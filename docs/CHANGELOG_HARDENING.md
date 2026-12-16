# CreatorIQ Hardening Changelog

## Phase 0 — Audit Only
- Created `docs/AUDIT.md` with Critical / High / Medium / Low findings across product, cross-role domain, security/privacy, AI/RAG, frontend UX/accessibility, and repo hygiene.

## Phase 1 — AI/RAG Correctness
1. **Single-model vector store guarantee (`alembic/versions/0006_ai_rag_hardening.py`, `app/models.py`, `app/ai/rag/embeddings.py`, `app/ai/rag/ingestion.py`, `app/ai/rag/retriever.py`):**
   - Added `embedding_model` and `updated_at` to `content_embeddings`, plus an HNSW cosine index (`ix_content_embeddings_embedding_hnsw`), and `description`/`transcript` columns on `posts` with reversible `upgrade()`/`downgrade()`.
   - Replaced silent per-call hash fallback with `embed_texts_strict()` and `embed_query_for_model()`, ensuring one embedding model per index/query and failing the whole index job on provider errors instead of mixing vector spaces.
2. **Richer documents & word-boundary chunking (`app/ai/rag/chunker.py`, `app/ai/rag/ingestion.py`):**
   - Embedded post title/caption, description, tags, and transcript while keeping numeric metrics (`views`, `likes`, `comments`, `shares`, `engagement_rate`) in `metadata_json` instead of prose.
   - Updated `chunk_text(chunk_size=600, overlap=80)` to only split long documents at word boundaries.
3. **Explicit SQL vs Vector Hybrid (`app/ai/rag/retriever.py`, `app/ai/agents/tools.py`, `app/ai/agents/growth_agent.py`):**
   - Removed substring keyword routing (`top`/`best`/`most`/`post`) from `retrieve_similar_chunks()`.
   - Added `query_content_analytics_sql` as an explicit agent tool alongside `search_creator_content_rag`.
4. **Background Celery indexing & polling (`app/models.py`, `app/workers/tasks.py`, `app/routers/ai.py`):**
   - Added `AiIndexJob` table + `index_creator_content_task` Celery task + `GET /api/v1/ai/index/{job_id}` polling endpoint, and batched Gemini embeddings via `:batchEmbedContents`.
5. **Gemini discovery, token limits, and `/api/v1/ai/health` (`app/ai/llm.py`, `app/routers/ai.py`):**
   - Added cached `models.list` discovery, raised default `maxOutputTokens` to `2048`, filtered `thought: true` parts, logged prompt blocks / thinking-only / HTTP errors to `last_error`, and added Admin-only `GET /api/v1/ai/health`.
   - Updated `POST /api/v1/ai/analyze-post/{post_id}` to request structured JSON `next_ideas` from Gemini and report `source` / `ideas_source` honestly.
6. **Evaluation & Tests (`scripts/eval_rag.py`, `tests/test_ai_phase1.py`):**
   - Added 15-case offline retrieval evaluation script and mocked-Gemini tests for discovery, thinking-only/blocked responses, strict embedding failure, `/ai/health`, job polling, and honest `analyze_post` source.

## Phase 2 — Domain Model: One Connected Platform
1. **Campaigns, Invites, Posts, Payouts & AuditLog (`alembic/versions/0007_connected_platform.py`, `app/models.py`, `app/routers/campaigns.py`, `app/services/audit.py`):**
   - Added `Campaign`, `CampaignInvite`, `CampaignPost`, `CampaignPayout`, and `AuditLog` with reversible Alembic migration `0007`.
   - Implemented full lifecycle: Marketing creates campaign -> invites creator (directly or via accepted agency) -> creator accepts/declines -> creator links published posts -> performance computed from real `PostAnalytics` -> payout marked paid automatically creates a `RevenueEntry` and notifies creator.
2. **Consent-Based Agency Linking (`app/routers/agencies.py`, `app/routers/creators.py`, `app/seed.py`):**
   - Replaced instant `POST /agencies/me/creators` linking with `status="requested"` + `visibility_scopes` (`analytics`, `campaigns`, `revenue`), creator accept/decline/revoke endpoints (`/creators/me/agency-requests`), and migrated existing links to `accepted`.
3. **Marketing Signup & Admin Verification/Moderation (`app/roles.py`, `app/routers/auth.py`, `app/routers/admin.py`):**
   - Enabled `marketing_team` signup (`is_verified=False` until admin approves; unverified accounts can browse but cannot invite).
   - Fixed LinkedIn OAuth `/linkedin/login` to require `CREATOR` auth and use a Redis nonce instead of raw session JWT in URL `state`.
   - Added admin campaign/post moderation, audit log viewer (`/admin/audit-logs`), and platform health (`/admin/health`) without exposing passwords or tokens.
4. **Removed Hardcoded KPIs (`app/routers/agencies.py`, `app/routers/analytics.py`):**
   - Computed real `Active Campaigns`, `Total Revenue`, `performance`, `growth`, `impressions`, and `days` window filtering.
5. **Role-Aware AI Copilot & MCP Auth (`app/ai/agents/tools.py`, `app/ai/agents/growth_agent.py`, `app/ai/mcp/server.py`):**
   - Scoped Copilot tools per role (`creator`, `agency`, `marketing_team`, `admin`) using authenticated token identity.
   - Secured MCP server tools with JWT validation (`auth_token` or `CREATORIQ_MCP_TOKEN`).

## Phase 3 — Frontend & UX
1. **Removed `ComingSoon.jsx` & Dead Nav/Buttons (`src/App.jsx`, `src/dashboard/data.js`, `src/dashboard/Sidebar.jsx`, `src/dashboard/Topbar.jsx`):**
   - Deleted `/m/:page` (`ComingSoon.jsx`), consolidated duplicate routes, removed fake `chevron` arrows, wired topbar quick-jump search, removed hardcoded notification dot, and replaced dead `Upgrade Plan` button with Copilot link.
2. **New Cross-Role Pages (`src/pages/CampaignsPage.jsx`, `src/pages/InvitationsPage.jsx`, `src/pages/AgencyRosterPage.jsx`, `src/pages/AdminGovernancePage.jsx`, `src/pages/AdminUsers.jsx`):**
   - Implemented full Campaign CRUD, creator invitations (with pending-verification banner), payout creation & `Mark Paid` -> `RevenueEntry` flow, creator invitations & agency consent inbox, agency roster requests, admin verification toggle, moderation, audit log viewer, and AI/platform health.
3. **Mobile 360px Drawer, Skeletons, Accessibility & Demo Login (`src/components/AppLayout.jsx`, `src/components/AIDrawer.jsx`, `src/dashboard/dashboard.css`, `src/styles.css`, `src/pages/Login.jsx`, `src/pages/Register.jsx`):**
   - Added responsive mobile slide-over sidebar drawer (`<= 860px`), loading skeletons, `.tone-teal`/`.tone-green`, improved placeholder contrast, `aria-modal` + Escape/backdrop close on `AIDrawer`, and removed `console.error` calls in `Widgets.jsx`.
   - Added one-click seeded demo login buttons (`Creator`, `Agency`, `Marketing`, `Admin`) on `Login.jsx` and `marketing_team` option on `Register.jsx`, plus backend demo-account password/deactivation protection and daily Celery Beat reset task.
4. **Tests (`frontend/package.json`, `src/__tests__/Phase3Flows.test.jsx`, `e2e/cross_role_flow.spec.js`):**
   - Added `"test": "vitest run"`, 4 new Vitest tests for Phase 3 flows, and Playwright E2E spec.

## Phase 4 — Polish, Docs & Release Readiness
1. **Dead Code & Stray Files Removed:**
   - Deleted stray root `neon.ts`, root `package.json`, and `package-lock.json`.
   - Removed dead `_resync_all()` / `_sync_loop()` from `backend/app/main.py` and dead `handleSync` / `handleInstagramSync` from `frontend/src/pages/Dashboard.jsx` (also fixed `handleLinkedInConnect` to call `/api/v1/auth/linkedin/login` without `?token=`).
2. **Observability & Readiness (`backend/app/main.py`):**
   - Added `X-Request-ID` middleware, structured request timing logs, safe global 500 JSON handler with `request_id`, and `GET /api/v1/ready` readiness probe.
3. **Linting & CI (`.github/workflows/ci.yml`, `backend/requirements-dev.txt`, `backend/pyproject.toml`):**
   - Added `ruff` config + CI lint step, `npm test` + `npm run build` in CI, and Playwright `e2e-tests` job.
4. **Documentation (`README.md`):**
   - Rewrote `README.md` to accurately reflect the connected cross-role domain, single-model RAG design, observed `15/15` offline eval score, security controls, and known limitations.



