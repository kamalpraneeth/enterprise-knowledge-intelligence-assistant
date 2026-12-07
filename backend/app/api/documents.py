"""
Document management API.
Upload, list, inspect chunks, reindex, and delete documents with
streaming size enforcement, magic-byte validation, document-level ACLs,
PostgreSQL raw_text persistence, and full audit logging.
"""
from datetime import datetime
import hashlib
from typing import List, Optional
import uuid

import structlog
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from pydantic import BaseModel
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user, require_admin, require_knowledge_manager
from app.core.rate_limit import get_client_ip, limiter
from app.db.session import get_db
from app.models.conversation import AuditEvent
from app.models.document import (
    Document,
    DocumentAccessLevel,
    DocumentChunk,
    DocumentStatus,
    ROLE_ACCESS_LEVELS,
)
from app.models.user import User, UserRole
from app.services.ingestion import (
    delete_upload_file,
    ingest_document,
    save_upload,
    validate_upload,
)

router = APIRouter()
logger = structlog.get_logger(__name__)

_READ_CHUNK_SIZE = 64 * 1024  # 64 KB streaming chunks to protect 512 MB RAM workers


class DocumentResponse(BaseModel):
    id: str
    original_filename: str
    file_type: str
    file_size_bytes: int
    title: Optional[str]
    description: Optional[str] = None
    category: Optional[str] = None
    access_level: str = DocumentAccessLevel.INTERNAL.value
    is_demo: bool = False
    embedding_model: Optional[str] = None
    status: str
    page_count: Optional[int]
    chunk_count: Optional[int]
    error_message: Optional[str]
    created_at: datetime
    indexed_at: Optional[datetime]

    class Config:
        from_attributes = True


class DocumentListResponse(BaseModel):
    items: List[DocumentResponse]
    total: int
    page: int
    page_size: int


class DocumentChunkOut(BaseModel):
    id: str
    chunk_index: int
    content: str
    page_number: Optional[int]
    section_title: Optional[str]
    token_count: Optional[int]
    embedding_model: Optional[str]


class DocumentChunksResponse(BaseModel):
    document_id: str
    document_name: str
    access_level: str
    total_chunks: int
    chunks: List[DocumentChunkOut]


def _to_doc_response(doc: Document) -> DocumentResponse:
    return DocumentResponse(
        id=doc.id,
        original_filename=doc.original_filename,
        file_type=doc.file_type,
        file_size_bytes=doc.file_size_bytes,
        title=doc.title,
        description=doc.description,
        category=doc.category,
        access_level=doc.access_level,
        is_demo=bool(doc.is_demo),
        embedding_model=doc.embedding_model,
        status=doc.status.value,
        page_count=doc.page_count,
        chunk_count=doc.chunk_count,
        error_message=doc.error_message,
        created_at=doc.created_at,
        indexed_at=doc.indexed_at,
    )


def _allowed_levels(user: User) -> List[str]:
    return list(ROLE_ACCESS_LEVELS.get(user.role.value, {DocumentAccessLevel.PUBLIC.value}))


def _can_access_document(doc: Document, user: User) -> bool:
    allowed = _allowed_levels(user)
    return (doc.access_level in allowed) or (doc.uploaded_by == user.id)


async def _read_upload_bounded(file: UploadFile, max_bytes: int) -> bytes:
    """Read UploadFile in fixed 64 KB chunks and reject immediately if max_bytes is exceeded."""
    chunks: List[bytes] = []
    total = 0
    while True:
        chunk = await file.read(_READ_CHUNK_SIZE)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(
                f"File exceeds maximum allowed size of {settings.MAX_FILE_SIZE_MB} MB."
            )
        chunks.append(chunk)
    return b"".join(chunks)


async def _run_ingestion(document_id: str) -> None:
    """Run document ingestion in an isolated DB session."""
    from app.db.session import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        await ingest_document(document_id, db)


@router.post(
    "/upload",
    response_model=DocumentResponse,
    status_code=201,
    summary="Upload a document",
)
@limiter.limit("20/minute")
async def upload_document(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: Optional[str] = Form(default=None),
    description: Optional[str] = Form(default=None),
    category: Optional[str] = Form(default=None),
    access_level: str = Form(default=DocumentAccessLevel.INTERNAL.value),
    sync: bool = Query(default=False, description="Await indexing before returning"),
    current_user: User = Depends(require_knowledge_manager()),
    db: AsyncSession = Depends(get_db),
):
    """
    Upload a PDF, DOCX, TXT, Markdown, or CSV document with streaming size caps,
    magic-byte validation, document-level ACL assignment, and persistent indexing.
    """
    try:
        validated_level = DocumentAccessLevel(access_level.lower()).value
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid access_level '{access_level}'. Allowed: {[lvl.value for lvl in DocumentAccessLevel]}",
        )

    if validated_level == DocumentAccessLevel.RESTRICTED.value and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Only administrators can assign the 'restricted' access level.",
        )

    try:
        content = await _read_upload_bounded(file, settings.max_file_size_bytes)
        await validate_upload(
            file.filename or "unknown",
            file.content_type or "",
            len(content),
            file_bytes=content,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    filename = file.filename or "document.txt"
    ext = filename.rsplit(".", 1)[-1].lower()
    raw_hash = hashlib.sha256(content).hexdigest()

    stored_filename = await save_upload(filename, content)

    doc = Document(
        id=str(uuid.uuid4()),
        filename=stored_filename,
        original_filename=filename,
        file_type=ext,
        file_size_bytes=len(content),
        title=(title.strip() if title else None),
        description=(description.strip() if description else None),
        category=(category.strip() if category else "General"),
        access_level=validated_level,
        is_demo=False,
        content_hash=raw_hash,
        status=DocumentStatus.PENDING,
        uploaded_by=current_user.id,
    )
    db.add(doc)
    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="document_upload",
            resource_type="document",
            resource_id=doc.id,
            details={
                "filename": doc.original_filename,
                "file_type": doc.file_type,
                "file_size_bytes": doc.file_size_bytes,
                "access_level": doc.access_level,
                "category": doc.category,
            },
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()
    await db.refresh(doc)

    logger.info("Document uploaded", document_id=doc.id, filename=doc.original_filename)

    if sync:
        await ingest_document(doc.id, db)
        await db.refresh(doc)
    else:
        background_tasks.add_task(_run_ingestion, doc.id)

    return _to_doc_response(doc)


@router.get("/", response_model=DocumentListResponse, summary="List authorized documents")
async def list_documents(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    category: Optional[str] = Query(default=None),
    access_level: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List documents visible to the caller's role with pagination and filtering."""
    allowed = _allowed_levels(current_user)
    query = select(Document).where(
        Document.status != DocumentStatus.DELETED,
        or_(
            Document.access_level.in_(allowed),
            Document.uploaded_by == current_user.id,
        ),
    )

    if status_filter:
        try:
            query = query.where(Document.status == DocumentStatus(status_filter))
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Invalid status: {status_filter}")

    if category:
        query = query.where(Document.category.ilike(f"%{category}%"))

    if access_level:
        query = query.where(Document.access_level == access_level.lower())

    if search:
        query = query.where(
            or_(
                Document.original_filename.ilike(f"%{search}%"),
                Document.title.ilike(f"%{search}%"),
                Document.category.ilike(f"%{search}%"),
            )
        )

    count_result = await db.execute(select(func.count()).select_from(query.subquery()))
    total = count_result.scalar() or 0

    query = query.order_by(Document.created_at.desc())
    query = query.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(query)
    docs = result.scalars().all()

    return DocumentListResponse(
        items=[_to_doc_response(d) for d in docs],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/reindex-all", summary="Re-embed all active documents and rebuild vector index (admin)")
async def reindex_all_documents(
    request: Request,
    force: bool = Query(
        default=False,
        description="Re-embed even if document already uses the active embedding model",
    ),
    current_user: User = Depends(require_admin()),
    db: AsyncSession = Depends(get_db),
):
    """
    Rebuild embeddings for all non-deleted documents using the currently active embedding
    provider and refresh the PostgreSQL pgvector HNSW index when running on PostgreSQL.
    """
    from app.services.embedding import embedding_service

    embedder = embedding_service()
    target_model = embedder.model_name

    res = await db.execute(
        select(Document)
        .where(Document.status != DocumentStatus.DELETED)
        .order_by(Document.created_at.asc())
    )
    docs = res.scalars().all()

    reindexed = 0
    skipped = 0
    failed = 0
    for doc in docs:
        if (
            not force
            and doc.status == DocumentStatus.INDEXED
            and doc.embedding_model == target_model
            and (doc.chunk_count or 0) > 0
        ):
            skipped += 1
            continue
        ok = await ingest_document(doc.id, db)
        if ok:
            reindexed += 1
        else:
            failed += 1

    hnsw_reindexed = False
    is_pg = "postgres" in settings.DATABASE_URL.lower()
    if is_pg and reindexed > 0:
        try:
            await db.execute(text("REINDEX INDEX ix_document_chunks_embedding_hnsw"))
            await db.commit()
            hnsw_reindexed = True
        except Exception as e:
            logger.warning("HNSW index reindex skipped", error=str(e))
            await db.rollback()

    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="documents_reindex_all",
            resource_type="document",
            resource_id="all",
            details={
                "total_documents": len(docs),
                "reindexed": reindexed,
                "skipped": skipped,
                "failed": failed,
                "target_embedding_model": target_model,
                "embedding_type": embedder.embedding_type,
                "hnsw_reindexed": hnsw_reindexed,
                "force": force,
            },
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()

    return {
        "total_documents": len(docs),
        "reindexed": reindexed,
        "skipped": skipped,
        "failed": failed,
        "target_embedding_model": target_model,
        "embedding_type": embedder.embedding_type,
        "hnsw_reindexed": hnsw_reindexed,
    }


@router.get("/{document_id}", response_model=DocumentResponse, summary="Get document metadata")
async def get_document(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()
    if not doc or doc.status == DocumentStatus.DELETED:
        raise HTTPException(status_code=404, detail="Document not found")
    if not _can_access_document(doc, current_user):
        raise HTTPException(status_code=403, detail="Access denied for this document's classification level")
    return _to_doc_response(doc)


@router.get("/{document_id}/chunks", response_model=DocumentChunksResponse, summary="Inspect indexed document chunks")
async def get_document_chunks(
    document_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return real indexed chunks for a document (enforces document-level ACL)."""
    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()
    if not doc or doc.status == DocumentStatus.DELETED:
        raise HTTPException(status_code=404, detail="Document not found")
    if not _can_access_document(doc, current_user):
        raise HTTPException(status_code=403, detail="Access denied for this document's classification level")

    total_res = await db.execute(
        select(func.count(DocumentChunk.id)).where(DocumentChunk.document_id == document_id)
    )
    total_chunks = int(total_res.scalar() or 0)

    chunks_res = await db.execute(
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document_id)
        .order_by(DocumentChunk.chunk_index)
        .offset(offset)
        .limit(limit)
    )
    chunks = chunks_res.scalars().all()

    return DocumentChunksResponse(
        document_id=doc.id,
        document_name=doc.title or doc.original_filename,
        access_level=doc.access_level,
        total_chunks=total_chunks,
        chunks=[
            DocumentChunkOut(
                id=c.id,
                chunk_index=c.chunk_index,
                content=c.content,
                page_number=c.page_number,
                section_title=c.section_title,
                token_count=c.token_count,
                embedding_model=c.embedding_model,
            )
            for c in chunks
        ],
    )


@router.post("/{document_id}/reindex", summary="Re-index document")
async def reindex_document(
    document_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    sync: bool = Query(default=False),
    current_user: User = Depends(require_knowledge_manager()),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()
    if not doc or doc.status == DocumentStatus.DELETED:
        raise HTTPException(status_code=404, detail="Document not found")

    doc.status = DocumentStatus.PENDING
    doc.error_message = None
    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="document_reindex",
            resource_type="document",
            resource_id=document_id,
            details={"filename": doc.original_filename},
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()

    if sync:
        await ingest_document(document_id, db)
        await db.refresh(doc)
        return {
            "message": "Re-indexing completed",
            "document_id": document_id,
            "status": doc.status.value,
            "chunk_count": doc.chunk_count,
        }

    background_tasks.add_task(_run_ingestion, document_id)
    logger.info("Reindex triggered", document_id=document_id)
    return {"message": "Re-indexing started", "document_id": document_id}


@router.delete("/{document_id}", status_code=204, summary="Delete document")
async def delete_document(
    document_id: str,
    request: Request,
    current_user: User = Depends(require_knowledge_manager()),
    db: AsyncSession = Depends(get_db),
):
    """Soft-delete document, hard-delete all associated chunks/embeddings, and remove disk artifact."""
    result = await db.execute(select(Document).where(Document.id == document_id))
    doc = result.scalar_one_or_none()
    if not doc or doc.status == DocumentStatus.DELETED:
        raise HTTPException(status_code=404, detail="Document not found")

    if doc.is_demo and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Only administrators can delete seeded demo documents.",
        )

    await db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == document_id))
    delete_upload_file(doc.filename)

    doc.status = DocumentStatus.DELETED
    doc.raw_text = None
    doc.chunk_count = 0
    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="document_delete",
            resource_type="document",
            resource_id=document_id,
            details={"filename": doc.original_filename},
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()
    logger.info("Document deleted", document_id=document_id, user_id=current_user.id)
