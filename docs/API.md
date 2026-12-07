# EKIA REST & Streaming API Reference

Interactive OpenAPI/Swagger documentation is available at `/docs` on any running backend instance.

## Authentication & System Health

| Method | Endpoint | Auth / Role | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | Liveness check (`200 OK`) |
| `GET` | `/ready` | Public | Database connectivity readiness probe (`200` or `503`) |
| `GET` | `/api/system/status` | Public | Active LLM provider/model, embedding config, DB/vector index, demo flags |
| `POST` | `/api/auth/demo-session` | Public (`10/min`) | Issues an isolated, read-only `demo` JWT session (preloaded with public sample docs) |
| `POST` | `/api/auth/login` | Public (`10/min`) | Authenticates user and returns `access_token` + `refresh_token` |
| `POST` | `/api/auth/register` | Public (`5/min`) | Self-registers a standard `employee` account (when `ALLOW_SELF_REGISTRATION=true`) |
| `POST` | `/api/auth/refresh` | Public (`20/min`) | Exchanges a valid refresh token for a fresh access token |
| `GET` | `/api/auth/me` | Authenticated | Returns current authenticated user profile |
| `POST` | `/api/auth/logout` | Authenticated | Logs audit event and signals client session termination |

## Knowledge Base & Document Ingestion

| Method | Endpoint | Auth / Role | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/documents/` | Authenticated | Lists documents permitted by caller's ACL clearance (`public`..`restricted`) |
| `POST` | `/api/documents/upload` | KM / Admin (`20/min`) | Streaming multipart upload (PDF, DOCX, TXT, MD, CSV; max 10 MB) with magic-byte check |
| `GET` | `/api/documents/{id}` | Authenticated (ACL) | Returns document metadata (`403` if outside role clearance) |
| `GET` | `/api/documents/{id}/chunks` | Authenticated (ACL) | Returns paginated real indexed chunks (`content`, `page_number`, `section_title`, `token_count`) |
| `POST` | `/api/documents/{id}/reindex` | KM / Admin | Re-chunks and re-embeds document using local file or persistent DB `raw_text` |
| `DELETE` | `/api/documents/{id}` | KM / Admin | Soft-deletes document, hard-deletes all chunks/embeddings, deletes local artifact |

## Conversational RAG & Hybrid Retrieval

| Method | Endpoint | Auth / Role | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/chat` | Authenticated (`30/min`) | Runs LangGraph orchestrator (or custom RAG), returns grounded answer, verified citations, node trace, and HITL status |
| `POST` | `/api/chat/stream` | Authenticated (`30/min`) | Streams real-time tokens via Server-Sent Events (`text/event-stream`), followed by persisted citations |
| `GET` | `/api/conversations` | Authenticated | Paginated list of caller's conversations |
| `GET` | `/api/conversations/{id}` | Owner | Full conversation history with eager-loaded citations |
| `DELETE` | `/api/conversations/{id}` | Owner | Deletes conversation and cascades messages, citations, and feedback |
| `POST` | `/api/feedback` | Owner | Upserts 1–5 rating and optional comment on an assistant message |
| `POST` | `/api/retrieval/search` | Authenticated (`60/min`) | Permission-aware Hybrid RRF (`pgvector` HNSW + GIN FTS) or dense vector search |

## LangGraph Agent Workflows, HITL Approvals & Tools

| Method | Endpoint | Auth / Role | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/agents/workflows` | Authenticated | Returns LangGraph StateGraph node topology and workflow modes |
| `POST` | `/api/agents/run` | Authenticated (`20/min`) | Executes LangGraph workflow directly (`auto`, `rag_qa`, `policy_compare`, `support_action`) |
| `GET` | `/api/agents/approvals` | Authenticated | Lists HITL approval requests (scoped to caller or all for Admin/KM) |
| `POST` | `/api/agents/approvals/{id}/approve` | Non-Demo | Approves pending HITL action, executes confirmed tool, persists `ToolExecution` & `AuditEvent` |
| `POST` | `/api/agents/approvals/{id}/reject` | Non-Demo | Rejects pending HITL action without execution |
| `GET` | `/api/agents/history` | Authenticated | Persistent `ToolExecution` audit history |
| `GET` | `/api/tools/available` | Authenticated | Dynamic catalog of allowlisted tools, JSON schemas, and RBAC permission flags |
| `POST` | `/api/tools/execute` | Authenticated (`60/min`) | Executes allowlisted tool with RBAC (`403` on denial), Pydantic validation, and audit logging |

## Evaluations & Administration

| Method | Endpoint | Auth / Role | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/evaluations/datasets` | Authenticated | Lists persisted benchmark datasets |
| `POST` | `/api/evaluations/datasets` | KM / Admin | Creates a new evaluation dataset with questions |
| `GET` | `/api/evaluations/` | Authenticated | Lists evaluation runs with real measured aggregate metrics |
| `POST` | `/api/evaluations/run` | KM / Admin (`10/min`) | Triggers an empirical evaluation run against the live RAG pipeline |
| `GET` | `/api/evaluations/{id}` | Authenticated | Gets evaluation run status and aggregate metrics |
| `GET` | `/api/evaluations/{id}/results` | Authenticated | Returns per-question generated answers and scores |
| `GET` | `/api/admin/metrics` | Authenticated | Live operational telemetry (documents, chunks, daily quota usage, latest eval) |
| `GET` | `/api/admin/audit-logs` | Admin | Paginated, filterable security audit log viewer |
| `GET/POST/PATCH/DELETE` | `/api/users/` | Admin | Enterprise user & role lifecycle management with self-lockout protection |
