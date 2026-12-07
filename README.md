# Enterprise Knowledge Intelligence Assistant (EKIA)

[![CI Pipeline](https://github.com/kamalpraneeth/enterprise-knowledge-intelligence-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/kamalpraneeth/enterprise-knowledge-intelligence-assistant/actions/workflows/ci.yml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688.svg?style=flat&logo=fastapi)](https://fastapi.tiangolo.com)
[![Next.js](https://img.shields.io/badge/Next.js-16.5-black.svg?style=flat&logo=next.js)](https://nextjs.org)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16%20%2B%20pgvector-336791.svg?style=flat&logo=postgresql)](https://github.com/pgvector/pgvector)
[![Groq](https://img.shields.io/badge/LLM-Groq%20Llama%203.3%2070B-F55036.svg?style=flat)](https://groq.com)
[![LangGraph](https://img.shields.io/badge/Orchestrator-LangGraph%201.2-1C3C3C.svg?style=flat)](docs/AGENT_GRAPH.md)

**Enterprise Knowledge Intelligence Assistant (EKIA)** is an enterprise Generative AI knowledge management platform featuring permission-aware Hybrid RAG (`pgvector` HNSW + PostgreSQL GIN Full-Text Search + Reciprocal Rank Fusion), LangGraph multi-node agent orchestration with Human-in-the-Loop (HITL) approvals, document-level access control, and empirical RAG evaluation.

---

## Core Capabilities

- **Source-Grounded Hybrid RAG**: Combines `pgvector` HNSW cosine similarity with PostgreSQL GIN full-text search (`ts_rank_cd`) via Reciprocal Rank Fusion (RRF), deduplication, and inline `[Source N]` citation validation that strips fabricated citation markers.
- **Groq Free Tier LLM Inference**: Powered by `llama-3.3-70b-versatile` with streaming SSE (`/api/chat/stream`), native tool calling, `Retry-After` rate-limit handling, and automatic fallback to `llama-3.1-8b-instant` on HTTP 429 (plus optional Google Gemini via `google-genai`).
- **LangGraph Agent Orchestration & HITL Approvals**: Compiled 6-node typed `StateGraph` (`router` → `retrieve` / `tool_node` → `generate` → `guardrail` → `fallback`) wired directly into `/api/chat` and `/api/agents/*` with step-by-step execution traces and mandatory Human-in-the-Loop confirmation for state-changing actions.
- **Persistent Multi-Format Document Ingestion**: Supports PDF (preserving real page numbers), DOCX (paragraphs + tables + zip-bomb protection), TXT, Markdown, and CSV with streaming 64 KB size caps, magic-byte signature validation, structure-aware section chunking, live Chunk Inspector UI, and full `raw_text` persistence in PostgreSQL.
- **Enterprise RBAC & Document-Level ACLs**: Four roles (`demo`, `employee`, `knowledge_manager`, `admin`) with `PyJWT` authentication, refresh tokens, isolated read-only public demo sessions (`POST /api/auth/demo-session`), four document clearance tiers (`public`, `internal`, `confidential`, `restricted`), proxy-aware rate limiting, persistent daily quotas, and immutable security audit logging.
- **Empirical Evaluation Suite**: Dedicated dev and held-out benchmarks (`evals/eval_runner.py` & `/api/evaluations/*`) measuring Retrieval Hit Rate, Precision@K, Recall@K, MRR, raw Citation Validity, Groundedness, Refusal Defense, Latency (mean/P50/P95), and token usage with zero fabricated metrics.

---

## System Architecture

```mermaid
flowchart TB
    UI["Next.js 16 + React 19 + Tailwind v4 (Vercel Hobby)"] -->|HTTPS REST & SSE| API["FastAPI Backend (Render Free, ~118 MB RSS)"]
    API --> Auth["PyJWT Auth + Document ACLs + Rate Limiter + Quotas"]
    API --> Graph["LangGraph 6-Node StateGraph + HITL Queue"]
    Graph --> Hybrid["Hybrid Retrieval (pgvector HNSW + GIN FTS + RRF)"]
    Graph --> Tools["Allowlisted RBAC Tools (6 Tools)"]
    Graph --> Groq["Groq Cloud API (Llama 3.3 70B / 3.1 8B Fallback)"]
    Hybrid --> PG[("Neon PostgreSQL 16 + pgvector")]
    Tools --> PG
    API --> Ingest["Ingestion Pipeline (PDF/DOCX/TXT/MD/CSV + raw_text)"] --> PG
```

See detailed diagrams and contracts in:
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — End-to-end architecture, ingestion sequence, hybrid RAG pipeline, and 16-table schema
- [`docs/AGENT_GRAPH.md`](docs/AGENT_GRAPH.md) — LangGraph StateGraph topology, node contracts, and HITL flow
- [`docs/API.md`](docs/API.md) — Complete REST & SSE API endpoint reference
- [`docs/SECURITY.md`](docs/SECURITY.md) — RBAC matrix, document ACL enforcement, upload hardening, and guardrails
- [`docs/EVALUATION.md`](docs/EVALUATION.md) — Empirical evaluation methodology and benchmark results
- [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) — Zero-cost cloud deployment (Vercel + Render + Neon + Groq) & Docker Compose

---

## Quick Start (Local Docker Compose)

```bash
git clone https://github.com/kamalpraneeth/enterprise-knowledge-intelligence-assistant.git
cd enterprise-knowledge-intelligence-assistant
cp .env.example .env
# Add your free GROQ_API_KEY in .env (from https://console.groq.com/keys)
docker compose up --build -d
```

- **Web Application:** `http://localhost:3000` (click **Launch Live Demo (No Sign-Up)** for an instant isolated demo session)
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

```bash
# Backend static checks & test suite (73 tests)
ruff check --config backend/pyproject.toml backend/app
APP_ENV=test PYTHONPATH=backend pytest backend/tests -v --cov=app

# Frontend audit, typecheck, lint, unit tests & production build
npm --prefix frontend audit --audit-level=high
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run test
npm --prefix frontend run build

# Empirical RAG Evaluation
python evals/eval_runner.py --mode mock --dataset evals/datasets/evaluation_dataset_v2_heldout.json
GROQ_API_KEY="gsk_..." python evals/eval_runner.py --mode live --provider groq --dataset evals/datasets/evaluation_dataset_v2_heldout.json
```

---

## Repository Structure

```text
├── backend/
│   ├── app/
│   │   ├── agents/          # LangGraph 6-node StateGraph orchestrator (graph.py)
│   │   ├── api/             # 10 FastAPI routers (health, auth, users, documents, chat, retrieval, tools, agents, evaluations, admin)
│   │   ├── core/            # Config, PyJWT security, RBAC deps, proxy-aware rate limiter, structured logging
│   │   ├── db/              # Async SQLAlchemy + Neon SSL normalization + idempotent seeder
│   │   ├── models/          # 15 ORM models (users, documents, chunks, conversations, approvals, usage, audit, evals)
│   │   ├── rag/             # Versioned prompts (answer_v1/v2), hybrid RRF retrieval, RAG + SSE pipeline
│   │   ├── services/        # Groq/Gemini LLM providers, decoupled embeddings, persistent ingestion, DB quotas
│   │   └── tools/           # 6 allowlisted RBAC/ACL tools with Pydantic schemas
│   ├── demo_documents/      # 5 synthetic enterprise policies (4 public + 1 confidential ACL verification doc)
│   ├── migrations/          # Alembic migrations (001_initial, 002_ekia_v3_upgrades with HNSW + GIN)
│   ├── tests/               # 73 Pytest unit & end-to-end API tests
│   └── Dockerfile
├── frontend/
│   ├── app/                 # Next.js 16 App Router (Landing, Auth, Overview, Chat, Knowledge Base, Retrieval, Agents/HITL, Evals, Users/Audit, Settings)
│   ├── components/          # Responsive Sidebar & live Header status indicators
│   ├── lib/                 # Typed API + SSE client & Zustand auth store
│   ├── __tests__/           # Vitest unit tests
│   └── Dockerfile
├── evals/
│   ├── datasets/            # v1 regression, dev set, and v2 held-out benchmark
│   ├── reports/             # Empirical evaluation reports (JSON + Markdown)
│   └── eval_runner.py       # Offline mock & live Groq/Gemini benchmark runner
├── scripts/
│   ├── validate_kb.py       # Pure-Python TF-IDF knowledge base quality validator
│   └── e2e_verify.py        # Playwright end-to-end browser verification harness
├── docs/                    # Architecture, API, Agent Graph, Security, Deployment, Evaluation docs
├── render.yaml              # Render Free Tier blueprint
├── docker-compose.yml       # Local PostgreSQL 16 + pgvector + FastAPI + Next.js stack
└── .github/workflows/ci.yml # Full CI with PostgreSQL 16 pgvector service container
```
