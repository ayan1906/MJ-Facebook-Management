# MJ Management — Render Backend Environment Checklist

Frontend Production URL: **`https://mjfacebookmanagemet.vercel.app`** *(no trailing slash)*

> **Security Note:** Real secrets are intentionally **NOT** written inside this file so it stays safe to commit to GitHub. Copy secret values directly from your local `backend/.env` when adding them in **Render → Service → Environment**.

---

## 1. Required Render Backend Environment Variables

Replace `<your-render-service>` with your actual Render domain once created (e.g. `mj-backend`).

```env
APP_NAME=AI Page Manager API
APP_ENV=production
DEBUG=false
API_V1_PREFIX=/api/v1

# Your deployed Vercel frontend URL (no trailing slash)
FRONTEND_URL=https://mjfacebookmanagemet.vercel.app
CORS_ORIGINS=https://mjfacebookmanagemet.vercel.app

# Copy EXACTLY from your local backend/.env
DATABASE_URL=<COPY_FROM_LOCAL_backend/.env>
SUPABASE_URL=<COPY_FROM_LOCAL_backend/.env>
META_APP_ID=<COPY_FROM_LOCAL_backend/.env>
META_APP_SECRET=<COPY_FROM_LOCAL_backend/.env>
META_TOKEN_ENCRYPTION_KEY=<COPY_EXACT_EXISTING_KEY_FROM_LOCAL_backend/.env>
META_WEBHOOK_VERIFY_TOKEN=<COPY_FROM_LOCAL_backend/.env>

# Update after Render assigns your backend HTTPS URL
META_REDIRECT_URI=https://<your-render-service>.onrender.com/api/v1/pages/oauth/meta/callback
META_GRAPH_API_VERSION=v27.0

# Optional background token health monitor (defaults shown)
META_HEALTH_MONITOR_ENABLED=true
META_HEALTH_CHECK_INTERVAL_MINUTES=360
```

> **Important:** Keep the **exact same** `META_TOKEN_ENCRYPTION_KEY` from local `backend/.env` so your already-connected **MJ Agent** Page token in Supabase PostgreSQL stays readable on Render.

---

## 2. Optional Backend Variables (Only If Needed)

```env
# Only needed when running scripts/bootstrap_super_admin.py
SUPABASE_SERVICE_ROLE_KEY=
SUPER_ADMIN_EMAIL=adasr0099@gmail.com
SUPER_ADMIN_PASSWORD=

# Only needed if Supabase signs JWTs with legacy HS256 instead of RS256/ES256 JWKS
SUPABASE_JWT_SECRET=
```

---

## 3. Render Build & Start Configuration

- **Root Directory:** `backend`
- **Build Command:** `pip install -r requirements.txt`
- **Pre-Deploy / Migration Command:** `python -m alembic upgrade head`
- **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/health`

*(Remember: `backend/requirements.txt` must be populated and pushed to GitHub before Render builds.)*

---

## 4. Vercel Frontend Environment Variables (`https://mjfacebookmanagemet.vercel.app`)

Set under **Vercel → Project Settings → Environment Variables** (redeploy after changing `VITE_API_BASE_URL`):

```env
VITE_APP_NAME=MJ
VITE_API_BASE_URL=https://<your-render-service>.onrender.com
VITE_SUPABASE_URL=<COPY_FROM_LOCAL_frontend/.env>
VITE_SUPABASE_ANON_KEY=<COPY_FROM_LOCAL_frontend/.env>
```

---

## 5. Supabase Auth → URL Configuration

- **Site URL:** `https://mjfacebookmanagemet.vercel.app`
- **Redirect URLs:**
  - `https://mjfacebookmanagemet.vercel.app/reset-password`

---

## 6. Meta Developer Dashboard URLs

### App Settings → Basic
- **App Domains:** `mjfacebookmanagemet.vercel.app`
- **Privacy Policy URL:** `https://mjfacebookmanagemet.vercel.app/privacy-policy`
- **Data Deletion Instructions URL:** `https://mjfacebookmanagemet.vercel.app/data-deletion`

### Facebook Login / Login for Business → Settings → Valid OAuth Redirect URIs
- `https://<your-render-service>.onrender.com/api/v1/pages/oauth/meta/callback`

### Webhooks → Page
- **Callback URL:** `https://<your-render-service>.onrender.com/api/v1/webhooks/meta`
- **Verify Token:** Same value as `META_WEBHOOK_VERIFY_TOKEN` on Render
- **Subscribed Field:** `feed`
