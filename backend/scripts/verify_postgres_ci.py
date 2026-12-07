"""
CI verification script for PostgreSQL 16 + pgvector + Alembic + Hybrid RRF + Document ACLs.
Executed inside GitHub Actions against the ephemeral pgvector/pgvector:pg16 service container.
"""
import asyncio
import sys
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db.seed import seed_database
from app.db.session import AsyncSessionLocal
from app.rag.retrieval import retrieve_similar_chunks


async def main() -> None:
    await seed_database()

    async with AsyncSessionLocal() as db:
        # 1. Verify pgvector extension, HNSW index, and GIN FTS index exist
        ext_res = await db.execute(
            text("SELECT extname FROM pg_extension WHERE extname = 'vector'")
        )
        assert ext_res.scalar_one_or_none() == "vector", "pgvector extension missing"

        idx_res = await db.execute(
            text(
                "SELECT indexname FROM pg_indexes "
                "WHERE tablename = 'document_chunks' "
                "AND indexname IN ('ix_document_chunks_embedding_hnsw', 'ix_document_chunks_content_fts')"
            )
        )
        indexes = {row[0] for row in idx_res.fetchall()}
        assert "ix_document_chunks_embedding_hnsw" in indexes, f"HNSW index missing: {indexes}"
        assert "ix_document_chunks_content_fts" in indexes, f"GIN FTS index missing: {indexes}"

        # 2. Verify hybrid RRF retrieval returns public policy chunk for demo role
        pub, latency_ms = await retrieve_similar_chunks(
            "domestic meal per diem reimbursement",
            db,
            top_k=3,
            user_role="demo",
            hybrid=True,
        )
        assert len(pub) >= 1, "Expected at least 1 public hybrid retrieval result"

        # 3. Verify 4-tier Document ACLs block confidential docs for demo/employee roles
        conf_demo, _ = await retrieve_similar_chunks(
            "Code-Red-900 executive compliance brief",
            db,
            top_k=5,
            user_role="demo",
            hybrid=True,
        )
        assert not any(
            "Compliance" in c.document_name for c in conf_demo
        ), "ACL leak: demo user retrieved confidential document"

        conf_emp, _ = await retrieve_similar_chunks(
            "Code-Red-900 executive compliance brief",
            db,
            top_k=5,
            user_role="employee",
            hybrid=True,
        )
        assert not any(
            "Compliance" in c.document_name for c in conf_emp
        ), "ACL leak: employee retrieved confidential document"

        # 4. Verify admin can retrieve confidential documents
        conf_admin, _ = await retrieve_similar_chunks(
            "Code-Red-900 executive compliance brief",
            db,
            top_k=5,
            user_role="admin",
            hybrid=True,
        )
        assert any(
            "Compliance" in c.document_name for c in conf_admin
        ), "Admin should retrieve confidential document"

        print(
            f"CI Postgres 16 + pgvector verification PASSED "
            f"(indexes={sorted(indexes)}, pub_hits={len(pub)}, latency_ms={latency_ms:.1f})"
        )


if __name__ == "__main__":
    asyncio.run(main())
