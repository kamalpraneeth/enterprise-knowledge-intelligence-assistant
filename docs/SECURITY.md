# EKIA Security & Access Control Architecture

## 1. Authentication & Token Security

- **JWT Implementation**: Migrated from unmaintained `python-jose` to `PyJWT[crypto]` (`HS256`) with `sub`, `role`, `type` (`access` | `refresh`), `iat`, `exp`, and unique `jti` claims.
- **Password Hashing**: `bcrypt` via direct `bcrypt` C-binding (eliminated deprecated `passlib`).
- **Production Secret Guard**: Startup fails fast if `APP_ENV=production` and `SECRET_KEY` is missing, default, or `< 32` characters.
- **Public Demo Isolation**: `POST /api/auth/demo-session` creates an isolated ephemeral `demo` account with a short-lived access token (no refresh token, no admin/KM privileges exposed in the UI).

## 2. Role-Based Access Control (RBAC) & Document-Level ACLs

| Role | Document Clearance | Knowledge Chat & Hybrid Search | Upload / Reindex / Delete Docs | Trigger Evaluations | HITL Write Tools (`create_support_request`) | Users & Audit Admin |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **`demo`** | `public` only | Yes (30 req/day cap) | No (`403`) | View only | No (`403`) | No (`403`) |
| **`employee`** | `public`, `internal` | Yes | No (`403`) | View only | Yes (requires HITL approval) | No (`403`) |
| **`knowledge_manager`** | `public`, `internal`, `confidential` | Yes | Yes (non-demo deletes) | Yes | Yes (requires HITL approval) | No (`403`) |
| **`admin`** | `public`, `internal`, `confidential`, `restricted` | Yes | Yes | Yes | Yes (requires HITL approval) | Yes |

Document-level ACLs are enforced uniformly across:
- `GET /api/documents/`, `GET /api/documents/{id}`, `GET /api/documents/{id}/chunks`
- `POST /api/retrieval/search` (PostgreSQL SQL `WHERE d.access_level = ANY(:allowed_levels)`)
- `POST /api/chat`, `POST /api/chat/stream`, `POST /api/agents/run`
- Every read-only agent tool (`search_knowledge_base`, `get_document_metadata`, `lookup_policy_record`, `summarize_document`, `compare_policies`)

## 3. Input Validation, Upload Hardening & IDOR Protections

- **Streaming Upload Size Cap**: Uploaded files are read in 64 KB chunks and aborted immediately above `MAX_FILE_SIZE_MB` (10 MB) to prevent memory exhaustion on 512 MB containers.
- **Magic-Byte & Archive Validation**: Verifies `%PDF-` header for PDFs, `PK\x03\x04` + `word/document.xml` + 50 MB uncompressed zip-bomb guard for DOCX, and rejects null bytes in text uploads.
- **IDOR Prevention**: Conversations (`GET`/`DELETE /api/conversations/{id}`) and feedback (`POST /api/feedback`) strictly verify `Conversation.user_id == current_user.id`.
- **Self-Lockout Prevention**: Administrators cannot delete or demote their own active admin account.

## 4. Prompt-Injection, Citation & Cost Abuse Defenses

- **Pre-Retrieval Injection Filter**: Blocks instruction-override, credential-exfiltration, and privilege-escalation attempts before retrieval or LLM invocation.
- **Untrusted Context Sanitization**: Delimits passages and neutralizes embedded override strings inside retrieved documents.
- **Secret-Leak Output Guardrail**: Blocks accidental disclosure of API key prefixes (`gsk_`, `AIza`, private key headers) in the LangGraph `guardrail` node.
- **Proxy-Aware Rate Limiting + Persistent Daily Quotas**: `slowapi` extracts real client IP from `X-Forwarded-For` behind Render/Vercel proxies, paired with PostgreSQL `llm_usage_logs` daily request & token caps surviving restarts.
- **HTTP Security Headers**: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, and `Strict-Transport-Security` (in production) on both FastAPI and Next.js responses.
