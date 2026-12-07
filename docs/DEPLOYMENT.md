# EKIA — Zero-Cost Free-Tier Cloud & Local Deployment Guide

This guide documents EKIA's verified **$0/month free-tier production architecture** (Vercel Hobby + Render Free Web Service + Neon PostgreSQL 16 Free + Groq Free Tier) alongside local Docker Compose deployment.

---

## 1. Zero-Cost Cloud Architecture ($0/month)

| Layer | Provider & Plan | Free-Tier Limits & Safeguards |
| :--- | :--- | :--- |
| **Frontend UI** | **Vercel Hobby** (Next.js 16) | Global CDN, automatic HTTPS, GitHub preview & production deploys |
| **Backend API** | **Render Free Web Service** (FastAPI + LangGraph) | 512 MB RAM (121.05 MB startup / 150.07 MB peak RSS under realistic load), 1 Uvicorn worker, auto-sleep after 15m idle, auto-runs `alembic upgrade head` on start |
| **Database & Vectors** | **Neon PostgreSQL 16 + `pgvector`** (Free) | 0.5 GB storage, 100 CU-hours/mo, scale-to-zero, HNSW cosine index + GIN full-text index, persistent document `raw_text` surviving Render ephemeral disk wipes |
| **Primary LLM** | **Groq Cloud Free Tier** | `openai/gpt-oss-120b` primary + `qwen/qwen3.8-27b` automatic 429 fallback (1,000 RPD / 8,000 TPM per model), DB-backed daily request/token quota caps |
| **Embeddings** | **Decoupled 0 MB Local ML RAM** | Google Gemini Free Tier dense neural embeddings (`gemini-embedding-001`, 768d) if `GOOGLE_API_KEY` set, Hugging Face Inference API dense neural embeddings (`BAAI/bge-base-en-v1.5`) if `HF_API_TOKEN` set, or built-in deterministic 768-dim signed BLAKE2b n-gram feature hashing (`LocalHashedSemanticProvider`, local lexical/subword fallback — not dense neural) |
| **CI/CD** | **GitHub Actions** (Public Repo) | Unlimited free CI minutes running Ruff, Pytest, PostgreSQL 16 + pgvector migration checks, Vitest, ESLint, Next.js build, and Docker validation |

---

## 2. Step-by-Step Free-Tier Deployment

### Step 1: Provision Neon PostgreSQL 16 + `pgvector`
1. Create a free PostgreSQL 16 project at [neon.tech](https://neon.tech) (region: `aws-us-east-1`).
2. Copy both connection strings:
   - **Pooled URI (`-pooler`)** → `DATABASE_URL` (`postgresql+asyncpg://...`)
   - **Direct URI** → `SYNC_DATABASE_URL` (`postgresql+psycopg2://...`) for Alembic migrations.

### Step 2: Create a Free Groq API Key
1. Sign in at [console.groq.com/keys](https://console.groq.com/keys) and create an API key (no credit card required).
2. Store it as `GROQ_API_KEY` on Render (never commit keys to Git).

### Step 3: Deploy Backend on Render Free Web Service
1. Connect the GitHub repository in [dashboard.render.com](https://dashboard.render.com) using the included [`render.yaml`](../render.yaml) Blueprint (or manual Web Service with `Root Directory: backend`).
2. Configure environment variables in Render Dashboard:
   - `APP_ENV=production`
   - `SECRET_KEY` (auto-generated random >= 32 chars)
   - `DATABASE_URL` (Neon pooled PostgreSQL URI)
   - `SYNC_DATABASE_URL` (Neon direct PostgreSQL URI)
   - `LLM_PROVIDER=groq`
   - `GROQ_API_KEY` (your Groq Free Tier key)
   - `GROQ_MODEL=openai/gpt-oss-120b`
   - `GROQ_FALLBACK_MODEL=qwen/qwen3.8-27b`
   - `GOOGLE_API_KEY` (Google AI Studio Free Tier key for dense neural `gemini-embedding-001` 768d embeddings)
   - `EMBEDDING_PROVIDER=auto` (resolves to `gemini` when `GOOGLE_API_KEY` is configured)
   - `AGENT_ORCHESTRATOR=langgraph`
   - `PUBLIC_DEMO_MODE=true`
   - `ENABLE_DEMO_SEED=true`
   - `DEMO_ADMIN_PASSWORD`, `DEMO_KM_PASSWORD`, `DEMO_EMPLOYEE_PASSWORD` (strong unique passwords)
   - `CORS_ORIGINS=https://<your-vercel-app>.vercel.app`
3. Start command (runs migrations automatically before booting FastAPI):
   ```bash
   alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1
   ```
4. Verify `GET https://<your-render-service>.onrender.com/health` and `/ready` return `200 OK`.

### Step 4: Deploy Frontend on Vercel Hobby
1. Import the GitHub repository in [vercel.com/new](https://vercel.com/new).
2. Set **Root Directory** to `frontend`.
3. Add Environment Variable:
   - `NEXT_PUBLIC_API_URL=https://<your-render-service>.onrender.com`
   - `NEXT_PUBLIC_APP_NAME=EKIA`
4. Deploy and update Render's `CORS_ORIGINS` to include the final Vercel production URL (`https://<your-app>.vercel.app`).

---

## 3. Local Development & Docker Compose

```bash
git clone https://github.com/kamalpraneeth/enterprise-knowledge-intelligence-assistant.git
cd enterprise-knowledge-intelligence-assistant
cp .env.example .env
# Add GROQ_API_KEY in .env
docker compose up --build -d
```

- Frontend: `http://localhost:3000`
- Backend API & Swagger Docs: `http://localhost:8000/docs`

---

## 4. Operational Notes & Free-Tier Cold Starts

- **Render Free Spin-Down**: After 15 minutes of inactivity, Render suspends the web container. The next request takes ~30–50 seconds to wake the service; EKIA's frontend API client (`frontend/lib/api.ts`) uses a 45–60s timeout and surfaces clear status indicators rather than crashing or falling back to mock data.
- **Persistent Uploads**: Uploaded document `raw_text` is persisted inside Neon PostgreSQL (`documents.raw_text`), ensuring re-indexing and citations remain intact across Render container restarts or redeploys.
- **Quota Protection**: Global (`800 req/day`, `180,000 tok/day`) and per-demo-session (`30 req/day`) limits are stored in PostgreSQL (`llm_usage_logs`) so free-tier Groq limits cannot be exhausted by abuse.
