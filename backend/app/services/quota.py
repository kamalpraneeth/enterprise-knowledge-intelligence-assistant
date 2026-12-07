"""
Persistent database-backed quota enforcement and real LLM usage logging.
Survives backend restarts and Render free-tier cold starts.
"""
from datetime import datetime, timezone
import uuid
from typing import Any, Dict, Optional

import structlog
from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.conversation import LLMUsageLog
from app.models.user import User, UserRole

logger = structlog.get_logger(__name__)


def _utc_day_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


async def check_and_enforce_quota(db: AsyncSession, user: User) -> Dict[str, Any]:
    """
    Verify persistent global and per-demo-session daily quotas before calling external LLM APIs.
    Raises HTTP 429 with a clear user-friendly message when limits are reached.
    """
    if settings.APP_ENV.lower() == "test":
        return {"remaining_user_requests": 9999, "remaining_global_requests": 9999}

    day_start = _utc_day_start()

    # 1. Global daily LLM request & token protection (protects Groq Free Tier RPD/TPD)
    global_res = await db.execute(
        select(
            func.count(LLMUsageLog.id),
            func.coalesce(func.sum(LLMUsageLog.total_tokens), 0),
        ).where(LLMUsageLog.created_at >= day_start)
    )
    global_count, global_tokens = global_res.one()

    if global_count >= settings.GLOBAL_DAILY_LLM_REQUEST_LIMIT:
        logger.warning("Global daily LLM request limit reached", count=global_count)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily AI service quota reached for today. Please try again after midnight UTC.",
        )

    if global_tokens >= settings.GLOBAL_DAILY_TOKEN_LIMIT:
        logger.warning("Global daily LLM token limit reached", tokens=global_tokens)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily AI token budget reached for today. Please try again after midnight UTC.",
        )

    # 2. Per-session quota for anonymous demo users
    user_remaining = settings.GLOBAL_DAILY_LLM_REQUEST_LIMIT - global_count
    if user.role == UserRole.DEMO:
        user_res = await db.execute(
            select(func.count(LLMUsageLog.id)).where(
                LLMUsageLog.user_id == user.id,
                LLMUsageLog.created_at >= day_start,
            )
        )
        user_count = user_res.scalar() or 0
        if user_count >= settings.DEMO_DAILY_REQUEST_LIMIT:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Public demo session limit ({settings.DEMO_DAILY_REQUEST_LIMIT} AI requests/day) reached. "
                    "Sign in with a standard account or return tomorrow."
                ),
            )
        user_remaining = settings.DEMO_DAILY_REQUEST_LIMIT - user_count

    return {
        "remaining_user_requests": max(0, int(user_remaining)),
        "remaining_global_requests": max(0, int(settings.GLOBAL_DAILY_LLM_REQUEST_LIMIT - global_count)),
        "global_tokens_used_today": int(global_tokens),
    }


async def record_llm_usage(
    db: AsyncSession,
    user_id: Optional[str],
    provider: str,
    model: str,
    operation: str,
    prompt_tokens: int,
    completion_tokens: int,
    latency_ms: float,
    status_str: str = "success",
) -> None:
    """Persist real LLM usage metrics to llm_usage_logs."""
    try:
        log_row = LLMUsageLog(
            id=str(uuid.uuid4()),
            user_id=user_id,
            provider=provider,
            model=model,
            operation=operation,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            latency_ms=round(latency_ms, 2),
            status=status_str,
        )
        db.add(log_row)
    except Exception as e:
        logger.warning("Failed to record LLM usage log", error=str(e))
