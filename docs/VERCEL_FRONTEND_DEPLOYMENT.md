# Vercel Frontend Deployment Guide (MJ Management)

## 1. Repository & Root Directory
Import your Git repository into Vercel (**Add New → Project**), then set **Root Directory**:
- If your Git repo root is `ai-page-manager/` → set **Root Directory** to `frontend`
- If your Git repo root is `MJ FB Management/` → set **Root Directory** to `ai-page-manager/frontend`

Vercel will automatically detect **Vite** using `frontend/vercel.json`:
- **Framework Preset:** `Vite`
- **Build Command:** `npm run build`
- **Output Directory:** `dist`
- **Install Command:** `npm install`

## 2. Required Vercel Environment Variables
Add these under **Project Settings → Environment Variables** (Production & Preview):

| Variable | Value |
| --- | --- |
| `VITE_APP_NAME` | `MJ` |
| `VITE_API_BASE_URL` | `https://<your-deployed-fastapi-backend-domain>` *(no trailing slash; never `localhost`)* |
| `VITE_SUPABASE_URL` | Your Supabase project URL (`https://<project>.supabase.co`) |
| `VITE_SUPABASE_ANON_KEY` | Your Supabase public **anon** key |

> **Security:** Never add `META_APP_SECRET`, `META_TOKEN_ENCRYPTION_KEY`, `META_WEBHOOK_VERIFY_TOKEN`, `SUPABASE_SERVICE_ROLE_KEY`, `DATABASE_URL`, or `SUPER_ADMIN_PASSWORD` to Vercel frontend env vars.

## 3. SPA Routing (Direct Refresh Support)
`frontend/vercel.json` includes a catch-all rewrite to `/index.html`, ensuring direct page loads and refreshes work on:
- `/privacy-policy` (public, no login required)
- `/data-deletion` (public, no login required)
- `/login`, `/register`, `/forgot-password`, `/reset-password`
- `/dashboard`, `/pages`, `/comments`, `/reply-settings`, `/reply-logs`, `/profile`, `/settings`
- `/admin/*`

## 4. Deploy
Click **Deploy**. Vercel will return your live HTTPS URL (e.g., `https://<your-app>.vercel.app`).

## 5. Post-Deployment Configuration
1. **Backend CORS & Redirects** (`backend/.env` / hosting env):
   - Add `https://<your-app>.vercel.app` to `CORS_ORIGINS`
   - Set `FRONTEND_URL=https://<your-app>.vercel.app`
2. **Supabase Auth → URL Configuration**:
   - Set **Site URL** to `https://<your-app>.vercel.app`
   - Add `https://<your-app>.vercel.app/reset-password` to **Redirect URLs**
3. **Meta Developer Dashboard → App Settings → Basic**:
   - **Privacy Policy URL:** `https://<your-app>.vercel.app/privacy-policy`
   - **Data Deletion Instructions URL:** `https://<your-app>.vercel.app/data-deletion`
   - **App Domains:** `<your-app>.vercel.app` *(no `https://`)*
   - *(Note: Once your FastAPI backend is deployed on a stable HTTPS domain, update `META_REDIRECT_URI` and Meta Webhook Callback URL to that backend domain as well.)*
