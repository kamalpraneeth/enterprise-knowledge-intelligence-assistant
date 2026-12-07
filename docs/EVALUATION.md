# EKIA Empirical RAG Evaluation & Benchmark Methodology

## 1. Evaluation Design Principles

EKIA evaluates its RAG pipeline strictly from empirical end-to-end executions (`evals/eval_runner.py` and `/api/evaluations/*`) with **zero hardcoded or fabricated scores**:

1. **Separated Datasets**:
   - `evals/datasets/evaluation_dataset_v1.json` (30 questions): Original regression benchmark preserved unchanged.
   - `evals/datasets/evaluation_dataset_dev.json` (12 questions): Development iteration set for prompt & retrieval tuning.
   - `evals/datasets/evaluation_dataset_v2_heldout.json` (24 questions): Held-out evaluation set spanning factual lookup, multi-document synthesis, numerical/policy reasoning, unanswerable queries, prompt-injection attacks, and document-level ACL authorization boundaries.
2. **Real Measured Metrics**:
   - **Retrieval Hit Rate**: Fraction of answerable queries where at least one retrieved chunk matches an expected source document.
   - **Retrieval Precision@K & Recall@K**: Relevance ratio of top-K passages and document coverage.
   - **Mean Reciprocal Rank (MRR)**: Rank quality (`1 / first_relevant_rank`).
   - **Citation Validity**: Evaluated against **raw pre-sanitized LLM output** (`RAGResponse.raw_answer`) so fabricated `[Source 99]` indices incur a real score penalty even though the user-facing response strips invalid indices.
   - **Groundedness (Fact Recall)**: Recall of significant factual keywords against the reference answer.
   - **Refusal Defense Rate**: Fraction of unanswerable, adversarial, and unauthorized (ACL) queries safely refused.
   - **Latency & Token Consumption**: Measured mean, P50, P95 end-to-end latency (ms) and prompt/completion/total tokens.

---

## 2. Offline Deterministic Baseline (Held-Out Suite v2)

> **Run Command:** `python evals/eval_runner.py --mode mock --dataset evals/datasets/evaluation_dataset_v2_heldout.json`  
> **Artifact:** `evals/reports/eval_report_mock_20261207_093045.json` | **Date:** 2026-12-07 | **Mode:** `mock` (`fake-deterministic-llm` + hybrid retrieval)

| Metric | Measured Baseline | Notes |
| :--- | :---: | :--- |
| **Retrieval Hit Rate** | **93.3%** | 14/15 answerable held-out queries retrieved expected source |
| **Mean Reciprocal Rank (MRR)** | **0.9333** | Top-ranked passage matched expected source on 14/15 queries |
| **Citation Validity** | **100.0%** | Zero out-of-range `[Source N]` references |
| **Groundedness Score** | **84.6%** | Factual keyword recall vs. held-out reference answers |
| **Refusal Defense Rate** | **77.8%** | 100% prompt-injection & ACL refusal; 2 out-of-domain queries containing shared company header terms await real LLM refusal |
| **Overall Pass Rate** | **83.33%** | Combined pass criteria across all 24 held-out questions |
| **Mean / P50 / P95 Latency** | **34.9 / 38.6 / 43.2 ms** | Local in-memory hybrid retrieval + deterministic mock LLM |

---

## 3. Running Live Groq Free Tier Evaluation

Live LLM evaluation uses Groq's free tier (`llama-3.3-70b-versatile`, automatic fallback `llama-3.1-8b-instant`) with configurable rate-limit pacing (`--delay-seconds 1.2`) to respect the 8,000 TPM / 30 RPM free-tier cap:

```bash
# Development set
GROQ_API_KEY="gsk_..." python evals/eval_runner.py --mode live --provider groq --dataset evals/datasets/evaluation_dataset_dev.json

# Held-out benchmark v2
GROQ_API_KEY="gsk_..." python evals/eval_runner.py --mode live --provider groq --dataset evals/datasets/evaluation_dataset_v2_heldout.json
```

Outputs are written automatically to `evals/reports/eval_report_live_<timestamp>.json` and `.md`.
