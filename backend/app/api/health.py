"""Health, readiness, and non-sensitive runtime system status endpoints."""
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from app.core.config import settings
from app.db.session import get_db
from app.services.embedding import embedding_service

router = APIRouter()
logger = structlog.get_logger(__name__)


@router.get("/health", summary="Health check")
async def health():
    """Returns 200 if the application process is running."""
    return {
        "status": "healthy",
        "service": "ekia-backend",
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
    }


@router.get("/ready", summary="Readiness check")
async def ready(response: Response, db: AsyncSession = Depends(get_db)):
    """Returns 200 if the application and database are ready, or 503 without leaking internals."""
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as e:
        logger.error("Database readiness check failed", exc_type=type(e).__name__)
        db_ok = False

    if not db_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "not_ready",
            "database": "unavailable",
        }

    return {
        "status": "ready",
        "database": "ok",
    }


@router.get("/api/system/status", summary="Non-sensitive runtime architecture status")
async def system_status():
    """Return accurate active runtime configuration for UI display (no secrets exposed)."""
    embedder = embedding_service()
    groq_ready = bool(settings.GROQ_API_KEY and not settings.GROQ_API_KEY.startswith("your-"))
    gemini_ready = bool(settings.GOOGLE_API_KEY and not settings.GOOGLE_API_KEY.startswith("your-"))

    is_pg = "postgres" in settings.DATABASE_URL.lower()

    return {
        "status": "ok",
        "version": settings.APP_VERSION,
        "environment": settings.APP_ENV,
        "llm_provider": settings.LLM_PROVIDER,
        "llm_model": settings.active_llm_model,
        "llm_fallback_model": settings.GROQ_FALLBACK_MODEL if settings.LLM_PROVIDER == "groq" else None,
        "llm_configured": groq_ready if settings.LLM_PROVIDER == "groq" else (gemini_ready if settings.LLM_PROVIDER == "gemini" else True),
        "embedding_provider": embedder.provider_name,
        "embedding_model": embedder.model_name,
        "embedding_type": embedder.embedding_type,
        "embedding_description": embedder.description,
        "embedding_dimension": embedder.dimension,
        "database_backend": "PostgreSQL 16 + pgvector" if is_pg else "SQLite (Local/Test)",
        "vector_index": "HNSW + GIN FTS" if is_pg else "In-Memory Hybrid RRF",
        "orchestrator": settings.AGENT_ORCHESTRATOR,
        "prompt_version": settings.PROMPT_VERSION,
        "hybrid_search_enabled": settings.HYBRID_SEARCH_ENABLED,
        "chunk_size": settings.CHUNK_SIZE,
        "chunk_overlap": settings.CHUNK_OVERLAP,
        "chunk_size_words": settings.CHUNK_SIZE,
        "chunk_overlap_words": settings.CHUNK_OVERLAP,
        "public_demo_mode": settings.PUBLIC_DEMO_MODE,
        "public_demo_enabled": settings.PUBLIC_DEMO_MODE,
        "allow_self_registration": settings.ALLOW_SELF_REGISTRATION,
        "demo_daily_request_limit": settings.DEMO_DAILY_REQUEST_LIMIT,
    }
