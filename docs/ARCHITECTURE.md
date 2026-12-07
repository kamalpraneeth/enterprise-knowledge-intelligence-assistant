# EKIA System Architecture

> Every component, endpoint, table, and flow documented below is implemented and verified in the codebase.

## 1. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Client["Public / Enterprise Client"]
        Browser["Next.js 16 + React 19 + Tailwind CSS v4 (Vercel Hobby)"]
    end

    subgraph Backend["FastAPI Backend (Render Free Web Service, 121 MB startup / 150 MB peak RSS)"]
        API["REST & SSE API Routers (10 Routers)"]
        Auth["PyJWT Auth + Demo Sessions + Proxy-Aware Rate Limiter"]
        Quota["DB-Backed Daily Quota Enforcer"]
        Ingest["Ingestion Pipeline (PDF/DOCX/TXT/MD/CSV + Magic Bytes + Chunking)"]
        Hybrid["Permission-Aware Hybrid Retrieval (pgvector HNSW + GIN FTS + RRF)"]
        Graph["LangGraph Typed StateGraph Orchestrator (6 Nodes + HITL)"]
        Tools["Allowlisted RBAC Tool Registry (6 Tools)"]
        Eval["Empirical RAG Evaluation Harness"]
    end

    subgraph Data["Managed Data & AI Providers ($0/mo Free Tier)"]
        Neon["Neon PostgreSQL 16 + pgvector (HNSW + GIN Indexes)"]
        Groq["Groq Cloud API (openai/gpt-oss-120b + qwen/qwen3.8-27b fallback)"]
        Emb["Decoupled Embeddings (Gemini / HuggingFace / Local 768d Signed N-Gram)"]
    end

    Browser -->|HTTPS JSON / SSE| API
    API --> Auth --> Quota
    API --> Ingest --> Neon
    API --> Graph
    Graph --> Hybrid --> Neon
    Graph --> Tools --> Neon
    Graph --> Groq
    Ingest --> Emb
    Hybrid --> Emb
    API --> Eval --> Neon
```

## 2. Document Ingestion & Restart-Resilient Persistence Flow

```mermaid
sequenceDiagram
    participant KM as Knowledge Manager / Admin
    participant API as POST /api/documents/upload
    participant Val as Magic-Byte & Size Validator
    participant DB as Neon PostgreSQL 16
    participant Emb as Embedding Provider (768d)

    KM->>API: Upload PDF/DOCX/TXT/MD/CSV + title, category, access_level
    API->>Val: Stream 64 KB chunks (cap 10 MB) + verify signature & ZIP bounds
    Val-->>API: Validated bytes + SHA-256 hash
    API->>DB: Create Document (PENDING) + AuditEvent
    API-->>KM: 201 Created (triggers BackgroundTask)
    Note over API,DB: Background Ingestion Pipeline
    API->>API: Extract text (real PDF pages, DOCX tables, CSV rows)
    API->>API: Validate quality (pure-Python TF-IDF duplicate & noise checks)
    API->>DB: Persist full raw_text + content_hash (survives Render ephemeral disk reset)
    API->>API: Structure-aware section chunking (300w / 48w overlap)
    API->>Emb: Generate 768-dim normalized vectors
    API->>DB: Store DocumentChunk rows (pgvector HNSW + GIN FTS) -> INDEXED
```

## 3. Permission-Aware Hybrid RAG Inference Flow

```mermaid
flowchart LR
    Q["User Question"] --> Guard["Prompt-Injection & Policy Override Pre-Check"]
    Guard -->|Blocked| Refusal["Safe Insufficient-Evidence Refusal"]
    Guard -->|Clean| Mem["Load Multi-Turn History & Contextualize Follow-Up"]
    Mem --> Ret["Hybrid Retrieval (ACL Filtered by Role)"]
    subgraph RetEngine["PostgreSQL 16 Hybrid Engine"]
        Vec["pgvector HNSW Cosine Search"]
        FTS["PostgreSQL GIN ts_rank_cd FTS"]
        RRF["Reciprocal Rank Fusion (RRF) + Deduplication"]
        Vec --> RRF
        FTS --> RRF
    end
    Ret --> RetEngine
    RetEngine -->|0 Passages| Refusal
    RetEngine -->|Top-K Passages| LLM["Groq LLM (Primary + 429 Fallback)"]
    LLM --> CitVal["Citation Validator (Strips Out-of-Range Markers)"]
    CitVal --> Out["Grounded Answer + Verified Citations + Usage Log"]
```

## 4. Database Schema Overview (16 Tables on PostgreSQL 16 + pgvector)

| Table | Purpose | Key Indexes / Constraints |
| :--- | :--- | :--- |
| `users` | Accounts with roles (`admin`, `knowledge_manager`, `employee`, `demo`) | Unique `email` |
| `documents` | Document metadata, `access_level`, `category`, `raw_text`, `content_hash`, `is_demo` | `status`, `access_level`, `content_hash` |
| `document_chunks` | Structure-aware chunks with `vector(768)` embeddings & `embedding_model` | `ix_document_chunks_embedding_hnsw` (HNSW cosine), `ix_document_chunks_content_fts` (GIN `to_tsvector`) |
| `conversations` | User-scoped chat sessions | `user_id` FK |
| `messages` | User & assistant turns with latency, `model_used`, `prompt_version`, `has_sufficient_evidence` | `conversation_id` FK |
| `citations` | Verified chunk citations mapped to each assistant message | `message_id`, `document_id`, `chunk_id` |
| `user_feedback` | 1–5 ratings & comments per message (upserted, owner-verified) | `message_id`, `user_id` |
| `tool_executions` | Persistent log of every tool invocation, duration, args, output | `user_id`, `tool_name`, `created_at` |
| `agent_approvals` | Human-in-the-Loop (HITL) approval queue (`pending`, `approved`, `rejected`, `executed`) | `user_id`, `status`, `created_at` |
| `audit_events` | Immutable security audit trail (auth, RBAC denials, uploads, queries, HITL decisions) | `event_type`, `resource_id VARCHAR(255)`, `created_at` |
| `llm_usage_logs` | Persistent per-request provider, model, prompt/completion/total tokens & latency | `user_id`, `created_at` (enforces daily quotas) |
| `evaluation_datasets` | Named benchmark datasets | `created_at` |
| `evaluation_questions` | Benchmark items with reference answers, expected docs, question types | `dataset_id` FK |
| `evaluation_runs` | Empirical run aggregates (`avg_retrieval_precision`, `avg_answer_correctness`, `avg_citation_accuracy`, `avg_latency_ms`) | `dataset_id`, `created_at` |
| `evaluation_results` | Per-question generated outputs and scores | `run_id` FK |
| `alembic_version` | Schema migration history (`001_initial`, `002_ekia_v3_upgrades`) | Primary key `version_num` |
