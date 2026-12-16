# CreatorIQ — Phase 0 Adversarial & Full-Stack Audit

**Date:** 2026-12-15  
**Scope:** Full repository audit (`backend/`, `frontend/`, `database/`, `.github/`, root config/docs) — **Audit only, zero code changes.**  
**Baseline Checks Observed:**
- **Frontend (`npx vitest run`):** `5 passed (5)` in `src/__tests__/EmbeddedAI.test.jsx` (with React Router v7 future-flag warnings and Recharts `width(0)/height(0)` stderr warnings in jsdom). `npm test` fails because `"test"` is missing from `frontend/package.json` scripts.
- **Backend (`creatoriq/backend/venv/Scripts/pytest.exe -q creatoriq/backend/tests`):** `76` tests collected (`4 passed, 2 failed, 70 errors` — Postgres `localhost:5433/creatoriq_test` is not running locally, causing DB fixture setup errors).

---

## Executive Summary

CreatorIQ has a working authentication core, YouTube/Instagram sync scaffolding, a `pgvector` RAG pipeline, and a clean React shell, **but it fails a 30-minute senior-engineer / recruiter review** in four major ways:
1. **Broken Cross-Role Domain:** `Creator`, `Agency`, `Marketing Team`, and `Admin` barely connect. There is **no `Campaign` model** at all; Marketing and Agency "Campaigns" nav items point to `/content`, and KPIs return hardcoded `"0"`, `"₹0"`, `"—"`, or `[]`.
2. **Critical Security & Auth Flaws:** Any agency can unilaterally link **any** `creator_id` without creator consent (`POST /agencies/me/creators`), gaining read access to their profile (`GET /creators/{creator_id}`). The MCP server accepts arbitrary `user_id` with **zero authentication**. LinkedIn OAuth leaks the user's raw session JWT inside the `state` URL query parameter.
3. **Flawed AI/RAG Architecture:** `embed_text()` silently falls back per call between Gemini `gemini-embedding-001` and a local SHA-256 hash vector, **mixing incompatible vector spaces in `content_embeddings`**. `chunk_text(400)` rarely splits short post summaries. Retrieval uses brittle keyword matching (`"top"`, `"best"`, `"most"`, `"post"`). `analyze_post` returns hardcoded `next_ideas` templates even when `source="llm"`. `maxOutputTokens: 600` risks truncating thinking-model responses, and candidate model names (`gemini-3.8-flash`, `gemini-3.6-flash`) are unverified against `models.list`. Indexing runs synchronously inside web requests.
4. **Incomplete Frontend UX & Hygiene:** Mobile users (`<= 860px`) lose the sidebar completely with **no hamburger/drawer menu**. Multiple buttons/inputs are dead (`Upgrade Plan`, topbar search, 4 stubbed social platforms). Several pages lack loading skeletons, empty states, or error handling. Repo root contains stray Neon CLI scaffolding (`neon.ts`, root `package.json`), and `frontend/.env.production` is tracked in git.

---

## 1. Critical Findings

### C1. Agency Can Link Any Creator Without Consent (IDOR / Privacy Breach)
- **Location:** `backend/app/routers/agencies.py:168-182` (`POST /agencies/me/creators`), chained with `backend/app/routers/creators.py:58-70` (`GET /creators/{creator_id}`).
- **Why it matters:** An authenticated `agency` user can pass any integer `creator_id` and immediately create an `AgencyCreator` link without creator approval or invitation. Once linked, `GET /creators/{creator_id}` grants the agency read access to that creator's profile.
- **Proposed fix:** Replace direct linking with a consent-based workflow: `AgencyCreatorLink` with `status` (`requested` / `accepted` / `revoked`) and creator-controlled visibility scopes. Only the target creator can accept or revoke a request. Migrate existing `agency_creators` rows to `accepted`.

### C2. MCP Server Exposes All Creator Data Without Authentication
- **Location:** `backend/app/ai/mcp/server.py:11-37` (`get_channel_kpis`, `get_revenue_summary`, `search_creator_content_rag`, `calculate_sponsorship_rate`).
- **Why it matters:** Every MCP tool takes a raw `user_id: int` parameter and queries PostgreSQL directly with zero authentication, token validation, or tenant scoping. Any client connected to the MCP server can read any user's KPIs, revenue, and indexed content.
- **Proposed fix:** Require an authenticated token/API key or scoped session context in the MCP server (deriving `user_id` from a verified credential, or restricting it explicitly to a configured local single-tenant/service-key mode and documenting the boundary).

### C3. Mixed Vector Spaces in `content_embeddings` (Silent Per-Call Embedding Fallback)
- **Location:** `backend/app/ai/rag/embeddings.py:12-40`, `backend/app/ai/rag/ingestion.py:71, 102`, `backend/app/models.py:266-281`.
- **Why it matters:** `embed_text()` calls `embed_with_llm()`, and on *any* HTTP error, timeout, or missing key, silently falls back to a deterministic SHA-256 hash vector. If Gemini fails mid-index or on a subsequent query, `content_embeddings` ends up with **incompatible vector spaces in the same table**, making cosine similarity mathematically meaningless. Furthermore, `ContentEmbedding` has no `embedding_model` column to track which model produced each vector.
- **Proposed fix:** Add `embedding_model` (and index metadata) to `ContentEmbedding` via Alembic migration. Require one consistent embedding provider per index job: if the configured provider fails during indexing, fail the entire job with a clear error instead of mixing vectors, and re-index all user chunks whenever `embedding_model` changes.

### C4. No Campaign Domain Model & Disconnected Cross-Role Workflows
- **Location:** `backend/app/models.py:1-283`, `backend/app/routers/agencies.py:84-85, 140-141`, `backend/app/routers/analytics.py:432, 440-444`, `frontend/src/dashboard/data.js:19-28`.
- **Why it matters:** `Marketing Team` has no profile table and no `Campaign` model. The entire core SaaS loop (Marketing creates Campaign -> invites Creator/Agency -> Creator accepts & links posts -> Campaign performance computed -> Payout creates `RevenueEntry` -> Agency views accepted creators' campaigns/earnings) does not exist. Clicking "Campaigns" in the sidebar for both `agency` and `marketing_team` navigates to `/content` (`ContentAnalytics.jsx`).
- **Proposed fix:** Implement `Campaign`, `CampaignInvite`, `CampaignPost`, `CampaignPayout`, and `AuditLog` models, migrations, routers, and role-scoped frontend pages.

### C5. LinkedIn OAuth Leaks Session JWT in URL `state` & Unauthenticated Login Redirect
- **Location:** `backend/app/routers/auth.py:88-133` (`GET /auth/linkedin/login`, `GET /auth/linkedin/callback`).
- **Why it matters:** `/auth/linkedin/login` accepts a raw `token` query parameter with no `get_current_user` check and passes the user's actual Bearer JWT as the OAuth `state` parameter. That exposes the long-lived session JWT in browser history, server logs, and Referer headers, and lacks CSRF protection (no random nonce bound to the user). Additionally, `/auth/linkedin/callback` (`auth.py:115-120`) auto-creates a `Creator` row even for `agency`, `marketing_team`, or `admin` users.
- **Proposed fix:** Generate a short-lived, single-use random `state` nonce stored in Redis (mapped to `user_id` + expiry) via an authenticated `POST`/`GET` endpoint, validate and consume it on callback, and enforce creator role checks before creating `Creator` profiles.

### C6. Mobile Navigation Completely Broken (`<= 860px`)
- **Location:** `frontend/src/dashboard/dashboard.css:125`, `frontend/src/components/AppLayout.jsx`, `frontend/src/dashboard/Topbar.jsx`.
- **Why it matters:** At `max-width: 860px`, `.sb { display: none; }` hides the sidebar, and there is **no hamburger button, mobile drawer, or bottom nav**. On a 360px mobile viewport, a user is trapped on whichever route they landed on.
- **Proposed fix:** Add a responsive mobile drawer / slide-over sidebar toggled by a hamburger button in `Topbar.jsx` with `Escape` and backdrop close support.

---

## 2. High Findings

### H1. Unverified Gemini Model Names, Low Output Token Limit, and Opaque Failures
- **Location:** `backend/app/ai/llm.py:23-53, 64, 125` (`_chat_models`, `generate_ai_text`, `call_gemini_with_tools`).
- **Why it matters:**
  - Candidate list hardcodes `["gemini-3.8-flash", "gemini-3.6-flash", "gemini-2.5-flash"]` without verifying against Gemini's `models.list` endpoint; unverified models trigger 404s on every call before falling back.
  - `maxOutputTokens: 600` is dangerously low for Gemini 2.5+ thinking models (where reasoning tokens count against `maxOutputTokens`), causing empty or truncated replies.
  - `_post_generate_content` returns `None` on exhaustion and swallows the actual error reason from callers/health checks.
- **Proposed fix:** Discover valid models via `models.list` at startup (cached), configure primary/fallback via env, raise `maxOutputTokens` safely (e.g., 2048+), handle empty/blocked/thinking-only responses explicitly, and record the real failure reason for `/api/v1/ai/health`.

### H2. Brittle Keyword Routing in RAG Retrieval & Agent Fallback
- **Location:** `backend/app/ai/rag/retriever.py:41-53, 61-70`, `backend/app/ai/agents/growth_agent.py:121-135`.
- **Why it matters:** `retrieve_similar_chunks` intercepts any query containing substrings like `"top"`, `"best"`, `"most"`, `"post"`, `"view"` and forces `_sql_top_posts()`, ignoring semantic intent (e.g., *"which video has the best comments about pricing?"* gets routed to raw view-count SQL instead of comment vector search). Conversely, `growth_agent.py` relies on substring matching in fallback mode and has zero tools for `agency`, `marketing_team`, or `admin` roles.
- **Proposed fix:** Expose an explicit SQL aggregate/ranking tool alongside vector search so the LLM agent chooses the right tool, and build role-scoped tools for all four roles where authorization comes strictly from the authenticated token.

### H3. `analyze_post` Returns Hardcoded `next_ideas` Templates While Claiming `source="llm"`
- **Location:** `backend/app/routers/ai.py:153-165`.
- **Why it matters:** Even when Gemini succeeds (`llm_analysis` is truthy), `next_ideas` is always a hardcoded 3-item Python f-string list (`"Part 2: Deep Dive into..."`, `"Common Mistakes in..."`, `"2026 Checklist: Mastering..."`), yet the response sets `"source": "llm"`. That misleads users and recruiters into thinking those ideas are AI-generated.
- **Proposed fix:** Request structured `next_ideas` from the LLM (JSON/structured output) and only label `"source": "llm"` when both analysis and ideas come from the LLM; clearly label fallback templates.

### H4. Shallow Post Documents & Non-Splitting Chunker
- **Location:** `backend/app/ai/rag/ingestion.py:48-57`, `backend/app/ai/rag/chunker.py:4-10`.
- **Why it matters:** Post documents are short (~150-220 chars) strings of `"Views: X, Likes: Y, Engagement Rate: Z%"` + caption. `chunk_text(chunk_size=400)` almost never splits them, and embedding raw numbers degrades semantic search quality.
- **Proposed fix:** Build richer documents (caption, description/tags, transcript if available, top comments) with metrics stored in `metadata_json` rather than embedded as prose, and chunk only long documents (comments/transcripts).

### H5. Synchronous Heavy Operations Inside FastAPI Web Requests
- **Location:** `backend/app/routers/ai.py:52` (`POST /ai/index`), `backend/app/routers/analytics.py:103, 111, 136` (`POST /analytics/youtube/sync`, `POST /analytics/instagram/sync`), `backend/app/workers/tasks.py:15-39`.
- **Why it matters:** `POST /ai/index` fetches YouTube comments over HTTP and calls embedding APIs for every chunk synchronously in the request thread, risking request timeouts (especially on serverless/Vercel). Celery is configured (`celery_app.py`) with only 1 periodic task and is **never** `.delay()`-ed by any router.
- **Proposed fix:** Move RAG indexing (and optionally syncs) to a Celery background task with a status-polling endpoint, and batch embedding calls.

### H6. Hardcoded KPIs, Fake Zeros, and Synthetic Data Presented as Real
- **Location:**
  - `backend/app/routers/agencies.py:84-85, 117, 124, 140-141, 152` (`"Active Campaigns": "0"`, `"Total Revenue": "₹0"`, `"growth": "—"`)
  - `backend/app/routers/analytics.py:197, 377, 386-395, 432, 434, 440-444` (`est_revenue = views * 0.0028`, synthetic `-35/day` follower history, hardcoded `64.5%/35.5%` sample demographics, `"Active Campaigns": "0"`, `"Total Impressions"` reusing `total_views`)
  - `backend/app/services/instagram.py:105, 116, 134-161` (`total_views = media_count * 12500`, 4 fake `sample_posts`)
  - `backend/app/routers/revenue.py:37-57` & `notifications.py:14-29` (auto-seeding fake rows on `GET` for `@creatoriq.com`)
  - `frontend/src/dashboard/Widgets.jsx:16, 426` (hardcoded `83` USD->INR multiplier)
  - `frontend/src/pages/AudiencePage.jsx:47, 51` (hardcoded `"18:00 - 21:00"`, `"India"`, `48`)
- **Why it matters:** A recruiter inspecting network responses or DB rows immediately spots fake numbers (`12500`, `0.0028`, `0`, `"—"`) masquerading as live analytics.
- **Proposed fix:** Compute all KPIs from real DB tables (campaigns, payouts, posts, analytics). Clearly isolate demo data to seeded demo accounts via an explicit seed script, and return honest empty/null states rather than synthetic metrics for real users.

### H7. Wrong / Misleading Sidebar Routes & Duplicate Pages
- **Location:** `frontend/src/dashboard/data.js:13-34`, `frontend/src/App.jsx:55-65`.
- **Why it matters:**
  - `creator` & `marketing_team`: `Content` (`/content`) and `Analytics` (`/analytics`) render the exact same `ContentAnalytics.jsx`.
  - `agency`: `Creators` -> `/audience` (`AudiencePage.jsx`), `Campaigns` -> `/content`, `Content Library` -> `/content`.
  - `marketing_team`: `Campaigns` -> `/content`.
  - `admin`: `Content Moderation` -> `/content`, `Platform Integrations` -> `/social-accounts`, `Activity Logs` -> `/notifications`, `System Settings` & `Account Settings` -> `/settings` (both highlight simultaneously).
  - Several items have `chevron: true` (`data.js:16-17, 21, 26`) with no submenu.
- **Proposed fix:** Build dedicated role-appropriate pages (Campaigns, Invitations, Agency Roster/Requests, Admin Moderation/Audit/Health) and remove or consolidate duplicate/misleading nav links.

### H8. Missing Rate Limiting on Sensitive Auth/Account/Sync Endpoints & Proxy IP Blindness
- **Location:** `backend/app/routers/auth.py:32` (`/register`), `backend/app/routers/account.py:27, 42` (`/change-password`, `/deactivate`), `backend/app/routers/analytics.py:93, 128` (sync endpoints), `backend/app/core/rate_limit.py:63-65`.
- **Why it matters:** Account takeover/brute-force on `change-password`/`deactivate`, spam signups on `/register`, and YouTube/RapidAPI quota exhaustion via unthrottled sync endpoints. Also `rate_limit` uses `request.client.host`, which behind Vercel/Nginx proxies collapses all users to a single proxy IP unless `X-Forwarded-For` is handled safely.
- **Proposed fix:** Add `rate_limit` dependencies to `/register`, `/change-password`, `/deactivate`, `/reports/export`, and sync endpoints; extract client IP safely when behind trusted proxies.

### H9. No `marketing_team` Signup Flow & No Demo One-Click Login
- **Location:** `backend/app/roles.py:17` (`SIGNUP_ROLES = (CREATOR, AGENCY)`), `frontend/src/pages/Register.jsx:9-12`, `frontend/src/pages/Login.jsx:1-61`.
- **Why it matters:** Marketing teams cannot sign up (even with pending admin verification), and recruiters visiting `/login` have to guess or manually type demo credentials instead of clicking a one-click demo button per role.
- **Proposed fix:** Allow `marketing_team` signup with an admin verification flag (unverified accounts can browse but not invite), and add one-click "Try demo as Creator / Agency / Marketing / Admin" buttons on `Login.jsx` backed by seeded, clearly badged, resettable demo accounts.

---

## 3. Medium Findings

### M1. Missing `pgvector` Index on `content_embeddings.embedding`
- **Location:** `backend/alembic/versions/0004_revenue_notifications_pgvector.py:54-65`.
- **Why it matters:** Cosine similarity queries perform sequential scans across the table as embeddings grow.
- **Proposed fix:** Add an HNSW (or IVFFlat) vector index in an Alembic migration with matching `downgrade()`.

### M2. `analytics/marketing/overview` Ignores `days` Parameter & Reuses `views` as `impressions`
- **Location:** `backend/app/routers/analytics.py:407, 434`.
- **Why it matters:** `days: int = Query(30, ge=1, le=3650)` is accepted and validated but never used in the query; `"Total Impressions"` displays `total_views` instead of `PostAnalytics.impressions`.
- **Proposed fix:** Filter posts/analytics by `days` (or compute campaign performance over the window) and report real `impressions` or label the metric accurately.

### M3. `posts/compare` Silently Drops >2 Post IDs
- **Location:** `backend/app/routers/analytics.py:250-287`.
- **Why it matters:** Accepts `post_ids` list but only compares `compared[0]` and `compared[1]`.
- **Proposed fix:** Return comparison metrics across all requested valid post IDs (up to a reasonable cap, e.g. 5).

### M4. Frontend Dead Buttons, Unused Handlers, and Missing Loading/Empty/Error States
- **Location:**
  - Dead UI: `frontend/src/dashboard/Sidebar.jsx:38` (`Upgrade Plan` button has no `onClick`), `frontend/src/dashboard/Topbar.jsx:16` (search input has no handler), `frontend/src/dashboard/Topbar.jsx:38` (notification dot always shown), `frontend/src/pages/SocialAccounts.jsx:58-61` (4 stubbed platforms with no action).
  - Dead code: `frontend/src/pages/Dashboard.jsx:76-107` (`handleSync`, `handleInstagramSync` never called).
  - Blank loading: `frontend/src/App.jsx:23, 33` (`if (loading) return null;`).
  - Missing empty states: `NotificationsPage.jsx:52-67`, `RevenuePage.jsx:162-172`, `AudiencePage.jsx:58-68`.
  - Silent catches / `console.error`: `Widgets.jsx:83, 143, 217, 225, 364, 421`, `AIGrowthBrief.jsx:13`, `Profile.jsx:60`, `SocialAccounts.jsx:19`, `NotificationsPage.jsx:25-34` (unhandled rejections).
  - Blob error parsing: `ReportsPage.jsx:15, 25` (`responseType: "blob"` hides JSON error detail).
- **Proposed fix:** Remove or wire dead UI/handlers, add loading skeletons, CTA empty states, and user-facing error banners across all pages.

### M5. Frontend Accessibility & CSS Defects
- **Location:**
  - `frontend/src/components/AIDrawer.jsx:42` (`role="dialog"` missing `aria-modal="true"`, Escape key handler, focus management).
  - Placeholder-only inputs without `<label>`/`aria-label`: `AIDrawer.jsx:79-83`, `AICopilot.jsx:232-241`, `ContentAnalytics.jsx:86, 116, 120, 138`, `RevenuePage.jsx:126-146`, `SocialAccounts.jsx:83, 99`, `Widgets.jsx:250, 258`.
  - Low placeholder contrast (`#a3a7bc` on `#fff`) in `frontend/src/styles.css:50`.
  - Undefined CSS classes `tone-teal` and `tone-green` used in `Widgets.jsx:46, 49` (missing in `dashboard.css:66-71`).
  - Duplicate `.card` (`dashboard.css:54, 221`) and `.users-table` (`dashboard.css:146, 199`) rules; `SocialAccounts.jsx:82, 98` flex forms lack `flexWrap: "wrap"` for 360px.
- **Proposed fix:** Standardize design tokens, fix undefined/duplicate CSS rules, add labels/ARIA attributes, and verify 360px layout + keyboard navigation.

### M6. User-Supplied `api_key` Interpolated Into YouTube URLs & No Password Reset
- **Location:** `backend/app/routers/analytics.py:90, 103`, `backend/app/services/youtube.py:140, 225`, `backend/app/routers/auth.py`.
- **Why it matters:** Passing raw `api_key` into URL strings without URL-encoding or strict format validation risks query-string injection; meanwhile there is no password-reset flow, and `change-password` does not invalidate active 60-min JWTs.
- **Proposed fix:** URL-encode query params (`urllib.parse.urlencode`) and consider a token-version / `password_changed_at` check in `get_current_user`.

### M7. CI & Linting Gaps
- **Location:** `.github/workflows/ci.yml:13-82`, `frontend/package.json:6-10`, `backend/requirements-dev.txt`.
- **Why it matters:** CI runs `pytest`, `pip-audit`, `vitest`, and `vite build`, but has **no linter/formatter** (`ruff`, `eslint`, `prettier`), **no typecheck**, and **no E2E tests** (Playwright). `frontend/package.json` lacks a `"test"` script.
- **Proposed fix:** Add `ruff` (backend), `eslint` + `prettier` + `"test"` script (frontend), Playwright E2E suite, and wire all of them into `.github/workflows/ci.yml`.

---

## 4. Low / Repo Hygiene Findings

### L1. Stray Root Files (`neon.ts`, Root `package.json`, `.neon`, `.vercel`)
- **Location:** `creatoriq/neon.ts`, `creatoriq/package.json`, `creatoriq/package-lock.json`, `creatoriq/.neon`.
- **Why it matters:** Root `package.json` only exists for `@neon/config` and `@neon/env`, creating confusion alongside `frontend/package.json` and `node_modules/` at repo root.
- **Proposed fix:** Justify or remove stray root `neon.ts` / `package.json` / `package-lock.json` in Phase 4.

### L2. `frontend/.env.production` Tracked in Git
- **Location:** `creatoriq/frontend/.env.production` (confirmed via `git ls-files`).
- **Why it matters:** Committing environment files to git is bad practice and risks accidental secret exposure if someone adds keys later.
- **Proposed fix:** Untrack `.env.production` if it contains environment-specific config or document why only public `VITE_API_URL` belongs in build config.

### L3. Dead Background Sync Loop in `main.py` & Unused `ComingSoon.jsx` Route
- **Location:** `backend/app/main.py:22-40` (`_resync_all`, `_sync_loop` never called), `frontend/src/App.jsx:65` (`/m/:page` -> `ComingSoon.jsx`), `frontend/src/pages/SocialAccounts.jsx:8` (default `"@chaiaurcode"` handle).
- **Why it matters:** Dead code confuses reviewers; `ComingSoon.jsx` shouldn't exist in a finished portfolio app.
- **Proposed fix:** Remove `_resync_all`/`_sync_loop` (Celery handles scheduled syncs), delete `ComingSoon.jsx` and `/m/:page`, and clear hardcoded default handle.

### L4. `README.md` Inaccuracies & Frontend Test Coverage Gaps
- **Location:** `creatoriq/README.md:86-96`, `frontend/src/__tests__/EmbeddedAI.test.jsx`.
- **Why it matters:** `README.md:86` states `73` backend pytest tests, whereas `76` tests exist in `backend/tests/`. Frontend only tests 5 cases in `EmbeddedAI.test.jsx`, leaving auth, routing, campaigns, admin, and role dashboards untested.
- **Proposed fix:** Update `README.md` with accurate counts, architecture, RAG design/limits, evaluation results, and setup instructions in Phase 4, and expand frontend + E2E test coverage in Phase 3.
