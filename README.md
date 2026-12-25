# CreatorIQ — Connected Creator Analytics, Campaign & AI Growth Platform

**Live App:** https://creatoriq-eight.vercel.app

CreatorIQ is a multi-role SaaS platform connecting **Creators**, **Talent Agencies**, **Marketing Teams**, and **Administrators** in one auditable workflow: brands launch campaigns and invite creators (directly or via accepted agencies), creators accept invites and link published social posts, campaign performance is computed from real post analytics, and settled payouts automatically create creator revenue ledger entries—backed by FastAPI, PostgreSQL + `pgvector`, Redis/Celery, React/Vite, and a role-aware Gemini AI Copilot.

---

## Architecture

```text
React 18 (Vite + Recharts, 360px Mobile Drawer)
   └──▶ FastAPI (/api/v1/*, X-Request-ID, Rate Limits)
           ├──▶ PostgreSQL 16 + pgvector (Alembic 0001–0007, HNSW cosine index)
           ├──▶ Redis (Analytics Cache, OAuth Nonces, Rate Limits, Celery Broker)
           ├──▶ Celery Worker & Beat (Background RAG Indexing, 6h YouTube Sync, Demo Reset)
           └──▶ AI Layer (Gemini models.list Discovery, Batch Embeddings, Role-Aware Agent, Auth'd FastMCP)
```

---

## Roles & Connected Workflow

1. **Marketing Team (`marketing_team`):** Publicly registers (starts `is_verified=false` until Admin approves; unverified accounts can browse but cannot invite). Verified accounts create `Campaign`s, invite `Creator`s directly or via accepted `Agency` links, track live `PostAnalytics` performance, and mark `CampaignPayout`s paid—which automatically creates a `RevenueEntry` and notifies the creator.
2. **Creator (`creator`):** Connects YouTube/Instagram/LinkedIn, views **Invitations & Agency Requests** (`/invitations`), accepts/declines campaign invites, links published posts to accepted campaigns, and approves/revokes agency link requests with granular `visibility_scopes` (`analytics`, `campaigns`, `revenue`).
3. **Talent Agency (`agency`):** Sends consent-based link requests to creators (`/agency/roster`). Only sees analytics, campaigns, and settled revenue for creators who accepted.
4. **Administrator (`admin`):** Manages users & verifies marketing/agency accounts (`/admin/users`), moderates campaigns/posts, inspects immutable `AuditLog` entries, and monitors AI/RAG & sync health (`/admin/governance`, `/api/v1/ai/health`).

---

## RAG Design & Evaluation

- **Single-Model Vector Store:** `content_embeddings` stores `embedding_model` per row with an HNSW cosine index (`0006_ai_rag_hardening`). When `LLM_API_KEY` is configured, indexing batches chunks via Gemini `:batchEmbedContents` (`gemini-embedding-001`, 384-dim) and fails the job on provider errors instead of mixing Gemini and local hash vectors. Without an API key, it falls back to deterministic `local-hash-384` feature hashing.
- **Hybrid SQL + Vector Agent:** The Growth Agent chooses explicitly between `query_content_analytics_sql` (for rankings and aggregates) and `search_creator_content_rag` (for semantic search across posts, transcripts, and comments).
- **Model Discovery & Source Labels:** `discover_gemini_models()` caches `models.list` results for 1h, filters `thought: true` parts, logs errors to `last_error`, and returns source fields (`source`, `summary_source`, `insights_source`) so callers can tell LLM output apart from formula or fallback text.
- **Evaluation (`backend/scripts/eval_rag.py`):**
  - Runs 15 offline smoke-test queries over 6 sample documents when Postgres isn't available. Because `local-hash-384` is lexical/trigram hashing, those checks only verify pipeline wiring—not true semantic synonym recall, which requires a live `LLM_API_KEY` (`gemini-embedding-001`).

---

## Security Notes

- Passwords hashed with `bcrypt`; JWTs signed with `HS256` (`SECRET_KEY` enforced >= 32 chars in production).
- Object-level authorization enforced across campaigns, invites, payouts, posts, revenue, notifications, and consent-based agency links.
- OAuth tokens are encrypted at rest with Fernet (`TOKEN_ENCRYPTION_KEY` required in production, including Vercel).
- LinkedIn OAuth uses a short-lived Redis nonce (`state`) instead of passing session JWTs in URLs.
- MCP server (`app.ai.mcp.server`) requires a valid JWT (`auth_token` or `CREATORIQ_MCP_TOKEN`); raw `user_id` parameters are not accepted.
- Demo accounts (`@creatoriq.com`, `Demo@1234`) are badged on `/login`, protected against password/deactivation changes, and reset daily via Celery Beat.

---

## Environment Variables

Copy `.env.example` (or `backend/.env.example`) to `backend/.env`:

| Variable | Required | Description |
|---|---|---|
| `DATABASE_URL` | Yes | PostgreSQL + `pgvector` URL (`postgresql+psycopg2://...`) |
| `SECRET_KEY` | Yes | Strong random secret (32+ chars in production) |
| `TOKEN_ENCRYPTION_KEY` | Prod | Fernet key for encrypting stored OAuth tokens |
| `REDIS_URL` | Optional | Redis URL for cache, rate limits, OAuth state & Celery |
| `FRONTEND_ORIGIN` | Yes | Allowed CORS origin(s), e.g. `http://localhost:5173` |
| `SEED_DEMO_USERS` | Optional | `true` to seed 4 demo accounts (`Demo@1234`) |
| `LLM_API_KEY` | Optional | Google Gemini API key for chat & `gemini-embedding-001` |
| `LLM_MODEL` | Optional | Primary Gemini chat model (default `gemini-2.5-flash`) |
| `YOUTUBE_API_KEY` | Optional | YouTube Data API v3 key for live channel & comment sync |
| `RAPIDAPI_KEY` | Optional | RapidAPI key for Instagram profile sync |
| `LINKEDIN_CLIENT_ID` / `SECRET` | Optional | LinkedIn OAuth credentials |

---

## Local Setup & Test Commands

```bash
# 1. Start PostgreSQL (pgvector) & Redis
docker compose up -d postgres redis

# 2. Backend virtual env, migrations & server
cd backend
python -m venv venv
# Windows: venv\Scripts\activate   |   macOS/Linux: source venv/bin/activate
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn app.main:app --reload

# 3. Frontend
cd frontend
npm install
npm run dev
```

### Testing & Linting
- **Backend tests:** `cd backend && pytest -v` (requires PostgreSQL `pgvector` on `localhost:5433` for DB fixtures)
- **Backend lint:** `cd backend && ruff check app tests`
- **RAG evaluation:** `cd backend && python -m scripts.eval_rag`
- **Frontend unit tests:** `cd frontend && npm test`
- **Frontend build:** `cd frontend && npm run build`
- **Playwright E2E:** `cd frontend && npx playwright test e2e/cross_role_flow.spec.js` (requires running backend + frontend)

---

## Known Limitations
- The Instagram basic RapidAPI endpoint syncs profile followers and media count only; post-level views are not fabricated.
- Audience demographics are labelled as sample data because platform Analytics OAuth isn't wired up yet.
- Follower growth charts only plot real recorded daily snapshots (no synthetic backfill).
- Full PostgreSQL integration tests and Playwright E2E require Docker/PostgreSQL (`pgvector`) and Redis running locally or in CI.
