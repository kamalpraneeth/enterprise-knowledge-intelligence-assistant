"""
Rebuild embeddings for all active documents in the configured database using the active
embedding provider and refresh the PostgreSQL pgvector HNSW index.

Usage:
    python backend/scripts/reindex_embeddings.py [--force]
"""
import argparse
import asyncio
import sys
from pathlib import Path

from sqlalchemy import select, text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.document import Document, DocumentStatus
from app.services.embedding import embedding_service, reset_embedding_service
from app.services.ingestion import ingest_document


async def reindex_all(force: bool = False) -> None:
    reset_embedding_service()
    embedder = embedding_service()
    print(
        f"Active embedder: provider={embedder.provider_name} | "
        f"model={embedder.model_name} | type={embedder.embedding_type}"
    )

    async with AsyncSessionLocal() as db:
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
                and doc.embedding_model == embedder.model_name
                and (doc.chunk_count or 0) > 0
            ):
                skipped += 1
                continue
            ok = await ingest_document(doc.id, db)
            if ok:
                reindexed += 1
                print(f"  [OK] {doc.original_filename} -> {embedder.model_name}")
            else:
                failed += 1
                print(f"  [FAIL] {doc.original_filename}")

        if "postgres" in settings.DATABASE_URL.lower() and reindexed > 0:
            try:
                await db.execute(text("REINDEX INDEX ix_document_chunks_embedding_hnsw"))
                await db.commit()
                print("Rebuilt PostgreSQL HNSW index: ix_document_chunks_embedding_hnsw")
            except Exception as e:
                print(f"Warning: HNSW REINDEX skipped ({e})")
                await db.rollback()

        print(
            f"Summary: total={len(docs)} reindexed={reindexed} skipped={skipped} failed={failed}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Rebuild document embeddings and HNSW index")
    parser.add_argument("--force", action="store_true", help="Re-embed even if model matches")
    args = parser.parse_args()
    asyncio.run(reindex_all(force=args.force))


if __name__ == "__main__":
    main()
