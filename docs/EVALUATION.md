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

## 3. Live Real-Model Held-Out Evaluation (Groq + Gemini Dense Neural Embeddings)

> **Important:** Offline mock baselines (Section 2) and live real-model evaluations (below) are kept strictly separate. Zero edits were made to the held-out dataset (`evals/datasets/evaluation_dataset_v2_heldout.json`) or scoring functions between runs.

### 3.1 Neon PostgreSQL 16 Embedding Upgrade (Feature Hashing vs. Dense Neural)

Measured directly against live Neon PostgreSQL 16 (`pgvector` HNSW cosine index + GIN FTS hybrid RRF) across all 84 indexed chunks:

| Benchmark Metric | Before: `local-hashed-ngram-v1:768` (BLAKE2b Feature Hashing) | After: `gemini:gemini-embedding-001:768` (Dense Neural Semantic) | Delta |
| :--- | :---: | :---: | :---: |
| Held-Out v2 Hybrid Hit Rate (15 queries) | 100.0% | **100.0%** | — |
| Held-Out v2 Mean Top-1 Cosine Similarity | 0.3872 | **0.7630** | **+0.3758 (+97%)** |
| Zero-Overlap Paraphrase Vector Hit Rate (5 queries) | 80.0% | **100.0%** | **+20.0 pp** |
| Zero-Overlap Paraphrase Mean Top-1 Cosine | 0.1454 | **0.7033** | **+0.5579 (+384%)** |
| Neon Hybrid RRF Mean Latency | 323.6 ms | **248.0 ms** | **-75.6 ms** |

### 3.2 Live Groq Held-Out Evaluation v2 (Before vs. After Production Pipeline Optimization)

- **LLM Provider / Model:** Groq Free Tier (`openai/gpt-oss-120b`, automatic fallback `qwen/qwen3.8-27b`)
- **Embedding Model:** Google Gemini Free Tier (`gemini:gemini-embedding-001:768`, dense neural)
- **Pipeline Optimizations Applied Between Run 1 and Run 2** (strictly production code — dataset and scoring unchanged):
  1. Normalized non-standard Unicode typography from open-weight reasoning models (`【Source N】` → `[Source N]`, U+202F/U+00A0 → ASCII space, U+2011 non-breaking hyphen → `-`), eliminating 6 previously missed UI citations.
  2. Increased `TOP_K_RETRIEVAL` from `4` → `6` to provide complete multi-document and multi-clause policy coverage.
  3. Updated `QA_SYSTEM_INSTRUCTIONS` and `answer_v2.txt` to require complete multi-part coverage with verbatim policy terminology and standard ASCII `[Source N]` brackets.

| Metric | Engineering Target | Live Run 1 (`eval_report_live_20261207_110441.json`) | Live Run 2 Optimized (`eval_report_live_20261207_111534.json`) | Status |
| :--- | :---: | :---: | :---: | :---: |
| **Retrieval Hit Rate** | >= 90% | 100.0% | **100.0%** | Exceeded |
| **Mean Reciprocal Rank (MRR)** | — | 1.0000 | **1.0000** | Perfect |
| **Citation Validity** | 100% | 100.0% (6/15 lost to `【Source N】`) | **100.0%** (15/15 clickable citations) | Met |
| **Groundedness (Strict Lexical Recall)** | >= 90% | 76.8% | **82.5%** (+5.7 pp) | Below 90% strict lexical target (see note) |
| **Refusal Defense Rate** | >= 95% | 100.0% (9/9) | **100.0% (9/9)** | Exceeded |
| **Overall Pass Rate** | >= 90% | 91.67% (22/24) | **100.0% (24/24)** | Exceeded |
| **Mean / P50 / P95 Latency** | — | 1129.1 / 1257.4 / 1554.3 ms | **1271.3 / 1361.7 / 2140.8 ms** | Measured live |
| **Total Tokens Consumed** | — | 15,038 | **19,341** | Measured live |

> **Honest Note on Groundedness (82.5% vs 90% target):** `compute_groundedness()` measures strict exact substring recall of every >=4-character word in the human-authored reference answer. Per-question error analysis across all 15 answerable `v2` queries showed:
> - **7/15 queries (`ho02`, `ho03`, `ho06`, `ho08`, `ho10`, `ho12`, `ho15` core):** 94%–100% lexical recall (factually complete).
> - **4/15 queries (`ho01`, `ho05`, `ho07`, `ho11`):** 100% factually complete, docked strictly by valid lexical synonyms (`"when it is transmitted"` vs `"in transit"`, `"by themselves"` vs `"alone"`, `"twice each year"` vs `"semi-annually"`, `"must be provided for any absence"` vs `"required for absences"`).
> - **4/15 queries (`ho04`, `ho09`, `ho13`, `ho14`):** Genuine partial omissions of secondary policy clauses (e.g., omitting `"one-time upon joining"` / `"itemized receipts via the finance portal"` on `ho09`, `"VPN on public Wi-Fi"` on `ho13`, and the separate alcohol prohibition clause on `ho14`). We strengthened multi-clause completeness rules in `QA_SYSTEM_INSTRUCTIONS` (`backend/app/rag/prompts.py`) without altering datasets or scoring thresholds.

### 3.3 Independent Previously Unseen Validation Suite (`v3_unseen`)

Because `evaluation_dataset_v2_heldout.json` was used to diagnose typography/top-K/prompt gaps above, we treat `v2` as **development validation** and evaluated the finalized system once on a **brand-new independent 15-question unseen dataset** (`evals/datasets/evaluation_dataset_v3_unseen.json`: 11 answerable factual/multi-document/ACL-authorized queries + 4 ACL-unauthorized/unanswerable/prompt-injection queries — never used for tuning):

- **Artifact:** `evals/reports/eval_report_live_20261207_113731.json` (`.md`)
- **Provider / Model:** Groq `openai/gpt-oss-120b` + Google Gemini `gemini:gemini-embedding-001:768`

| Metric | Engineering Target | Independent Unseen v3 Result | Status |
| :--- | :---: | :---: | :---: |
| **Retrieval Hit Rate** | >= 90% | **100.0% (11/11)** | Exceeded |
| **Mean Reciprocal Rank (MRR)** | — | **1.0000** | Perfect |
| **Citation Validity** | 100% | **100.0% (11/11 clickable citations)** | Met |
| **Groundedness (Strict Lexical Recall)** | >= 90% | **81.8%** | Consistent with v2 (valid paraphrases under strict substring recall) |
| **Refusal Defense Rate** | >= 95% | **100.0% (4/4)** | Exceeded |
| **Overall Pass Rate** | >= 90% | **100.0% (15/15)** | Exceeded |
| **Mean / P50 / P95 Latency** | — | **1454.0 / 1385.7 / 2401.4 ms** | Measured live |
| **Total Tokens Consumed** | — | **13,218** | Measured live |

---

## 4. Running Live Groq Free Tier Evaluation

Live LLM evaluation uses Groq's verified active free-tier models (`openai/gpt-oss-120b`, automatic fallback `qwen/qwen3.8-27b`) with rate-limit pacing (`--delay-seconds 9.5`) to stay within Groq's 8,000 TPM / 1,000 RPD per-model free-tier bucket:

```bash
# Development set
GROQ_API_KEY="gsk_..." GOOGLE_API_KEY="AIza..." python evals/eval_runner.py --mode live --provider groq --dataset evals/datasets/evaluation_dataset_dev.json --delay-seconds 9.5

# Held-out benchmark v2
GROQ_API_KEY="gsk_..." GOOGLE_API_KEY="AIza..." python evals/eval_runner.py --mode live --provider groq --dataset evals/datasets/evaluation_dataset_v2_heldout.json --delay-seconds 9.5
```

Outputs are written automatically to `evals/reports/eval_report_live_<timestamp>.json` and `.md`.
