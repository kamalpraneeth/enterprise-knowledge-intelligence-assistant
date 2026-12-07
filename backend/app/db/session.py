"""
SQLAlchemy async database session and engine configuration.
Supports standard PostgreSQL, Neon serverless PostgreSQL (SSL normalization &
PgBouncer-friendly pool limits), and SQLite for isolated unit tests.
"""
from typing import AsyncGenerator, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
import ssl as ssl_lib

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings

logger = structlog.get_logger(__name__)


def normalize_async_database_url(raw_url: str) -> Tuple[str, dict]:
    """
    Normalize PostgreSQL URLs for asyncpg compatibility (especially Neon URLs).
    Converts postgres:// or postgresql:// -> postgresql+asyncpg:// and translates
    sslmode=require / channel_binding params into asyncpg connect_args.
    """
    url = raw_url.strip()
    if url.startswith("sqlite"):
        return url, {}

    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://") and "+asyncpg" not in url:
        url = "postgresql+asyncpg://" + url[len("postgresql://"):]

    parts = urlsplit(url)
    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    connect_args: dict = {}
    filtered_query = []
    requires_ssl = False

    for k, v in query_pairs:
        kl = k.lower()
        if kl in ("sslmode", "ssl"):
            if v.lower() in ("require", "verify-ca", "verify-full", "true", "1"):
                requires_ssl = True
            continue
        if kl in ("channel_binding",):
            # asyncpg does not accept libpq channel_binding query param
            continue
        filtered_query.append((k, v))

    if requires_ssl or "neon.tech" in (parts.hostname or ""):
        ssl_ctx = ssl_lib.create_default_context()
        connect_args["ssl"] = ssl_ctx

    clean_url = urlunsplit((
        parts.scheme,
        parts.netloc,
        parts.path,
        urlencode(filtered_query),
        parts.fragment,
    ))
    return clean_url, connect_args


_db_url, _connect_args = normalize_async_database_url(settings.DATABASE_URL)
is_sqlite = _db_url.startswith("sqlite")

engine_kwargs: dict = {
    "echo": settings.APP_ENV == "development" and settings.LOG_LEVEL.upper() == "DEBUG",
}
if not is_sqlite:
    engine_kwargs.update({
        "pool_pre_ping": True,
        "pool_size": 5,
        "max_overflow": 5,
        "pool_recycle": 300,
        "connect_args": _connect_args,
    })

engine = create_async_engine(_db_url, **engine_kwargs)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy models."""
    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Dependency: yield an async DB session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


async def init_db():
    """
    Initialize PostgreSQL pgvector extension, ensure tables exist in dev/fallback,
    and run idempotent demo seeding when ENABLE_DEMO_SEED=true.
    """
    import app.models  # noqa: F401 — ensure all ORM models are registered

    if engine.dialect.name != "sqlite":
        async with engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Database initialized and pgvector extension ensured")
    else:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    if settings.ENABLE_DEMO_SEED:
        from app.db.seed import seed_demo_accounts, seed_demo_documents, seed_demo_evaluation_dataset
        async with AsyncSessionLocal() as session:
            await seed_demo_accounts(session)
            await seed_demo_documents(session)
            await seed_demo_evaluation_dataset(session)
        logger.info("Idempotent demo seed completed")
