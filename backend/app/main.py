"""
EKIA Backend - Enterprise Knowledge Intelligence Assistant
FastAPI application entry point.
"""
from contextlib import asynccontextmanager
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
import structlog

from app.api import (
    admin,
    agents,
    auth,
    chat,
    documents,
    evaluations,
    health,
    retrieval,
    tools,
    users,
)
from app.core.config import settings
from app.core.logging import configure_logging
from app.core.rate_limit import limiter
from app.db.session import init_db

configure_logging()
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: initialize schema and idempotently seed demo data if enabled."""
    logger.info(
        "EKIA starting up",
        environment=settings.APP_ENV,
        llm_provider=settings.LLM_PROVIDER,
        llm_model=settings.active_llm_model,
        embedding_provider=settings.EMBEDDING_PROVIDER,
        orchestrator=settings.AGENT_ORCHESTRATOR,
    )
    await init_db()

    if settings.ENABLE_DEMO_SEED and settings.APP_ENV.lower() != "test":
        try:
            from app.db.seed import seed_database

            await seed_database()
        except Exception as e:
            logger.error("Startup demo seeding encountered an error", error=str(e))

    yield
    logger.info("EKIA shutting down")


app = FastAPI(
    title="EKIA — Enterprise Knowledge Intelligence Assistant",
    description=(
        "Enterprise Generative AI platform featuring permission-aware Hybrid RAG "
        "(PostgreSQL pgvector HNSW + Full-Text Search + RRF), LangGraph agentic "
        "orchestration with Human-in-the-Loop approvals, RBAC, and real evaluation."
    ),
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# --- Middleware ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Accept"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def security_and_request_id_middleware(request: Request, call_next):
    """Attach a unique request ID and hardened security headers to every HTTP response."""
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = request_id
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if settings.is_production:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    """Return safe error messages without leaking internal stack traces or credentials."""
    logger.error(
        "Unhandled exception",
        request_id=getattr(request.state, "request_id", "unknown"),
        path=request.url.path,
        exc_type=type(exc).__name__,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal error occurred. Please try again later."},
    )


# --- Routers ---
app.include_router(health.router, tags=["System"])
app.include_router(auth.router, prefix="/api/auth", tags=["Authentication"])
app.include_router(users.router, prefix="/api/users", tags=["Users"])
app.include_router(documents.router, prefix="/api/documents", tags=["Documents"])
app.include_router(chat.router, prefix="/api", tags=["Assistant"])
app.include_router(retrieval.router, prefix="/api/retrieval", tags=["Retrieval"])
app.include_router(evaluations.router, prefix="/api/evaluations", tags=["Evaluation"])
app.include_router(tools.router, prefix="/api/tools", tags=["Tools"])
app.include_router(agents.router, prefix="/api/agents", tags=["Agent Workflows"])
app.include_router(admin.router, prefix="/api/admin", tags=["Administration"])
