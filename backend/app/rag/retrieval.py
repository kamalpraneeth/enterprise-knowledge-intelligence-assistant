"""
Permission-aware Hybrid Vector + Full-Text Retrieval Engine with Reciprocal Rank Fusion (RRF),
lightweight lexical/exact-term reranking, and duplicate passage filtering.

- PostgreSQL: pgvector HNSW cosine similarity + PostgreSQL GIN full-text search (ts_rank_cd) + RRF
- SQLite (unit tests / offline evals): cosine similarity + BM25-like lexical scoring + RRF
"""
import math
import re
import time
from typing import Dict, List, Optional, Set, Tuple

import structlog
from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.document import (
    Document,
    DocumentAccessLevel,
    DocumentChunk,
    DocumentStatus,
    ROLE_ACCESS_LEVELS,
)
from app.rag.prompts import RetrievedChunk
from app.services.embedding import embedding_service

logger = structlog.get_logger(__name__)

_STOP_WORDS = frozenset({
    "what", "when", "where", "which", "who", "whom", "whose", "why", "how",
    "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
    "have", "has", "had", "does", "did", "can", "could", "should", "would",
    "will", "may", "might", "must", "about", "into", "your", "our", "their",
    "company", "employee", "employees", "policy", "policies",
})


def _extract_query_terms(query: str) -> List[str]:
    tokens = re.findall(r"[a-zA-Z0-9$%\-]{2,}", query.lower())
    specific = [t for t in tokens if t not in _STOP_WORDS and len(t) >= 3]
    if specific:
        return specific
    return [t for t in tokens if len(t) >= 2]


def _lexical_overlap_score(query_terms: List[str], content: str, section_title: Optional[str] = None, doc_name: str = "") -> float:
    """Compute a normalized BM25-inspired term overlap score in [0.0, 1.0]."""
    if not query_terms:
        return 0.0
    text_lower = f"{doc_name} {section_title or ''} {content}".lower()
    hits = 0.0
    for term in set(query_terms):
        if re.search(rf"\b{re.escape(term)}", text_lower):
            hits += 1.0
            # Extra signal when term matches document name or section header
            if section_title and term in section_title.lower():
                hits += 0.35
            if term in doc_name.lower():
                hits += 0.25
        elif len(term) >= 5 and term[:5] in text_lower:
            hits += 0.5
    return min(1.0, hits / max(len(set(query_terms)), 1))


def _cosine_similarity(v1: Optional[List[float]], v2: Optional[List[float]]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = 0.0
    n1 = 0.0
    n2 = 0.0
    for a, b in zip(v1, v2):
        if math.isnan(a) or math.isnan(b) or math.isinf(a) or math.isinf(b):
            return 0.0
        dot += a * b
        n1 += a * a
        n2 += b * b
    if n1 <= 0.0 or n2 <= 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (math.sqrt(n1) * math.sqrt(n2))))


def _allowed_levels_for_role(user_role: Optional[str]) -> List[str]:
    if not user_role:
        # Internal / test call with no role restriction
        return [lvl.value for lvl in DocumentAccessLevel]
    return list(ROLE_ACCESS_LEVELS.get(user_role.lower(), {DocumentAccessLevel.PUBLIC.value}))


def _deduplicate_chunks(chunks: List[RetrievedChunk], max_results: int) -> List[RetrievedChunk]:
    """Remove near-duplicate overlapping passages while preserving highest-ranked chunks."""
    selected: List[RetrievedChunk] = []
    seen_fingerprints: List[Set[str]] = []

    for chunk in chunks:
        words = set(re.findall(r"[a-z0-9]{4,}", chunk.content.lower()))
        is_dup = False
        if words:
            for prev_words in seen_fingerprints:
                overlap = len(words & prev_words) / max(min(len(words), len(prev_words)), 1)
                if overlap >= 0.85:
                    is_dup = True
                    break
        if not is_dup:
            selected.append(chunk)
            seen_fingerprints.append(words)
        if len(selected) >= max_results:
            break
    return selected


async def retrieve_similar_chunks(
    query: str,
    db: AsyncSession,
    top_k: Optional[int] = None,
    similarity_threshold: Optional[float] = None,
    document_ids: Optional[List[str]] = None,
    category: Optional[str] = None,
    user_role: Optional[str] = None,
    user_id: Optional[str] = None,
    hybrid: Optional[bool] = None,
) -> Tuple[List[RetrievedChunk], float]:
    """
    Execute permission-aware hybrid retrieval (pgvector dense + PostgreSQL FTS + RRF)
    and return (ranked_chunks, latency_ms).
    """
    top_k = top_k or settings.TOP_K_RETRIEVAL
    threshold = similarity_threshold if similarity_threshold is not None else settings.SIMILARITY_THRESHOLD
    use_hybrid = settings.HYBRID_SEARCH_ENABLED if hybrid is None else hybrid
    allowed_levels = _allowed_levels_for_role(user_role)
    candidate_k = max(top_k * 3, 12)
    query_terms = _extract_query_terms(query)

    start = time.perf_counter()

    embedder = embedding_service()
    query_embedding = await embedder.embed_query(query)

    bind = db.bind or (db.sync_session.bind if hasattr(db, "sync_session") else None)
    dialect_name = bind.dialect.name if bind else "postgresql"

    chunks: List[RetrievedChunk] = []

    if dialect_name == "sqlite":
        stmt = (
            select(
                DocumentChunk.id.label("chunk_id"),
                DocumentChunk.document_id,
                DocumentChunk.content,
                DocumentChunk.page_number,
                DocumentChunk.section_title,
                Document.original_filename.label("document_name"),
                Document.access_level,
                Document.category,
                Document.uploaded_by,
                DocumentChunk.embedding,
            )
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(Document.status == DocumentStatus.INDEXED)
        )

        # Document-level access control
        if user_role:
            acl_cond = Document.access_level.in_(allowed_levels)
            if user_id:
                acl_cond = or_(acl_cond, Document.uploaded_by == user_id)
            stmt = stmt.where(acl_cond)

        if document_ids:
            stmt = stmt.where(DocumentChunk.document_id.in_(document_ids))
        if category:
            stmt = stmt.where(Document.category == category)

        res = await db.execute(stmt)
        rows = res.fetchall()

        dense_ranked: List[Tuple[float, object]] = []
        lex_ranked: List[Tuple[float, object]] = []
        row_map: Dict[str, object] = {}
        dense_scores: Dict[str, float] = {}
        lex_scores: Dict[str, float] = {}

        for r in rows:
            cid = r.chunk_id
            row_map[cid] = r
            d_sim = _cosine_similarity(query_embedding, r.embedding)
            l_sim = _lexical_overlap_score(query_terms, r.content, r.section_title, r.document_name)
            dense_scores[cid] = d_sim
            lex_scores[cid] = l_sim
            dense_ranked.append((d_sim, r))
            if l_sim > 0.0:
                lex_ranked.append((l_sim, r))

        dense_ranked.sort(key=lambda x: x[0], reverse=True)
        lex_ranked.sort(key=lambda x: x[0], reverse=True)

        # Reciprocal Rank Fusion + calibrated hybrid score
        rrf_k = 60.0
        rrf_scores: Dict[str, float] = {}
        for rank, (_, r) in enumerate(dense_ranked[:candidate_k], start=1):
            rrf_scores[r.chunk_id] = rrf_scores.get(r.chunk_id, 0.0) + 1.0 / (rrf_k + rank)
        if use_hybrid:
            for rank, (_, r) in enumerate(lex_ranked[:candidate_k], start=1):
                rrf_scores[r.chunk_id] = rrf_scores.get(r.chunk_id, 0.0) + 1.25 / (rrf_k + rank)

        fused_candidates: List[Tuple[float, float, object]] = []
        for cid, rrf in rrf_scores.items():
            d_s = dense_scores[cid]
            l_s = lex_scores[cid]
            # Calibrated relevance score blending dense + lexical signals
            combined_score = min(0.99, max(d_s, (0.45 * d_s + 0.55 * l_s) if use_hybrid else d_s))
            if combined_score >= threshold or (use_hybrid and l_s >= 0.40):
                fused_candidates.append((rrf + combined_score * 0.05, combined_score, row_map[cid]))

        fused_candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)

        raw_chunks = [
            RetrievedChunk(
                chunk_id=row.chunk_id,
                document_id=row.document_id,
                content=row.content,
                page_number=row.page_number,
                section_title=row.section_title,
                document_name=row.document_name,
                similarity_score=round(score, 4),
            )
            for _, score, row in fused_candidates[:candidate_k]
        ]
        chunks = _deduplicate_chunks(raw_chunks, top_k)

    else:
        # PostgreSQL pgvector HNSW dense search + PostgreSQL GIN full-text search + RRF
        embedding_str = "[" + ",".join(f"{float(x):.6f}" for x in query_embedding) + "]"

        filters = ["d.status = 'indexed'"]
        params: Dict[str, object] = {
            "embedding": embedding_str,
            "query_text": query,
            "cand_k": candidate_k,
        }

        if user_role:
            if user_id:
                filters.append("(d.access_level = ANY(:allowed_levels) OR d.uploaded_by = :user_id)")
                params["user_id"] = user_id
            else:
                filters.append("d.access_level = ANY(:allowed_levels)")
            params["allowed_levels"] = allowed_levels

        if document_ids:
            filters.append("dc.document_id = ANY(:doc_ids)")
            params["doc_ids"] = document_ids

        if category:
            filters.append("d.category = :category")
            params["category"] = category

        where_sql = " AND ".join(filters)

        # 1. Dense HNSW vector retrieval (ORDER BY distance LIMIT K for index scan)
        dense_sql = text(f"""
            SELECT
                dc.id AS chunk_id,
                dc.document_id,
                dc.content,
                dc.page_number,
                dc.section_title,
                d.original_filename AS document_name,
                (dc.embedding <=> CAST(:embedding AS vector)) AS distance
            FROM document_chunks dc
            JOIN documents d ON d.id = dc.document_id
            WHERE {where_sql}
              AND dc.embedding IS NOT NULL
            ORDER BY dc.embedding <=> CAST(:embedding AS vector)
            LIMIT :cand_k
        """)
        dense_rows = (await db.execute(dense_sql, params)).fetchall()

        # 2. Full-text lexical retrieval (GIN index on to_tsvector('english', content))
        fts_rows = []
        if use_hybrid and query.strip():
            fts_sql = text(f"""
                SELECT
                    dc.id AS chunk_id,
                    dc.document_id,
                    dc.content,
                    dc.page_number,
                    dc.section_title,
                    d.original_filename AS document_name,
                    ts_rank_cd(to_tsvector('english', dc.content), websearch_to_tsquery('english', :query_text)) AS fts_rank
                FROM document_chunks dc
                JOIN documents d ON d.id = dc.document_id
                WHERE {where_sql}
                  AND to_tsvector('english', dc.content) @@ websearch_to_tsquery('english', :query_text)
                ORDER BY fts_rank DESC
                LIMIT :cand_k
            """)
            try:
                fts_rows = (await db.execute(fts_sql, params)).fetchall()
            except Exception as e:
                logger.warning("PostgreSQL FTS query fallback", error=str(e))
                fts_rows = []

        # 3. Reciprocal Rank Fusion + lightweight lexical rerank
        rrf_k = 60.0
        rrf_scores: Dict[str, float] = {}
        row_lookup: Dict[str, object] = {}
        dense_sim_map: Dict[str, float] = {}

        for rank, row in enumerate(dense_rows, start=1):
            cid = row.chunk_id
            sim = max(0.0, 1.0 - float(row.distance))
            row_lookup[cid] = row
            dense_sim_map[cid] = sim
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)

        for rank, row in enumerate(fts_rows, start=1):
            cid = row.chunk_id
            row_lookup.setdefault(cid, row)
            rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.2 / (rrf_k + rank)

        scored: List[Tuple[float, float, object]] = []
        for cid, rrf in rrf_scores.items():
            row = row_lookup[cid]
            d_sim = dense_sim_map.get(cid, 0.0)
            l_sim = _lexical_overlap_score(query_terms, row.content, row.section_title, row.document_name)
            combined = min(0.99, max(d_sim, 0.55 * d_sim + 0.45 * l_sim) if use_hybrid else d_sim)
            if combined >= threshold or (use_hybrid and l_sim >= 0.40):
                scored.append((rrf + combined * 0.05, combined, row))

        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        raw_chunks = [
            RetrievedChunk(
                chunk_id=row.chunk_id,
                document_id=row.document_id,
                content=row.content,
                page_number=row.page_number,
                section_title=row.section_title,
                document_name=row.document_name,
                similarity_score=round(score, 4),
            )
            for _, score, row in scored[:candidate_k]
        ]
        chunks = _deduplicate_chunks(raw_chunks, top_k)

    latency_ms = (time.perf_counter() - start) * 1000
    logger.info(
        "Hybrid retrieval complete",
        query_len=len(query),
        chunks_found=len(chunks),
        hybrid=use_hybrid,
        latency_ms=round(latency_ms, 2),
    )
    return chunks, latency_ms
