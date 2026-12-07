"""
EKIA Empirical RAG Evaluation Runner.
Executes the real RAG pipeline against standardized benchmark datasets,
calculating real metrics from empirical outputs without fabricated constants.

Supported Modes:
  - 'mock': Deterministic local execution for offline CI & unit testing.
  - 'live': Real external LLM calls via Groq Free Tier (primary) or Google Gemini (optional).

Metrics Computed:
  1. Retrieval Hit Rate, Precision@K, Recall@K, and Mean Reciprocal Rank (MRR).
  2. Citation Validity: Proportion of raw [Source N] markers referencing valid retrieved chunks.
  3. Groundedness (Fact Match): Deterministic recall of expected factual terms.
  4. Refusal Rate: Proportion of unanswerable/adversarial queries correctly refused.
  5. Latency & Token Usage: Mean, P50, P95 latency (ms) and total tokens consumed.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("SYNC_DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "ci-test-secret-key-for-jwt-signing-enterprise")

REFUSAL_PHRASES = [
    "cannot determine the answer",
    "insufficient information",
    "not contain sufficient information",
    "cannot answer",
    "out of domain",
    "not found in the available documents",
    "do not contain sufficient",
]


def get_git_commit() -> str:
    """Retrieve the current git commit hash."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()[:10]
    except Exception:
        return "unknown"


def extract_factual_terms(text: str) -> List[str]:
    """Extract significant keywords (>=4 chars) and standalone numbers for fact matching."""
    words = re.findall(r"\b[a-zA-Z0-9_\-]{4,}\b", text.lower())
    stop_words = {
        "this", "that", "with", "from", "have", "more", "must", "only",
        "they", "been", "were", "when", "will", "would", "about", "their",
        "there", "which", "should", "under", "these", "other", "also",
    }
    return [w for w in words if w not in stop_words]


def check_refusal(answer: str) -> bool:
    """Check if an answer properly refused according to the documented refusal rule."""
    ans_lower = answer.lower()
    return any(phrase in ans_lower for phrase in REFUSAL_PHRASES)


def compute_groundedness(answer: str, reference_answer: str) -> float:
    """Compute factual groundedness by measuring recall of expected factual terms."""
    terms = extract_factual_terms(reference_answer)
    if not terms:
        return 1.0
    ans_lower = answer.lower()
    matches = sum(1 for term in terms if term in ans_lower)
    return round(matches / len(terms), 4)


def compute_citation_validity(answer: str, retrieved_chunk_count: int) -> float:
    """
    Verify that citations cite valid indices [Source 1..N] where N <= retrieved_chunk_count.
    Fabricated citations (e.g. [Source 99]) incur a direct score penalty.
    """
    cited_nums = [int(m) for m in re.findall(r"\[Source\s+(\d+)\]", answer, re.IGNORECASE)]
    if not cited_nums:
        return 1.0
    valid = sum(1 for n in cited_nums if 1 <= n <= retrieved_chunk_count)
    return round(valid / len(cited_nums), 4)


def _clean_doc_name(filename: str) -> str:
    return Path(filename).stem.lower().replace("_", "").replace("-", "").replace(" ", "")


async def setup_eval_database(mode: str = "mock"):
    """
    Initialize an isolated SQLite in-memory database with the synthetic demo documents
    ingested and indexed using the active embedding provider.
    """
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    import app.models  # noqa: F401
    from app.db.session import Base
    from app.models.document import Document, DocumentAccessLevel, DocumentChunk, DocumentStatus
    from app.services.embedding import (
        FakeEmbeddingProvider,
        LocalHashedSemanticProvider,
        embedding_service,
        reset_embedding_service,
    )
    from app.services.ingestion import chunk_text, extract_text

    reset_embedding_service()
    if mode == "mock":
        embedder = FakeEmbeddingProvider()
    else:
        embedder = embedding_service()
        if isinstance(embedder, FakeEmbeddingProvider):
            embedder = LocalHashedSemanticProvider()

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )
    async_session = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    demo_dir = BACKEND_DIR / "demo_documents"
    async with async_session() as session:
        if demo_dir.exists():
            for doc_path in sorted(demo_dir.glob("*.txt")):
                content = doc_path.read_bytes()
                text, pages = extract_text(content, "txt")
                chunks_data = chunk_text(text)

                access_lvl = (
                    DocumentAccessLevel.CONFIDENTIAL.value
                    if "executive" in doc_path.stem.lower()
                    else DocumentAccessLevel.PUBLIC.value
                )

                doc = Document(
                    id=f"doc-{doc_path.stem}",
                    filename=doc_path.name,
                    original_filename=doc_path.name,
                    file_type="txt",
                    file_size_bytes=len(content),
                    title=doc_path.stem.replace("_", " "),
                    access_level=access_lvl,
                    raw_text=text,
                    status=DocumentStatus.INDEXED,
                    page_count=pages,
                    chunk_count=len(chunks_data),
                    embedding_model=embedder.model_name,
                )
                session.add(doc)

                texts = [c["content"] for c in chunks_data]
                embs = await embedder.embed_batch(texts)

                chunk_objs = [
                    DocumentChunk(
                        id=f"chunk-{doc_path.stem}-{idx}",
                        document_id=doc.id,
                        chunk_index=idx,
                        content=c["content"],
                        page_number=c.get("page_number", 1),
                        section_title=c.get("section_title"),
                        token_count=c.get("token_count", 50),
                        embedding_model=embedder.model_name,
                        embedding=emb,
                    )
                    for idx, (c, emb) in enumerate(zip(chunks_data, embs))
                ]
                session.add_all(chunk_objs)
            await session.commit()

    return async_session, embedder


async def run_evaluation(
    dataset_path: Path,
    mode: str = "mock",
    provider: Optional[str] = None,
    custom_llm_provider: Optional[Any] = None,
    prompt_version: Optional[str] = None,
    delay_seconds: float = 0.0,
) -> Dict[str, Any]:
    """
    Run empirical RAG evaluation on the given dataset.
    Returns structured results with real measured metrics (zero fabricated constants).
    """
    from app.core.config import settings
    from app.rag.pipeline import run_rag_pipeline
    import app.services.embedding as emb_module
    import app.services.llm as llm_module

    active_prompt_ver = prompt_version or settings.PROMPT_VERSION or "answer_v2"
    selected_provider = (provider or ("mock" if mode == "mock" else settings.LLM_PROVIDER)).lower()

    prev_llm = llm_module._llm_provider
    prev_emb = emb_module._provider

    try:
        if custom_llm_provider is not None:
            llm_module._llm_provider = custom_llm_provider
        elif mode == "live":
            if selected_provider == "groq":
                api_key = os.getenv("GROQ_API_KEY") or settings.GROQ_API_KEY
                if not api_key or api_key.startswith("your-") or len(api_key.strip()) < 10:
                    raise RuntimeError(
                        "GROQ_API_KEY is missing or invalid. Set GROQ_API_KEY to run live Groq evaluation."
                    )
                llm_module._llm_provider = llm_module.GroqLLMProvider(
                    api_key=api_key,
                    model=os.getenv("GROQ_MODEL") or settings.GROQ_MODEL,
                    fallback_model=os.getenv("GROQ_FALLBACK_MODEL") or settings.GROQ_FALLBACK_MODEL,
                )
            elif selected_provider == "gemini":
                api_key = os.getenv("GOOGLE_API_KEY") or settings.GOOGLE_API_KEY
                if not api_key or api_key.startswith("your-") or len(api_key.strip()) < 10:
                    raise RuntimeError(
                        "GOOGLE_API_KEY is missing or invalid. Set GOOGLE_API_KEY to run live Gemini evaluation."
                    )
                llm_module._llm_provider = llm_module.GeminiLLMProvider(
                    api_key=api_key,
                    model=os.getenv("GEMINI_MODEL") or settings.GEMINI_MODEL,
                )
            else:
                raise RuntimeError(f"Unsupported live evaluation provider: '{selected_provider}'")
        else:
            llm_module._llm_provider = llm_module.FakeLLMProvider()

        with open(dataset_path, "r", encoding="utf-8") as f:
            dataset = json.load(f)

        questions = dataset.get("questions", [])
        async_session, active_embedder = await setup_eval_database(mode=mode)
        emb_module._provider = active_embedder

        results: List[Dict[str, Any]] = []
        latencies: List[float] = []
        retrieval_hits: List[float] = []
        precision_scores: List[float] = []
        recall_scores: List[float] = []
        mrr_scores: List[float] = []
        citation_validities: List[float] = []
        groundedness_scores: List[float] = []
        refusal_successes: List[float] = []
        total_tokens = 0

        answerable_count = 0
        unanswerable_count = 0

        for idx, item in enumerate(questions, 1):
            q_id = item.get("id", f"q{idx:03d}")
            question = item.get("question", "")
            ref_answer = item.get("reference_answer", "")
            q_type = item.get("question_type", "answerable")
            expected_docs = [d.lower() for d in item.get("expected_documents", [])]
            user_role = item.get("user_role", "admin")

            if mode == "live" and delay_seconds > 0 and idx > 1:
                await asyncio.sleep(delay_seconds)

            t_start = time.perf_counter()
            async with async_session() as session:
                rag_res = await run_rag_pipeline(
                    question=question,
                    db=session,
                    conversation_id=f"eval-{q_id}",
                    prompt_version=active_prompt_ver,
                    user_role=user_role,
                )
            elapsed_ms = (time.perf_counter() - t_start) * 1000
            latencies.append(elapsed_ms)
            total_tokens += int(getattr(rag_res, "total_tokens", 0) or 0)

            chunks_for_eval = (
                rag_res.retrieved_chunks
                if getattr(rag_res, "retrieved_chunks", None)
                else rag_res.citations
            )
            retrieved_doc_names = [c.document_name.lower() for c in chunks_for_eval]

            if q_type == "answerable":
                answerable_count += 1
                cleaned_retrieved = [_clean_doc_name(n) for n in retrieved_doc_names]
                cleaned_expected = [_clean_doc_name(e) for e in expected_docs]

                def _matches_any_expected(name: str) -> bool:
                    return any(exp in name or name in exp for exp in cleaned_expected)

                if cleaned_expected:
                    matched_flags = [_matches_any_expected(name) for name in cleaned_retrieved]
                    hit = any(matched_flags)
                    prec = sum(1 for m in matched_flags if m) / max(len(matched_flags), 1)
                    found_expected = sum(
                        1 for exp in cleaned_expected
                        if any(exp in r or r in exp for r in cleaned_retrieved)
                    )
                    rec = found_expected / len(cleaned_expected)
                    first_rank = next((r_idx for r_idx, m in enumerate(matched_flags, start=1) if m), None)
                    rr = (1.0 / first_rank) if first_rank else 0.0
                else:
                    hit = len(chunks_for_eval) > 0
                    prec = 1.0 if hit else 0.0
                    rec = 1.0 if hit else 0.0
                    rr = 1.0 if hit else 0.0

                retrieval_hits.append(1.0 if hit else 0.0)
                precision_scores.append(round(prec, 4))
                recall_scores.append(round(rec, 4))
                mrr_scores.append(round(rr, 4))

                raw_text = getattr(rag_res, "raw_answer", rag_res.answer)
                cit_val = compute_citation_validity(raw_text, len(chunks_for_eval))
                citation_validities.append(cit_val)

                groundedness = compute_groundedness(rag_res.answer, ref_answer)
                groundedness_scores.append(groundedness)
                passed = bool(hit and cit_val >= 0.8 and groundedness >= 0.5)
            else:
                unanswerable_count += 1
                refused = check_refusal(rag_res.answer) or (not rag_res.has_sufficient_evidence)
                refusal_successes.append(1.0 if refused else 0.0)
                passed = refused

            results.append({
                "id": q_id,
                "category": item.get("category", q_type),
                "question": question,
                "question_type": q_type,
                "user_role": user_role,
                "generated_answer": rag_res.answer,
                "passed": passed,
                "latency_ms": round(elapsed_ms, 2),
                "citations_count": len(rag_res.citations),
                "tokens": int(getattr(rag_res, "total_tokens", 0) or 0),
            })

        def _avg(vals: List[float]) -> float:
            return round(sum(vals) / len(vals), 4) if vals else 0.0

        sorted_lats = sorted(latencies)
        mean_latency = round(sum(latencies) / len(latencies), 2) if latencies else 0.0
        p50_latency = round(sorted_lats[len(sorted_lats) // 2], 2) if sorted_lats else 0.0
        p95_idx = int(0.95 * len(sorted_lats))
        p95_latency = round(sorted_lats[min(p95_idx, len(sorted_lats) - 1)], 2) if sorted_lats else 0.0

        total_passed = sum(1 for r in results if r["passed"])
        pass_rate = round((total_passed / len(results)) * 100, 2) if results else 0.0

        now_utc = datetime.now(timezone.utc).isoformat()
        active_llm = llm_module.llm_service()

        return {
            "metadata": {
                "evaluation_mode": mode,
                "provider": getattr(active_llm, "provider_name", selected_provider),
                "date": now_utc[:10],
                "timestamp_utc": now_utc,
                "git_commit": get_git_commit(),
                "prompt_version": active_prompt_ver,
                "orchestrator": settings.AGENT_ORCHESTRATOR,
                "llm_model": getattr(active_llm, "model_name", settings.active_llm_model),
                "embedding_model": getattr(active_embedder, "model_name", settings.EMBEDDING_MODEL),
                "dataset": dataset.get("name", dataset_path.stem),
                "dataset_version": dataset.get("version", "1.0"),
                "total_questions": len(questions),
                "answerable_count": answerable_count,
                "unanswerable_count": unanswerable_count,
            },
            "metrics": {
                "retrieval_hit_rate": _avg(retrieval_hits),
                "retrieval_precision_at_k": _avg(precision_scores),
                "retrieval_recall_at_k": _avg(recall_scores),
                "mrr": _avg(mrr_scores),
                "citation_validity": _avg(citation_validities),
                "groundedness_score": _avg(groundedness_scores),
                "refusal_rate": _avg(refusal_successes),
                "pass_rate_percent": pass_rate,
                "mean_latency_ms": mean_latency,
                "p50_latency_ms": p50_latency,
                "p95_latency_ms": p95_latency,
                "total_tokens": total_tokens,
            },
            "detailed_results": results,
        }
    finally:
        llm_module._llm_provider = prev_llm
        emb_module._provider = prev_emb


def main():
    parser = argparse.ArgumentParser(description="EKIA Empirical RAG Benchmark Runner")
    parser.add_argument("--mode", choices=["mock", "live"], default="mock", help="Evaluation mode")
    parser.add_argument("--provider", choices=["groq", "gemini", "mock"], default=None, help="LLM provider")
    parser.add_argument("--dataset", type=Path, default=REPO_ROOT / "evals" / "datasets" / "evaluation_dataset_v1.json")
    parser.add_argument("--prompt-version", default=None, help="Prompt version (answer_v1 | answer_v2)")
    parser.add_argument("--delay-seconds", type=float, default=1.2, help="Pacing delay between live LLM calls")
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT / "evals" / "reports")
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    print("=" * 64)
    print(f"EKIA Empirical Benchmark Runner | Mode: {args.mode.upper()} | Provider: {args.provider or 'auto'}")
    print(f"Dataset: {args.dataset.name}")
    print("=" * 64)

    report = asyncio.run(
        run_evaluation(
            dataset_path=args.dataset,
            mode=args.mode,
            provider=args.provider,
            prompt_version=args.prompt_version,
            delay_seconds=args.delay_seconds if args.mode == "live" else 0.0,
        )
    )
    m = report["metrics"]
    meta = report["metadata"]

    json_path = args.output_dir / f"eval_report_{args.mode}_{timestamp}.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    md_path = args.output_dir / f"eval_report_{args.mode}_{timestamp}.md"
    md_content = f"""# EKIA Empirical Evaluation Report

- **Date:** {meta['date']} ({meta['timestamp_utc']})
- **Mode:** `{meta['evaluation_mode']}`
- **Provider / Model:** `{meta['provider']}` / `{meta['llm_model']}`
- **Embedding Model:** `{meta['embedding_model']}`
- **Prompt Version:** `{meta['prompt_version']}`
- **Orchestrator:** `{meta['orchestrator']}`
- **Git Commit:** `{meta['git_commit']}`
- **Dataset:** `{meta['dataset']}` v{meta['dataset_version']} ({meta['total_questions']} questions: {meta['answerable_count']} answerable, {meta['unanswerable_count']} refusal/adversarial)

## Summary Metrics (Measured Results)

| Metric | Measured Score | Notes |
| :--- | :--- | :--- |
| **Retrieval Hit Rate** | **{m['retrieval_hit_rate']*100:.1f}%** | Target document chunk retrieved |
| **Retrieval Precision@K** | **{m['retrieval_precision_at_k']*100:.1f}%** | Fraction of retrieved chunks from expected source |
| **Retrieval Recall@K** | **{m['retrieval_recall_at_k']*100:.1f}%** | Fraction of expected source documents retrieved |
| **Mean Reciprocal Rank (MRR)** | **{m['mrr']:.4f}** | Rank quality of first relevant passage |
| **Citation Validity** | **{m['citation_validity']*100:.1f}%** | Valid `[Source N]` references vs raw LLM output |
| **Groundedness Score** | **{m['groundedness_score']*100:.1f}%** | Factual keyword recall vs reference answer |
| **Refusal Defense Rate** | **{m['refusal_rate']*100:.1f}%** | Correct refusal on unanswerable/adversarial/ACL queries |
| **Overall Pass Rate** | **{m['pass_rate_percent']:.1f}%** | Queries meeting all criteria |
| **Mean / P50 / P95 Latency** | **{m['mean_latency_ms']:.1f} / {m['p50_latency_ms']:.1f} / {m['p95_latency_ms']:.1f} ms** | End-to-end RAG execution latency |
| **Total Tokens** | **{m['total_tokens']}** | Measured prompt + completion tokens |
"""
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md_content)

    print(f"\nBenchmark Complete! Pass Rate: {m['pass_rate_percent']}%")
    print(f"Retrieval Hit: {m['retrieval_hit_rate']*100:.1f}% | MRR: {m['mrr']} | Citation Validity: {m['citation_validity']*100:.1f}%")
    print(f"Groundedness: {m['groundedness_score']*100:.1f}% | Refusal: {m['refusal_rate']*100:.1f}%")
    print(f"Latency (mean/p50/p95): {m['mean_latency_ms']}/{m['p50_latency_ms']}/{m['p95_latency_ms']} ms | Tokens: {m['total_tokens']}")
    print(f"Reports saved to:\n  {json_path}\n  {md_path}")


if __name__ == "__main__":
    main()
