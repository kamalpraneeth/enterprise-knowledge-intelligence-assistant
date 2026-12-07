"""
Operational monitoring & admin audit API.
Returns strictly real database-measured metrics — zero fabricated KPIs.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_current_user, require_admin
from app.db.session import get_db
from app.models.conversation import (
    AgentApproval,
    ApprovalStatus,
    AuditEvent,
    Conversation,
    LLMUsageLog,
    ToolExecution,
)
from app.models.document import Document, DocumentChunk, DocumentStatus, ROLE_ACCESS_LEVELS
from app.models.evaluation import EvaluationRun, EvaluationRunStatus
from app.models.user import User, UserRole

router = APIRouter()


@router.get("/metrics", summary="Real operational and usage metrics")
async def get_metrics(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return real DB-measured counts, latencies, token usage, and latest evaluation run."""
    allowed_levels = list(ROLE_ACCESS_LEVELS.get(current_user.role.value, {"public"}))

    # Authorized documents count
    doc_filter = [
        Document.status != DocumentStatus.DELETED,
        or_(Document.access_level.in_(allowed_levels), Document.uploaded_by == current_user.id),
    ]
    total_docs = (await db.execute(select(func.count(Document.id)).where(*doc_filter))).scalar() or 0
    indexed_docs = (
        await db.execute(
            select(func.count(Document.id)).where(*doc_filter, Document.status == DocumentStatus.INDEXED)
        )
    ).scalar() or 0
    failed_docs = (
        await db.execute(
            select(func.count(Document.id)).where(*doc_filter, Document.status == DocumentStatus.FAILED)
        )
    ).scalar() or 0
    total_chunks = (
        await db.execute(
            select(func.count(DocumentChunk.id))
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(*doc_filter, Document.status == DocumentStatus.INDEXED)
        )
    ).scalar() or 0

    # User's own conversations & messages
    user_convs = (
        await db.execute(select(func.count(Conversation.id)).where(Conversation.user_id == current_user.id))
    ).scalar() or 0

    # Real LLM usage metrics (scoped to user for demo/employee, global for admin/km)
    day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    seven_days_ago = datetime.now(timezone.utc) - timedelta(days=7)

    usage_q = select(
        func.count(LLMUsageLog.id),
        func.coalesce(func.sum(LLMUsageLog.total_tokens), 0),
        func.avg(LLMUsageLog.latency_ms),
    ).where(LLMUsageLog.created_at >= seven_days_ago)
    if current_user.role not in (UserRole.ADMIN, UserRole.KNOWLEDGE_MANAGER):
        usage_q = usage_q.where(LLMUsageLog.user_id == current_user.id)

    req_7d, tok_7d, avg_lat_7d = (await db.execute(usage_q)).one()

    today_q = select(
        func.count(LLMUsageLog.id),
        func.coalesce(func.sum(LLMUsageLog.total_tokens), 0),
    ).where(LLMUsageLog.created_at >= day_start)
    if current_user.role == UserRole.DEMO:
        today_q = today_q.where(LLMUsageLog.user_id == current_user.id)
    req_today, tok_today = (await db.execute(today_q)).one()

    # Latest completed evaluation run (real DB row, None if never run)
    latest_eval_res = await db.execute(
        select(EvaluationRun)
        .where(EvaluationRun.status == EvaluationRunStatus.COMPLETED)
        .order_by(EvaluationRun.completed_at.desc())
        .limit(1)
    )
    latest_eval = latest_eval_res.scalar_one_or_none()

    # Pending HITL approvals for current user (or all for admin)
    appr_q = select(func.count(AgentApproval.id)).where(AgentApproval.status == ApprovalStatus.PENDING)
    if current_user.role != UserRole.ADMIN:
        appr_q = appr_q.where(AgentApproval.user_id == current_user.id)
    pending_approvals = (await db.execute(appr_q)).scalar() or 0

    # Tool execution count
    tool_q = select(func.count(ToolExecution.id))
    if current_user.role != UserRole.ADMIN:
        tool_q = tool_q.where(ToolExecution.user_id == current_user.id)
    tool_executions = (await db.execute(tool_q)).scalar() or 0

    # Total non-demo users (admin only)
    total_users = None
    if current_user.role == UserRole.ADMIN:
        total_users = (
            await db.execute(select(func.count(User.id)).where(User.role != UserRole.DEMO))
        ).scalar() or 0

    daily_req_limit = (
        settings.DEMO_DAILY_REQUEST_LIMIT
        if current_user.role == UserRole.DEMO
        else settings.GLOBAL_DAILY_LLM_REQUEST_LIMIT
    )
    avg_lat_val = round(float(avg_lat_7d), 1) if avg_lat_7d is not None else None
    from app.services.embedding import embedding_service
    embedder = embedding_service()

    return {
        "documents": {
            "total": int(total_docs),
            "indexed": int(indexed_docs),
            "failed": int(failed_docs),
            "chunks": int(total_chunks),
            "total_chunks": int(total_chunks),
        },
        "conversations": {
            "total": int(user_convs),
        },
        "users": {
            "total": int(total_users or 0),
        },
        "approvals": {
            "pending": int(pending_approvals),
        },
        "llm_usage_today": {
            "requests": int(req_today or 0),
            "request_limit": daily_req_limit,
            "tokens": int(tok_today or 0),
            "token_limit": settings.GLOBAL_DAILY_TOKEN_LIMIT,
            "avg_latency_ms": avg_lat_val,
        },
        "ai_usage": {
            "requests_last_7d": int(req_7d or 0),
            "tokens_last_7d": int(tok_7d or 0),
            "avg_latency_ms_7d": avg_lat_val,
            "requests_today": int(req_today or 0),
            "tokens_today": int(tok_today or 0),
            "daily_request_limit": daily_req_limit,
        },
        "agents": {
            "tool_executions": int(tool_executions),
            "pending_approvals": int(pending_approvals),
        },
        "latest_evaluation": (
            {
                "id": latest_eval.id,
                "status": latest_eval.status.value,
                "avg_retrieval_precision": latest_eval.avg_retrieval_precision,
                "avg_answer_correctness": latest_eval.avg_answer_correctness,
                "avg_citation_accuracy": latest_eval.avg_citation_accuracy,
                "avg_latency_ms": latest_eval.avg_latency_ms,
                "model_used": latest_eval.model_used,
                "completed_at": latest_eval.completed_at.isoformat() if latest_eval.completed_at else None,
            }
            if latest_eval
            else None
        ),
        "runtime": {
            "llm_provider": settings.LLM_PROVIDER,
            "llm_model": settings.active_llm_model,
            "embedding_provider": embedder.provider_name,
            "embedding_model": embedder.model_name,
            "embedding_type": embedder.embedding_type,
            "orchestrator": settings.AGENT_ORCHESTRATOR,
            "hybrid_search": settings.HYBRID_SEARCH_ENABLED,
        },
        "total_users": total_users,
    }


@router.get("/audit-logs", summary="List security audit events (admin)")
async def list_audit_logs(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    limit: Optional[int] = Query(default=None, ge=1, le=100),
    offset: Optional[int] = Query(default=None, ge=0),
    event_type: Optional[str] = Query(default=None),
    _: User = Depends(require_admin()),
    db: AsyncSession = Depends(get_db),
):
    effective_limit = limit if limit is not None else page_size
    effective_offset = offset if offset is not None else (page - 1) * effective_limit
    query = select(AuditEvent)
    if event_type:
        query = query.where(AuditEvent.event_type == event_type)

    total = (await db.execute(select(func.count()).select_from(query.subquery()))).scalar() or 0
    rows = (
        await db.execute(
            query.order_by(AuditEvent.created_at.desc())
            .offset(effective_offset)
            .limit(effective_limit)
        )
    ).scalars().all()

    return {
        "items": [
            {
                "id": r.id,
                "user_id": r.user_id,
                "event_type": r.event_type,
                "resource_type": r.resource_type,
                "resource_id": r.resource_id,
                "details": r.details,
                "ip_address": r.ip_address,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }
