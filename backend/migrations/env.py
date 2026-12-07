"""
Alembic environment script — reads SYNC_DATABASE_URL (or derives sync URL from DATABASE_URL).
"""
import os
from logging.config import fileConfig

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import engine_from_config, pool

load_dotenv()

config = context.config


def _normalize_sync_pg_url(url: str) -> str:
    if url.startswith("postgresql+asyncpg://"):
        url = "postgresql+psycopg2://" + url[len("postgresql+asyncpg://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    elif url.startswith("postgres://"):
        url = "postgresql+psycopg2://" + url[len("postgres://"):]
    elif url.startswith("sqlite+aiosqlite://"):
        url = "sqlite://" + url[len("sqlite+aiosqlite://"):]
    return url


def _get_sync_url() -> str:
    sync_url = os.getenv("SYNC_DATABASE_URL", "").strip()
    if sync_url:
        return _normalize_sync_pg_url(sync_url)
    async_url = os.getenv("DATABASE_URL", "").strip()
    if async_url:
        return _normalize_sync_pg_url(async_url)
    return "postgresql+psycopg2://ekia_user:ekia_password@localhost:5432/ekia_db"


config.set_main_option("sqlalchemy.url", _get_sync_url().replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

from app.db.session import Base  # noqa: E402
import app.models  # noqa: F401, E402 — registers all ORM models

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
