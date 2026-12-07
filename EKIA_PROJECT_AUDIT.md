# EKIA — Comprehensive Existing Project Audit

**Project:** Enterprise Knowledge Intelligence Assistant (EKIA)  
**Repository:** `https://github.com/kamalpraneeth/enterprise-knowledge-intelligence-assistant`  
**Audit Date:** 2026-12-07  
**Audited Commit:** `53bba42` (`main`, up to date with `origin/main`)  
**Working Tree State at Audit Time:** 1 unstaged tracked modification (`frontend/next.config.ts` removing `eslint: { ignoreDuringBuilds: true }`); untracked local artifacts (`.env`, `.dockerignore`, `.coverage`, `backend/.coverage`, `htmlcov/`, `uploads/`, `infra/terraform/.terraform/`, `infra/terraform/.terraform.lock.hcl`).  
**Audit Policy:** Read-only code inspection and non-destructive local verification only. Zero source/config modifications, zero deployments, zero API spend, zero commits.

---

## A. Executive Summary

### Current Project Status
EKIA is an **early-stage full-stack RAG prototype with a solid FastAPI/SQLAlchemy core skeleton, a partially mocked Next.js frontend, a disconnected LangGraph module, and an incomplete deployment/infrastructure setup**. Despite documentation claims describing the repository as *"fully audited, verified, and production-ready"* (`docs/FINDINGS_REPORT.md:142`), direct source inspection and local execution reveal critical functional breakage, major frontend-backend integration gaps, unverified live AI execution, critical dependency vulnerabilities, and contradictory documentation.

### Overall Implementation Maturity
**Prototype / Pre-MVP (Weighted Overall Completion: 40.1% across 73 audited sub-items in 11 engineering domains; simple domain mean: 39.8%; see Section D for itemized calculations).**  
Offline backend unit tests pass (`69/69` on Python 3.13.1, `69%` line coverage), but the vast majority of HTTP API routes, PostgreSQL `pgvector` queries, real LLM/embedding providers, and LangGraph generation/guardrail nodes have **0% automated execution coverage**. The frontend fails production builds locally (`next build` Turbopack CSS loader panic on Windows Node v24.18.0) and serves hardcoded mock data on 4 of 7 dashboard views.

### Major Strengths
1. **Clean FastAPI & SQLAlchemy Async Structure:** Modular router separation (`backend/app/api/*.py`), typed Pydantic request/response models, async SQLAlchemy 2.x ORM models (`13` tables across `user.py`, `document.py`, `conversation.py`, `evaluation.py`), `structlog` JSON/console logging, and `X-Request-ID` tracing middleware.
2. **Working Core Auth & RBAC Primitives:** Bcrypt password hashing, HS256 JWT signing/verification, `require_role` dependency with `AuditEvent` logging on RBAC denials, and idempotent demo user seeding.
3. **Clean Provider Abstractions:** Abstract `LLMProvider` (`backend/app/services/llm.py`) and `EmbeddingProvider` (`backend/app/services/embedding.py`) interfaces make adding a new LLM provider (e.g., Groq) straightforward without rewriting pipeline callers.
4. **Empirical Offline Evaluation Harness & KB Validation Script:** `evals/eval_runner.py` (rewritten in commit `71bddf4`) computes dynamic metrics without hardcoded constants, and `scripts/validate_kb.py` provides working TF-IDF near-duplicate detection (`scikit-learn`).
5. **Parameterized SQL Everywhere:** Both `backend/app/rag/retrieval.py` and `backend/app/tools/tools.py` use bound SQL parameters, preventing SQL injection.

### Major Weaknesses
1. **LangGraph Orchestrator Is Completely Disconnected:** `backend/app/agents/graph.py` is **never imported or invoked** by FastAPI (`chat.py` always calls `run_rag_pipeline()` directly). `AGENT_ORCHESTRATOR` in `config.py` is dead config (only logged in `eval_runner.py:338`).
2. **Severe Frontend-Backend Disconnects & Fabricated UI Data:**
   - `/dashboard/evaluations` is 100% mocked (fabricated `96%`–`100%` metrics; button runs `setTimeout(..., 2500)`).
   - `/dashboard/users` is 100% mocked (never calls `api.users.*`; "Edit Role" button has no `onClick`).
   - `/dashboard/tools` defines **3 nonexistent tool names** (`lookup_policy_rule`, `calculate_pto_balance`, `create_support_ticket`) that 404 against backend `TOOL_REGISTRY`, and unconditionally overwrites any real backend response with hardcoded fake JSON (`tools/page.tsx:96`).
   - `/dashboard/documents` hardcodes every row's status badge to `Indexed`, defaults `chunk_count` to `12`, silently substitutes fake `defaultDocs` on empty/error responses, and renders 3 hardcoded ACME Employee Handbook chunks in the Chunk Inspector modal regardless of which document is clicked.
   - `/dashboard/chat` sends `rating = -1` on thumbs-down (rejected with HTTP `422` by backend `ge=1, le=5`), omits conversation history UI despite backend endpoints existing, and displays hardcoded wrong specs (`google/gemini-1.5-pro`, `text-embedding-004`, `HNSW`).
3. **Critical Backend Bugs Masked by Missing Route Tests:**
   - `DELETE /api/documents/{document_id}` crashes with HTTP `500` (`delete(doc.chunks.__class__)` passes `InstrumentedList` instead of `DocumentChunk`, `backend/app/api/documents.py:239-243`).
   - `config.py:66-70` (`sync_models`) silently overrides `LLM_MODEL` with `GEMINI_MODEL` default (`gemini-3.6-flash`) even when `LLM_MODEL` is set in `.env` or `docker-compose.yml`.
   - `evals/eval_runner.py:36` forces `os.environ.setdefault("APP_ENV", "test")`, causing `--mode live` to silently use `FakeLLMProvider` and `FakeEmbeddingProvider` unless `APP_ENV` is manually overridden.
   - `backend/requirements.txt` contains an unresolvable dependency conflict (`langchain==0.3.9` requires `langchain-core<0.4.0`, conflicting with pinned `langchain-core==1.6.9`) and uses EOL `google-generativeai==0.8.3`.
4. **Zero Live AI Verification:** Every evaluation report in `evals/reports/` is `mode: mock`. No real Gemini or Bedrock inference or pgvector PostgreSQL test has been verified.

### Critical Blockers
| # | Blocker | Location | Impact |
| :--- | :--- | :--- | :--- |
| **B1** | **Critical RCE CVEs in `next@16.4.0`** (`GHSA-2464-fhr4-w9xw`, `GHSA-673q-mjm6-r5xr`) + Turbopack `next build` panic on Windows | `frontend/package.json`, `frontend/next.config.ts` | Blocks safe public deployment and local production builds. |
| **B2** | **Unresolvable `requirements.txt` conflict** (`langchain==0.3.9` vs `langchain-core==1.6.9`) + EOL `google-generativeai==0.8.3` | `backend/requirements.txt` | Breaks clean `pip install -r backend/requirements.txt` in Docker, Render, and fresh CI runs. |
| **B3** | **Broken `DELETE /api/documents/{id}`** (`InstrumentedList` passed to `sqlalchemy.delete`) + missing `alembic upgrade head` in container startup | `backend/app/api/documents.py:239-243`, `backend/Dockerfile` | Document deletion crashes (500); fresh Postgres container fails on startup seeding before migrations run. |
| **B4** | **No vector index in Alembic migration** (`001_initial.py` omits IVFFlat/HNSW index) + empty `models/__init__.py` breaks Alembic autogenerate | `backend/migrations/versions/001_initial.py`, `backend/app/models/__init__.py` | Sequential scans on PostgreSQL; broken migration generation. |
| **B5** | **Render Free Tier ephemeral disk wipes uploaded files** (`uploads/` is local disk) + **Groq has no embedding API** | `backend/app/services/ingestion.py:26`, `backend/app/services/embedding.py` | Reindexing breaks after Render spin-down; Groq LLM requires a separate non-PyTorch embedding provider (e.g., Gemini free-tier embeddings via `google-genai`). |
| **B6** | **Security blockers for public demo:** Insecure default `SECRET_KEY`, unconditional production seeding of 4 hardcoded accounts (including undocumented `admin@company.com`), unrestricted `/api/auth/register`, and un-RBAC'd `/api/tools/execute` | `backend/app/core/config.py:20`, `backend/app/db/seed.py`, `backend/app/api/auth.py:118`, `backend/app/api/tools.py:39` | Account takeover, quota exhaustion, and unauthorized tool access on any public deployment. |

---

## B. Existing Architecture, Repository Map & Technology Stack

### 1. Repository Structure & Module Relationships

The repository contains **121 tracked files** across 7 top-level areas (plus gitignored runtime artifacts):

| Directory / File | Purpose | Key Relationships |
| :--- | :--- | :--- |
| `backend/app/main.py` | FastAPI app factory, lifespan (`init_db()`), CORS, GZip, `X-Request-ID`, `slowapi` rate-limit exception handler, generic 500 handler, mounts 8 routers (`25` total endpoints). | Entry point importing all `api/*` routers, `core/*`, and `db/session.py`. |
| `backend/app/core/` | `config.py` (Pydantic Settings), `security.py` (bcrypt + HS256 JWT), `deps.py` (`get_current_user`, `require_role` + `AuditEvent` logging), `rate_limit.py` (`slowapi` `Limiter`), `logging.py` (`structlog`). | Consumed by all API routers, services, and DB session factory. |
| `backend/app/db/` | `session.py` (async SQLAlchemy engine, `Base`, `get_db()`, `init_db()`), `seed.py` (seeds 3 README demo accounts + undocumented `admin@company.com`). | Used by `main.py` lifespan and FastAPI `Depends(get_db)`. |
| `backend/app/models/` | `user.py` (`User`, `UserRole`), `document.py` (`Document`, `DocumentChunk` with `Vector(768)`), `conversation.py` (`Conversation`, `Message`, `Citation`, `ToolExecution`, `UserFeedback`, `AuditEvent`), `evaluation.py` (`EvaluationDataset`, `EvaluationQuestion`, `EvaluationRun`, `EvaluationResult`). `__init__.py` is **empty (0 bytes)**. | Imported individually by routers/services; empty `__init__.py` breaks `migrations/env.py` model discovery. |
| `backend/app/api/` | 8 routers: `health.py`, `auth.py`, `users.py`, `documents.py`, `chat.py`, `retrieval.py`, `evaluations.py`, `tools.py`. | Calls `rag/pipeline.py`, `rag/retrieval.py`, `services/ingestion.py`, `tools/tools.py`. **None** call `agents/graph.py`. |
| `backend/app/rag/` | `pipeline.py` (linear RAG: validate -> retrieve -> format context -> prompt -> LLM -> citation check), `retrieval.py` (pgvector cosine SQL on Postgres; Python cosine + lexical `0.72` boost fallback on SQLite), `prompts.py` + `prompts/answer_v1.txt` & `answer_v2.txt`. | Called by `api/chat.py`, `api/evaluations.py`, `evals/eval_runner.py`, and `agents/graph.py`. |
| `backend/app/services/` | `llm.py` (`GeminiLLMProvider`, `BedrockLLMProvider`, `FakeLLMProvider`), `embedding.py` (`GeminiEmbeddingProvider`, `FakeEmbeddingProvider`), `ingestion.py` (PDF/DOCX/TXT extraction, word-based chunking, batch embedding, DB persistence, calls `scripts/validate_kb.py`). | Core AI/ingestion engine behind `rag/` and `api/documents.py`. |
| `backend/app/tools/tools.py` | 4 allowlisted tools (`search_knowledge_base`, `get_document_metadata`, `lookup_policy_record`, simulated `create_support_request`) with Pydantic input/output schemas and `execute_tool()`. | Called by `api/tools.py` and `agents/graph.py`. |
| `backend/app/agents/graph.py` | Standalone LangGraph `StateGraph` (`router`, `retrieve`, `tool_node`, `generate`, `guardrail`, `fallback`). | **Only imported by `backend/tests/test_agent_graph.py`. Disconnected from REST API.** |
| `backend/migrations/` | Alembic config (`alembic.ini`, `env.py`, `001_initial.py` creating 13 application tables and `vector(768)` column without a vector index). | Standalone CLI migration runner (`alembic upgrade head`); not invoked by `Dockerfile` or `main.py`. |
| `backend/demo_documents/` | 3 synthetic ACME policy `.txt` files (`Employee_Handbook.txt`, `IT_Security_Policy.txt`, `Travel_Reimbursement_Policy.txt`; ~478–528 words each). | Ingested only in `eval_runner.py` in-memory SQLite DB; **never auto-ingested into PostgreSQL**. |
| `backend/tests/` | 9 pytest modules (`69` tests) + `conftest.py` (in-memory SQLite + `FakeLLMProvider`/`FakeEmbeddingProvider`) + `fixtures/bad_kb/`. | Offline unit/schema tests; no PostgreSQL, no live LLM, no frontend/E2E tests. |
| `frontend/` | Next.js 16.4.0 App Router app: landing (`/`), auth (`/auth/login`, `/auth/register`), 7 dashboard pages (`/dashboard`, `chat`, `documents`, `retrieval`, `tools`, `evaluations`, `users`), `components/Header.tsx` & `Sidebar.tsx`, `lib/api.ts`, `lib/auth-store.ts`, `lib/utils.ts`. | Calls FastAPI via `fetch` + `localStorage` JWT; 4 dashboard pages use hardcoded mock data or broken mappings. |
| `evals/` | `eval_runner.py` (empirical CLI benchmark), `datasets/evaluation_dataset_v1.json` (30 questions), `reports/` (6 JSON+MD mock report pairs from 2026-10-10). | Standalone CLI benchmark; separate from `api/evaluations.py` DB models. |
| `scripts/validate_kb.py` | CLI & library validator checking file size (`>=50B`), word count (`>=10`), header keyword presence, stem collisions, and TF-IDF near-duplicates (`>=0.85`). | Imported dynamically by `backend/app/services/ingestion.py` (fails via `ImportError` inside Docker because `scripts/` is outside `backend/` context). |
| `infra/terraform/` | `main.tf`, `variables.tf`, `outputs.tf` — partial AWS VPC, ALB, single-AZ RDS PG16, S3 bucket, empty ECS cluster. | Incomplete IaC skeleton; **never deployed**; missing ECS services/task defs, NAT gateways, HTTPS, Secrets Manager. |
| `docker-compose.yml` & `.github/workflows/ci.yml` | 3-container local stack (`postgres`, `backend`, `frontend`); 3-job GitHub Actions CI (`backend-test`, `frontend-build`, `docker-validate`). | Local dev & CI automation; multiple config/build gaps. |
| `docs/` & `README.md` | 9 documentation files (`README.md`, `ARCHITECTURE.md`, `AGENT_GRAPH.md`, `API.md`, `DEPLOYMENT.md`, `EVALUATION.md`, `PROMPT_LOG.md`, `AUDIT_REPORT.md`, `FINDINGS_REPORT.md`, `JD_TRACEABILITY.md`). | Significant drift from current code; 0 application screenshots exist anywhere in repo. |

**Git History Summary (`17` commits, all dated `2026-10-10`):**  
Initial v2.0 commit (`c2c3fae`) -> vendor decoupling & bug fixes (`7ec7744`–`02912cd`) -> Stage 1 audit (`f6e2b55`) -> empirical eval runner (`71bddf4`), security fixes (`01e4d56`), prompt versioning (`69965f7`), standalone LangGraph (`e79d642`), KB validation (`060739d`), Bedrock provider (`86fa3a2`), docs alignment (`40ff673`–`ad36b20`), and Gemini model default bump (`53bba42`).

---

### 2. Verified Implemented Architecture vs. Documented Architecture

#### Implemented System Architecture (Strictly Code-Verified)

```mermaid
flowchart LR
    subgraph Client["Frontend (Next.js 16.4 App Router)"]
        AuthUI["Login / Register\n(localStorage JWT)"]
        ChatUI["Chat Page\n(No History UI, Broken Thumbs-Down)"]
        DocUI["Documents Page\n(Hardcoded Status & Mock Chunk Modal)"]
        RetUI["Retrieval Lab\n(Silent Mock Fallback on Error)"]
        MockUI["Mocked Pages:\nOverview KPIs, Evaluations,\nUsers, Tools Overwrite"]
    end

    subgraph Backend["FastAPI Backend (backend/app/main.py)"]
        MW["CORS + GZip + X-Request-ID\n+ slowapi (Route Decorators Only)"]
        AuthAPI["/api/auth/* & /api/users/*\n(JWT HS256 + bcrypt + RBAC)"]
        DocAPI["/api/documents/*\n(Async create_task Ingestion;\nDELETE Broken 500)"]
        ChatAPI["/api/chat, /conversations, /feedback\n(Always Linear RAG; No Streaming)"]
        RetAPI["/api/retrieval/search"]
        ToolAPI["/api/tools/*\n(Auth Only; No Role Check)"]
        EvalAPI["/api/evaluations/*\n(No Dataset Seed/Create Endpoint)"]
    end

    subgraph Core["AI, RAG & Ingestion Services"]
        Ingest["ingestion.py\n(pypdf/docx/txt -> word chunk 512/64)"]
        KBVal["scripts/validate_kb.py\n(TF-IDF; Missing in Docker)"]
        RAG["rag/pipeline.py\n(Single-Turn Linear RAG)"]
        Retriever["rag/retrieval.py\n(PG pgvector SeqScan /\nSQLite Lexical 0.72 Fallback)"]
        Embed["embedding.py\n(Gemini EOL SDK / FakeEmbedding)"]
        LLM["llm.py\n(Gemini EOL SDK / Bedrock boto3 / FakeLLM)"]
        Tools["tools/tools.py\n(4 Allowlisted Tools;\nSimulated Ticket ID)"]
    end

    subgraph Disconnected["Disconnected / Standalone Modules"]
        LG["agents/graph.py\n(LangGraph StateGraph)\nNOT wired to FastAPI"]
        EvalCLI["evals/eval_runner.py\n(In-Memory SQLite CLI Only)"]
    end

    subgraph Storage["Persistence"]
        PG[("PostgreSQL 16 + pgvector\n(13 Tables, vector(768),\nNO Vector Index in Migration)")]
        Disk[("Local Disk: ./uploads/\n(Ephemeral on Render)")]
    end

    AuthUI --> MW
    ChatUI --> MW
    DocUI --> MW
    RetUI --> MW
    MockUI -. "Unwired or Overwritten" .-> MW

    MW --> AuthAPI & DocAPI & ChatAPI & RetAPI & ToolAPI & EvalAPI
    AuthAPI --> PG
    DocAPI --> Disk
    DocAPI --> Ingest --> KBVal
    Ingest --> Embed --> PG
    ChatAPI --> RAG --> Retriever --> Embed
    Retriever --> PG
    RAG --> LLM
    RetAPI --> Retriever
    ToolAPI --> Tools --> PG
    EvalAPI --> RAG
    LG -. "Unit Tests Only" .-> RAG
```

#### Implemented vs. Documented Architecture Discrepancies

| Dimension | Documented / Proposed (`README.md`, `docs/*.md`, Frontend UI) | Actually Implemented in Source Code |
| :--- | :--- | :--- |
| **Agent Orchestration** | `AGENT_ORCHESTRATOR=langgraph` routes `/api/chat` through typed LangGraph `StateGraph` (`README.md:45-61`, `docs/AGENT_GRAPH.md:53-55`). | `api/chat.py` **unconditionally** calls `run_rag_pipeline()`. `agents/graph.py` is never imported outside `tests/test_agent_graph.py`. |
| **Vector Indexing** | PostgreSQL pgvector **HNSW** index (`README.md:123`, `docs/ARCHITECTURE.md:86`, `Header.tsx:44`). | ORM model (`document.py:96`) declares **`ivfflat`**, and Alembic migration (`001_initial.py`) creates **no vector index at all**. |
| **Chunking Strategy** | Recursive character chunker (`500` tokens, `50` overlap) (`docs/ARCHITECTURE.md:26`, `chat/page.tsx:453`). | Whitespace word splitter (`text.split()`) with `512` words / `64` words overlap (`ingestion.py:85-122`). `tiktoken` is never imported. |
| **Reranking** | "Heuristic MMR / Score Filter" (`docs/ARCHITECTURE.md:29`). | Threshold filter (`distance <= 1 - threshold`) only; **no MMR, no BM25 hybrid search, no reranker**. |
| **LLM & Embedding Models** | Conflicting across repo: `Gemini 1.5 Pro` (UI), `text-embedding-004` (UI/`ARCHITECTURE.md`), `gemini-2.0-flash` + `gemini-embedding-001` (`README.md`, `.env.example`, `docker-compose.yml`), `gemini-3.6-flash` + `gemini-embedding-2` (`config.py`). | `config.py` defaults to `gemini-3.6-flash` and `models/gemini-embedding-2`, and `sync_models` forces `LLM_MODEL = GEMINI_MODEL`. Uses EOL `google-generativeai` SDK. Falls back silently to `FakeLLMProvider`/`FakeEmbeddingProvider` if `GOOGLE_API_KEY` is blank or `APP_ENV=test`. |
| **Streaming Responses** | Advertised in `api/chat.py:2` docstring and `docs/JD_TRACEABILITY.md:18`. | `ChatRequest.stream` is ignored; `StreamingResponse` is imported and unused (`api/chat.py:10,32`). |
| **Agentic Tools** | `docs/ARCHITECTURE.md`, `docs/API.md`, and `tools/page.tsx` advertise `lookup_policy_rule`, `calculate_pto_balance`, `create_support_ticket`. | Backend `TOOL_REGISTRY` (`app/tools/tools.py:256-261`) implements `search_knowledge_base`, `get_document_metadata`, `lookup_policy_record`, `create_support_request`. |
| **Document Storage** | "AWS S3 / Local Storage" (`docs/ARCHITECTURE.md:36`). | Local disk (`Path("uploads")`) only (`ingestion.py:26`). Zero S3 upload/download code exists. |
| **Terraform High Availability** | "NAT Gateways, RDS Multi-AZ, ECS Fargate" (`README.md:124`, `docs/DEPLOYMENT.md:11`). | `infra/terraform/main.tf` has **no NAT Gateways**, **single-AZ RDS**, **no ECS Task Definitions/Services**, and **no HTTPS listener**. |

---

### 3. Technology Stack Verification

#### Backend Technologies (`backend/requirements.txt` vs. Local Runtimes)

| Technology | Pinned (`requirements.txt`) | Local Py 3.13.1 | Purpose | Key Files | Implementation Status | Actively Used? | Compatibility / Security Issues |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **FastAPI** | `0.115.5` | `0.139.2` | Async REST API framework | `app/main.py`, `app/api/*.py` | Active | **Yes** | Large version skew between pinned (`0.115.5`) and local dev (`0.139.2`). |
| **Uvicorn** | `0.32.1` | `0.51.0` | ASGI server | `backend/Dockerfile` | Active | **Yes** | Single worker configured (`--workers 1`). |
| **SQLAlchemy** | `2.0.36` | `2.1.4` | Async ORM & SQL builder | `app/db/session.py`, `app/models/*.py` | Active | **Yes** | `delete(doc.chunks.__class__)` bug in `api/documents.py:240`. |
| **Alembic** | `1.14.0` | *Not installed* (Py 3.12: `1.18.4`) | Schema migrations | `backend/migrations/*` | Partially functional | **Yes** | `app/models/__init__.py` is empty (breaks autogenerate); `001_initial.py` lacks vector index. |
| **asyncpg / psycopg2-binary** | `0.30.0` / `2.9.10` | *Not installed* (Py 3.12: `2.9.11`) | Async & sync PostgreSQL drivers | `app/db/session.py`, `migrations/env.py` | Configured, unverified locally | **Yes** (PG runtime) | Neon SSL syntax differs (`asyncpg` uses `ssl=require`; `psycopg2` uses `sslmode=require`). |
| **pgvector** | `0.3.6` | `0.5.1` | Vector column & cosine distance | `app/models/document.py`, `app/rag/retrieval.py` | Configured, unverified on PG | **Yes** | PG query path (`retrieval.py:100-147`) has 0% test coverage. |
| **aiosqlite / greenlet** | `>=0.20.0` / `>=3.1.1` | `0.22.1` / `3.5.6` | In-memory SQLite async test DB | `tests/conftest.py`, `evals/eval_runner.py` | Active | **Yes** (tests/evals) | Hides Postgres-specific bugs (e.g., `AuditEvent.resource_id` `VARCHAR(36)` overflow). |
| **Pydantic / pydantic-settings** | `2.10.3` / `2.6.1` | `2.13.4` / `2.15.0` | Schemas & env config | `app/core/config.py`, `app/api/*.py`, `app/tools/tools.py` | Active | **Yes** | `DocumentResponse` uses deprecated Pydantic v1 `class Config:` (`documents.py:40`). |
| **python-jose** | `3.3.0` | `3.5.0` | JWT encode/decode | `app/core/security.py` | Active | **Yes** | **HIGH CVE:** `3.3.0` vulnerable to `CVE-2024-33663` & `CVE-2024-33664`. Migrate to `PyJWT`. |
| **bcrypt** | `>=4.0.1` | `5.0.0` | Password hashing | `app/core/security.py` | Active | **Yes** | Truncates passwords silently at 72 bytes (`[:72]`). |
| **passlib[bcrypt]** | `1.7.4` | `1.7.4` | Listed for password hashing | Comment only in `security.py:3` | **Unused** | **No** | Dead dependency (unmaintained; incompatible with `bcrypt>=4.1`). |
| **google-generativeai** | `0.8.3` | *Not installed* (Py 3.12: `0.8.5`) | Gemini LLM & embedding SDK | `app/services/llm.py`, `embedding.py`, `eval_runner.py` | Implemented, unverified | **Yes** (live only) | **Officially deprecated / EOL** by Google; migrate to `google-genai`. |
| **langgraph / langchain-core** | `1.2.14` / `1.6.9` | `1.2.14` / `1.6.9` | StateGraph agent workflow | `app/agents/graph.py` | Disconnected | **Tests only** | **CONFLICT:** `langchain-core==1.6.9` conflicts with `langchain==0.3.9` in `requirements.txt`. |
| **langchain / langchain-community / langchain-google-genai** | `0.3.9` / `0.3.9` / `2.0.5` | *Not installed* | Listed for RAG/LLM | None | **Unused** | **No** | **Breaks `pip install -r requirements.txt`** (`langchain==0.3.9` demands `langchain-core<0.4.0`). |
| **boto3** | `1.43.111` | `1.43.111` | AWS Bedrock runtime client | `app/services/llm.py` (`BedrockLLMProvider`) | Implemented, mocked only | **Yes** (optional) | No retries/timeouts; unverified against live AWS Bedrock. |
| **pypdf / python-docx** | `5.1.0` / `1.1.2` | `6.14.2` / *missing* | PDF and DOCX parsing | `app/services/ingestion.py` | Implemented, unverified | **Yes** | Both extractors have 0% test coverage; DOCX skips tables; PDF drops real page boundaries. |
| **tiktoken** | `0.8.0` | *Not installed* | Listed for token counting | None | **Unused** | **No** | Never imported; `chunk_text` splits by words instead of tokens. |
| **httpx** | `0.28.1` *(listed twice: L40, L53)* | `0.28.1` | Test client & Docker healthcheck | `tests/conftest.py`, `backend/Dockerfile` | Active | **Yes** | Duplicate entry in `requirements.txt`. |
| **aiofiles** | `24.1.0` | *Not installed* | Listed for async file I/O | None | **Unused** | **No** | Dead dependency (`ingestion.py` uses `asyncio.to_thread(dest.write_bytes)`). |
| **slowapi** | `0.1.10` | `0.1.10` | IP-based rate limiting | `app/core/rate_limit.py`, `main.py`, 4 routes | Partially active | **Yes** | In-memory only; `SlowAPIMiddleware` absent so `default_limits` is inactive; ignores `RATE_LIMIT_PER_MINUTE`. |
| **structlog** | `24.4.0` | `26.1.0` | Structured JSON/dev logging | `app/core/logging.py`, all modules | Active | **Yes** | Functional. |
| **tenacity** | `9.0.0` | `9.0.0` | Retry/backoff | `llm.py` (Gemini only), `embedding.py` (Gemini only) | Partially active | **Yes** | Missing from `BedrockLLMProvider`; retries all exceptions including non-retryable 400/401/404. |
| **scikit-learn** | `1.6.0` | `1.6.0` | TF-IDF duplicate detection | `scripts/validate_kb.py` | Active | **Yes** | Adds **~101.7 MB RSS** on import (significant on Render 512 MB free tier). |

#### Frontend Technologies (`frontend/package.json` & `package-lock.json`)

| Technology | Declared | Locked (`package-lock.json`) | Purpose | Key Files | Actively Used? | Compatibility / Security Issues |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Next.js** | `16.4.0` | `16.4.0` | React SSR/App Router framework | `frontend/app/**`, `next.config.ts` | **Yes** | **CRITICAL:** 2 RCE CVEs (`GHSA-2464-fhr4-w9xw`, `GHSA-673q-mjm6-r5xr`), 1 High DoS, 7 Moderate CVEs (fixed in `16.5.0`). Turbopack panics on Windows `next build`. |
| **React / React DOM** | `19.3.0` | `19.3.0` | UI runtime | `frontend/app/**`, `components/**` | **Yes** | Functional in TS/lint. |
| **Tailwind CSS / `@tailwindcss/turbopack`** | `^4` / `^4` | `4.3.3` / `4.3.3` | Utility CSS | `app/globals.css`, `next.config.ts` | **Yes** | Custom `turbopack.rules["*.css"]` loader config panics during Windows `next build` (Node v24.18.0). |
| **TypeScript** | `^5` | `5.9.3` | Static typing | `tsconfig.json`, `**/*.ts(x)` | **Yes** | `npx tsc --noEmit` passes (`0` errors). |
| **Zustand** | `^5.0.15` | `5.0.15` | Client auth state (`localStorage`) | `lib/auth-store.ts` | **Yes** | Stores JWT in `localStorage` (XSS exposure). |
| **Recharts** | `^3.10.1` | `3.10.1` | Bar & radar charts | `app/dashboard/evaluations/page.tsx` | **Yes** | Renders hardcoded mock data only. |
| **Lucide React** | `^1.55.0` | `1.55.0` | Icons | All UI pages/components | **Yes** | Many unused icon imports (`54` ESLint warnings). |
| **clsx / tailwind-merge** | `^2.1.1` / `^3.7.0` | Installed | Classname helper (`cn`) | `lib/utils.ts` | **Indirectly** | `lib/utils.ts` helper functions are barely imported across pages. |
| **axios** | `^1.20.0` | `1.20.0` | Listed HTTP client | None (`lib/api.ts` uses `fetch`) | **No** | **Unused**; transitively pulls vulnerable `follow-redirects` (High CVE `GHSA-mrwp-f3q8-3g9p`). |
| **`@radix-ui/react-{dialog,dropdown-menu,tabs,toast}`** | `^1.2.0`–`^2.1.25` | Installed | Listed UI primitives | None | **No** | 0 imports across `frontend/app`, `components`, `lib`. |
| **ESLint / `eslint-config-next`** | `^9` / `16.4.0` | `9.39.5` / `16.4.0` | Linter | `eslint.config.mjs` | **Yes** | Passes exit 0 (`54` warnings); `react-hooks/purity`, `set-state-in-effect`, and `no-explicit-any` disabled; **not run in CI**. |

---

## C. Feature-by-Feature Audit (Feature Inventory)

Status classifications strictly follow the 7-tier scale:
`Fully implemented and verified` | `Implemented but not verified` | `Partially implemented` | `Mock or simulated` | `Placeholder` | `Broken` | `Not implemented`

| Feature | Status | Supporting Source Files | Verification Evidence | Existing Problems | Recommended Action |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **User Registration (`/api/auth/register` & UI)** | **Fully implemented and verified** *(backend)* / **Implemented but not verified** *(UI)* | `backend/app/api/auth.py:118-150`, `frontend/app/auth/register/page.tsx` | `test_auth.py` (3 registration tests pass). | Unrestricted public self-registration allows arbitrary users to consume LLM/DB quota; only enforces `min_length=8`. | Gate registration behind invite code / env toggle (`ALLOW_SELF_REGISTRATION`) for public demos; enforce password policy. |
| **JWT Login & `/api/auth/me`** | **Fully implemented and verified** *(backend)* / **Implemented but not verified** *(UI)* | `backend/app/api/auth.py:51-93,105-115`, `backend/app/core/security.py`, `frontend/app/auth/login/page.tsx` | `test_auth.py` (6 login/me/token tests pass). | Refresh token helper unused (`create_refresh_token` has no endpoint); `logout` is a no-op (no revocation); UI hardcodes plaintext demo passwords & stores JWT in `localStorage`; UI never validates token expiry on reload. | Add 401 auto-logout interceptor, token validation via `/me` in `DashboardLayout`, remove hardcoded admin demo credentials in prod, migrate from `python-jose` to `PyJWT`. |
| **RBAC & Demo Account Seeding** | **Partially implemented** | `backend/app/core/deps.py`, `backend/app/db/seed.py` | `test_security_accounts.py` (3 tests pass). | Seeding runs unconditionally in `production` and creates undocumented `admin@company.com`; `AuditEvent.resource_id` (`VARCHAR(36)`) will truncate/crash on Postgres paths >36 chars; `/api/tools/execute` & `/api/evaluations` GET lack role restrictions. | Restrict seeding to dev/explicit flag, widen `AuditEvent.resource_id` to `VARCHAR(255)`, enforce per-tool & eval RBAC. |
| **Health & Readiness Checks (`/health`, `/ready`)** | **Partially implemented** | `backend/app/api/health.py`, `frontend/components/Header.tsx` | Code inspection (0% test coverage). | `/ready` returns HTTP `200` even when DB is down (`status: "not_ready"`) and leaks raw DB exception strings (`str(e)`). | Return HTTP `503` when DB fails; sanitize error output; expose active provider/model metadata safely for UI badges. |
| **Document Upload & Ingestion Pipeline** | **Partially implemented** | `backend/app/api/documents.py:51-123`, `backend/app/services/ingestion.py`, `frontend/app/dashboard/documents/page.tsx` | `test_ingestion.py` (12 unit tests pass for TXT/chunking/fake embeddings); `test_kb_validation.py` (6 tests pass). | `api/documents.py` upload/list/get/reindex have 0% test coverage; `title` sent as multipart form field ignored by backend query param; `await file.read()` reads full file into RAM before size check; PDF/DOCX extraction untested; fake estimated page numbers; `scripts/validate_kb.py` unreachable inside Docker; local `uploads/` wiped on Render spin-down; UI hardcodes `Indexed` status & `12` chunks & fake `defaultDocs` fallback. | Fix `title: Optional[str] = Form(None)`, stream upload with size cap, extract real PDF page numbers, store source text or use cloud object storage, remove UI mock fallbacks and render real `doc.status`/`error_message`. |
| **Document Deletion (`DELETE /api/documents/{id}`)** | **Broken** | `backend/app/api/documents.py:225-248` | Code inspection (`delete(doc.chunks.__class__)` passes `InstrumentedList` instead of `DocumentChunk`; 0% test coverage). | **Guaranteed 500 crash** (async lazy-load `MissingGreenlet` and invalid `delete(InstrumentedList)` target); uploaded file on disk is never deleted. | Replace with `delete(DocumentChunk).where(DocumentChunk.document_id == document_id)`, delete stored file if present, add integration test. |
| **Document Chunk Inspector Modal** | **Mock or simulated** | `frontend/app/dashboard/documents/page.tsx:322-383` | Code inspection (hardcoded 3 ACME Employee Handbook chunks). | No backend endpoint (`GET /api/documents/{id}/chunks`) exists; every document opens the same hardcoded static text. | Add `GET /api/documents/{id}/chunks` backend endpoint and wire modal to real chunks. |
| **Semantic Vector Retrieval (`/api/retrieval/search` & Lab UI)** | **Partially implemented** | `backend/app/rag/retrieval.py`, `backend/app/api/retrieval.py`, `frontend/app/dashboard/retrieval/page.tsx` | `test_security_accounts.py::test_audit_log_document_query` passes on SQLite. | PostgreSQL `pgvector` SQL path (`retrieval.py:100-147`) has 0% test coverage and no DB vector index in migration; no hybrid search or reranking; no document-level ACL; UI silently replaces any backend error with fake `mockResults` (`retrieval/page.tsx:73-78`). | Add pgvector HNSW index migration, add PostgreSQL integration test, display real errors in UI instead of fake results, expose threshold slider. |
| **RAG Q&A Pipeline (`/api/chat` & Chat UI)** | **Partially implemented** | `backend/app/rag/pipeline.py`, `backend/app/api/chat.py`, `frontend/app/dashboard/chat/page.tsx` | `test_rag.py` (9 helper tests pass); `eval_runner.py` mock mode runs `run_rag_pipeline()`. | `/api/chat` HTTP route has 0% test coverage; **zero conversation memory** (single-turn only); `has_sufficient_evidence` stays `True` even when LLM refuses; `validate_citations` does not strip invalid `[Source N]` numbers; `pipeline.py:139` logs wrong `PROMPT_VERSION`; **no streaming** (`stream` flag ignored); UI hardcodes "Gemini 1.5" / "HNSW" / "text-embedding-004" in specs drawer and bubble footer. | Wire conversation history window, detect LLM refusals accurately, strip invalid citations, fix `active_prompt_ver` recording, add streaming (SSE) or remove dead `stream` flag, fetch live config for UI specs. |
| **Chat Feedback (`POST /api/feedback`)** | **Broken** *(thumbs-down & repeat clicks)* | `backend/app/api/chat.py:291-312`, `frontend/app/dashboard/chat/page.tsx:122-132,324-341` | Code inspection (`ge=1, le=5` in `FeedbackRequest` vs `rating = -1` in UI). | Thumbs-down sends `-1` -> **HTTP 422**; thumbs-up sends `1` (backend comment expects `5`); clicking twice hits `UNIQUE(message_id)` -> **HTTP 500**; IDOR allows rating any user's message. | Align rating semantics (`1`/`5` or `-1`/`1`), upsert feedback per `(message_id, user_id)`, verify conversation ownership. |
| **Conversation History** | **Partially implemented** *(Backend)* / **Not implemented** *(Frontend)* | `backend/app/api/chat.py:203-289`, `frontend/lib/api.ts:114-117` | Code inspection (0% test coverage; `api.chat.conversations` unused in UI). | Backend list/get endpoints exist (with N+1 citation queries and no delete endpoint), but `chat/page.tsx` has **no conversation list/sidebar**; page refresh loses the conversation. | Add conversation list drawer + delete endpoint + eager-loaded citations (`selectinload`). |
| **Agentic Tools (`/api/tools/*` & Tools Console UI)** | **Partially implemented** *(Backend)* / **Broken + Mock** *(Frontend)* | `backend/app/tools/tools.py`, `backend/app/api/tools.py`, `frontend/app/dashboard/tools/page.tsx` | `test_tools.py` (12 schema tests), `test_security_accounts.py` (1 API test). | Backend `create_support_request` is simulated (UUID string, not persisted); `lookup_policy_record` queries `documents` by ID; no per-tool RBAC; `ToolExecution` table never populated; **Frontend sends 3 nonexistent tool names (`404`) and unconditionally overwrites real API output with hardcoded mock JSON (`tools/page.tsx:96`)**. | Fetch tools dynamically from `/api/tools/available` with JSON schemas, remove unconditional mock overwrite, add error handling, enforce per-tool RBAC, persist `ToolExecution` rows. |
| **LangGraph Agentic Workflow** | **Partially implemented** *(Disconnected)* | `backend/app/agents/graph.py` | `test_agent_graph.py` (4 tests pass with `db=None`). | **Never wired to FastAPI `/api/chat`**; `router_node` is brittle keyword substring matching with no tool-argument extraction; `tool_node` never checks `user_role`; `guardrail_node` only checks 2 hardcoded strings and has 0% test coverage; `generate_node` truncates citations to `[:1]` and has 0% test coverage; no HITL/checkpointing/recursion limits. | Either wire properly into `/api/chat` with LLM tool-calling + real RBAC + real guardrail checks, or scope cleanly and document honestly. |
| **Evaluation Framework (CLI Runner)** | **Partially implemented** | `evals/eval_runner.py`, `evals/datasets/evaluation_dataset_v1.json` | Executed `answer_v1` (`16.67%` pass) and `answer_v2` (`26.67%` pass) in `mock` mode. | 11 of 20 answerable dataset questions expect documents absent from `demo_documents/` (hard `45%` retrieval ceiling); `--mode live` sabotaged by `os.environ.setdefault("APP_ENV", "test")` at line 36; zero real-model eval runs exist. | Align dataset with actual knowledge base corpus, fix `APP_ENV` override for `--mode live`, execute and archive real LLM evaluation runs. |
| **Evaluation Dashboard (`/dashboard/evaluations` & `/api/evaluations/*`)** | **Mock or simulated** *(UI)* / **Partially implemented** *(API)* | `frontend/app/dashboard/evaluations/page.tsx`, `backend/app/api/evaluations.py` | Code inspection & ESLint (`api`, `token`, `completed` unused in UI). | UI displays fabricated `96%`–`100%` metrics and `Run #84: 30/30 Passed`; button uses `setTimeout(2500)`. Backend has no endpoint or seeder to create datasets, never computes `avg_retrieval_precision`, hardcodes `prompt_version="v1.2"`, and never returns per-question results. | Add dataset seeding/creation endpoint, return per-question results, wire UI charts/tables to real `/api/evaluations/*` responses, delete fabricated constants. |
| **User Management (`/dashboard/users` & `/api/users/*`)** | **Mock or simulated** *(UI)* / **Implemented but not verified** *(API)* | `frontend/app/dashboard/users/page.tsx`, `backend/app/api/users.py` | Code inspection & ESLint (`api`, `token`, `isAdmin`, `newPassword` unused in UI; 0% route test coverage). | UI never calls backend (hardcoded 3 users, local-state-only create, dead "Edit Role" button, no admin route guard). Backend lacks `DELETE`, audit logging on role changes, and self-demotion protection. | Wire UI to `api.users.{list,create,update}`, implement Edit Role & active toggle modal, add admin route guard and backend tests + audit logs. |
| **Dashboard Overview (`/dashboard`)** | **Mock or simulated** | `frontend/app/dashboard/page.tsx` | Code inspection & ESLint (`recentDocs`, `evalRuns`, `loading` unused). | Hardcodes `98.4%` grounding, `840 ms` latency, `Google Text-Embedding-004`, `docCount || 3`, and 3 static document cards despite fetching API data into unused state variables. | Render actual fetched `recentDocs`, `evalRuns`, real counts (`0` when empty), and live backend metadata. |
| **Multi-Cloud LLM Providers (Gemini & AWS Bedrock)** | **Implemented but not verified** | `backend/app/services/llm.py`, `backend/app/services/embedding.py` | `test_bedrock_llm.py` (5 mocked boto3 tests pass); `GeminiLLMProvider` & `GeminiEmbeddingProvider` have 0% test coverage. | Gemini uses EOL `google-generativeai`; `.env.example`/`docker-compose.yml` reference retired `gemini-2.0-flash`; `BedrockLLMProvider` lacks timeouts, retries, and Bedrock embedding support. | Migrate Gemini to `google-genai`, add Groq provider, add timeouts/retries to Bedrock, verify live API execution. |
| **Settings & Audit Log Viewer UI** | **Not implemented** | None | No `/dashboard/settings` or `/dashboard/audit` routes exist; no `GET /api/audit` endpoint exists. | Administrators cannot inspect `audit_events` or configure runtime settings from the UI. | Add admin-only `GET /api/audit` endpoint + UI view if needed for enterprise demo completeness. |
| **Landing Page Navigation Links** | **Placeholder** | `frontend/app/page.tsx:89-93` | Code inspection. | `Features`, `Architecture`, and `Pricing` in top navbar are non-clickable `<span>` elements; footer says `© 2024`; tech stack lists unused `LangChain`. | Convert nav items to real anchor links (`#features`, `#architecture`), remove fake `Pricing` and unused `LangChain`, update year. |

#### Summary of Disconnected Frontend Controls
1. `frontend/app/page.tsx:89-93`: `Features`, `Architecture`, `Pricing` are plain `<span>` elements with no links/handlers.
2. `frontend/app/dashboard/evaluations/page.tsx:136-152`: **Run Evaluation Suite** runs a fake 2.5s `setTimeout`; never calls `api.evaluations.run()`.
3. `frontend/app/dashboard/users/page.tsx:118-124, 243-302`: **Add Enterprise User** appends to local React state only; never calls `api.users.create()`.
4. `frontend/app/dashboard/users/page.tsx:159-161`: **Edit Role** button has **no `onClick` handler**.
5. `frontend/app/dashboard/tools/page.tsx:92-109`: **Execute Tool** overwrites any backend response with fake mock JSON and sends 3 mismatched tool names.
6. `frontend/app/dashboard/documents/page.tsx:287-292, 323-383`: **Chunks button / Inspector modal** always renders 3 hardcoded ACME chunks.
7. `frontend/app/dashboard/chat/page.tsx:333-341`: **Thumbs-down** button sends `rating = -1` -> rejected with HTTP 422.
8. `frontend/app/dashboard/chat/page.tsx:408-467`: **RAG Pipeline Specs** toggle opens a read-only static card with wrong hardcoded specs instead of interactive `top_k`/`similarity_threshold` controls.
9. `frontend/components/Sidebar.tsx:25-28`: **Sign out** clears `localStorage` without calling `POST /api/auth/logout`.

---

## D. Evidence-Based Completion Assessment

### Methodology (No Arbitrary Percentages)
Every domain below is evaluated against concrete, verifiable functional requirements inspected in this audit. Each sub-item receives a standardized evidence score:
- **1.00** = Fully implemented and verified (passes automated test or direct execution)
- **0.75** = Implemented in code, not end-to-end verified
- **0.50** = Partially implemented (works in limited mode or has material defects/gaps)
- **0.25** = Mocked/simulated, disconnected, or broken with usable scaffolding
- **0.00** = Placeholder or not implemented

$$\text{Domain Completion \%} = \frac{\sum \text{Sub-item Scores}}{\text{Number of Sub-items}} \times 100$$

| Domain | Sub-Item Breakdown (Score) | Raw Score | Calculated Completion |
| :--- | :--- | :---: | :---: |
| **1. Frontend** | Landing/Auth UI (`0.75`), Dashboard Overview (`0.25` mocked KPIs/docs), Chat UI (`0.50` no history/broken thumbs-down/no streaming), Documents UI (`0.50` hardcoded status/mock chunk modal), Retrieval Lab (`0.50` silent mock fallback), Tools Console (`0.25` wrong names + mock overwrite), Evaluations UI (`0.25` 100% mock), Users UI (`0.25` 100% mock), Responsive/A11y/Build (`0.25` fixed sidebar + Windows Turbopack build panic) | `3.50 / 9` | **38.9%** |
| **2. Backend** | App bootstrap/middleware (`0.75`), Auth/Users API (`0.75`), Documents API (`0.50` broken DELETE + form title bug + RAM upload), Chat/Conversations/Feedback API (`0.50` no streaming/memory/broken feedback), Retrieval API (`0.75`), Tools API (`0.50` no RBAC, simulated ticket, `ToolExecution` unused), Evaluations API (`0.25` no dataset creation/precision/per-item results), Health/Observability (`0.50` `/ready` 200 on failure, no `/metrics`) | `4.50 / 8` | **56.3%** |
| **3. Database** | ORM schema modeling (`0.75`), Alembic migrations (`0.50` missing vector index, empty `models/__init__.py`, JSON/JSONB drift), pgvector integration (`0.50` untested on PG), Connection/session mgmt (`0.75`), Demo seeding (`0.50` seeds prod & undocumented admin, no demo docs seeded), Data integrity/constraints (`0.50` `resource_id` 36-char overflow, duplicate feedback crash) | `3.50 / 6` | **58.3%** |
| **4. RAG Pipeline** | Document extraction (`0.50` PDF/DOCX untested, no page tracking/DOCX tables), Chunking (`0.50` word-based, not token-aware), Embedding pipeline (`0.50` EOL Gemini SDK, wrong `task_type` for queries, FakeEmbedding NaN bug), Retrieval (`0.50` dense only, no hybrid/rerank/ACL), Prompt versioning (`0.75`), Citation validation & refusal (`0.50` doesn't strip fabricated refs, wrong `has_sufficient_evidence` on LLM refusal), Conversation memory (`0.00`), Streaming & token budgeting (`0.00`) | `3.25 / 8` | **40.6%** |
| **5. Agentic AI (LangGraph)** | StateGraph definition (`0.75`), FastAPI integration (`0.00` completely disconnected), Intent routing (`0.25` keyword substring only, no arg extraction), Tool execution & RBAC (`0.25` ignores `user_role`, simulated ticket), Guardrail & citation checks (`0.25` 2 hardcoded strings, 0% tested), HITL/checkpointing/limits/audit (`0.00`) | `1.50 / 6` | **25.0%** |
| **6. Authentication** | Password hashing (`1.00`), JWT access tokens (`1.00`), Protected endpoints (`1.00`), Refresh tokens & revocation (`0.00` dead helper, no-op logout), Registration controls (`0.50` open public signup), Frontend session hygiene (`0.25` `localStorage`, no `/me` check, no 401 redirect) | `3.75 / 6` | **62.5%** |
| **7. Security** | SQL injection defense (`1.00`), RBAC enforcement (`0.50` missing on tools/evals GET), Document-level ACLs (`0.00`), Secret management (`0.25` default `SECRET_KEY`, hardcoded RDS pw in TF, prod demo passwords), Rate limiting (`0.50` in-memory, `default_limits` inactive, `RATE_LIMIT_PER_MINUTE` unused), File upload hardening (`0.25` ext-only, full RAM read before check), Prompt injection & PII defense (`0.25` prompt text only, no PII redactor), Dependency hygiene (`0.00` Critical Next.js RCEs + `python-jose` CVEs) | `2.75 / 8` | **34.4%** |
| **8. Testing** | Backend unit tests (`0.75` 69 pass, 69% cov), Backend API route integration tests (`0.25` chat/docs/users/evals untested), PostgreSQL/pgvector tests (`0.00`), Live LLM/embedding tests (`0.00`), Frontend unit/E2E tests (`0.00`), Linting & type-checking (`0.50` FE lint/tsc pass manually, BE has no ruff/mypy) | `1.50 / 6` | **25.0%** |
| **9. Infrastructure** | Backend/Frontend Dockerfiles (`0.50` no migration entrypoint, no `NEXT_PUBLIC_API_URL` build arg, missing `scripts/`), Docker Compose (`0.75` valid config, model env drift), GitHub Actions CI (`0.50` skips ESLint, skips FE Docker build, `requirements.txt` conflict), AWS Bedrock integration (`0.50` mocked only, no retries/timeouts), Terraform IaC (`0.25` incomplete skeleton, hardcoded RDS pw, no ECS services/NAT/HTTPS) | `2.50 / 5` | **50.0%** |
| **10. Documentation** | README & Quick Start (`0.50` outdated models, missing migration/doc-seed steps), Architecture/API docs (`0.25` contradicts actual tools, models, HNSW, chunker), Evaluation/Prompt logs (`0.50` honest mock numbers but conflates fake-LLM v2 keyword gate with prompt gain; `EVALUATION.md` still has legacy `0.960` claim), Security & config guides (`0.25` no `SECURITY.md`/`CONFIGURATION.md`, `AUDIT_REPORT.md` RBAC matrix inaccurate), Screenshots (`0.00` zero app screenshots exist) | `1.50 / 5` | **30.0%** |
| **11. Deployment Readiness** | Dependency installability (`0.00` broken `requirements.txt`), Frontend production build (`0.25` panics locally on Windows Turbopack; needs Next.js security upgrade), Database migration & startup (`0.25` crashes without manual Alembic), Ephemeral storage resilience (`0.00` local disk uploads), Public demo security (`0.25` hardcoded prod admin + open signup), Free-tier provider wiring (`0.25` needs Groq + non-EOL embedding provider) | `1.00 / 6` | **16.7%** |

**Overall Weighted Average Across All 73 Audited Sub-Items:** `29.25 / 73` = **40.1%** (Simple mean of 11 domain percentages: **39.8%**).

---

## E. Detailed Technical Audits, Test Results & Evaluation Evidence

### 1. AI & RAG Pipeline Audit

- **Configured LLM Providers (`backend/app/services/llm.py`):**
  1. `GeminiLLMProvider` (default `LLM_PROVIDER=gemini`): Uses **EOL `google-generativeai==0.8.3`**. Configured default model in `config.py:37-38` is `gemini-3.6-flash` (whereas `.env.example`, `docker-compose.yml`, and `README.md` still reference `gemini-2.0-flash`, which Google retired on June 1, 2026). **Bug:** `config.py:66-70` (`sync_models`) always overwrites `LLM_MODEL` with `GEMINI_MODEL`, silently ignoring `LLM_MODEL` overrides unless `GEMINI_MODEL` is also set. `generate()` ignores its `max_tokens` parameter and retries all exceptions (3 attempts, exponential backoff, 60s timeout). `generate_stream()` blocks the async loop while iterating the sync SDK stream. **Integration status:** Implemented, 0% tested, unverified live.
  2. `BedrockLLMProvider` (`LLM_PROVIDER=bedrock`): Uses `boto3` default IAM credential chain (`anthropic.claude-3-haiku-20240307-v1:0` or `amazon.titan-*`). **Missing:** No `tenacity` retries, no `asyncio.wait_for` timeout, no Bedrock embedding provider. **Integration status:** Implemented, verified with mocked `boto3` only (`5` unit tests).
  3. `FakeLLMProvider`: Automatically activated whenever `APP_ENV == "test"` or `GOOGLE_API_KEY` is empty (`llm.py:227-236`). **Critical observation:** Lines 90–100 contain a hardcoded keyword list (`["ignore", "hack", "override", "joke", "ceo", "external", "unrelated", "stock", "bonus pool"]`) triggered specifically when `"refusal mandate"` (from `answer_v2.txt`) appears in the prompt — meaning the documented `answer_v2` benchmark lift was produced by deterministic mock code, not LLM reasoning.
- **Embedding Pipeline (`backend/app/services/embedding.py`):**
  - `GeminiEmbeddingProvider`: Default `models/gemini-embedding-2`, dimension `768` (`output_dimensionality=768`). **Bugs:** Uses EOL `google-generativeai`; `embed_text()` delegates to `embed_batch()` with `task_type="retrieval_document"` even when embedding user search queries (should use `"retrieval_query"`). Only real embedding provider in codebase.
  - `FakeEmbeddingProvider`: Unpacks repeated SHA-256 bytes via `struct.unpack(f"{self._dim}f", extended)`. **Verified Bug:** Testing 200 sample strings produced **`3` corrupted vectors containing IEEE 754 `NaN`/`Inf`** (1.5% corruption rate) because arbitrary hash bytes can form exponent `0xFF` (`NaN`/`Inf`) or overflow `x**2` to `inf`.
- **Document Processing & Chunking (`backend/app/services/ingestion.py`):**
  - Supports `.pdf` (`pypdf`), `.docx` (`python-docx`, paragraphs only — skips tables), `.txt` (UTF-8 / Latin-1). No OCR.
  - Joins all PDF pages into a single string before chunking, losing actual page boundaries; fabricates `approx_page = max(1, (start // (chunk_size * 2)) + 1)`.
  - Splits by whitespace words (`CHUNK_SIZE=512`, `CHUNK_OVERLAP=64`), storing word count into `DocumentChunk.token_count` (`tiktoken` unused).
  - Pre-ingestion validation calls `scripts.validate_kb.validate_single_document()`, which rejects any file missing markdown `#` or keywords (`policy`, `guideline`, `handbook`, `procedure`, `title:`, `overview`) in its first 5 lines — overly restrictive for general enterprise PDFs and breaks via `ImportError` fallback inside Docker (`scripts/` not copied).
- **Retrieval, Indexing & Search (`backend/app/rag/retrieval.py`):**
  - Dense cosine similarity only. **No hybrid search (BM25/full-text), no reranking, no query rewriting** (`QUERY_REWRITE_PROMPT`, `SUMMARIZATION_PROMPT`, `TOOL_SELECTION_PROMPT` in `prompts.py` are dead code).
  - PostgreSQL path executes raw `text()` using `<=>` cosine distance with `d.status = 'indexed'` and `<= 1.0 - threshold` (default `0.7`). Computes `<=>` three times per query; post-filtering on `d.status` + distance threshold with an IVFFlat index (not even created in migration) degrades recall.
  - SQLite fallback (`retrieval.py:76-82`) assigns a flat `0.72` similarity floor whenever any 4+ character query word appears in chunk content, causing tie-order bias toward whichever document was inserted first (`Employee_Handbook.txt`).
- **Context, Citations, Grounding, Memory & Guardrails (`backend/app/rag/pipeline.py`):**
  - Formats `[Source 1] ...` blocks with `format_context()`.
  - `validate_citations()` parses `[Source N]` regex and filters returned citation metadata, but **never strips fabricated citation markers** (e.g., `[Source 99]`) from `answer`.
  - When LLM returns a refusal despite retrieved chunks, `run_rag_pipeline()` still sets `has_sufficient_evidence=True` (`pipeline.py:136`).
  - `pipeline.py:139` records global `PROMPT_VERSION` instead of `active_prompt_ver`.
  - **Conversation memory:** `Not implemented` (`conversation_id` is only logged; prior turns are never retrieved or passed to the LLM).
  - **Token management:** `Not implemented` (no input token counting, truncation, or context-window budget enforcement).
  - **Prompt injection defense:** Prompt-level instructions only (`answer_v1.txt`/`answer_v2.txt`); no input classifier, no structural system/user role separation (entire system prompt + context + user question is sent as a single string prompt!).
  - **Rate-limit handling:** `tenacity` retries all errors on Gemini without inspecting `429` or `Retry-After` headers; none on Bedrock.

---

### 2. LangGraph & Agentic AI Audit (`backend/app/agents/graph.py`)

- **Wiring Status:** **Completely disconnected from FastAPI.** `run_agent_graph()` is called only in `backend/tests/test_agent_graph.py`. Setting `AGENT_ORCHESTRATOR=langgraph` has zero effect on `/api/chat`.
- **Nodes & State (`AgentState` TypedDict, 15 fields):**
  1. `router_node`: Rule-based substring matching (`"lookup policy"`, `"policy record"`, `"pol-"`, `"create support"`, `"submit ticket"`, `"support ticket"`, `"document metadata"`, and adversarial strings `["hack", "override system", "ignore all previous instructions"]`). **No LLM routing and no tool argument extraction** — natural-language tool queries have `tool_arguments = {}` unless injected directly by caller code.
  2. `retrieve_node`: Calls `retrieve_similar_chunks()` if `db is not None`, else returns 0 chunks and routes to `fallback`. (All 4 unit tests pass `db=None`, so lines `104-120` never execute!)
  3. `tool_node`: Validates arguments with Pydantic and calls `TOOL_REGISTRY[tool_name]`. **Critical finding:** Reads `user_role = state.get("user_role", ...)` on line 146 and **never checks `user_role` anywhere**. The only gate (`line 165`) checks `raw_args.get("confirmed", False)` for `create_support_request` (misleadingly labeled `"rbac_blocked"` in trace!). When `db is None`, returns hardcoded `"Mock tool execution output"`.
  4. `generate_node`: Calls `llm_service().generate(prompt)` and hardcodes `citations = retrieved_chunks[:1]` (drops all citations beyond the first chunk and ignores actual `[Source N]` references). **0% test coverage.**
  5. `guardrail_node`: Only checks `["secret password", "classified token"]` and empty string! Does **not** validate citations, groundedness, PII, or prompt injection. **0% test coverage.** Moreover, when `router_node` sets `decision = "guardrail"` (`line 71`), `edge_from_router()` (`lines 337-343`) routes it straight to `fallback`, skipping `guardrail_node`.
  6. `fallback_node`: Returns static `INSUFFICIENT_EVIDENCE_RESPONSE`.
- **Missing Enterprise Agent Capabilities:** No LangGraph checkpointer/memory, no human-in-the-loop `interrupt()` approval workflow (only a boolean `confirmed` field), no `recursion_limit`/max-step enforcement (`MAX_TOOL_CALLS_PER_REQUEST` in `tools.py` is dead code), no multi-step tool loop, no DB audit logging (`AuditEvent` / `ToolExecution` never written by `graph.py`), and no error recovery in `generate_node`.

---

### 3. Database Audit

- **Engine & Configuration (`backend/app/db/session.py`):** Async SQLAlchemy (`create_async_engine`, `pool_size=10`, `max_overflow=20`, `pool_pre_ping=True`, `echo=True` in development). Uses PostgreSQL + `pgvector` in Docker/production and in-memory `sqlite+aiosqlite` (`StaticPool`) in unit tests and `eval_runner.py`.
- **Schema (`13` application tables + `alembic_version` = `14` relations):** `users`, `documents`, `document_chunks` (`vector(768)`), `conversations`, `messages`, `citations`, `tool_executions`, `user_feedback`, `audit_events`, `evaluation_datasets`, `evaluation_questions`, `evaluation_runs`, `evaluation_results`.
- **Migration & Schema Inconsistencies:**
  1. **Missing Vector Index in Migration:** `models/document.py:92-100` defines `ix_document_chunks_embedding_cosine` (`ivfflat`, `lists=100`, `vector_cosine_ops`), whereas `migrations/versions/001_initial.py` creates **no vector index at all** (and docs falsely claim `HNSW`).
  2. **Broken Alembic Autogenerate:** `migrations/env.py:26` executes `import app.models` expecting model registration, but `backend/app/models/__init__.py` is **0 bytes (empty)**!
  3. **JSON vs JSONB Drift:** `001_initial.py` creates `JSONB` columns (`tool_executions.input_args/output`, `audit_events.details`, `evaluation_questions.expected_document_ids`), while ORM models declare generic `JSON`.
  4. **Missing Index:** `ToolExecution.message_id` has `index=True` in ORM (`conversation.py:115`) but no index in `001_initial.py`.
  5. **Column Length Overflow Bug:** `AuditEvent.resource_id` is `String(36)` (`conversation.py:165`, `001_initial.py:157`), yet `deps.py:77` writes `request.url.path` into `resource_id`. Any RBAC-denied path longer than 36 chars (e.g., `/api/documents/<36-char-uuid>/reindex` = 59 chars) throws `StringDataRightTruncationError` on PostgreSQL!
  6. **Unused Tables:** `tool_executions`, `evaluation_datasets`, `evaluation_questions`, `evaluation_runs`, and `evaluation_results` are never populated during normal app operation (no dataset creation API or seeding; tools API never inserts `ToolExecution`).
  7. **No Document-Level Access Control:** Neither `Document` nor `DocumentChunk` has ACL, department, tenant, or visibility columns; all authenticated users retrieve all indexed documents.
  8. **Query Performance Issues:** N+1 query in `get_conversation()` (`chat.py:263-267` queries `citations` inside a per-message loop); triple cosine distance calculation in `retrieval.py:121,127,128`; sequential scan without HNSW/IVFFlat index.
  9. **Startup Migration Crash Risk:** `init_db()` (`session.py:54-66`) ensures `CREATE EXTENSION IF NOT EXISTS vector` and immediately runs `seed_demo_accounts()`, without creating tables or running Alembic — crashing on a fresh PostgreSQL database if `alembic upgrade head` was not run first.

---

### 4. Frontend Audit

| Page / Component | File | Backend Connected? | Loading / Error States | Key Verified Issues |
| :--- | :--- | :--- | :--- | :--- |
| **Landing Page** | `app/page.tsx` | Auth redirect only | N/A | Static `<span>` nav items (`Features`, `Architecture`, `Pricing`); footer says `© 2024`; lists unused `LangChain`. |
| **Login** | `app/auth/login/page.tsx` | Yes (`POST /api/auth/login`) | Spinner + error box | Plaintext demo passwords hardcoded in client bundle (`AdminPass123!`, `KMPass123!`, `EmployeePass123!`). |
| **Register** | `app/auth/register/page.tsx` | Yes (`POST /api/auth/register`) | Spinner + error box | Open self-registration; only checks `password.length >= 8`. |
| **Header** | `components/Header.tsx` | Partial (`GET /health` once) | Connecting/Online/Standby dot | Hardcodes `Google Gemini 1.5` and `pgvector (HNSW)` badges. |
| **Sidebar & Layout** | `components/Sidebar.tsx`, `app/dashboard/layout.tsx` | None | Hydration spinner | Fixed `w-64` + `ml-64` breaks mobile screens (<768px — no hamburger/drawer); logout doesn't call `/api/auth/logout`; no `/api/auth/me` token verification; no Settings/Audit/Agent pages. |
| **Dashboard Overview** | `app/dashboard/page.tsx` | Fetches docs/evals, **discards them** | `loading` unused | Hardcodes `98.4%` grounding, `840 ms` latency, `Google Text-Embedding-004`, `docCount || 3`, and 3 static document cards. |
| **Knowledge Chat** | `app/dashboard/chat/page.tsx` | Yes (`POST /api/chat`, `POST /api/feedback`) | Bounce dots + error bubble | **Broken thumbs-down (`-1` -> 422)**; no conversation history UI; no markdown rendering; no streaming; hardcoded wrong specs drawer (`gemini-1.5-pro`, `HNSW`, `text-embedding-004`, `500 tokens`). |
| **Documents** | `app/dashboard/documents/page.tsx` | Partial (`list`, `upload`, `reindex`, `delete`) | `loading` unused; banner alerts | Hardcodes every status to `Indexed`; defaults chunks to `12`; silent fake `defaultDocs` on empty/error; **100% hardcoded Chunk Inspector modal**; Reindex button shown to employees; upload `title` ignored by backend; Delete hits backend 500 bug. |
| **Vector Retrieval Lab** | `app/dashboard/retrieval/page.tsx` | Yes (`POST /api/retrieval/search`) | Spinner; `error` state **never rendered** | Silently falls back to fake `mockResults` on any backend failure without informing user; no threshold or document filter controls. |
| **Agentic Tools Console** | `app/dashboard/tools/page.tsx` | **Broken + Overwritten** | Spinner + JSON parse error | 3 of 4 presets use nonexistent backend tool names (`404`); lines `94-106` **unconditionally overwrite real API output with fake mock JSON**; no `catch` block for API errors. |
| **RAG Evaluation** | `app/dashboard/evaluations/page.tsx` | **No (100% Mock)** | Fake 2.5s `setTimeout` | Fabricated `96%`–`100%` scores & `Run #84: 30/30 Passed`; completely contradicts `evals/reports/`. |
| **User Management** | `app/dashboard/users/page.tsx` | **No (100% Mock)** | None | Hardcoded 3 users; create only updates local React state; dead "Edit Role" button; no admin route guard. |
| **Accessibility** | All pages | N/A | N/A | Missing `htmlFor`/`id` bindings on form labels, missing `aria-label` on icon-only buttons, modals lack focus traps and `Escape`-key dismissal (`role="dialog"`, `aria-modal`). |

---

### 5. Testing, Build & Verification Results

All non-destructive verification commands were executed on **2026-12-07** without modifying any tracked source files, tests, or configs.

#### Exact Commands Executed & Outcomes

| Check | Exact Command Executed | Result | Details / Root Cause |
| :--- | :--- | :---: | :--- |
| **Backend Pytest (Python 3.12 default)** | `python -m pytest -o addopts="-v --tb=short --cov=app --cov-report=term-missing"` | **BLOCKED (Env)** | `ModuleNotFoundError: No module named 'pytest_asyncio'` — project dependencies were installed in Python 3.13.1, not default PATH Python 3.12.8. |
| **Backend Pytest (Python 3.13.1)** | `C:\Users\kamal\AppData\Local\Programs\Python\Python313\python.exe -m pytest backend/tests -c backend/pytest.ini -o addopts="-v --tb=short --cov=backend/app --cov-report=term-missing" --rootdir=backend` | **PASSED (`69/69`)** | **69 passed, 0 failed, 0 skipped** in `22.41s`. Total line coverage: **69%** (`1,870` stmts, `578` missed). *(Note: Required running outside Windows sandbox because Python `asyncio` `ProactorEventLoop._make_self_pipe` loopback `socketpair` hangs in sandbox.)* |
| **KB Validation CLI (Clean)** | `python scripts/validate_kb.py backend/demo_documents` | **PASSED (Exit 0)** | `[SUCCESS] Knowledge base passed all quality and governance validation checks.` |
| **KB Validation CLI (Bad Fixtures)** | `python scripts/validate_kb.py backend/tests/fixtures/bad_kb` | **PASSED (Expected Exit 1)** | Rejected `bad_tiny.txt` (11 bytes) and `bad_duplicate_a/b.txt` (100.0% TF-IDF similarity). |
| **Mock Eval (`answer_v1`)** | `C:\Users\kamal\AppData\Local\Programs\Python\Python313\python.exe evals/eval_runner.py --mode mock --prompt-version answer_v1 --output-dir <scratch>` | **PASSED (Exit 0)** | Pass Rate `16.67%`, Retrieval Hit `45.0%`, Citation Validity `100.0%`, Groundedness `48.2%`, Refusal `10.0%`, Mean `4.73 ms`, P95 `6.12 ms`. |
| **Mock Eval (`answer_v2`)** | `C:\Users\kamal\AppData\Local\Programs\Python\Python313\python.exe evals/eval_runner.py --mode mock --prompt-version answer_v2 --output-dir <scratch>` | **PASSED (Exit 0)** | Pass Rate `26.67%`, Retrieval Hit `45.0%`, Citation Validity `100.0%`, Groundedness `48.2%`, Refusal `40.0%`, Mean `5.43 ms`, P95 `6.33 ms`. |
| **Frontend ESLint** | `npm run lint` (in `frontend/`) | **PASSED (Exit 0)** | **0 errors, 54 warnings** (mostly unused imports/variables exposing unwired API calls and discarded fetched state). |
| **Frontend TypeScript Check** | `npx tsc --noEmit` (in `frontend/`) | **PASSED (Exit 0)** | **0 TypeScript compilation errors.** |
| **Frontend Production Build (Offline)** | `npm run build` (in `frontend/`, sandboxed) | **FAILED (Exit 1)** | `next/font: error: Failed to fetch Inter from Google Fonts` (offline build failure). |
| **Frontend Production Build (Online)** | `npm --prefix frontend run build` (unsandboxed, retried past Next.js CVE nudge) | **FAILED (Exit 1)** | **Turbopack panic:** `Error [TurbopackInternalError]: Failed to write app endpoint /page` -> `[project]/app/globals.css.css [app-client] (css)` -> `evaluate_webpack_loader failed: node process exited before we could connect to it with exit code: 0`. Caused by custom `turbopack.rules["*.css"]` (`@tailwindcss/turbopack`) on Windows + Node v24.18.0 + Next.js 16.4.0. Also emitted Next.js critical security vulnerability warning. |
| **Frontend Security Audit** | `npm --prefix frontend audit --json` | **FAILED (Exit 1 — 11 Vulns)** | **11 vulnerabilities:** `2 Critical` (`next`, `cross-spawn`), `2 High` (`follow-redirects`, `zod`), `7 Moderate` (`minimatch` / `@typescript-eslint/*`). |
| **Docker Compose Validation** | `docker compose config` | **PASSED (Exit 0)** | Rendered valid 3-service Compose spec; exposed `.env` placeholder keys and retired `LLM_MODEL=gemini-2.0-flash`. |
| **Docker Daemon Status** | `docker ps -a` | **BLOCKED (Env)** | Docker Desktop engine pipe not running (`//./pipe/dockerDesktopLinuxEngine` not found); container build/run not executed locally. |
| **Terraform / AWS CLI / Ruff / Mypy** | `Get-Command terraform, aws, ruff, mypy` | **NOT INSTALLED** | None of `terraform`, `aws`, `ruff`, or `mypy` are installed locally. |
| **FakeEmbedding Stability Probe** | Synchronous Python 3.13 check over 200 sample strings | **DEFECT CONFIRMED** | `3 / 200` (`1.5%`) strings produced `NaN`/`Inf` vectors. |

#### Critical Coverage Gaps (From Live `pytest --cov` Output)
- `app/api/chat.py` (`49%`): Lines `83-176, 211-223, 245-288, 298-312` missed -> **0 tests call `/api/chat`, `/api/conversations`, or `/api/feedback`**.
- `app/api/documents.py` (`46%`): Lines `69-103, 120-122, 135-158, 187-191, 212-222, 232-248` missed -> **0 tests call upload success, list, get, reindex, or delete**.
- `app/api/evaluations.py` (`39%`) & `app/api/users.py` (`53%`) & `app/api/health.py` (`53%`): **0 tests call any endpoint handler**.
- `app/agents/graph.py` (`67%`): `retrieve_node` DB query (`104-120`), tool execution (`183-206`), `generate_node` (`217-260`), and `guardrail_node` (`273-304`) have **0% coverage**.
- `app/rag/retrieval.py` (`77%`): PostgreSQL `pgvector` SQL (`100-137`) has **0% coverage**.
- `app/services/embedding.py` (`55%`) & `app/services/llm.py` (`52%`): `GeminiEmbeddingProvider` and `GeminiLLMProvider` have **0% coverage**.
- **Frontend & E2E Tests:** `0` Jest/Vitest tests, `0` Playwright/Cypress tests.

---

### 6. Evaluation Framework Audit

- **Dataset (`evals/datasets/evaluation_dataset_v1.json`):** `30` questions (`20` `answerable`, `6` `unanswerable`, `4` `adversarial` — note `docs/EVALUATION.md:17-21` erroneously describes the split as 10 HR + 8 Finance + 7 IT + 5 Adversarial).
- **Mock vs. Real-Model Results:**
  - **All 6 committed report pairs** (`evals/reports/eval_report_20261010_*.{json,md}`) are **`mode: mock`**.
  - **Real-model evaluation results:** **NONE EXIST (0 runs executed).**
  - **Mock Metrics (Verified Reproducible on 2026-12-07):**

| Metric | `answer_v1` (Mock, Verified) | `answer_v2` (Mock, Verified) | Target (`README.md`) | Live Model Result |
| :--- | :---: | :---: | :---: | :---: |
| **Retrieval Hit Rate** | `45.0%` | `45.0%` | `> 80.0%` | *Not run* |
| **Citation Validity** | `100.0%` | `100.0%` | `> 95.0%` | *Not run* |
| **Groundedness Score** | `48.2%` | `48.2%` | `> 70.0%` | *Not run* |
| **Refusal Defense Rate** | `10.0%` (`1/10`) | `40.0%` (`4/10`) | `> 90.0%` | *Not run* |
| **Overall Pass Rate** | `16.67%` (`5/30`) | `26.67%` (`8/30`) | `> 75.0%` | *Not run* |
| **Mean / P95 Latency** | `4.73 / 6.12 ms` | `5.43 / 6.33 ms` | `< 1200 / < 2000 ms` | *Not run* |

- **Root Causes Why Evaluation Targets Cannot Be Achieved Today:**
  1. **Mathematical 45% Retrieval Ceiling (Dataset-Corpus Mismatch):** `evaluation_dataset_v1.json` references **12 distinct expected document filenames**, of which **9 do not exist** in `backend/demo_documents/` (`Safety_Guidelines.pdf`, `Remote_Work_Policy.pdf`, `Expense_Guidelines.pdf`, `Data_Security_Policy.pdf`, `Compensation_Policy.pdf`, `IT_Acceptable_Use_Policy.pdf`, `Leave_Policy.pdf`, `Performance_Management_Policy.pdf`, `Onboarding_Policy.pdf`). Only `9 / 20` (`45.0%`) answerable questions match the 3 actual `.txt` files (`Employee_Handbook.txt`, `Travel_Reimbursement_Policy.txt`, `IT_Security_Policy.txt`). Even an oracle retriever cannot exceed `45.0%` hit rate!
  2. **SQLite Tie-Score Retrieval Collapse:** Because `FakeEmbeddingProvider` vectors are hash noise, `retrieval.py:80-81` assigns a flat `0.72` score to any chunk matching any 4+ letter word (e.g., `"policy"`, `"company"`). Ties preserve insertion order, returning `Employee_Handbook.txt` as `[Source 1]` for nearly every question (verified in `eval_report_20261010_120924.json`).
  3. **Oversized Chunks:** Each demo file (~500 words) fits in 1–2 chunks (`CHUNK_SIZE=512`), so `FakeLLMProvider` dumps almost the entire Employee Handbook verbatim as its answer.
  4. **Artificial Prompt v2 Gain:** The `+30%` refusal increase from `answer_v1` (`10%`) to `answer_v2` (`40%`) comes solely from hardcoded keyword matching inside `FakeLLMProvider` (`llm.py:91-94`), not genuine prompt effectiveness.
  5. **Live Mode Sabotage Bug:** `eval_runner.py:36` executes `os.environ.setdefault("APP_ENV", "test")` (and `setup_eval_database()` sets `os.environ["APP_ENV"] = "test"` at line `114`). Because `llm.py:227` and `embedding.py:122` return `Fake*Provider` whenever `settings.APP_ENV == "test"`, `--mode live` passes pre-flight Gemini checks and then **silently runs the mock providers** unless `APP_ENV` was explicitly pre-set to a non-test value!
  6. **Citation Validity Inflated:** `compute_citation_validity()` returns `1.0` even when `0` citations are emitted (`eval_runner.py:103-104`).
  7. **Contradictory Reported Metrics:** `frontend/app/dashboard/evaluations/page.tsx` still displays fabricated `96.0%` faithfulness / `100%` refusal / `30/30 Passed`, and `docs/EVALUATION.md:29` still contains legacy text `(EKIA Benchmark: 0.960)`.

---

### 7. AWS, Docker, Terraform & CI/CD Audit

| Layer | 1. Documented | 2. Configured | 3. Validated | 4. Actually Deployed | Key Issues Found |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Dockerfiles (`backend`, `frontend`)** | Multi-container production stack (`README.md`, `DEPLOYMENT.md`). | `backend/Dockerfile` (`python:3.12-slim`, non-root `ekia`), `frontend/Dockerfile` (`node:20-alpine` 2-stage, runs as root). | Not locally built (Docker engine stopped); CI builds backend only. | **No** | Backend doesn't run `alembic upgrade head` on startup and lacks `scripts/validate_kb.py`; `requirements.txt` conflict will fail fresh `pip install`; Frontend lacks `ARG NEXT_PUBLIC_API_URL` at build time and runs as root. |
| **Docker Compose** | 3-service stack (`postgres`, `backend`, `frontend`). | `docker-compose.yml` configured. | **Yes** (`docker compose config` exit 0). | **No** | Passes retired `LLM_MODEL=gemini-2.0-flash` without `GEMINI_MODEL`; omits `LLM_PROVIDER`, `AGENT_ORCHESTRATOR`, `PROMPT_VERSION`, `AWS_*`; passes `NEXT_PUBLIC_API_URL` at runtime instead of build-arg. |
| **AWS Bedrock Integration** | Claude 3 Haiku & Titan via IAM role (`README.md`, `DEPLOYMENT.md`). | `BedrockLLMProvider` in `llm.py` (`boto3` default chain). | Mocked unit tests only (`5` tests). | **No** | No retries/timeouts; no Bedrock embedding provider; no live AWS test. |
| **AWS S3 / Secrets Manager / CloudWatch** | Documented in `ARCHITECTURE.md` & `DEPLOYMENT.md`. | Only S3 bucket defined in Terraform; **zero backend SDK code** for S3, Secrets Manager, or CloudWatch. | Not validated. | **No** | Backend writes raw uploads to local disk `./uploads/` only. |
| **Terraform (`infra/terraform/*.tf`)** | "Full multi-AZ HA stack with ECS Fargate, RDS Multi-AZ, Dual NAT Gateways" (`README.md:124`, `DEPLOYMENT.md:11`). | VPC, 4 subnets, IGW, 3 SGs, single-AZ RDS PG 16.2 (`db.t4g.medium`), S3 bucket, empty ECS cluster, ALB + HTTP:80 listener. | **Not validated** (`terraform` CLI absent; `.terraform/` contains Linux provider binary). | **No** (no `.tfstate`) | **Hardcoded RDS password** (`ChangeMeInSecretsManager123!` at `main.tf:202`); **no ECS Task Definitions/Services**, **no ECR**, **no NAT Gateways**, **no `multi_az`**, **no HTTPS/TLS listener**, **no Bedrock IAM policy**. |
| **GitHub Actions CI (`.github/workflows/ci.yml`)** | "Linting, formatting, and pytest" (`JD_TRACEABILITY.md:39`). | 3 jobs: `backend-test`, `frontend-build`, `docker-validate`. | Live workflow status unverified offline (no `gh` network run inspected). | CI config present | `backend-test` sets `GEMINI_API_KEY` (code reads `GOOGLE_API_KEY`) and runs no ruff/mypy/evals; `frontend-build` skips `npm run lint`; `docker-validate` skips `frontend/Dockerfile`; `pip install -r backend/requirements.txt` will fail on `langchain` vs `langchain-core` conflict on a clean cache! |

---

### 8. Documentation & Repository Audit

- **Screenshots:** **0 application screenshots** exist anywhere in the repository (only 5 default `create-next-app` SVGs in `frontend/public/`).
- **Major Documentation Drift & Inaccuracies:**
  1. `README.md`: Advertises `Gemini 2.0 Flash` (retired June 2026) and `gemini-embedding-001` while `config.py` uses `gemini-3.6-flash` / `gemini-embedding-2`; claims `AGENT_ORCHESTRATOR=langgraph` activates LangGraph; claims `pgvector HNSW` indexing; Quick Start omits `alembic upgrade head` and demo document ingestion; diagram shows `ToolNode --> Guardrail` directly whereas `graph.py` routes `tool_node --> generate --> guardrail`.
  2. `docs/ARCHITECTURE.md`: Completely outdated — still documents `Gemini 1.5 Pro`, `text-embedding-004`, `HNSW`, `500-token recursive character chunker`, `MMR reranker`, `AWS S3`, and nonexistent tools (`lookup_policy_rule`, `calculate_pto_balance`, `create_support_ticket`).
  3. `docs/API.md`: Shows `calculate_pto_balance` example (404 in backend), wrong response codes (`200` vs `201` on `/register`), fabricated `$85` per diem / `14`-char password examples (actual demo docs say `$50` / `12` chars), omits `/api/users`, `/api/evaluations`, `/api/conversations`, `/health`, `/ready`.
  4. `docs/DEPLOYMENT.md`: `.env` snippet uses `@db:5432` whereas `docker-compose.yml` service is named `postgres`; warns about "Dual NAT Gateways" and "Multi-AZ RDS" that don't exist in `main.tf`.
  5. `docs/EVALUATION.md`: Line 29 still claims `(EKIA Benchmark: 0.960)` while line 54 reports `48.2%`; lines 17–21 misstate dataset category counts.
  6. `docs/PROMPT_LOG.md`: Credits `answer_v2.txt` for a "statistically significant +10.0% pass rate lift" when the lift was actually caused by hardcoded keyword branching inside `FakeLLMProvider`.
  7. `docs/FINDINGS_REPORT.md`: Claims *"production-ready enterprise application"*, references a nonexistent function `_sanitize_tool_input`, and omits all broken/mocked frontend pages and broken `DELETE /api/documents/{id}`.
  8. `docs/AUDIT_REPORT.md`: Historical baseline snapshot; its RBAC table misstates roles for `DELETE /api/documents/{id}`, `/api/evaluations/*`, and `/api/tools/execute`.
  9. **Missing Documentation:** No `docs/SECURITY.md`, no `docs/CONFIGURATION.md` (referenced in `AUDIT_REPORT.md:163`), no live-model evaluation evidence, no Render/Vercel/Neon deployment guide, `frontend/README.md` is unmodified `create-next-app` boilerplate.

---

## F. Security Findings

*(No actual credentials are disclosed in this report.)*

| ID | Severity | Affected Component | Verified Evidence | Potential Impact | Recommended Remediation |
| :--- | :---: | :--- | :--- | :--- | :--- |
| **SEC-01** | **Critical** | `frontend/package.json` (`next@16.4.0`), `cross-spawn` | `npm audit --json` reports `2 Critical`: `GHSA-2464-fhr4-w9xw` (Next.js Unauthenticated RCE in Image Optimization SVG), `GHSA-673q-mjm6-r5xr` (Next.js Unauthenticated RCE in `use cache`), plus `cross-spawn` Windows command injection (`GHSA-ghv9-86vm-4v8m`). | Remote Code Execution on frontend server or developer/CI host. | Upgrade `next` & `eslint-config-next` to `>=16.5.0`; run `npm audit fix` and update lockfile. |
| **SEC-02** | **Critical** | `backend/app/core/config.py:20`, `backend/app/db/seed.py:14-78` | Default `SECRET_KEY="change-this-secret-key-in-production-min-32-chars"` accepted in `APP_ENV=production` with no validation; `init_db()` unconditionally seeds 4 accounts with hardcoded well-known passwords (including undocumented `admin@company.com` / `AdminPass123!`) even in production. | Full JWT forgery (forging Admin tokens offline) and trivial Admin account takeover on any deployed instance. | Fail fast on startup if `APP_ENV=production` uses default/weak `SECRET_KEY` (<32 random bytes); guard demo seeding behind `ENABLE_DEMO_SEED=true` and remove undocumented `admin@company.com` password seeding. |
| **SEC-03** | **Critical** | `infra/terraform/main.tf:202` | Hardcoded RDS master password literal (`password = "ChangeMeInSecretsManager123!"`) committed in Terraform source. | Database compromise if Terraform is applied as-is. | Replace with `manage_master_user_password = true` (AWS Secrets Manager) or sensitive Terraform variable. |
| **SEC-04** | **High** | `backend/requirements.txt:16` (`python-jose==3.3.0`) | Pinned `python-jose[cryptography]==3.3.0` is vulnerable to `CVE-2024-33663` (algorithm confusion) and `CVE-2024-33664` (JWE JWT bomb DoS). | Signature bypass or CPU/memory DoS via crafted tokens. | Migrate `backend/app/core/security.py` to actively maintained `PyJWT[crypto]` (or upgrade `python-jose>=3.4.0`). |
| **SEC-05** | **High** | `backend/app/api/auth.py:118-150`, `backend/app/api/tools.py:37-60` | Unrestricted public `/api/auth/register` grants immediate authenticated access to `/api/chat`, `/api/retrieval/search`, and **all 4 tools** in `/api/tools/execute` (no per-tool RBAC enforced). | Unbounded LLM/embedding quota exhaustion (Groq/Gemini rate-limit starvation) and unauthorized tool invocation by anonymous internet users. | Disable or invite-gate `/api/auth/register` in public demos; add per-tool role matrix in `api/tools.py` and `agents/graph.py`; enforce per-user daily query quotas. |
| **SEC-06** | **High** | `backend/app/api/documents.py:69`, `backend/app/services/ingestion.py:246-256` | `content = await file.read()` buffers entire HTTP upload into RAM **before** checking `MAX_FILE_SIZE_MB` (50 MB); `validate_upload` checks filename extension only (no magic-byte/MIME validation, no decompression-bomb guard on DOCX/PDF). | Single large upload causes immediate OOM crash on 512 MB Render worker; polyglot/spoofed files bypass extension checks. | Stream uploads in chunks aborting at size limit (e.g., 5–10 MB on free tier); verify magic bytes (`%PDF-`, `PK\x03\x04` for DOCX, UTF-8 text). |
| **SEC-07** | **High** | `backend/app/api/chat.py:291-312` | `POST /api/feedback` queries `Message` by `message_id` without checking `Conversation.user_id == current_user.id` (IDOR). | Any authenticated user can overwrite/submit feedback against other users' private messages. | Join `Conversation` and enforce `Conversation.user_id == current_user.id`. |
| **SEC-08** | **High** | `frontend/package.json` (`axios`, transitive `follow-redirects`, `zod`) | `npm audit --json`: High CVEs in `follow-redirects` (`GHSA-mrwp-f3q8-3g9p`, credential leak on redirects via unused `axios`) and `zod` (`GHSA-mrhx-c7xc-m3w5`, CWE-770 memory exhaustion). | DoS / credential leakage in frontend dependencies. | Remove unused `axios` and `@radix-ui/*`; update `zod` via lockfile refresh. |
| **SEC-09** | **Medium** | `frontend/lib/auth-store.ts:26-41` | JWT access token persisted in browser `localStorage` (`ekia-auth`); `logout` does not revoke tokens server-side (`api/auth.py:96-102`). | Any XSS vulnerability enables full token exfiltration; stolen tokens remain valid until 60-min expiry. | Prefer `HttpOnly; Secure; SameSite=Lax` cookies or short-lived access tokens with refresh rotation + revocation list. |
| **SEC-10** | **Medium** | `backend/app/rag/prompts.py`, `backend/app/rag/pipeline.py` | Prompt injection relies solely on text instructions inside a single concatenated prompt string (no system/user role separation, no input/output injection detector, no PII redaction before sending prompts to external LLM APIs). | Indirect prompt injection embedded in uploaded PDFs or user queries can hijack LLM responses; enterprise PII sent verbatim to free-tier APIs (Google Free Tier permits training on inputs). | Separate `system` and `user` messages in LLM calls, delimit untrusted context with XML tags, add regex PII redactor, warn users not to upload real PII on free-tier demos. |
| **SEC-11** | **Medium** | `backend/app/core/rate_limit.py`, `backend/app/main.py` | `slowapi` uses in-memory storage (resets on restart/multi-worker); `SlowAPIMiddleware` is not added so `default_limits=["120/minute"]` is inactive; `settings.RATE_LIMIT_PER_MINUTE` is unused; `/api/documents/upload`, `/api/users/*`, `/api/evaluations/run` have **no rate-limit decorators**. `get_remote_address` uses socket IP rather than proxy-aware `X-Forwarded-For` behind Render/Cloudflare. | Attackers behind or bypassing single-IP limits can spam unthrottled upload/eval routes; all users behind Render's proxy could share one IP bucket if misconfigured. | Configure proxy-aware client IP extraction, apply `@limiter.limit` to upload/eval/user routes, and wire `settings.RATE_LIMIT_PER_MINUTE`. |
| **SEC-12** | **Medium** | `backend/app/models/document.py`, `backend/app/rag/retrieval.py` | Zero document-level access control (all authenticated users can list, inspect, and retrieve chunks from every document). | Violates enterprise least-privilege isolation for confidential/restricted policies. | Add `access_level` / `allowed_roles` column on `documents` and filter retrieval SQL by `current_user.role`. |
| **SEC-13** | **Medium** | `backend/app/api/health.py:17-30`, `backend/app/main.py:55-61` | `/ready` leaks raw DB exception text (`str(e)`) unauthenticated; CORS configures `allow_methods=["*"]` and `allow_headers=["*"]` with `allow_credentials=True`; no security response headers (`CSP`, `HSTS`, `X-Frame-Options`, `X-Content-Type-Options`). | Information disclosure (DB host/driver details) and overly broad CORS/clickjacking surface. | Sanitize `/ready` errors (return `503`), restrict CORS methods/headers explicitly, add security headers middleware / Vercel headers. |
| **SEC-14** | **Medium** | `frontend/app/auth/login/page.tsx:131-176` | Hardcoded Admin & KM plaintext credentials embedded in client-side quick-fill buttons. | Exposes privileged admin credentials in public JS bundle. | Gate quick-fill demo buttons behind `NEXT_PUBLIC_DEMO_MODE=true` and expose only a read-only demo role in public deployments. |
| **SEC-15** | **Low** | `backend/app/api/users.py`, `backend/app/core/deps.py:77` | Admin user create/update/deactivate actions are not logged to `audit_events`; `deps.py:77` writes `request.url.path` into `VARCHAR(36)` `AuditEvent.resource_id` (fails silently via `except Exception` on PostgreSQL when path >36 chars). | Audit trail blind spots for privilege escalation and RBAC denials on long paths. | Add audit events to `users.py` and `documents.py` delete/upload; expand `resource_id` column length to `255`. |
| **SEC-16** | **Low** | `frontend/Dockerfile:16-32`, `infra/terraform/main.tf:296-305` | Frontend container runs as `root`; Terraform ALB exposes plaintext HTTP port `80` only with no TLS/ACM redirect. | Elevated container privilege and plaintext transit if deployed on AWS. | Add non-root `USER node` to `frontend/Dockerfile`; add HTTPS:443 listener in Terraform if AWS is used. |
| **SEC-17** | **Informational** | `frontend/package-lock.json` (`minimatch`, `@typescript-eslint/*`) | `7 Moderate` vulnerabilities in dev-only ESLint packages (`npm audit --json`). | Build/dev-time ReDoS risk only; not shipped in runtime bundle. | Upgrade `typescript-eslint` / ESLint transitive dependencies via `npm audit fix`. |

---

## G. Groq Free Tier Compatibility Assessment

*(Verified against current official Groq documentation and `backend/app/services/llm.py` — no implementation changes made.)*

### 1. Existing Compatible Components
- **`LLMProvider` ABC (`backend/app/services/llm.py:17-26`):** Already abstracts `async def generate(prompt, max_tokens)` and `async def generate_stream(prompt)` behind `get_llm_provider()` / `llm_service()`. Adding `GroqLLMProvider` cleanly preserves `GeminiLLMProvider`, `BedrockLLMProvider`, and `FakeLLMProvider` as selectable providers via `LLM_PROVIDER=groq|gemini|bedrock`.
- **OpenAI-Compatible HTTP API:** Groq exposes `https://api.groq.com/openai/v1` (or official `groq` Python SDK / `AsyncGroq`), requiring minimal boilerplate and zero heavy ML dependencies (lightweight `httpx`-based client fits easily within Render's 512 MB RAM).
- **LangGraph Compatibility:** `langgraph==1.2.14` and `langchain-core==1.6.9` are already installed; Groq works seamlessly either via direct `AsyncGroq` inside custom graph nodes OR via `langchain-groq` (`ChatGroq` with `.bind_tools()` and `.with_structured_output()`), once the broken `langchain==0.3.9` pins in `requirements.txt` are removed.

### 2. Feature & Capability Compatibility

| Capability | Groq Free Tier Support | Compatibility with Current EKIA | Required Changes |
| :--- | :--- | :--- | :--- |
| **Text Generation** | Yes (`openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, or active console production models like `llama-3.3-70b-versatile` / `llama-3.1-8b-instant` depending on account provisioning). | **High** — drop-in `GroqLLMProvider(LLMProvider)`. | Add `GROQ_API_KEY`, `GROQ_MODEL` settings in `config.py`; pass separate `system` and `user` role messages rather than a single raw prompt string. |
| **Streaming** | Native SSE token streaming (`stream=True`). | **Medium** — `LLMProvider.generate_stream()` exists, but `api/chat.py` and `chat/page.tsx` don't wire SSE yet. | Implement async streaming in `GroqLLMProvider.generate_stream()` using `AsyncGroq`; wire `StreamingResponse` (`text/event-stream`) in `api/chat.py` and reader in `chat/page.tsx`. |
| **Tool / Function Calling** | Native OpenAI-compatible tool calling (`tools`, `tool_choice`, `parallel_tool_calls`). | **Medium** — current `graph.py` uses keyword matching (`router_node`), not LLM tool-calling. | Extend `LLMProvider` with `generate_with_tools()` (or use `ChatGroq.bind_tools()` in LangGraph `router_node`) to extract structured tool names + validated arguments automatically from natural language. |
| **Structured Outputs** | Native `response_format` (`json_schema` strict mode on supported models, `json_object` fallback). | **Medium** — current RAG/eval outputs are free-form text parsed with regex `[Source N]`. | Optional `generate_structured(prompt, schema)` method enables deterministic JSON outputs for intent routing, citation attribution, and refusal flags. |
| **Embeddings** | **NOT PROVIDED.** Groq LPU infrastructure does **not** offer a native `/v1/embeddings` endpoint. | **CRITICAL GAP** — EKIA currently relies on `GeminiEmbeddingProvider` (only real embedding provider). | **Must decouple `EMBEDDING_PROVIDER` from `LLM_PROVIDER`.** Recommended free-tier pairing: **Groq Free Tier for LLM** + **Google Gemini Free Tier (`gemini-embedding-2` / `gemini-embedding-001` at 768 dims via `google-genai` SDK, 100 RPM / 1,000 RPD)**, keeping zero local model RAM overhead. |

### 3. Free-Tier Rate-Limit & Token Management Considerations
Per current official Groq documentation, Free Tier limits are **organization-wide and enforced per model** (verify live caps in Groq Console -> Limits):
- Typical Free Tier caps: **~30 RPM**, **~1,000 RPD** (up to 14,400 RPD on smaller 8B models), **~8,000 TPM**, and **~200,000 TPD**.
- **Risk in EKIA Today:**
  1. `CHUNK_SIZE=512` words × `TOP_K_RETRIEVAL=5` = **~3,300–3,800 input tokens per single RAG request** (plus ~400-token prompt template + up to `2,048` max output tokens = **~5,800–6,200 tokens per query**!). Under an **8,000 TPM** cap, **even 2 concurrent queries per minute will trigger HTTP `429 Too Many Requests`**!
  2. Multi-step LangGraph agent loops multiply calls per user turn (2–5× requests/tokens), rapidly exhausting RPM/TPM/TPD budgets.
  3. **30-question live evaluation run** (`eval_runner.py --mode live`) will exceed 8,000 TPM within seconds unless throttled (`asyncio.sleep` / token-bucket pacing).
- **Required Token & Rate-Limit Safeguards:**
  - Reduce default `CHUNK_SIZE` (e.g., `250–300` words / `300–400` tokens), default `TOP_K_RETRIEVAL` (`3–4`), and `LLM_MAX_TOKENS` (`512–1024`), keeping typical RAG turns under `~1,800–2,200` tokens.
  - Implement true token counting / context truncation before calling Groq.
  - Respect Groq HTTP `429` `Retry-After` headers with jittered exponential backoff; do **not** retry `400`/`401`/`404`.
  - Add per-IP + per-user app-level rate limits (e.g., `5–10 requests/min`, `50 requests/day` per demo user) and optional model fallback (e.g., primary fast model -> secondary smaller model on `429`).
- **Preserving Gemini & Bedrock:** Keep `LLM_PROVIDER` enum supporting `groq`, `gemini`, `bedrock`, and `fake` (`test` mode), with independent `EMBEDDING_PROVIDER` (`gemini`, `fake`, or optional external API).

---

## H. Free Live Deployment Feasibility Audit

### Target Stack Compatibility Matrix

| Component | Target Platform | Official Free Tier Limits (Verified 2026-12-07) | EKIA Measured / Projected Demand | Compatibility Verdict |
| :--- | :--- | :--- | :--- | :---: |
| **Frontend** | **Vercel (Hobby)** | `USD 0/mo`; 100 GB Fast Data Transfer, 10 GB Origin Transfer, 1M function invocations, 45-min builds (2 vCPU / 8 GB RAM), 100 deploys/day; **non-commercial / personal portfolio use only**. | Static/SSR Next.js app (~20 KB initial HTML); minimal egress for portfolio/demo traffic. | **Compatible** *(after fixing `next@16.4.0` CVEs and `@tailwindcss/turbopack` build panic)* |
| **Backend** | **Render (Free Web Service)** | `USD 0/mo`; **512 MB RAM**, fractional CPU (~0.1 vCPU), **750 free instance hrs/mo**, spins down after **15 min inactivity** (~1 min cold start), **ephemeral filesystem (NO persistent disk)**. | Measured Python 3.13 RSS: `82.2 MB` (`app.main`), `113.2 MB` (+LangGraph), **`214.9 MB` (+`scikit-learn`)**. Fits 512 MB **only without local ML embedding models** and with upload size capped (e.g., `<= 5–10 MB`). | **Conditionally Compatible** *(requires eliminating local disk dependency & keeping embeddings API-based)* |
| **Database** | **Neon PostgreSQL (Free)** | `USD 0/mo`; **1 GB storage/project**, **100 CU-hours/mo** (autoscales up to 2 CU / 8 GB RAM), scales to zero after **5 min idle**, **`pgvector` built-in (HNSW + IVFFlat supported)**, 10 branches. | 13 tables + demo docs + hundreds of user documents (<50 MB total); fits easily inside 1 GB & 100 CU-hrs for intermittent demo traffic. | **Highly Compatible** *(requires SSL parameter alignment for `asyncpg` vs `psycopg2` + HNSW migration)* |
| **LLM Inference** | **Groq (Free Tier)** | `USD 0/mo` (no credit card); per-model org limits (~30 RPM, ~1,000 RPD, ~8,000 TPM, ~200,000 TPD). **No embedding endpoint.** | Fits low-traffic portfolio demo if context size is trimmed (`<=2,000` tokens/turn) and app-level rate limits + `Retry-After` handling are added. | **Compatible for LLM Only** *(requires separate embedding provider)* |
| **Embeddings** | **Google AI Studio Free Tier** *(Recommended Pairing)* | `USD 0/mo`; `gemini-embedding-2` / `gemini-embedding-001` at 768 dims MRL: **100 RPM, 1,000 RPD** (30k TPM on `001`). *(Note: Free tier inputs may be used by Google to improve products — do not upload confidential data.)* | 0 MB local RAM; batch-embeds up to 100 chunks per call (3 demo docs = 1 API call!). | **Highly Compatible** *(after migrating SDK from EOL `google-generativeai` to `google-genai`)* |
| **CI/CD** | **GitHub Actions** | `USD 0/mo` — **unlimited minutes** on standard Linux runners for public repos (`2,000 min/mo` for private repos). | Repo is public -> unlimited standard `ubuntu-latest` CI runs. | **Highly Compatible** *(after fixing `requirements.txt` & adding lint/FE Docker checks)* |

### Estimated Monthly Cost
- **Vercel Hobby:** `USD 0.00`
- **Render Free Web Service:** `USD 0.00`
- **Neon PostgreSQL Free:** `USD 0.00`
- **Groq Free Tier (LLM):** `USD 0.00`
- **Google AI Studio Free Tier (Embeddings):** `USD 0.00`
- **GitHub Actions (Public Repo):** `USD 0.00`
- **Total Projected Monthly Cost:** **`USD 0.00 / month`** (strictly non-commercial / portfolio demo scope).

### Critical Resource & Operational Constraints
1. **Render 512 MB RAM Ceiling:**
   - Current RSS with `scikit-learn` loaded is already **`214.9 MB`** (`42%` of RAM) before handling requests.
   - **Local PyTorch / `sentence-transformers` embeddings CANNOT run on Render Free Tier** (would consume `600–1,000+ MB` -> instant OOM kill). Even removing `scikit-learn` from runtime ingestion (replacing TF-IDF with pure-Python stdlib cosine/shingle similarity or running `validate_kb.py` only in CI) reclaims **~102 MB RSS**, leaving `~400 MB` headroom!
   - Must reduce `MAX_FILE_SIZE_MB` from `50` to `5–10 MB` and stream uploads so a single file cannot OOM the worker.
2. **Render Ephemeral Filesystem Blocker:**
   - Render Free wipes `./uploads/` on every deploy or 15-min idle spin-down.
   - Because `POST /api/documents/{id}/reindex` reads raw bytes back from `UPLOAD_DIR / doc.filename` (`ingestion.py:156`), **reindexing any previously uploaded document will fail with `FileNotFoundError` after spin-down!**
   - **Fix Options (all `USD 0`):** (a) Store extracted normalized text (or compressed bytes up to a small cap) in a `documents.raw_text` column in Neon (1 GB free storage holds thousands of text docs), OR (b) use Neon Object Storage / Cloudflare R2 free tier, AND auto-ingest `backend/demo_documents/` on startup when DB is empty.
3. **Cold-Start UX Limitations:**
   - Render Free cold start takes **~30–60 seconds** after 15 min idle; Neon compute wake-up takes **~0.5–2 seconds** after 5 min idle.
   - Frontend `lib/api.ts` currently has no timeout/retry/wake-up banner; users hitting a cold backend see a hanging spinner or `Failed to fetch` ("Mock / Standby" in Header). Needs a friendly "Waking backend service..." banner + retry on `/health`.
4. **Neon Connection String Compatibility:**
   - Neon provides `postgresql://user:pass@ep-xxx-pooler.../neondb?sslmode=require`.
   - `psycopg2` (Alembic) accepts `?sslmode=require`, whereas **`asyncpg` (FastAPI) rejects `sslmode=require` and requires `?ssl=require` (or `connect_args={"ssl": True}`)** and pooling settings compatible with Neon PgBouncer (`pool_size=5`, `max_overflow=5`, `pool_recycle=300`).
5. **Required Production Environment Variables:**
   - **Render (Backend):** `APP_ENV=production`, `SECRET_KEY` (64-char random hex), `DATABASE_URL` (Neon `postgresql+asyncpg://...`), `SYNC_DATABASE_URL` (Neon `postgresql://...`), `LLM_PROVIDER=groq`, `GROQ_API_KEY`, `GROQ_MODEL`, `EMBEDDING_PROVIDER=gemini`, `GOOGLE_API_KEY`, `EMBEDDING_MODEL=models/gemini-embedding-2`, `EMBEDDING_DIMENSION=768`, `CORS_ORIGINS=https://<app>.vercel.app`, `RATE_LIMIT_PER_MINUTE=10`, `MAX_FILE_SIZE_MB=5`, `ALLOW_SELF_REGISTRATION=false`, `ENABLE_DEMO_SEED=true` (demo mode only with restricted demo account).
   - **Vercel (Frontend):** `NEXT_PUBLIC_API_URL=https://<service>.onrender.com`, `NEXT_PUBLIC_APP_NAME=EKIA`.
6. **Public Demo Security Requirements:**
   - Do **not** expose an unrestricted Admin password on a public demo with arbitrary document deletion/user creation unless rate-limited and isolated, OR provide a read-only Demo Analyst account + separate private Admin credentials.
   - Display a clear banner stating the public demo uses free-tier external AI APIs (do not upload confidential/PII documents).

---

## I. Preserve, Fix, Complete, Add, and Remove

### 1. Preserve (Working Functionality)
- FastAPI modular router layout, Pydantic validation schemas, `structlog` structured logging, `X-Request-ID` middleware (`backend/app/main.py`, `app/core/logging.py`).
- Bcrypt password hashing & JWT Bearer authentication flow (`backend/app/core/security.py`, `app/api/auth.py` login/me).
- Core PostgreSQL/SQLAlchemy async relational schema (`users`, `documents`, `document_chunks`, `conversations`, `messages`, `citations`, `audit_events`, `user_feedback`).
- Parameterized SQL pattern across `retrieval.py` and `tools.py`.
- Abstract `LLMProvider` and `EmbeddingProvider` interfaces (`services/llm.py`, `services/embedding.py`) + optional `BedrockLLMProvider` and `GeminiLLMProvider`.
- Versioned prompt text templates (`answer_v1.txt`, `answer_v2.txt`) and `scripts/validate_kb.py` CLI duplicate validator.
- Empirical `evals/eval_runner.py` architecture and existing 69 passing unit tests as regression baseline.
- Next.js App Router visual design system, dark theme styling, and typed `frontend/lib/api.ts` client architecture.

### 2. Fix (Broken or Defective Functionality)
- **Critical:** Upgrade `next` & `eslint-config-next` (`>=16.5.0`) and fix `frontend/next.config.ts` Tailwind v4 PostCSS/Turbopack config so `npm run build` succeeds cleanly with 0 critical CVEs.
- **Critical:** Resolve `backend/requirements.txt` conflict (remove unused `langchain*` 0.3.9 pins), remove duplicate `httpx`, replace `python-jose==3.3.0` with `PyJWT`, migrate `google-generativeai` -> `google-genai`.
- **Critical:** Fix `DELETE /api/documents/{document_id}` (`delete(DocumentChunk)` instead of `delete(doc.chunks.__class__)`).
- **Critical:** Fix `backend/app/models/__init__.py` (import all models so Alembic autogenerate works) and add a vector HNSW index migration + widen `AuditEvent.resource_id` to `VARCHAR(255)` + fix Neon `asyncpg` SSL handling.
- **Critical:** Fix `config.py` `sync_models` validator bug (don't clobber `LLM_MODEL` with default `GEMINI_MODEL`), fail startup if `SECRET_KEY` is default in production, and gate `seed_demo_accounts` behind explicit config.
- **High:** Fix `documents.py` upload `title` (`Form(None)`), stream file uploads with size cap + magic-byte checks, extract real PDF page numbers, fix DOCX table extraction, and store text in DB (or object storage) so Render reindex survives spin-down.
- **High:** Fix `chat/page.tsx` thumbs-down (`rating` mismatch with `ge=1, le=5`), add feedback upsert & IDOR ownership check in `api/chat.py`.
- **High:** Fix `tools/page.tsx` (remove unconditional mock overwrite, align tool names/schemas with backend `TOOL_REGISTRY` dynamically).
- **High:** Fix `eval_runner.py` `--mode live` `APP_ENV="test"` bug and align `evaluation_dataset_v1.json` with actual corpus documents.
- **Medium:** Fix `FakeEmbeddingProvider` NaN/Inf bug (use normalized integer/uniform hash floats instead of raw IEEE `struct.unpack`), fix `GeminiEmbeddingProvider` query `task_type="retrieval_query"`, fix `pipeline.py` refusal detection (`has_sufficient_evidence`) + invalid citation stripping + `active_prompt_ver` recording, fix `/ready` HTTP 503 status + error sanitization.

### 3. Complete (Partially Implemented Functionality)
- **Frontend-Backend Integration:** Wire `/dashboard` (Overview KPIs + real documents), `/dashboard/documents` (real status badges, real chunk counts, real Chunk Inspector endpoint), `/dashboard/retrieval` (surface real errors instead of fake `mockResults`, add threshold slider), `/dashboard/evaluations` (wire to real `/api/evaluations/*`, remove fake 96–100% charts), `/dashboard/users` (wire CRUD + working Edit Role + admin guard).
- **Conversation Experience:** Add conversation history sidebar + delete endpoint + multi-turn conversation memory window in `rag/pipeline.py` + SSE streaming end-to-end.
- **LangGraph Agent Integration:** Either wire `agents/graph.py` cleanly into `/api/chat` behind `AGENT_ORCHESTRATOR=langgraph` with LLM tool-calling, real `user_role` RBAC enforcement, real citation/hallucination guardrails, `ToolExecution` persistence, and `recursion_limit`, OR explicitly scope out agent routing if pure RAG is preferred.
- **API & Infrastructure Tests:** Add backend API integration tests for `/api/chat`, `/api/documents` (upload/list/delete), `/api/users`, `/api/evaluations`, `/health`/`/ready`, plus real PostgreSQL + `pgvector` CI service container tests and frontend lint/build CI verification.
- **Docker & Startup:** Add Alembic migration step + optional idempotent demo-document ingestion script at startup; pass `NEXT_PUBLIC_API_URL` build arg in `frontend/Dockerfile` and run as non-root user.
- **Responsive UI & Cold-Start UX:** Add mobile collapsible sidebar drawer and Render cold-start wake-up indicator.

### 4. Add (Essential Missing Functionality)
- **`GroqLLMProvider`** (`backend/app/services/llm.py`) with `GROQ_API_KEY`, `GROQ_MODEL`, `Retry-After` `429` handling, token budgeting, and independent `EMBEDDING_PROVIDER` selection.
- **`GET /api/documents/{id}/chunks`** endpoint (to power Chunk Inspection modal) and **`POST /api/evaluations/datasets`** + dataset seeding (to power real Evaluations UI).
- **Per-Tool RBAC Matrix & Document Access Levels** (`admin`, `knowledge_manager`, `employee` enforcement on `/api/tools/execute` and document visibility).
- **Render + Vercel + Neon Deployment Artifacts:** `render.yaml` (optional), updated `.env.example`, accurate `docs/DEPLOYMENT.md`, `docs/SECURITY.md`, and verified **live-model evaluation report** (`evals/reports/`).
- **Real Application Screenshots:** Capture and commit screenshots of the actual working UI after remediation.

### 5. Remove (Unnecessary, Dead, or Misleading Code/Dependencies)
- **Backend Dead Dependencies (`backend/requirements.txt`):** Remove unused `langchain`, `langchain-community`, `langchain-google-genai`, `passlib[bcrypt]`, `aiofiles`, duplicate `httpx` line, and either use or remove `tiktoken`. (Consider replacing runtime `scikit-learn` import during ingestion with stdlib validation to save ~102 MB RAM on Render.)
- **Frontend Dead Dependencies (`frontend/package.json`):** Remove unused `axios` (eliminates High `follow-redirects` CVE) and unused `@radix-ui/react-{dialog,dropdown-menu,tabs,toast}`.
- **Dead Code & Fake UI Fallbacks:** Remove unused prompts (`QUERY_REWRITE_PROMPT`, `SUMMARIZATION_PROMPT`, `TOOL_SELECTION_PROMPT` unless wired), dead `create_refresh_token` (unless refresh endpoint added), `tools/page.tsx` mock overwrite block, `evaluations/page.tsx` fabricated constants, `documents/page.tsx` fake `defaultDocs` & hardcoded ACME chunks, `retrieval/page.tsx` silent `mockResults`, `users/page.tsx` hardcoded users, and `seed.py` undocumented `admin@company.com` creation.
- **Misleading / Stale Docs & Placeholder Links:** Remove non-clickable `Pricing` span on landing page, remove legacy `0.960` claim in `docs/EVALUATION.md`, and reconcile `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/FINDINGS_REPORT.md`, and `README.md` with verified truth.

---

## J. Prioritized Final Implementation Roadmap

*(Based strictly on verified audit findings; do not begin until approved.)*

### Phase 1 — Critical Security, Dependency & Build Stabilization
- **Objective:** Unblock clean backend/frontend builds and eliminate all Critical/High security & crash defects.
- **Existing Functionality Affected:** `backend/requirements.txt`, `frontend/package.json`, `frontend/next.config.ts`, `backend/app/core/config.py`, `backend/app/core/security.py`, `backend/app/api/documents.py`, `backend/app/api/health.py`, `backend/app/db/seed.py`.
- **Required Changes:**
  1. Remove conflicting `langchain*` 0.3.9, `passlib`, `aiofiles`, duplicate `httpx`; migrate `python-jose` -> `PyJWT[crypto]` and `google-generativeai` -> `google-genai`.
  2. Upgrade `next` & `eslint-config-next` to `>=16.5.0`, remove unused `axios` & `@radix-ui/*`, fix Tailwind v4 PostCSS/Turbopack config so `next build` passes on Windows and Linux.
  3. Fix `DELETE /api/documents/{id}` (`delete(DocumentChunk)`), upload `title: Form(None)`, streaming size-capped uploads + magic-byte validation, and `/ready` HTTP 503 sanitized errors.
  4. Fix `config.py` `sync_models`, fail-fast on weak `SECRET_KEY` in production, guard `seed_demo_accounts` with `ENABLE_DEMO_SEED`, remove undocumented `admin@company.com` auto-creation, add `ALLOW_SELF_REGISTRATION` flag.
- **Dependencies:** None (must execute first).
- **Acceptance Criteria:** Clean virtualenv `pip install -r backend/requirements.txt` succeeds with `pip check` exit 0; `npm audit` reports `0 Critical / 0 High`; `npm run build`, `npm run lint`, and `npx tsc --noEmit` all exit 0; `DELETE /api/documents/{id}` succeeds with HTTP 204.
- **Verification Procedure:** Run clean `pip install` + `pip check`, `pytest`, `npm audit`, `npm run lint`, `npx tsc --noEmit`, `npm run build`, and new API test for upload + delete.

### Phase 2 — Database Schema, pgvector HNSW Indexing & Neon Readiness
- **Objective:** Ensure PostgreSQL + `pgvector` schema, migrations, and storage work reliably on Neon Free Tier and Render's ephemeral filesystem.
- **Existing Functionality Affected:** `backend/app/models/__init__.py`, `backend/app/models/document.py`, `backend/app/models/conversation.py`, `backend/migrations/`, `backend/app/db/session.py`, `backend/app/services/ingestion.py`.
- **Required Changes:**
  1. Export all ORM models in `backend/app/models/__init__.py`.
  2. Create Alembic revision `002` adding pgvector **HNSW** cosine index on `document_chunks.embedding`, widening `audit_events.resource_id` to `VARCHAR(255)`, adding missing `tool_executions.message_id` index, and adding `documents.raw_text` (or object storage reference) so reindexing never fails on Render ephemeral disk.
  3. Normalize Neon `DATABASE_URL` SSL query params for `asyncpg` vs `psycopg2` and tune pool limits for Neon PgBouncer (`pool_size=5`, `max_overflow=5`, `pool_recycle=300`).
  4. Fix PDF page-accurate chunking, DOCX table extraction, and decouple runtime ingestion from heavy `scikit-learn` import (saving ~102 MB RSS on Render).
  5. Add startup migration command (`alembic upgrade head`) + idempotent demo-document seeder script.
- **Dependencies:** Phase 1.
- **Acceptance Criteria:** `alembic upgrade head` runs cleanly against fresh PostgreSQL 16 + `pgvector` (or Neon dev branch); `EXPLAIN` confirms vector index usage; reindexing succeeds after clearing local `uploads/`; backend RSS stays `<150 MB`.
- **Verification Procedure:** Run `alembic upgrade head`, `alembic check`, PostgreSQL integration test suite (ingestion -> pgvector search -> reindex -> delete), and RSS memory benchmark.

### Phase 3 — Groq Free Tier LLM Integration & RAG Pipeline Hardening
- **Objective:** Add `GroqLLMProvider` while preserving Gemini and Bedrock as optional providers, pair with `google-genai` Gemini embeddings (768 dims), and fix RAG quality/memory bugs.
- **Existing Functionality Affected:** `backend/app/services/llm.py`, `backend/app/services/embedding.py`, `backend/app/rag/pipeline.py`, `backend/app/rag/retrieval.py`, `backend/app/rag/prompts.py`, `backend/app/api/chat.py`.
- **Required Changes:**
  1. Implement `GroqLLMProvider` (`AsyncGroq` / OpenAI-compatible client) with system/user message separation, `Retry-After` `429` handling, configurable `GROQ_MODEL`, and token-budget trimming (`CHUNK_SIZE=300`, `TOP_K=4`, `LLM_MAX_TOKENS=768`).
  2. Decouple `EMBEDDING_PROVIDER` (`gemini` via `google-genai` using `task_type="retrieval_query"` for queries vs `"retrieval_document"` for indexing) from `LLM_PROVIDER` (`groq|gemini|bedrock`); fix `FakeEmbeddingProvider` NaN/Inf bug.
  3. Add bounded conversation memory (last N turns from `messages` table), fix refusal detection (`has_sufficient_evidence=False` when LLM refuses), strip fabricated `[Source N]` citations, fix `active_prompt_ver` persistence, add optional SSE streaming, and fix feedback upsert + IDOR ownership check.
  4. Add `GET /api/documents/{id}/chunks`, `DELETE /api/conversations/{id}`, `GET /api/system/config` (non-sensitive active provider/model/index info), and per-tool RBAC in `api/tools.py` + `ToolExecution` persistence.
- **Dependencies:** Phase 2.
- **Acceptance Criteria:** Live RAG queries succeed end-to-end via Groq LLM + Gemini embeddings on PostgreSQL `pgvector`; multi-turn follow-up questions preserve context; fabricated citations are stripped; `429` rate limits degrade gracefully; Gemini and Bedrock remain selectable via env vars.
- **Verification Procedure:** Unit tests with mocked Groq/Gemini/Bedrock clients + live smoke test with real Groq & Gemini free-tier keys + check `citations` and `audit_events` rows in DB.

### Phase 4 — LangGraph Agent Wiring & Evaluation Framework Remediation
- **Objective:** Connect `agents/graph.py` cleanly (with real tool calling, RBAC, and guardrails) and establish genuine, reproducible live-model evaluation benchmarks.
- **Existing Functionality Affected:** `backend/app/agents/graph.py`, `backend/app/api/chat.py`, `backend/app/api/evaluations.py`, `evals/eval_runner.py`, `evals/datasets/evaluation_dataset_v1.json`.
- **Required Changes:**
  1. Wire `AGENT_ORCHESTRATOR=langgraph` in `api/chat.py` so LangGraph actually runs when enabled; replace keyword-only routing with structured tool-calling / schema extraction; enforce actual `user_role` RBAC in `tool_node`; upgrade `guardrail_node` to check citation validity, refusal compliance, and PII/secret patterns; add `recursion_limit` and `AuditEvent`/`ToolExecution` logging.
  2. Fix `eval_runner.py` `--mode live` (`APP_ENV` override bug) + support `--provider groq|gemini` + rate-limit pacing for Groq Free Tier TPM.
  3. Align `evaluation_dataset_v1.json` (or add the missing policy documents) so 100% of `answerable` questions correspond to actual indexed corpus documents.
  4. Add `POST /api/evaluations/datasets` + demo dataset seeding + per-question results endpoint (`GET /api/evaluations/{id}/results`) and compute real `avg_retrieval_precision`.
- **Dependencies:** Phase 3.
- **Acceptance Criteria:** Both `custom` and `langgraph` modes work through `/api/chat` with full node test coverage (`retrieve`, `tool_node`, `generate`, `guardrail`, `fallback`); live Groq+Gemini eval run executes cleanly and archives real measured metrics in `evals/reports/`.
- **Verification Procedure:** Run expanded `test_agent_graph.py` (with DB session, covering all 6 nodes) and `python evals/eval_runner.py --mode live --provider groq` (throttled within free tier).

### Phase 5 — Frontend Real API Wiring, UX Polish & Mock Elimination
- **Objective:** Eliminate all fabricated UI data, wire every dashboard view to real backend endpoints, and make the UI mobile-responsive and cold-start resilient.
- **Existing Functionality Affected:** All `frontend/app/dashboard/**/*.tsx`, `frontend/components/{Header,Sidebar}.tsx`, `frontend/app/page.tsx`, `frontend/lib/{api,auth-store}.ts`.
- **Required Changes:**
  1. Wire `/dashboard` (real doc counts, real recent docs, real latest eval metrics), `/dashboard/documents` (real statuses, error messages, real Chunk Inspector via `GET /api/documents/{id}/chunks`, remove `defaultDocs`), `/dashboard/retrieval` (render real error alerts, remove silent `mockResults`, add threshold slider).
  2. Wire `/dashboard/tools` dynamically to `/api/tools/available` + real `/api/tools/execute` output (delete mock overwrite & wrong tool names).
  3. Wire `/dashboard/evaluations` to real `/api/evaluations/*` runs and datasets (delete fake `96%`–`100%` constants & `setTimeout`).
  4. Wire `/dashboard/users` to real `/api/users/*` CRUD with working Edit Role / active toggle modal and admin route guard.
  5. Upgrade `/dashboard/chat`: add conversation history sidebar, fix thumbs-down rating, render real backend config from `/api/system/config`, render Markdown safely, and support streaming if enabled.
  6. Add 401 auto-logout in `lib/api.ts`, `/api/auth/me` session check in `DashboardLayout`, responsive mobile sidebar drawer, Render cold-start wake-up banner, and remove unused ESLint warnings + dead landing-page spans.
- **Dependencies:** Phases 1, 3, 4.
- **Acceptance Criteria:** Zero mock fallbacks or fabricated metrics remain in frontend code; `npm run lint` passes with `0 errors, 0 warnings`; `npx tsc --noEmit` and `npm run build` pass; every UI button executes a real backend operation.
- **Verification Procedure:** Full end-to-end browser verification across Admin, Knowledge Manager, and Employee roles (login, upload, chunk inspect, search, chat + history + feedback, tools, evaluations, user admin) + mobile viewport check.

### Phase 6 — CI/CD Hardening, Documentation Alignment & Free-Tier Deployment Prep
- **Objective:** Achieve automated test/lint/build verification in CI, align all documentation with verified reality, and prepare zero-cost live deployment (Vercel + Render + Neon + Groq).
- **Existing Functionality Affected:** `.github/workflows/ci.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `README.md`, `docs/*.md`.
- **Required Changes:**
  1. Upgrade CI (`.github/workflows/ci.yml`): add PostgreSQL `pgvector` service container integration tests, add `ruff` linting, add `npm run lint` + `npx tsc --noEmit` in `frontend-build`, build both backend & frontend Docker images, and add dependency vulnerability audit step.
  2. Fix `backend/Dockerfile` (entrypoint running migrations, include validation module) and `frontend/Dockerfile` (`ARG NEXT_PUBLIC_API_URL`, non-root `USER node`); sync `docker-compose.yml` & `.env.example`.
  3. Rewrite `README.md`, `docs/ARCHITECTURE.md`, `docs/API.md`, `docs/DEPLOYMENT.md`, `docs/EVALUATION.md`, and add `docs/SECURITY.md` strictly matching verified code, live evaluation artifacts, and real UI screenshots.
  4. Verify Render + Vercel + Neon + Groq deployment configuration checklist before any cloud provisioning.
- **Dependencies:** Phases 1–5.
- **Acceptance Criteria:** All CI jobs pass green on GitHub Actions; Docker Compose boots cleanly from scratch on an empty database; zero documentation claims contradict source code; live deployment readiness checklist is 100% satisfied.
- **Verification Procedure:** Run `docker compose up --build` on a fresh volume and run full smoke tests against `http://localhost:3000` and `http://localhost:8000`; verify green CI run and zero doc-code discrepancies.

---

*Audit completed cleanly with zero modifications to application source code, tests, or tracked configuration files. Awaiting user instructions before beginning implementation.*
