# MJ Management — Scheduled Post Background Worker Deployment Guide

> **Status:** Code implemented locally and tested with mocked Meta calls. **No Render Background Worker service has been created or deployed yet.**
> **Important:** Render **Background Workers require a paid Render instance plan** (Free tier does not support Background Workers).

---

## 1. Architecture Summary

- **Entry point:** `python -m app.workers.scheduled_post_worker`
- **File:** `backend/app/workers/scheduled_post_worker.py`
- **Queue store:** Existing Supabase PostgreSQL `scheduled_posts` table (no Redis or Celery required).
- **Do NOT run this inside FastAPI web processes** — running it as one dedicated worker process avoids duplicate startup overhead across multiple web workers/restarts.
- **Claiming:** Uses PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` inside a short transaction so multiple worker replicas can never claim the same post.
- **Duplicate protection:**
  - `scheduled → publishing → published` (saves `meta_post_id` and `published_at`).
  - Definite pre-dispatch transient errors (`ConnectError`, `ConnectTimeout`, HTTP `429`/`5xx`, Meta codes `1/2/4/17/32/341/613`) retry with bounded exponential backoff (`30s`, `60s`, `120s`, ..., max `3600s`) up to `SCHEDULED_POST_WORKER_MAX_ATTEMPTS`.
  - Ambiguous post-dispatch errors (`ReadTimeout`, `RemoteProtocolError`, unexpected exceptions) and expired `publishing` leases transition to **`needs_review`** instead of retrying automatically, preventing duplicate Facebook posts.
  - Permanent errors (disconnected Page, expired token, missing `pages_manage_posts`, workspace inactive, downgraded quota exceeded) transition straight to **`failed`**.

---

## 2. Database Migration Required Before Enabling Worker

Local migration file created (NOT applied to production yet):
- `backend/alembic/versions/f2a3b4c5d6e7_phase_17_scheduled_post_worker.py`
  - Revises: `e1f2a3b4c5d6`
  - Adds nullable/defaulted columns: `meta_post_id`, `attempt_count` (`server_default="0"`), `next_retry_at`, `locked_at`, `locked_by`
  - Adds indexes: `ix_scheduled_posts_meta_post_id`, `ix_scheduled_posts_next_retry_at`, `ix_scheduled_posts_due_poll`
  - Extends `ck_scheduled_posts_status` to allow `publishing` and `needs_review`

> Take a fresh `pg_dump` backup outside the repo before running `alembic upgrade head` on production Supabase.

---

## 3. Render Background Worker Configuration

Create a **New → Background Worker** connected to `https://github.com/ayan1906/MJ-Facebook-Management` (`main`):

- **Root Directory:** `backend` (or adjust commands to `cd backend && ...`)
- **Environment:** `Python 3`
- **Build Command:**
  ```bash
  pip install -r requirements.txt
  ```
- **Start Command:**
  ```bash
  python -m app.workers.scheduled_post_worker
  ```
- **Instance Type:** Smallest **paid** Render Background Worker instance (e.g., Starter — check current Render pricing; Background Workers are not available on the Free tier).

### Required Environment Variables

Reuse the exact same secrets securely from your existing Render backend service (never commit values to Git):

| Variable | Required | Notes |
|---|---|---|
| `DATABASE_URL` | **Yes** | Same Supabase PostgreSQL connection string (SSL required) |
| `META_APP_ID` | **Yes** | Same Meta App ID as backend |
| `META_APP_SECRET` | **Yes** | Same Meta App Secret as backend |
| `META_TOKEN_ENCRYPTION_KEY` | **Yes** | Exact same Fernet key used to encrypt Page tokens |
| `META_GRAPH_API_VERSION` | Optional | Defaults to `v27.0` |
| `SCHEDULED_POST_WORKER_POLL_SECONDS` | Optional | Default `20` (clamped `5–300`) |
| `SCHEDULED_POST_WORKER_BATCH_SIZE` | Optional | Default `10` (clamped `1–100`) |
| `SCHEDULED_POST_WORKER_MAX_ATTEMPTS` | Optional | Default `3` (clamped `1–10`) |
| `SCHEDULED_POST_WORKER_LEASE_SECONDS` | Optional | Default `300` (clamped `60–3600`) |
| `LOG_LEVEL` | Optional | Default `INFO` |

> **Connection Pool Note:** The worker opens short-lived SQLAlchemy sessions per claim/publish step (`with factory() as db:`), keeping Supabase active connection usage low.

---

## 4. Monitoring & Health Approach

Background workers do not serve HTTP endpoints. Monitor via:
1. **Render Logs:** Watch for structured log keys:
   - `scheduled_post_worker_started`
   - `scheduled_post_published`
   - `scheduled_post_retry_scheduled`
   - `scheduled_post_failed`
   - `scheduled_post_needs_review`
   - `scheduled_post_stale_leases_recovered`
   - `scheduled_post_worker_stopped`
2. **Database Alert Query (read-only):**
   ```sql
   SELECT status, count(*)
   FROM scheduled_posts
   WHERE status IN ('scheduled', 'publishing', 'needs_review', 'failed')
   GROUP BY status;
   ```
   Investigate any row stuck in `needs_review` manually on Facebook before re-queuing or marking `published`/`failed`.

---

## 5. Graceful Shutdown

- Handles `SIGTERM` and `SIGINT` by setting a threading `Event`.
- Finishes the currently executing post publish call before exiting cleanly (no mid-request cancellation).
- If the process is killed abruptly (`SIGKILL`), the next cycle recovers any stale `publishing` lease older than `SCHEDULED_POST_WORKER_LEASE_SECONDS` by transitioning it safely to **`needs_review`** (never blindly re-publishing).
