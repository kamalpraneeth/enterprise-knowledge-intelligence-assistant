"""
Tool execution API — authenticated, RBAC-enforced, allowlisted tool calling
with persistent ToolExecution records and sanitized audit logging.
"""
from typing import Any, Dict, Optional
import uuid

import structlog
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.core.rate_limit import get_client_ip, limiter
from app.db.session import get_db
from app.models.conversation import AuditEvent, ToolExecution, ToolStatus
from app.models.user import User
from app.services.quota import check_and_enforce_quota
from app.tools.tools import (
    TOOL_REGISTRY,
    execute_tool,
    get_available_tools_metadata,
)

router = APIRouter()
logger = structlog.get_logger(__name__)


class ToolExecuteRequest(BaseModel):
    tool_name: str
    arguments: Dict[str, Any] = {}


class ToolExecuteResponse(BaseModel):
    tool_name: str
    status: str
    output: Optional[Any]
    error: Optional[str]
    duration_ms: float


def _sanitize_args(args: Dict[str, Any]) -> Dict[str, Any]:
    return {
        k: (
            "***"
            if any(sec in k.lower() for sec in ("token", "secret", "password", "key", "auth"))
            else v
        )
        for k, v in args.items()
    }


@router.post("/execute", response_model=ToolExecuteResponse, summary="Execute an allowlisted tool")
@limiter.limit("60/minute")
async def execute(
    request: Request,
    body: ToolExecuteRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Execute an approved tool with RBAC checks, Pydantic input validation,
    document-level access isolation, and full audit logging.
    """
    if body.tool_name not in TOOL_REGISTRY:
        raise HTTPException(
            status_code=404,
            detail=f"Tool '{body.tool_name}' not found. Available: {list(TOOL_REGISTRY.keys())}",
        )

    if body.tool_name == "summarize_document":
        await check_and_enforce_quota(db, current_user)

    result = await execute_tool(
        tool_name=body.tool_name,
        raw_args=body.arguments,
        db=db,
        user_role=current_user.role.value,
        user_id=current_user.id,
    )

    sanitized_args = _sanitize_args(body.arguments)

    if result.status == "forbidden":
        db.add(
            AuditEvent(
                id=str(uuid.uuid4()),
                user_id=current_user.id,
                event_type="rbac_denied",
                resource_type="tool",
                resource_id=body.tool_name,
                details={
                    "role": current_user.role.value,
                    "tool_name": body.tool_name,
                    "error": result.error,
                },
                ip_address=get_client_ip(request),
            )
        )
        await db.commit()
        raise HTTPException(status_code=403, detail=result.error)

    status_map = {
        "success": ToolStatus.SUCCESS,
        "skipped": ToolStatus.SKIPPED,
    }
    try:
        db.add(
            ToolExecution(
                id=str(uuid.uuid4()),
                message_id=None,
                user_id=current_user.id,
                tool_name=body.tool_name,
                input_args=sanitized_args,
                output=result.output if isinstance(result.output, dict) else {"result": result.output},
                status=status_map.get(result.status, ToolStatus.ERROR),
                duration_ms=round(result.duration_ms, 2),
                error_category=result.error_category,
            )
        )
        db.add(
            AuditEvent(
                id=str(uuid.uuid4()),
                user_id=current_user.id,
                event_type="tool_execution",
                resource_type="tool",
                resource_id=body.tool_name,
                details={
                    "tool_name": body.tool_name,
                    "status": result.status,
                    "duration_ms": round(result.duration_ms, 2),
                    "error": result.error,
                    "arguments": sanitized_args,
                },
                ip_address=get_client_ip(request),
            )
        )
        await db.commit()
    except Exception as e:
        logger.error("Failed to persist tool execution audit", error=str(e))

    return ToolExecuteResponse(
        tool_name=result.tool_name,
        status=result.status,
        output=result.output,
        error=result.error,
        duration_ms=round(result.duration_ms, 2),
    )


@router.get("/available", summary="List available tools with dynamic schemas and RBAC flags")
async def list_tools(current_user: User = Depends(get_current_user)):
    """Return dynamic tool catalog generated directly from TOOL_REGISTRY."""
    return {
        "tools": get_available_tools_metadata(user_role=current_user.role.value),
        "current_user_role": current_user.role.value,
    }
