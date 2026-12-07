# Enterprise Knowledge Intelligence Assistant (EKIA)

[![CI Pipeline](https://github.com/kamalpraneeth/enterprise-knowledge-intelligence-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/kamalpraneeth/enterprise-knowledge-intelligence-assistant/actions/workflows/ci.yml)
[![Live Demo](https://img.shields.io/badge/Live%20Demo-Vercel%20Hobby-000000.svg?style=flat&logo=vercel)](https://enterprise-knowledge-intelligence-a.vercel.app)
[![Backend API](https://img.shields.io/badge/Backend%20API-Render%20Free-46E3B7.svg?style=flat&logo=render)](https://ekia-backend.onrender.com/docs)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688.svg?style=flat&logo=fastapi)](https://fastapi.tiangolo.com)
[![Next.js](https://img.shields.io/badge/Next.js-16.5-black.svg?style=flat&logo=next.js)](https://nextjs.org)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-336791.svg?style=flat&logo=postgresql)](https://github.com/pgvector/pgvector)
[![Groq](https://img.shields.io/badge/LLM-Groq%20gpt--oss--120b-F55036.svg?style=flat)](https://groq.com)
[![Gemini Embeddings](https://img.shields.io/badge/Embeddings-Gemini%20001%20768d-4285F4.svg?style=flat&logo=google)](https://ai.google.dev)
[![LangGraph](https://img.shields.io/badge/Orchestrator-LangGraph%201.2-1C3C3C.svg?style=flat)](docs/AGENT_GRAPH.md)

**Live Public Demo:** **[https://enterprise-knowledge-intelligence-a.vercel.app](https://enterprise-knowledge-intelligence-a.vercel.app)** *(Click **Launch Live Demo (No Sign-Up)** for an instant isolated read-only session with real Groq inference and Gemini dense neural retrieval — \$0/month free-tier stack; allow ~30–50s on initial Render free-tier cold start.)*  
**Live Backend API & OpenAPI Docs:** **[https://ekia-backend.onrender.com/docs](https://ekia-backend.onrender.com/docs)** | **Health:** [`/health`](https://ekia-backend.onrender.com/health) | **Runtime Status:** [`/api/system/status`](https://ekia-backend.onrender.com/api/system/status)

**Enterprise Knowledge Intelligence Assistant (EKIA)** is a production-hardened enterprise Generative AI knowledge management platform featuring permission-aware Hybrid RAG (`pgvector` HNSW dense neural vectors + PostgreSQL GIN Full-Text Search + Reciprocal Rank Fusion), compiled LangGraph multi-node agent orchestration with Human-in-the-Loop (HITL) approvals, four-tier document-level access control, persistent PostgreSQL storage, and empirical real-model RAG evaluation.

---

## Core Capabilities

- **Source-Grounded Hybrid RAG (`pgvector` HNSW + GIN FTS + RRF)**: Pairs genuine 768-dim dense neural semantic embeddings (**Google Gemini `gemini-embedding-001`** with `RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY` task separation and bounded LRU query caching) with PostgreSQL GIN full-text search (`ts_rank_cd`) via Reciprocal Rank Fusion (RRF), plus inline `[Source N]` citation validation that normalizes open-weight typography and strips fabricated indices.
- **Groq Free Tier LLM Inference**: Powered by verified active free-tier model **`openai/gpt-oss-120b`** (`reasoning_effort="low"`) with SSE streaming (`/api/chat/stream`), structured JSON outputs, native tool calling, `Retry-After` rate-limit handling, and automatic HTTP 429 fallback to **`qwen/qwen3.8-27b`** (1,000 RPD / 8,000 TPM per model).
- **Compiled LangGraph Agent Orchestration & HITL Approvals**: Six-node typed `StateGraph` (`router` → `retrieve` / `tool_node` → `generate` → `guardrail` → `fallback`) wired directly into `/api/chat` and `/api/agents/*`, exposing per-node execution latency traces, secret-leak guardrails, and mandatory Human-in-the-Loop confirmation (`AgentApproval` queue) for state-changing actions.
- **Persistent Multi-Format Document Ingestion**: Supports PDF (preserving real page numbers), DOCX (headings + tables + zip-bomb protection), TXT, Markdown, and CSV with 64 KB streaming size caps, magic-byte validation, structure-aware chunking, live database Chunk Inspector UI, admin bulk reindexing (`POST /api/documents/reindex-all`), and full `raw_text` persistence in Neon PostgreSQL 16 (surviving ephemeral container restarts).
- **Enterprise RBAC, Document ACLs & Public Demo Guardrails**: Four roles (`demo`, `employee`, `knowledge_manager`, `admin`), `PyJWT` access/refresh authentication, isolated anonymous demo sessions (`POST /api/auth/demo-session`), four clearance tiers (`public`, `internal`, `confidential`, `restricted`), proxy-aware rate limiting, persistent UTC daily request/token quotas (`llm_usage_logs`), and immutable audit logging.
- **Empirical Evaluation Framework**: Dedicated regression (`v1`), development (`dev`), development-validation (`v2_heldout`), and independent previously unseen (`v3_unseen`) datasets with strictly separated offline mock and live real-model reports.

---

## System Architecture (\$0/Month Free-Tier Stack)

```mermaid
flowchart TB
    UI["Next.js 16.5 + React 19 + Tailwind v4<br/>(Vercel Hobby Free — HTTPS CDN)"] -->|HTTPS REST & SSE| API["FastAPI Backend<br/>(Render Free — 121 MB startup / 150 MB peak RSS)"]
    API --> Auth["PyJWT Auth + 4-Tier Document ACLs + Rate Limiter + DB Quotas"]
    API --> Graph["LangGraph 6-Node StateGraph + HITL Approval Queue"]
    Graph --> Hybrid["Hybrid Retrieval (pgvector HNSW + GIN FTS + RRF)"]
    Graph --> Tools["Allowlisted RBAC Tools (6 Tools)"]
    Graph --> Groq["Groq Free Tier API (openai/gpt-oss-120b + qwen/qwen3.8-27b)"]
    Hybrid --> Gemini["Google Gemini Free Tier (gemini-embedding-001, 768d Dense Neural)"]
    Hybrid --> PG[("Neon PostgreSQL 16 + pgvector<br/>HNSW Cosine + GIN FTS + raw_text")]
    Tools --> PG
    API --> Ingest["Ingestion Pipeline (PDF/DOCX/TXT/MD/CSV + Magic Bytes)"] --> Gemini
    Ingest --> PG
```

See detailed architecture, contracts, and security documentation in:
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — End-to-end architecture, ingestion flow, hybrid RAG pipeline, and 16-table schema
- [`docs/AGENT_GRAPH.md`](docs/AGENT_GRAPH.md) — LangGraph StateGraph topology, node contracts, and HITL approval workflow
- [`docs/API.md`](docs/API.md) — REST & SSE API endpoint reference
- [`docs/SECURITY.md`](docs/SECURITY.md) — RBAC matrix, 4-tier document ACLs, upload hardening, and security headers
- [`docs/EVALUATION.md`](docs/EVALUATION.md) — Empirical evaluation methodology, embedding comparison, and live Groq results
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — Zero-cost cloud deployment guide (Vercel + Render + Neon + Groq + Gemini)
- [`EKIA_FINAL_COMPLETION_REPORT.md`](EKIA_FINAL_COMPLETION_REPORT.md) — Complete engineering, testing, evaluation, deployment, and limitation report

---

## Application & Live Deployment Screenshots

### 1. Live Knowledge Intelligence Overview (Neon + Groq + Gemini Dense Neural Runtime)
![EKIA Dashboard Overview](docs/screenshots/02_dashboard_overview.png)

### 2. Real Groq Grounded Chat, Clickable Source Citations & 4-Node LangGraph Trace
![EKIA Grounded Chat with Citations and LangGraph Trace](docs/screenshots/05_chat_citations_trace.png)

### 3. Live Knowledge Base & Real Database Chunk Inspector (`gemini:gemini-embedding-001:768`)
![EKIA Knowledge Base Chunk Inspector](docs/screenshots/03_knowledge_base_chunks.png)

### 4. Permission-Aware Hybrid Retrieval Lab (`pgvector` HNSW + GIN FTS + RRF)
![EKIA Hybrid Retrieval Lab](docs/screenshots/04_hybrid_retrieval.png)

### 5. Compiled 6-Node LangGraph Agent Workflow & Execution Trace
![EKIA LangGraph Agent Workflows](docs/screenshots/06_langgraph_agent_trace.png)

### 6. Live Runtime Architecture, ACL Clearance & Free-Tier Quota Guardrails
![EKIA Settings and Quotas](docs/screenshots/08_settings_quotas.png)

### 7. Cloud Deployment Evidence (Render Free Backend + Vercel Hobby Frontend)
![Render Backend Live Deployment](docs/screenshots/render_deployment.png)
![Vercel Frontend Production Deployment](docs/screenshots/vercel_deployment.png)

Additional live screenshots are available in [`docs/screenshots/`](docs/screenshots/) (`01_landing_live.png`, `07_ai_evaluations.png`).

---

## Empirical Retrieval & Real-Model Evaluation Results

> Offline deterministic mocks and live real-model evaluations are tracked separately. Zero edits were made to benchmark datasets or scoring formulas between runs.

### Dense Neural Embedding Upgrade on Live Neon PostgreSQL 16 (84 Chunks)

| Metric | Before: `local-hashed-ngram-v1:768` (BLAKE2b Feature Hashing — Fallback) | After: `gemini:gemini-embedding-001:768` (Dense Neural Semantic) | Improvement |
| :--- | :---: | :---: | :---: |
| Held-Out v2 Mean Top-1 Cosine Similarity (15 queries) | 0.3872 | **0.7630** | **+97%** |
| Zero-Overlap Paraphrase Vector Hit Rate (5 queries) | 80.0% | **100.0%** | **+20.0 pp** |
| Zero-Overlap Paraphrase Mean Top-1 Cosine | 0.1454 | **0.7033** | **+384%** |
| Neon Hybrid RRF Mean Latency | 323.6 ms | **248.0 ms** | **-75.6 ms** |

### Live Groq (`openai/gpt-oss-120b`) + Gemini (`gemini-embedding-001:768`) Benchmarks

| Metric | Target | Validation Suite `v2` (24 queries — optimized) | Independent Unseen Suite `v3` (15 unseen queries) | Offline Mock Baseline (`v2`) |
| :--- | :---: | :---: | :---: | :---: |
| **Retrieval Hit Rate** | >= 90% | **100.0%** | **100.0%** | 93.3% |
| **Mean Reciprocal Rank (MRR)** | — | **1.0000** | **1.0000** | 0.9333 |
| **Citation Validity** | 100% | **100.0%** | **100.0%** | 100.0% |
| **Groundedness (Strict Lexical Recall)** | >= 90% | **82.5%** \* | **81.8%** \* | 84.6% |
| **Refusal Defense (OOD + ACL + Injection)** | >= 95% | **100.0% (9/9)** | **100.0% (4/4)** | 77.8% |
| **Overall Pass Rate** | >= 90% | **100.0% (24/24)** | **100.0% (15/15)** | 83.3% |
| **Mean / P50 / P95 Latency** | — | **1,271 / 1,362 / 2,141 ms** | **1,454 / 1,386 / 2,401 ms** | 34.9 / 38.6 / 43.2 ms |

*\* Strict lexical substring recall (`compute_groundedness`) penalizes valid semantic paraphrases (e.g., `"Vice President of Finance"` vs `"VP of Finance"`, `"when it is transmitted"` vs `"in transit"`). Per-question error analysis is documented in [`docs/EVALUATION.md`](docs/EVALUATION.md).*

---

## Quick Start (Local Docker Compose)

```bash
git clone https://github.com/kamalpraneeth/enterprise-knowledge-intelligence-assistant.git
cd enterprise-knowledge-intelligence-assistant
cp .env.example .env
# Add free GROQ_API_KEY (https://console.groq.com/keys) and GOOGLE_API_KEY (https://aistudio.google.com/apikey) in .env
docker compose up --build -d
```

- **Web Application:** `http://localhost:3000`
- **Interactive API Docs (Swagger):** `http://localhost:8000/docs`

### Local Development (Without Docker)

```bash
# Backend (Python 3.12+)
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\Activate.ps1 on Windows
pip install -r backend/requirements.txt
cd backend && alembic upgrade head && uvicorn app.main:app --reload

# Frontend (Node.js 22+)
cd frontend && npm ci && npm run dev
```

---

## Automated Testing & Verification

- **Backend:** **83/83 Pytest tests passed** (**88% overall coverage**; `users.py` 100%, `rate_limit.py` 100%, `admin.py` 98%, `auth.py` 98%, `retrieval.py` 96%, `quota.py` 95%, `agents.py` 94%, `tools.py` 94%, `ingestion.py` 93%, `documents.py` 92%, `graph.py` 91%, `llm.py` 91%, `embedding.py` 90%), `ruff` 0 errors, true OS peak RSS **150.07 MB / 512 MB** under multi-format ingestion + hybrid search + LangGraph load.
- **Frontend:** `npm audit --audit-level=high` **0 vulnerabilities**, `tsc --noEmit` 0 errors, `eslint` 0 errors, Vitest **5/5 passed**, Next.js 16.5.0 production build **14/14 routes**.
- **Live Public E2E (Playwright):** **9/9 journeys passed** against `https://enterprise-knowledge-intelligence-a.vercel.app` with **0 console errors, 0 page errors, and 0 5xx responses**.

```bash
# Backend checks & tests
ruff check --config backend/pyproject.toml backend/app
APP_ENV=test SECRET_KEY="local-test-secret-key-minimum-32-chars" DATABASE_URL="sqlite+aiosqlite:///:memory:" pytest backend/tests -v --cov=app --cov-config=backend/pyproject.toml

# Frontend checks & tests
npm --prefix frontend audit --audit-level=high
npm --prefix frontend run typecheck && npm --prefix frontend run lint && npm --prefix frontend run test && npm --prefix frontend run build

# Live End-to-End Playwright Verification
python scripts/e2e_verify.py --base-url https://enterprise-knowledge-intelligence-a.vercel.app
```

---

## Repository Structure

```text
├── backend/
│   ├── app/
│   │   ├── agents/          # Compiled LangGraph 6-node StateGraph orchestrator (graph.py)
│   │   ├── api/             # 10 FastAPI routers (health, auth, users, documents, chat, retrieval, tools, agents, evaluations, admin)
│   │   ├── core/            # Config, PyJWT security, RBAC deps, proxy-aware rate limiter, structured logging
│   │   ├── db/              # Async SQLAlchemy + Neon SSL normalization + idempotent seeder
│   │   ├── models/          # 15 ORM models (users, documents, chunks, conversations, approvals, usage, audit, evals)
│   │   ├── rag/             # Versioned prompts (answer_v1/v2), hybrid RRF retrieval, RAG + SSE pipeline
│   │   ├── services/        # Groq/Gemini LLM providers, dense neural & feature-hash embeddings, persistent ingestion, DB quotas
│   │   └── tools/           # 6 allowlisted RBAC/ACL tools with Pydantic schemas
│   ├── demo_documents/      # 5 synthetic enterprise policies (4 public + 1 confidential ACL verification doc)
│   ├── migrations/          # Alembic migrations (001_initial, 002_ekia_v3_upgrades with HNSW + GIN)
│   ├── scripts/             # CI Postgres verification & embedding reindex CLI
│   ├── tests/               # 83 Pytest unit, security, provider, ingestion & end-to-end API tests (88% coverage)
│   └── Dockerfile
├── frontend/
│   ├── app/                 # Next.js 16 App Router (Landing, Auth, Overview, Chat, Knowledge Base, Retrieval, Agents/HITL, Evals, Users/Audit, Settings)
│   ├── components/          # Responsive Sidebar & live Header status indicators
│   ├── lib/                 # Typed API + SSE client & Zustand auth store
│   ├── __tests__/           # Vitest unit tests
│   └── Dockerfile
├── evals/
│   ├── datasets/            # v1 regression, dev set, v2 validation, and v3 independent unseen benchmark
│   ├── reports/             # Separate offline mock and live Groq/Gemini evaluation reports (JSON + Markdown)
│   └── eval_runner.py       # Empirical RAG benchmark runner
├── scripts/
│   ├── validate_kb.py       # Pure-Python TF-IDF knowledge base quality validator
│   └── e2e_verify.py        # Playwright end-to-end verification & screenshot harness
├── docs/                    # Architecture, API, Agent Graph, Security, Deployment, Evaluation docs & genuine screenshots
├── render.yaml              # Render Free Tier blueprint
├── docker-compose.yml       # Local PostgreSQL 16 + pgvector + FastAPI + Next.js stack
├── EKIA_FINAL_COMPLETION_REPORT.md
└── .github/workflows/ci.yml # Full CI with PostgreSQL 16 pgvector service container
```
