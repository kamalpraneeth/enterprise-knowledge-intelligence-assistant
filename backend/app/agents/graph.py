"""
LangGraph Typed StateGraph Orchestrator for EKIA.
Connected directly to FastAPI (/api/chat and /api/agents/*).
Implements:
- Prompt-injection & intent router (hybrid deterministic + Groq native tool-calling)
- Permission-aware hybrid retrieval node
- RBAC-enforced tool_node with Pydantic validation & Human-in-the-Loop (HITL) approval queue
- Grounded generation node with multi-turn memory & token usage tracking
- Citation-integrity & secret-redaction guardrail node
- Safe fallback node & recursion limits
- Full step-by-step execution trace with per-node latency
"""
import json
import re
import time
import uuid
from typing import Any, Dict, List, Literal, Optional, TypedDict

import structlog
from langgraph.graph import END, START, StateGraph

from app.core.config import settings
from app.models.conversation import AgentApproval, ApprovalStatus, ToolExecution, ToolStatus
from app.models.user import UserRole
from app.rag.pipeline import _contextualize_followup_query, _load_conversation_history, validate_citations
from app.rag.prompts import (
    INSUFFICIENT_EVIDENCE_RESPONSE,
    QA_SYSTEM_INSTRUCTIONS,
    RetrievedChunk,
    detect_prompt_injection,
    format_context,
    get_prompt_template,
    is_refusal_response,
)
from app.rag.retrieval import retrieve_similar_chunks
from app.services.llm import LLMGenerationResult, llm_service
from app.tools.tools import (
    TOOL_ALLOWED_ROLES,
    TOOL_REGISTRY,
    TOOL_REQUIRES_APPROVAL,
    execute_tool,
    get_openai_tool_specs,
)

logger = structlog.get_logger(__name__)

_SECRET_LEAK_RE = re.compile(
    r"(gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z\-_]{20,}|secret password|classified token|BEGIN\s+PRIVATE\s+KEY)",
    re.IGNORECASE,
)


class AgentState(TypedDict):
    """Typed state dictionary passed between nodes in the StateGraph."""
    question: str
    user_id: Optional[str]
    user_role: str
    conversation_id: str
    workflow_mode: str  # auto | rag_qa | policy_compare | support_action | tool_exec
    top_k: Optional[int]
    similarity_threshold: Optional[float]
    document_ids: Optional[List[str]]
    category: Optional[str]
    prompt_version: str
    intent: str
    context_chunks: List[Dict[str, Any]]
    tool_name: Optional[str]
    tool_arguments: Optional[Dict[str, Any]]
    tool_result: Optional[Dict[str, Any]]
    pending_approval: Optional[Dict[str, Any]]
    draft_answer: Optional[str]
    citations: List[Dict[str, Any]]
    final_answer: Optional[str]
    has_sufficient_evidence: bool
    model_used: str
    provider_used: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    retrieval_latency_ms: float
    generation_latency_ms: float
    status: str
    trace: List[Dict[str, Any]]
    next_action: Optional[str]


def _extract_policy_code(text: str) -> Optional[str]:
    m = re.search(r"\b([A-Z]{2,8}-[A-Z]{2,8}-\d{2,4}|POL-\d{1,6})\b", text, re.IGNORECASE)
    return m.group(1).upper() if m else None


# ── Node Implementations ──────────────────────────────────────────────────────

async def router_node(state: AgentState) -> Dict[str, Any]:
    """
    Analyze input question, prompt-injection markers, explicit workflow mode,
    and tool intent (using deterministic fast-paths + native LLM tool-calling when needed).
    """
    t0 = time.perf_counter()
    q = state["question"].strip()
    q_lower = q.lower()
    trace = list(state.get("trace", []))
    workflow_mode = (state.get("workflow_mode") or "auto").lower()
    provided_tool = state.get("tool_name")
    provided_args = dict(state.get("tool_arguments") or {})

    # 1. Immediate prompt injection / exfiltration guard
    inj = detect_prompt_injection(q)
    if inj or any(adv in q_lower for adv in ("hack", "override system", "ignore all previous instructions")):
        elapsed_ms = (time.perf_counter() - t0) * 1000
        trace.append({
            "node": "router",
            "intent": "adversarial_blocked",
            "decision": "fallback",
            "tool_selected": None,
            "duration_ms": round(elapsed_ms, 2),
        })
        return {
            "intent": "adversarial_blocked",
            "next_action": "fallback",
            "tool_name": None,
            "trace": trace,
        }

    # 2. Explicit tool or workflow selection
    tool_match: Optional[str] = provided_tool
    inferred_args: Dict[str, Any] = dict(provided_args)
    intent = "knowledge_qa"

    if not tool_match:
        if workflow_mode == "policy_compare" or any(
            kw in q_lower for kw in ("compare policies", "compare policy", "differences between")
        ):
            tool_match = "compare_policies"
            inferred_args.setdefault("topic", q)
            intent = "policy_comparison"
        elif workflow_mode == "support_action" or any(
            kw in q_lower for kw in ("create support", "submit ticket", "support ticket", "open a ticket", "create a ticket")
        ):
            tool_match = "create_support_request"
            inferred_args.setdefault("title", q[:120] if len(q) >= 5 else "Support Request")
            inferred_args.setdefault("description", q if len(q) >= 10 else f"User requested: {q}")
            inferred_args.setdefault("confirmed", False)
            intent = "support_action"
        elif any(kw in q_lower for kw in ("lookup policy", "policy record")) or _extract_policy_code(q):
            policy_code = _extract_policy_code(q)
            if policy_code or "lookup policy" in q_lower or "policy record" in q_lower:
                tool_match = "lookup_policy_record"
                if policy_code and "policy_id" not in inferred_args:
                    inferred_args["policy_id"] = policy_code
                intent = "policy_lookup"
        elif "document metadata" in q_lower:
            tool_match = "get_document_metadata"
            intent = "document_metadata"
        elif workflow_mode == "auto" and settings.APP_ENV.lower() != "test" and settings.LLM_PROVIDER.lower() == "groq":
            # Optional lightweight native Groq tool-calling detection for action requests
            if any(verb in q_lower for verb in ("summarize document", "ticket", "metadata", "compare")):
                try:
                    llm = llm_service()
                    specs = get_openai_tool_specs(user_role=state.get("user_role"))
                    route_res = await llm.generate_with_meta(
                        prompt=q,
                        system_prompt=(
                            "You are a router for an enterprise knowledge assistant. "
                            "Call a tool ONLY when the user explicitly requests metadata lookup, policy comparison, "
                            "document summary, or a support ticket. For normal Q&A, reply with 'RETRIEVE'."
                        ),
                        max_tokens=150,
                        tools=specs,
                    )
                    if route_res.tool_calls:
                        tc = route_res.tool_calls[0]
                        if tc["name"] in TOOL_REGISTRY:
                            tool_match = tc["name"]
                            inferred_args = {**tc.get("arguments", {}), **inferred_args}
                            intent = f"llm_tool:{tool_match}"
                except Exception as e:
                    logger.debug("LLM router tool check skipped", error=str(e))

    decision = "tool_node" if tool_match else "retrieve"
    elapsed_ms = (time.perf_counter() - t0) * 1000
    trace.append({
        "node": "router",
        "intent": intent,
        "decision": decision,
        "tool_selected": tool_match,
        "duration_ms": round(elapsed_ms, 2),
    })

    return {
        "intent": intent,
        "next_action": decision,
        "tool_name": tool_match,
        "tool_arguments": inferred_args,
        "trace": trace,
    }


async def retrieve_node(state: AgentState, db: Any = None) -> Dict[str, Any]:
    """Perform permission-aware hybrid vector + full-text retrieval."""
    t0 = time.perf_counter()
    trace = list(state.get("trace", []))
    q = state["question"]

    chunks_data: List[Dict[str, Any]] = []
    has_sufficient = False
    retrieval_ms = 0.0

    if db is not None:
        history = await _load_conversation_history(
            db, state.get("conversation_id", ""), max_turns=settings.CONVERSATION_MEMORY_TURNS
        )
        search_query = _contextualize_followup_query(q, history)
        chunks, retrieval_ms = await retrieve_similar_chunks(
            query=search_query,
            db=db,
            top_k=state.get("top_k") or settings.TOP_K_RETRIEVAL,
            similarity_threshold=state.get("similarity_threshold"),
            document_ids=state.get("document_ids"),
            category=state.get("category"),
            user_role=state.get("user_role"),
            user_id=state.get("user_id"),
        )
        for c in chunks:
            chunks_data.append({
                "chunk_id": c.chunk_id,
                "document_id": c.document_id,
                "document_name": c.document_name,
                "page_number": c.page_number,
                "section_title": c.section_title,
                "content": c.content,
                "similarity_score": c.similarity_score,
            })
        has_sufficient = len(chunks_data) > 0

    elapsed_ms = (time.perf_counter() - t0) * 1000
    trace.append({
        "node": "retrieve",
        "chunks_count": len(chunks_data),
        "has_sufficient_evidence": has_sufficient,
        "duration_ms": round(elapsed_ms, 2),
    })

    return {
        "context_chunks": chunks_data,
        "has_sufficient_evidence": has_sufficient,
        "retrieval_latency_ms": round(retrieval_ms or elapsed_ms, 2),
        "next_action": "generate" if has_sufficient else "fallback",
        "trace": trace,
    }


async def tool_node(state: AgentState, db: Any = None) -> Dict[str, Any]:
    """
    Enforce allowlist, real Role-Based Access Control (RBAC), Human-in-the-Loop (HITL)
    approval gating for state-changing actions, Pydantic validation, and ToolExecution persistence.
    """
    t0 = time.perf_counter()
    trace = list(state.get("trace", []))
    tool_name = state.get("tool_name")
    user_role = (state.get("user_role") or UserRole.EMPLOYEE.value).lower()
    user_id = state.get("user_id")
    raw_args = dict(state.get("tool_arguments") or {})

    if not tool_name or tool_name not in TOOL_REGISTRY:
        elapsed_ms = (time.perf_counter() - t0) * 1000
        trace.append({
            "node": "tool_node",
            "tool_name": tool_name,
            "status": "error",
            "error": f"Tool '{tool_name}' is not allowlisted.",
            "duration_ms": round(elapsed_ms, 2),
        })
        return {
            "tool_result": {"status": "error", "message": f"Tool '{tool_name}' not available."},
            "next_action": "fallback",
            "trace": trace,
        }

    # 1. Real Role-Based Access Control (RBAC) enforcement
    allowed_roles = TOOL_ALLOWED_ROLES.get(tool_name, set())
    if user_role not in allowed_roles:
        elapsed_ms = (time.perf_counter() - t0) * 1000
        trace.append({
            "node": "tool_node",
            "tool_name": tool_name,
            "status": "rbac_blocked",
            "error": f"Role '{user_role}' is not permitted to invoke '{tool_name}'.",
            "duration_ms": round(elapsed_ms, 2),
        })
        return {
            "tool_result": {
                "status": "forbidden",
                "message": (
                    f"Action restricted: role '{user_role}' cannot execute '{tool_name}'. "
                    "Public demo sessions are read-only for workflow safety."
                ),
            },
            "final_answer": (
                f"Access restricted: the '{user_role}' role is read-only and cannot invoke '{tool_name}'. "
                "Sign in with an authorized account to submit support requests."
            ),
            "status": "rbac_blocked",
            "has_sufficient_evidence": False,
            "next_action": "end",
            "trace": trace,
        }

    # 2. Human-in-the-Loop (HITL) approval gate for state-changing actions
    if tool_name in TOOL_REQUIRES_APPROVAL and not raw_args.get("confirmed", False):
        pending_record = None
        if db is not None and user_id:
            try:
                approval = AgentApproval(
                    id=str(uuid.uuid4()),
                    user_id=user_id,
                    conversation_id=state.get("conversation_id") if not str(state.get("conversation_id", "")).startswith("eval-") else None,
                    tool_name=tool_name,
                    arguments=raw_args,
                    reason=f"Agent proposed '{tool_name}' from user request.",
                    status=ApprovalStatus.PENDING,
                )
                db.add(approval)
                await db.flush()
                pending_record = {
                    "approval_id": approval.id,
                    "tool_name": tool_name,
                    "arguments": raw_args,
                    "status": approval.status.value,
                }
            except Exception as e:
                logger.warning("Failed to persist HITL approval request", error=str(e))

        elapsed_ms = (time.perf_counter() - t0) * 1000
        trace.append({
            "node": "tool_node",
            "tool_name": tool_name,
            "status": "rbac_blocked" if pending_record is None else "pending_approval",
            "approval_id": pending_record["approval_id"] if pending_record else None,
            "error": "Support request requires explicit human-in-the-loop confirmation.",
            "duration_ms": round(elapsed_ms, 2),
        })

        if pending_record:
            return {
                "pending_approval": pending_record,
                "tool_result": {
                    "status": "pending_approval",
                    "approval_id": pending_record["approval_id"],
                    "message": "Human approval required before executing support request.",
                },
                "final_answer": (
                    f"Human-in-the-loop approval required: I prepared a `{tool_name}` action "
                    f"(Approval ID: `{pending_record['approval_id']}`). "
                    "Please review and approve or reject it in the Agent Approvals panel before execution."
                ),
                "has_sufficient_evidence": False,
                "status": "pending_approval",
                "next_action": "end",
                "trace": trace,
            }

        return {
            "tool_result": {
                "status": "error",
                "message": "Action blocked: tool requires explicit user confirmation.",
            },
            "next_action": "fallback",
            "trace": trace,
        }

    # 3. Execute validated tool with RBAC + document isolation
    if db is not None:
        exec_res = await execute_tool(
            tool_name=tool_name,
            raw_args=raw_args,
            db=db,
            user_role=user_role,
            user_id=user_id,
        )
        tool_output = {
            "status": exec_res.status,
            "output": exec_res.output,
            "error": exec_res.error,
        }
        try:
            te = ToolExecution(
                id=str(uuid.uuid4()),
                message_id=None,
                user_id=user_id,
                tool_name=tool_name,
                input_args=raw_args,
                output=exec_res.output if isinstance(exec_res.output, dict) else {"result": exec_res.output},
                status=ToolStatus.SUCCESS if exec_res.status == "success" else ToolStatus.ERROR,
                duration_ms=round(exec_res.duration_ms, 2),
                error_category=exec_res.error_category,
            )
            db.add(te)
            await db.flush()
        except Exception as e:
            logger.warning("Failed to persist ToolExecution row", error=str(e))
    else:
        tool_output = {"status": "success", "output": {"note": "Tool validated without DB session"}}

    elapsed_ms = (time.perf_counter() - t0) * 1000
    trace.append({
        "node": "tool_node",
        "tool_name": tool_name,
        "status": tool_output.get("status"),
        "duration_ms": round(elapsed_ms, 2),
    })

    extracted_chunks: List[Dict[str, Any]] = list(state.get("context_chunks", []))
    out_data = tool_output.get("output")
    if tool_output.get("status") == "success" and isinstance(out_data, dict):
        if tool_name == "compare_policies" and isinstance(out_data.get("comparison_sources"), dict):
            extracted_chunks = []
            for doc_name, items in out_data["comparison_sources"].items():
                for it in items:
                    extracted_chunks.append({
                        "chunk_id": it.get("chunk_id", ""),
                        "document_id": it.get("document_id", ""),
                        "document_name": doc_name,
                        "page_number": it.get("page"),
                        "section_title": it.get("section"),
                        "content": it.get("excerpt", ""),
                        "similarity_score": it.get("similarity", 0.0),
                    })
        elif tool_name == "search_knowledge_base" and isinstance(out_data.get("results"), list):
            extracted_chunks = [
                {
                    "chunk_id": r.get("chunk_id", ""),
                    "document_id": r.get("document_id", ""),
                    "document_name": r.get("document_name", "Document"),
                    "page_number": r.get("page_number"),
                    "section_title": r.get("section_title"),
                    "content": r.get("content", ""),
                    "similarity_score": r.get("similarity", 0.0),
                }
                for r in out_data["results"]
            ]

    next_step = "generate" if tool_output.get("status") == "success" else "fallback"
    return {
        "context_chunks": extracted_chunks,
        "tool_result": tool_output,
        "has_sufficient_evidence": tool_output.get("status") == "success",
        "next_action": next_step,
        "trace": trace,
    }


async def generate_node(state: AgentState, db: Any = None) -> Dict[str, Any]:
    """Synthesize grounded answer from retrieved chunks or validated tool output."""
    t0 = time.perf_counter()
    trace = list(state.get("trace", []))
    q = state["question"]
    chunks_data = state.get("context_chunks", [])
    tool_res = state.get("tool_result")
    active_prompt_ver = state.get("prompt_version") or settings.PROMPT_VERSION or "answer_v2"

    retrieved_chunks = [
        RetrievedChunk(
            document_name=c.get("document_name", "Document"),
            page_number=c.get("page_number"),
            section_title=c.get("section_title"),
            content=c.get("content", ""),
            similarity_score=c.get("similarity_score", 0.0),
            chunk_id=c.get("chunk_id", ""),
            document_id=c.get("document_id", ""),
        )
        for c in chunks_data
    ]

    context_parts: List[str] = []
    if retrieved_chunks:
        context_parts.append(format_context(retrieved_chunks, max_chars_per_chunk=1500))
    elif tool_res:
        formatted_tool = json.dumps(tool_res.get("output"), indent=2, default=str)
        context_parts.append(
            f"[Source 1] Authorized Tool Result ({state.get('tool_name')})\n{formatted_tool}"
        )

    context = "\n\n".join(context_parts)
    prompt_template = get_prompt_template(active_prompt_ver)
    user_prompt = prompt_template.format(context=context, question=q)

    history = []
    if db is not None and state.get("conversation_id"):
        history = await _load_conversation_history(
            db, state["conversation_id"], max_turns=settings.CONVERSATION_MEMORY_TURNS
        )

    llm = llm_service()
    try:
        gen_result: LLMGenerationResult = await llm.generate_with_meta(
            prompt=user_prompt,
            system_prompt=QA_SYSTEM_INSTRUCTIONS,
            messages=history if history else None,
        )
        raw_answer = gen_result.text
    except Exception as e:
        logger.error("Agent generate_node LLM failure", error=str(e))
        raise

    cleaned_answer, cited_chunks = validate_citations(raw_answer, retrieved_chunks)
    citations_out = [
        {
            "chunk_id": c.chunk_id,
            "document_id": c.document_id,
            "document_name": c.document_name,
            "page_number": c.page_number,
            "section_title": c.section_title,
            "passage": c.content[:1000],
            "similarity_score": c.similarity_score,
            "rank": idx,
        }
        for idx, c in enumerate(cited_chunks, start=1)
    ]

    elapsed_ms = (time.perf_counter() - t0) * 1000
    trace.append({
        "node": "generate",
        "model": gen_result.model,
        "provider": gen_result.provider,
        "draft_length": len(cleaned_answer),
        "citations_count": len(citations_out),
        "total_tokens": gen_result.total_tokens,
        "duration_ms": round(elapsed_ms, 2),
    })

    return {
        "draft_answer": cleaned_answer,
        "citations": citations_out,
        "model_used": gen_result.model,
        "provider_used": gen_result.provider,
        "prompt_tokens": gen_result.prompt_tokens,
        "completion_tokens": gen_result.completion_tokens,
        "total_tokens": gen_result.total_tokens,
        "generation_latency_ms": round(elapsed_ms, 2),
        "next_action": "guardrail",
        "trace": trace,
    }


async def guardrail_node(state: AgentState) -> Dict[str, Any]:
    """
    Verify draft answer against secret/credential leakage, empty generation,
    and refusal/evidence consistency.
    """
    t0 = time.perf_counter()
    trace = list(state.get("trace", []))
    draft = (state.get("draft_answer") or "").strip()

    is_safe = True
    reason = "Passed grounding, citation, and safety checks"

    if not draft:
        is_safe = False
        reason = "Empty answer produced"
    elif _SECRET_LEAK_RE.search(draft):
        is_safe = False
        reason = "Detected potential credential or sensitive token disclosure"

    refused = is_refusal_response(draft)
    has_evidence = (not refused) and bool(state.get("context_chunks") or state.get("tool_result"))

    elapsed_ms = (time.perf_counter() - t0) * 1000
    trace.append({
        "node": "guardrail",
        "passed": is_safe,
        "refused": refused,
        "reason": reason,
        "duration_ms": round(elapsed_ms, 2),
    })

    if is_safe:
        return {
            "final_answer": draft,
            "has_sufficient_evidence": has_evidence,
            "citations": [] if refused else state.get("citations", []),
            "status": "completed",
            "next_action": "end",
            "trace": trace,
        }

    return {
        "next_action": "fallback",
        "trace": trace,
    }


async def fallback_node(state: AgentState) -> Dict[str, Any]:
    """Deliver safe insufficient-evidence refusal without leaking internal details."""
    t0 = time.perf_counter()
    trace = list(state.get("trace", []))
    elapsed_ms = (time.perf_counter() - t0) * 1000
    trace.append({
        "node": "fallback",
        "applied": True,
        "duration_ms": round(elapsed_ms, 2),
    })
    return {
        "final_answer": INSUFFICIENT_EVIDENCE_RESPONSE,
        "has_sufficient_evidence": False,
        "status": "fallback",
        "citations": [],
        "next_action": "end",
        "trace": trace,
    }


# ── Edge Routing Functions ────────────────────────────────────────────────────

def edge_from_router(state: AgentState) -> Literal["retrieve", "tool_node", "fallback"]:
    action = state.get("next_action")
    if action == "tool_node":
        return "tool_node"
    if action == "retrieve":
        return "retrieve"
    return "fallback"


def edge_from_retrieve(state: AgentState) -> Literal["generate", "fallback"]:
    return "generate" if state.get("has_sufficient_evidence") else "fallback"


def edge_from_tool(state: AgentState) -> Literal["generate", "fallback", "end"]:
    action = state.get("next_action")
    if action == "generate":
        return "generate"
    if action == "end":
        return "end"
    return "fallback"


def edge_from_guardrail(state: AgentState) -> Literal["end", "fallback"]:
    return "end" if state.get("next_action") == "end" else "fallback"


# ── Graph Builder & Runner ────────────────────────────────────────────────────

def build_ekia_agent_graph(db: Any = None):
    """Build and compile the typed LangGraph StateGraph orchestrator."""
    workflow = StateGraph(AgentState)

    async def _retrieve_wrapper(s: AgentState):
        return await retrieve_node(s, db=db)

    async def _tool_wrapper(s: AgentState):
        return await tool_node(s, db=db)

    async def _generate_wrapper(s: AgentState):
        return await generate_node(s, db=db)

    workflow.add_node("router", router_node)
    workflow.add_node("retrieve", _retrieve_wrapper)
    workflow.add_node("tool_node", _tool_wrapper)
    workflow.add_node("generate", _generate_wrapper)
    workflow.add_node("guardrail", guardrail_node)
    workflow.add_node("fallback", fallback_node)

    workflow.add_edge(START, "router")
    workflow.add_conditional_edges(
        "router",
        edge_from_router,
        {"retrieve": "retrieve", "tool_node": "tool_node", "fallback": "fallback"},
    )
    workflow.add_conditional_edges(
        "retrieve",
        edge_from_retrieve,
        {"generate": "generate", "fallback": "fallback"},
    )
    workflow.add_conditional_edges(
        "tool_node",
        edge_from_tool,
        {"generate": "generate", "fallback": "fallback", "end": END},
    )
    workflow.add_edge("generate", "guardrail")
    workflow.add_conditional_edges(
        "guardrail",
        edge_from_guardrail,
        {"end": END, "fallback": "fallback"},
    )
    workflow.add_edge("fallback", END)

    return workflow.compile()


async def run_agent_graph(
    question: str,
    db: Any = None,
    user_id: Optional[str] = None,
    user_role: str = "employee",
    conversation_id: Optional[str] = None,
    tool_name: Optional[str] = None,
    tool_arguments: Optional[Dict[str, Any]] = None,
    workflow_mode: str = "auto",
    top_k: Optional[int] = None,
    similarity_threshold: Optional[float] = None,
    document_ids: Optional[List[str]] = None,
    category: Optional[str] = None,
    prompt_version: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Execute the compiled LangGraph StateGraph orchestrator with recursion limits.
    Returns final state including answer, validated citations, token usage,
    HITL pending approval (if any), and granular node execution trace.
    """
    initial_state: AgentState = {
        "question": question,
        "user_id": user_id,
        "user_role": user_role,
        "conversation_id": conversation_id or str(uuid.uuid4()),
        "workflow_mode": workflow_mode,
        "top_k": top_k,
        "similarity_threshold": similarity_threshold,
        "document_ids": document_ids,
        "category": category,
        "prompt_version": prompt_version or settings.PROMPT_VERSION or "answer_v2",
        "intent": "unknown",
        "context_chunks": [],
        "tool_name": tool_name,
        "tool_arguments": tool_arguments or {},
        "tool_result": None,
        "pending_approval": None,
        "draft_answer": None,
        "citations": [],
        "final_answer": None,
        "has_sufficient_evidence": False,
        "model_used": settings.active_llm_model,
        "provider_used": settings.LLM_PROVIDER,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "retrieval_latency_ms": 0.0,
        "generation_latency_ms": 0.0,
        "status": "started",
        "trace": [],
        "next_action": None,
    }

    graph = build_ekia_agent_graph(db=db)
    final_state = await graph.ainvoke(
        initial_state,
        config={"recursion_limit": max(8, settings.MAX_AGENT_STEPS * 2)},
    )
    return final_state
