"""
LangGraph Agentic Workflows & Human-in-the-Loop (HITL) Approval API.
Exposes graph workflow metadata, explicit agent execution with full node trace,
HITL approval queue (list, approve + execute, reject), and tool execution history.
"""
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.graph import run_agent_graph
from app.core.deps import get_current_user, require_non_demo
from app.core.rate_limit import get_client_ip, limiter
from app.db.session import get_db
from app.models.conversation import (
    AgentApproval,
    ApprovalStatus,
    AuditEvent,
    ToolExecution,
    ToolStatus,
)
from app.models.user import User, UserRole
from app.services.quota import check_and_enforce_quota, record_llm_usage
from app.tools.tools import execute_tool

router = APIRouter()
logger = structlog.get_logger(__name__)


class AgentRunRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=5000)
    workflow_mode: str = Field(
        default="auto",
        description="auto | rag_qa | policy_compare | support_action | tool_exec",
    )
    tool_name: Optional[str] = None
    tool_arguments: Optional[Dict[str, Any]] = None
    top_k: Optional[int] = Field(default=None, ge=1, le=20)
    similarity_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    category: Optional[str] = Field(default=None, max_length=100)


class ApprovalDecisionRequest(BaseModel):
    comment: Optional[str] = Field(default=None, max_length=500)


@router.get("/workflows", summary="Describe available LangGraph workflows and graph topology")
async def list_workflows(current_user: User = Depends(get_current_user)):
    """Return EKIA's LangGraph StateGraph topology, modes, and RBAC/HITL rules."""
    return {
        "orchestrator": "langgraph",
        "nodes": [
            {"id": "router", "role": "Intent classification, prompt-injection guard & tool routing"},
            {"id": "retrieve", "role": "Permission-aware hybrid vector + full-text retrieval (RRF)"},
            {"id": "tool_node", "role": "Allowlisted RBAC tool execution & HITL approval gating"},
            {"id": "generate", "role": "Grounded LLM synthesis with citation validation"},
            {"id": "guardrail", "role": "Secret-leak redaction & refusal consistency verification"},
            {"id": "fallback", "role": "Safe insufficient-evidence refusal handler"},
        ],
        "workflows": [
            {
                "id": "auto",
                "name": "Adaptive Enterprise Assistant",
                "description": "Automatically classifies intent and routes between hybrid RAG retrieval, read-only policy tools, or HITL support actions.",
                "requires_approval": False,
            },
            {
                "id": "rag_qa",
                "name": "Grounded Knowledge Q&A",
                "description": "Permission-scoped hybrid retrieval, grounded synthesis, and strict citation verification.",
                "requires_approval": False,
            },
            {
                "id": "policy_compare",
                "name": "Cross-Policy Comparison",
                "description": "Retrieves and groups passages across multiple authorized documents to synthesize structured comparisons.",
                "requires_approval": False,
            },
            {
                "id": "support_action",
                "name": "Governed Support Ticket Workflow (HITL)",
                "description": "Prepares an internal support request and queues it for mandatory human-in-the-loop approval before execution.",
                "requires_approval": True,
                "restricted_for_demo": True,
            },
        ],
        "current_user_role": current_user.role.value,
    }


@router.post("/run", summary="Execute a LangGraph agent workflow with full node trace")
@limiter.limit("20/minute")
async def execute_agent_workflow(
    request: Request,
    body: AgentRunRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Run EKIA's LangGraph StateGraph directly and return answer, citations, HITL approval, and full node trace."""
    await check_and_enforce_quota(db, current_user)

    try:
        state = await run_agent_graph(
            question=body.question,
            db=db,
            user_id=current_user.id,
            user_role=current_user.role.value,
            tool_name=body.tool_name,
            tool_arguments=body.tool_arguments,
            workflow_mode=body.workflow_mode,
            top_k=body.top_k,
            similarity_threshold=body.similarity_threshold,
            category=body.category,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    total_tokens = int(state.get("total_tokens") or 0)
    gen_ms = float(state.get("generation_latency_ms") or 0.0)
    if total_tokens > 0 or gen_ms > 0:
        await record_llm_usage(
            db=db,
            user_id=current_user.id,
            provider=state.get("provider_used") or "unknown",
            model=state.get("model_used") or "unknown",
            operation="agent_workflow",
            prompt_tokens=int(state.get("prompt_tokens") or 0),
            completion_tokens=int(state.get("completion_tokens") or 0),
            latency_ms=gen_ms,
        )

    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="agent_workflow_run",
            resource_type="agent_graph",
            resource_id=body.workflow_mode,
            details={
                "intent": state.get("intent"),
                "status": state.get("status"),
                "tool_name": state.get("tool_name"),
                "nodes_executed": [step.get("node") for step in state.get("trace", [])],
                "total_tokens": total_tokens,
            },
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()

    return {
        "final_answer": state.get("final_answer"),
        "intent": state.get("intent"),
        "status": state.get("status"),
        "has_sufficient_evidence": bool(state.get("has_sufficient_evidence")),
        "citations": state.get("citations") or [],
        "tool_name": state.get("tool_name"),
        "tool_result": state.get("tool_result"),
        "pending_approval": state.get("pending_approval"),
        "trace": state.get("trace") or [],
        "model_used": state.get("model_used"),
        "provider_used": state.get("provider_used"),
        "total_tokens": total_tokens,
        "retrieval_latency_ms": state.get("retrieval_latency_ms", 0.0),
        "generation_latency_ms": gen_ms,
    }


@router.get("/approvals", summary="List Human-in-the-Loop (HITL) approval requests")
async def list_approvals(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: int = Query(default=30, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List pending and historical HITL agent approvals visible to the current user."""
    query = select(AgentApproval)
    if current_user.role not in (UserRole.ADMIN, UserRole.KNOWLEDGE_MANAGER):
        query = query.where(AgentApproval.user_id == current_user.id)

    if status_filter:
        try:
            query = query.where(AgentApproval.status == ApprovalStatus(status_filter.lower()))
        except ValueError:
            raise HTTPException(status_code=422, detail=f"Invalid approval status: {status_filter}")

    res = await db.execute(query.order_by(AgentApproval.created_at.desc()).limit(limit))
    rows = res.scalars().all()

    return {
        "items": [
            {
                "id": r.id,
                "user_id": r.user_id,
                "conversation_id": r.conversation_id,
                "tool_name": r.tool_name,
                "arguments": r.arguments,
                "reason": r.reason,
                "status": r.status.value,
                "decision_by": r.reviewed_by,
                "execution_result": r.execution_result,
                "created_at": r.created_at,
                "decided_at": r.resolved_at,
            }
            for r in rows
        ],
        "total": len(rows),
    }


@router.post("/approvals/{approval_id}/approve", summary="Approve and execute a pending HITL agent action")
async def approve_action(
    approval_id: str,
    request: Request,
    body: ApprovalDecisionRequest = ApprovalDecisionRequest(),
    current_user: User = Depends(require_non_demo()),
    db: AsyncSession = Depends(get_db),
):
    """Approve a pending HITL tool proposal and execute the confirmed action."""
    res = await db.execute(select(AgentApproval).where(AgentApproval.id == approval_id))
    approval = res.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=404, detail="Approval request not found")

    if (
        approval.user_id != current_user.id
        and current_user.role not in (UserRole.ADMIN, UserRole.KNOWLEDGE_MANAGER)
    ):
        raise HTTPException(status_code=403, detail="Not authorized to approve this action")

    if approval.status != ApprovalStatus.PENDING:
        raise HTTPException(
            status_code=409,
            detail=f"Approval request is already '{approval.status.value}'",
        )

    confirmed_args = dict(approval.arguments or {})
    confirmed_args["confirmed"] = True

    exec_res = await execute_tool(
        tool_name=approval.tool_name,
        raw_args=confirmed_args,
        db=db,
        user_role=current_user.role.value,
        user_id=current_user.id,
    )

    approval.status = (
        ApprovalStatus.EXECUTED if exec_res.status == "success" else ApprovalStatus.APPROVED
    )
    approval.reviewed_by = current_user.id
    approval.resolved_at = datetime.now(timezone.utc)
    if body.comment:
        approval.reason = f"{approval.reason or ''} | Decision note: {body.comment}".strip(" |")
    approval.execution_result = {
        "status": exec_res.status,
        "output": exec_res.output,
        "error": exec_res.error,
        "duration_ms": round(exec_res.duration_ms, 2),
    }

    db.add(
        ToolExecution(
            id=str(uuid.uuid4()),
            message_id=None,
            user_id=current_user.id,
            tool_name=approval.tool_name,
            input_args=confirmed_args,
            output=exec_res.output if isinstance(exec_res.output, dict) else {"result": exec_res.output},
            status=ToolStatus.SUCCESS if exec_res.status == "success" else ToolStatus.ERROR,
            duration_ms=round(exec_res.duration_ms, 2),
            error_category=exec_res.error_category,
        )
    )
    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="hitl_approval_approved",
            resource_type="agent_approval",
            resource_id=approval.id,
            details={
                "tool_name": approval.tool_name,
                "execution_status": exec_res.status,
                "comment": body.comment,
            },
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()

    return {
        "id": approval.id,
        "status": approval.status.value,
        "tool_name": approval.tool_name,
        "execution_result": approval.execution_result,
        "decided_at": approval.resolved_at,
    }


@router.post("/approvals/{approval_id}/reject", summary="Reject a pending HITL agent action")
async def reject_action(
    approval_id: str,
    request: Request,
    body: ApprovalDecisionRequest = ApprovalDecisionRequest(),
    current_user: User = Depends(require_non_demo()),
    db: AsyncSession = Depends(get_db),
):
    """Reject a pending HITL tool proposal without executing it."""
    res = await db.execute(select(AgentApproval).where(AgentApproval.id == approval_id))
    approval = res.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=404, detail="Approval request not found")

    if (
        approval.user_id != current_user.id
        and current_user.role not in (UserRole.ADMIN, UserRole.KNOWLEDGE_MANAGER)
    ):
        raise HTTPException(status_code=403, detail="Not authorized to reject this action")

    if approval.status != ApprovalStatus.PENDING:
        raise HTTPException(
            status_code=409,
            detail=f"Approval request is already '{approval.status.value}'",
        )

    approval.status = ApprovalStatus.REJECTED
    approval.reviewed_by = current_user.id
    approval.resolved_at = datetime.now(timezone.utc)
    if body.comment:
        approval.reason = f"{approval.reason or ''} | Rejected: {body.comment}".strip(" |")

    db.add(
        AuditEvent(
            id=str(uuid.uuid4()),
            user_id=current_user.id,
            event_type="hitl_approval_rejected",
            resource_type="agent_approval",
            resource_id=approval.id,
            details={"tool_name": approval.tool_name, "comment": body.comment},
            ip_address=get_client_ip(request),
        )
    )
    await db.commit()

    return {
        "id": approval.id,
        "status": approval.status.value,
        "tool_name": approval.tool_name,
        "decided_at": approval.resolved_at,
    }


@router.get("/history", summary="List recent tool & agent execution history")
async def list_execution_history(
    limit: int = Query(default=30, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Return persistent ToolExecution rows scoped to caller role."""
    query = select(ToolExecution)
    if current_user.role != UserRole.ADMIN:
        query = query.where(ToolExecution.user_id == current_user.id)

    res = await db.execute(query.order_by(ToolExecution.created_at.desc()).limit(limit))
    rows = res.scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "tool_name": r.tool_name,
                "status": r.status.value,
                "duration_ms": r.duration_ms,
                "error_category": r.error_category,
                "input_args": r.input_args,
                "output": r.output,
                "created_at": r.created_at,
            }
            for r in rows
        ],
        "total": len(rows),
    }
