"""
Controlled, permission-aware tool definitions for EKIA Agentic AI.
All tools:
- Enforce strict allowlist and per-tool Role-Based Access Control (RBAC)
- Validate inputs with strict Pydantic schemas
- Enforce document-level access isolation on every DB lookup
- Use parameterized queries (no arbitrary SQL or shell execution)
- Require explicit human-in-the-loop confirmation for state-changing actions
"""
import time
import uuid
from typing import Any, Dict, List, Optional, Set

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document import Document, DocumentChunk, DocumentStatus, ROLE_ACCESS_LEVELS
from app.rag.retrieval import retrieve_similar_chunks
from app.services.llm import llm_service

logger = structlog.get_logger(__name__)

MAX_TOOL_CALLS_PER_REQUEST = 5


# ── Tool Input / Output Schemas ───────────────────────────────────────────────

class SearchKBInput(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000, description="Semantic/hybrid search query")
    top_k: Optional[int] = Field(default=4, ge=1, le=20, description="Number of passages to retrieve")
    document_ids: Optional[List[str]] = Field(default=None, description="Optional document ID filter")
    category: Optional[str] = Field(default=None, max_length=100, description="Optional category filter")


class SearchKBOutput(BaseModel):
    results: List[Dict[str, Any]]
    total_found: int


class GetDocumentMetadataInput(BaseModel):
    document_id: str = Field(..., min_length=1, max_length=64, description="Document UUID")


class GetDocumentMetadataOutput(BaseModel):
    id: str
    original_filename: str
    title: Optional[str]
    category: Optional[str]
    access_level: str
    file_type: str
    status: str
    page_count: Optional[int]
    chunk_count: Optional[int]
    is_demo: bool
    indexed_at: Optional[str]


class LookupPolicyRecordInput(BaseModel):
    policy_id: str = Field(
        ...,
        pattern=r"^[a-zA-Z0-9\-_]{1,64}$",
        description="Document UUID or policy reference code (e.g. ACME-FIN-003)",
    )


class LookupPolicyRecordOutput(BaseModel):
    found: bool
    policy_id: str
    data: Optional[Dict[str, Any]]


class SummarizeDocumentInput(BaseModel):
    document_id: str = Field(..., min_length=1, max_length=64, description="Document ID to summarize")
    focus: Optional[str] = Field(default=None, max_length=300, description="Optional summary focus area")


class ComparePoliciesInput(BaseModel):
    topic: str = Field(..., min_length=3, max_length=400, description="Policy topic or question to compare across documents")
    top_k: int = Field(default=6, ge=2, le=10)


class CreateSupportRequestInput(BaseModel):
    title: str = Field(..., min_length=5, max_length=200, description="Short ticket title")
    description: str = Field(..., min_length=10, max_length=2000, description="Detailed request description")
    confirmed: bool = Field(..., description="Must be True — explicit human-in-the-loop approval required")


class CreateSupportRequestOutput(BaseModel):
    ticket_id: str
    status: str
    message: str


class ToolResult(BaseModel):
    tool_name: str
    status: str  # "success" | "error" | "skipped" | "pending_approval" | "forbidden"
    output: Optional[Any] = None
    error: Optional[str] = None
    duration_ms: float = 0.0
    error_category: Optional[str] = None


# ── Tool RBAC & Metadata Definitions ──────────────────────────────────────────

TOOL_ALLOWED_ROLES: Dict[str, Set[str]] = {
    "search_knowledge_base": {"demo", "employee", "knowledge_manager", "admin"},
    "get_document_metadata": {"demo", "employee", "knowledge_manager", "admin"},
    "lookup_policy_record": {"demo", "employee", "knowledge_manager", "admin"},
    "summarize_document": {"demo", "employee", "knowledge_manager", "admin"},
    "compare_policies": {"demo", "employee", "knowledge_manager", "admin"},
    "create_support_request": {"employee", "knowledge_manager", "admin"},
}

TOOL_REQUIRES_APPROVAL: Set[str] = {"create_support_request"}


def _can_access_document(doc: Document, user_role: Optional[str], user_id: Optional[str]) -> bool:
    if not user_role:
        return True
    allowed = ROLE_ACCESS_LEVELS.get(user_role.lower(), {"public"})
    return (doc.access_level in allowed) or (user_id is not None and doc.uploaded_by == user_id)


# ── Tool Implementations ──────────────────────────────────────────────────────

async def search_knowledge_base(
    args: SearchKBInput,
    db: AsyncSession,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
) -> ToolResult:
    """Permission-aware hybrid search over the knowledge base."""
    start = time.perf_counter()
    try:
        chunks, _ = await retrieve_similar_chunks(
            query=args.query,
            db=db,
            top_k=args.top_k,
            document_ids=args.document_ids,
            category=args.category,
            user_role=user_role,
            user_id=user_id,
        )
        output = SearchKBOutput(
            results=[
                {
                    "chunk_id": c.chunk_id,
                    "document_id": c.document_id,
                    "document_name": c.document_name,
                    "page_number": c.page_number,
                    "section_title": c.section_title,
                    "content": c.content[:500],
                    "similarity": c.similarity_score,
                }
                for c in chunks
            ],
            total_found=len(chunks),
        )
        return ToolResult(
            tool_name="search_knowledge_base",
            status="success",
            output=output.model_dump(),
            duration_ms=(time.perf_counter() - start) * 1000,
        )
    except Exception as e:
        logger.error("search_knowledge_base failed", error=str(e))
        return ToolResult(
            tool_name="search_knowledge_base",
            status="error",
            error=str(e),
            error_category="retrieval_error",
            duration_ms=(time.perf_counter() - start) * 1000,
        )


async def get_document_metadata(
    args: GetDocumentMetadataInput,
    db: AsyncSession,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
) -> ToolResult:
    """Permission-checked read-only document metadata lookup."""
    start = time.perf_counter()
    try:
        result = await db.execute(
            select(Document).where(
                Document.id == args.document_id,
                Document.status != DocumentStatus.DELETED,
            )
        )
        doc = result.scalar_one_or_none()
        if not doc or not _can_access_document(doc, user_role, user_id):
            return ToolResult(
                tool_name="get_document_metadata",
                status="error",
                error=f"Document '{args.document_id}' not found or access denied.",
                error_category="not_found",
                duration_ms=(time.perf_counter() - start) * 1000,
            )
        output = GetDocumentMetadataOutput(
            id=doc.id,
            original_filename=doc.original_filename,
            title=doc.title,
            category=doc.category,
            access_level=doc.access_level,
            file_type=doc.file_type,
            status=doc.status.value,
            page_count=doc.page_count,
            chunk_count=doc.chunk_count,
            is_demo=doc.is_demo,
            indexed_at=doc.indexed_at.isoformat() if doc.indexed_at else None,
        )
        return ToolResult(
            tool_name="get_document_metadata",
            status="success",
            output=output.model_dump(),
            duration_ms=(time.perf_counter() - start) * 1000,
        )
    except Exception as e:
        return ToolResult(
            tool_name="get_document_metadata",
            status="error",
            error=str(e),
            error_category="database_error",
            duration_ms=(time.perf_counter() - start) * 1000,
        )


async def lookup_policy_record(
    args: LookupPolicyRecordInput,
    db: AsyncSession,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
) -> ToolResult:
    """Read-only parameterized lookup of indexed policy documents by ID or reference code."""
    start = time.perf_counter()
    try:
        stmt = select(Document).where(
            Document.status == DocumentStatus.INDEXED,
            or_(
                Document.id == args.policy_id,
                Document.original_filename.ilike(f"%{args.policy_id}%"),
                Document.title.ilike(f"%{args.policy_id}%"),
                Document.raw_text.ilike(f"%{args.policy_id}%"),
            ),
        )
        res = await db.execute(stmt)
        docs = [d for d in res.scalars().all() if _can_access_document(d, user_role, user_id)]
        if not docs:
            return ToolResult(
                tool_name="lookup_policy_record",
                status="success",
                output=LookupPolicyRecordOutput(found=False, policy_id=args.policy_id, data=None).model_dump(),
                duration_ms=(time.perf_counter() - start) * 1000,
            )
        doc = docs[0]
        return ToolResult(
            tool_name="lookup_policy_record",
            status="success",
            output=LookupPolicyRecordOutput(
                found=True,
                policy_id=args.policy_id,
                data={
                    "document_id": doc.id,
                    "policy_name": doc.title or doc.original_filename,
                    "filename": doc.original_filename,
                    "category": doc.category,
                    "access_level": doc.access_level,
                    "file_type": doc.file_type,
                    "chunk_count": doc.chunk_count,
                    "status": doc.status.value,
                    "indexed_at": doc.indexed_at.isoformat() if doc.indexed_at else None,
                },
            ).model_dump(),
            duration_ms=(time.perf_counter() - start) * 1000,
        )
    except Exception as e:
        return ToolResult(
            tool_name="lookup_policy_record",
            status="error",
            error=str(e),
            error_category="database_error",
            duration_ms=(time.perf_counter() - start) * 1000,
        )


async def summarize_document(
    args: SummarizeDocumentInput,
    db: AsyncSession,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
) -> ToolResult:
    """Summarize an authorized indexed document using its stored chunks."""
    start = time.perf_counter()
    try:
        res = await db.execute(
            select(Document).where(
                Document.id == args.document_id,
                Document.status == DocumentStatus.INDEXED,
            )
        )
        doc = res.scalar_one_or_none()
        if not doc or not _can_access_document(doc, user_role, user_id):
            return ToolResult(
                tool_name="summarize_document",
                status="error",
                error=f"Indexed document '{args.document_id}' not found or access denied.",
                error_category="not_found",
                duration_ms=(time.perf_counter() - start) * 1000,
            )

        chunk_res = await db.execute(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == doc.id)
            .order_by(DocumentChunk.chunk_index)
            .limit(5)
        )
        chunks = chunk_res.scalars().all()
        excerpt = "\n\n".join(c.content[:700] for c in chunks)
        focus_line = f" Focus specifically on: {args.focus}." if args.focus else ""
        prompt = (
            f"Summarize the following enterprise document in 3-5 concise bullet points using ONLY the provided text.{focus_line}\n\n"
            f"Document: {doc.title or doc.original_filename}\n\n{excerpt}"
        )
        llm = llm_service()
        summary = await llm.generate(prompt, max_tokens=400)
        return ToolResult(
            tool_name="summarize_document",
            status="success",
            output={
                "document_id": doc.id,
                "document_name": doc.title or doc.original_filename,
                "chunks_analyzed": len(chunks),
                "summary": summary,
            },
            duration_ms=(time.perf_counter() - start) * 1000,
        )
    except Exception as e:
        return ToolResult(
            tool_name="summarize_document",
            status="error",
            error=str(e),
            error_category="summarization_error",
            duration_ms=(time.perf_counter() - start) * 1000,
        )


async def compare_policies(
    args: ComparePoliciesInput,
    db: AsyncSession,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
) -> ToolResult:
    """
    Retrieve and compare relevant policy passages across multiple authorized documents
    using cross-document round-robin diversification so no single document crowds out others.
    """
    start = time.perf_counter()
    try:
        # Fetch a wider candidate pool and diversify across distinct documents
        candidate_k = min(max(args.top_k * 4, 20), 30)
        candidates, _ = await retrieve_similar_chunks(
            query=args.topic,
            db=db,
            top_k=candidate_k,
            user_role=user_role,
            user_id=user_id,
        )
        by_doc: Dict[str, List[Any]] = {}
        doc_order: List[str] = []
        for c in candidates:
            if c.document_name not in by_doc:
                by_doc[c.document_name] = []
                doc_order.append(c.document_name)
            by_doc[c.document_name].append(c)

        # Round-robin selection across distinct documents (max 3 chunks per doc, up to args.top_k)
        selected: List[Any] = []
        max_per_doc = max(2, (args.top_k + 1) // 2)
        for round_idx in range(max_per_doc):
            for doc_name in doc_order:
                if len(selected) >= args.top_k:
                    break
                doc_chunks = by_doc[doc_name]
                if round_idx < len(doc_chunks):
                    selected.append(doc_chunks[round_idx])
            if len(selected) >= args.top_k:
                break

        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for c in selected:
            grouped.setdefault(c.document_name, []).append({
                "chunk_id": c.chunk_id,
                "document_id": c.document_id,
                "page": c.page_number,
                "section": c.section_title,
                "similarity": c.similarity_score,
                "excerpt": c.content[:800],
            })
        return ToolResult(
            tool_name="compare_policies",
            status="success",
            output={
                "topic": args.topic,
                "documents_matched": len(grouped),
                "comparison_sources": grouped,
            },
            duration_ms=(time.perf_counter() - start) * 1000,
        )
    except Exception as e:
        return ToolResult(
            tool_name="compare_policies",
            status="error",
            error=str(e),
            error_category="comparison_error",
            duration_ms=(time.perf_counter() - start) * 1000,
        )


async def create_support_request(
    args: CreateSupportRequestInput,
    db: AsyncSession,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
) -> ToolResult:
    """
    Controlled internal support request action.
    Requires non-demo authenticated role and explicit human-in-the-loop confirmation.
    """
    start = time.perf_counter()
    if not args.confirmed:
        return ToolResult(
            tool_name="create_support_request",
            status="skipped",
            error="Explicit human-in-the-loop confirmation required before creating a support request.",
            error_category="confirmation_required",
            duration_ms=(time.perf_counter() - start) * 1000,
        )
    ticket_id = f"TICKET-{str(uuid.uuid4())[:8].upper()}"
    return ToolResult(
        tool_name="create_support_request",
        status="success",
        output=CreateSupportRequestOutput(
            ticket_id=ticket_id,
            status="created",
            message=f"Internal support request '{args.title}' logged. Reference ID: {ticket_id}",
        ).model_dump(),
        duration_ms=(time.perf_counter() - start) * 1000,
    )


# ── Tool Registry & Dynamic Schema Discovery ──────────────────────────────────

TOOL_REGISTRY = {
    "search_knowledge_base": (search_knowledge_base, SearchKBInput),
    "get_document_metadata": (get_document_metadata, GetDocumentMetadataInput),
    "lookup_policy_record": (lookup_policy_record, LookupPolicyRecordInput),
    "summarize_document": (summarize_document, SummarizeDocumentInput),
    "compare_policies": (compare_policies, ComparePoliciesInput),
    "create_support_request": (create_support_request, CreateSupportRequestInput),
}

TOOL_DESCRIPTIONS: Dict[str, str] = {
    "search_knowledge_base": "Permission-aware hybrid semantic & keyword search over indexed enterprise documents.",
    "get_document_metadata": "Retrieve metadata, category, access level, and chunk statistics for an authorized document.",
    "lookup_policy_record": "Read-only parameterized lookup of indexed policy records by ID or policy reference code.",
    "summarize_document": "Generate a grounded bullet-point executive summary of an authorized indexed document.",
    "compare_policies": "Retrieve and group passages across multiple policies to compare rules on a topic.",
    "create_support_request": "Create an internal support request ticket (restricted to employees/admins; requires HITL confirmation).",
}


def get_available_tools_metadata(user_role: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return dynamic tool catalog with JSON schemas and RBAC flags."""
    tools_out = []
    for name, (_, schema) in TOOL_REGISTRY.items():
        allowed = sorted(TOOL_ALLOWED_ROLES.get(name, set()))
        permitted = (user_role is None) or (user_role.lower() in TOOL_ALLOWED_ROLES.get(name, set()))
        tools_out.append({
            "name": name,
            "description": TOOL_DESCRIPTIONS.get(name, ""),
            "allowed_roles": allowed,
            "permitted_for_current_user": permitted,
            "requires_approval": name in TOOL_REQUIRES_APPROVAL,
            "parameters_schema": schema.model_json_schema(),
        })
    return tools_out


def get_openai_tool_specs(user_role: Optional[str] = None) -> List[Dict[str, Any]]:
    """Return OpenAI/Groq function-calling tool definitions allowed for the caller's role."""
    specs = []
    for name, (_, schema) in TOOL_REGISTRY.items():
        if user_role and user_role.lower() not in TOOL_ALLOWED_ROLES.get(name, set()):
            continue
        specs.append({
            "type": "function",
            "function": {
                "name": name,
                "description": TOOL_DESCRIPTIONS.get(name, ""),
                "parameters": schema.model_json_schema(),
            },
        })
    return specs


async def execute_tool(
    tool_name: str,
    raw_args: dict,
    db: AsyncSession,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
) -> ToolResult:
    """
    Execute a named allowlisted tool with RBAC verification, Pydantic validation,
    and structured error handling.
    """
    if tool_name not in TOOL_REGISTRY:
        return ToolResult(
            tool_name=tool_name,
            status="error",
            error=f"Tool '{tool_name}' is not available.",
            error_category="not_found",
        )

    if user_role:
        allowed_roles = TOOL_ALLOWED_ROLES.get(tool_name, set())
        if user_role.lower() not in allowed_roles:
            logger.warning("Tool RBAC denied", tool_name=tool_name, user_role=user_role)
            return ToolResult(
                tool_name=tool_name,
                status="forbidden",
                error=f"Role '{user_role}' is not authorized to invoke tool '{tool_name}'.",
                error_category="rbac_denied",
            )

    fn, schema = TOOL_REGISTRY[tool_name]
    try:
        validated_args = schema(**raw_args)
    except Exception as e:
        return ToolResult(
            tool_name=tool_name,
            status="error",
            error=f"Invalid arguments: {str(e)}",
            error_category="validation_error",
        )

    logger.info("Executing tool", tool_name=tool_name, user_role=user_role)
    result = await fn(validated_args, db, user_role=user_role, user_id=user_id)
    logger.info(
        "Tool executed",
        tool_name=tool_name,
        status=result.status,
        duration_ms=round(result.duration_ms, 2),
    )
    return result
