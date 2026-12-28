# MJ Management — Meta Developer Account & App Review Readiness Checklist

> **Status:** Local readiness package only. Nothing has been submitted to Meta.
> **Rule:** Never paste `META_APP_SECRET`, access tokens, or database credentials into documents, tickets, or screenshots.

---

## 1. Current Repository & Deployment Configuration Audit

| Item | Current Value / Status | Verified Source |
|---|---|---|
| Frontend URL | `https://mjfacebookmanagemet.vercel.app` | Vercel canonical domain |
| Backend API URL | `https://mj-facebook-management.onrender.com` | Render backend service |
| OAuth Redirect URI | `https://mj-facebook-management.onrender.com/api/v1/pages/oauth/meta/callback` | `backend/app/api/v1/pages.py` |
| Webhook Callback URL | `https://mj-facebook-management.onrender.com/api/v1/webhooks/meta` | `backend/app/api/v1/webhooks.py` |
| Graph API Version | `v27.0` | `backend/app/core/config.py` |
| `META_APP_ID` / `META_APP_SECRET` | Configured via Render environment variables (values not exposed) | `backend/app/core/config.py` |
| Page Token Encryption | Fernet symmetric encryption at rest (`META_TOKEN_ENCRYPTION_KEY`) | `backend/app/core/encryption.py` |
| Privacy Policy URL | `https://mjfacebookmanagemet.vercel.app/privacy-policy` — **Exists (updated Dec 28, 2026)** | `frontend/src/pages/legal/PrivacyPolicyPage.jsx` |
| Data Deletion URL | `https://mjfacebookmanagemet.vercel.app/data-deletion` — **Exists (supports `?code=` confirmation display)** | `frontend/src/pages/legal/DataDeletionPage.jsx` |
| Terms of Service URL | `https://mjfacebookmanagemet.vercel.app/terms` — **Exists (implemented Dec 28, 2026)** | `frontend/src/pages/legal/TermsOfServicePage.jsx` |
| Deauthorization Callback Endpoint | `POST https://mj-facebook-management.onrender.com/api/v1/webhooks/meta/deauthorize` — **Implemented locally (HMAC-SHA256 `signed_request`)** | `backend/app/api/v1/webhooks.py` |
| Data Deletion Callback JSON Endpoint | `POST https://mj-facebook-management.onrender.com/api/v1/webhooks/meta/data-deletion` — **Implemented locally (returns `{url, confirmation_code}`)** | `backend/app/api/v1/webhooks.py` |
| Webhook Fields | `feed`, `messages`, `messaging_postbacks` | `backend/app/api/v1/webhooks.py` |
| App Mode & Roles | Must be inspected directly in Meta App Dashboard (Development vs Live, Admin/Developer/Tester roles) | Manual dashboard check |
| Business Portfolio Status | Must be inspected directly in Meta Business Settings | Manual dashboard check |

---

## 2. Permission Matrix (Mapped to Real API Usage)

All 7 scopes requested by `build_meta_oauth_url()` in `backend/app/integrations/meta_graph.py`:

| Permission | Feature in MJ Management | Actual API Usage | Access Needed for External Customers | Evidence Required for App Review |
|---|---|---|---|---|
| `pages_show_list` | Discover Facebook Pages during OAuth connect | `GET /me/accounts` | **Advanced Access** | Screencast showing user clicking **Connect Facebook**, granting access, and selecting a Page from the list. |
| `pages_read_engagement` | Read Page info, post captions, and comment context | `GET /{page_id}`, `GET /{page_id}/published_posts` | **Advanced Access** | Screencast showing connected Page details and post caption context loaded in Comment Manager / Analytics. |
| `pages_read_user_content` | Read customer comments on Page posts | `GET /{page_id}/published_posts?fields=comments{...}`, `feed` webhook | **Advanced Access** | Screencast showing a real customer comment appearing in Comment Manager. |
| `pages_manage_engagement` | Reply to customer comments (Auto/AI/Manual) | `POST /{comment_id}/comments` | **Advanced Access** | Screencast showing a reply sent from MJ Management appearing under the Facebook comment. |
| `pages_messaging` | Read & reply to Facebook Messenger conversations | `GET /{page_id}/conversations`, `POST /{page_id}/messages`, `messages` webhook | **Advanced Access** | Screencast showing an incoming message arriving in Messenger Inbox and a Page reply delivered within the 24-hour window. |
| `pages_manage_metadata` | Subscribe/manage Page webhook events | `POST /{page_id}/subscribed_apps` | **Advanced Access** | Screencast showing webhook subscription status changing to subscribed in Facebook Pages settings. |
| `pages_manage_posts` | Publish posts directly (`Create Post`) and via Scheduled Post Worker | `POST /{page_id}/feed`, `POST /{page_id}/photos`, `DELETE /{post_id}` | **Advanced Access** | Screencast showing a text/image/link post created in MJ Management appearing on the live Facebook Page. |

> No unnecessary permissions are requested. Do not add unrelated permissions (such as `ads_management` or `instagram_*`) until those features are built.

---

## 3. Verification Types — Do NOT Confuse These

These are **four separate Meta requirements**, not the same step:

1. **Developer Account Confirmation (Identity/Security Checkpoint):**
   - Resolves *"We've noticed unusual activity on this developer account."*
   - Restores access to the Meta Developer Portal and lifts the temporary *"Feature Unavailable"* block on your own apps.
   - Does **not** verify your business or approve public permissions.
2. **Business Verification (Meta Business Portfolio):**
   - Confirms that your organization/business is a real legal entity using official documents, business email/phone, and domain verification.
   - Required before **Advanced Access** for most Page/Messenger permissions when serving external businesses.
3. **Tech Provider Access Verification:**
   - Applies when a SaaS platform manages Meta assets (Pages, Messenger, comments, posts) on behalf of **other businesses**.
   - Confirms how MJ Management protects client data, serves third-party businesses, and enforces workspace isolation.
4. **App Review (Individual Permission Approval → Advanced Access):**
   - Meta reviewers test each requested permission individually via your screencasts, written use-case descriptions, and test credentials before upgrading each permission from **Standard Access** (App Roles only) to **Advanced Access** (public customers).

Because MJ Management is a multi-tenant SaaS serving **other businesses' Facebook Pages**, you should plan for **all four** before switching to public Live Mode.

---

## 4. Meta Dashboard Configuration Checklist

- [ ] Developer account confirmed (no active *"Account confirmation needed"* banner).
- [ ] **2FA enabled** on the primary Facebook Admin account.
- [ ] App linked to your **Meta Business Portfolio**.
- [ ] **App Settings → Basic:**
  - App Domain: `mjfacebookmanagemet.vercel.app`
  - Website / Site URL: `https://mjfacebookmanagemet.vercel.app`
  - Privacy Policy URL: `https://mjfacebookmanagemet.vercel.app/privacy-policy`
  - User Data Deletion URL: `https://mjfacebookmanagemet.vercel.app/data-deletion`
  - Terms of Service URL: `https://mjfacebookmanagemet.vercel.app/terms`
  - Deauthorize Callback URL: `https://mj-facebook-management.onrender.com/api/v1/webhooks/meta/deauthorize`
  - Data Deletion Callback URL: `https://mj-facebook-management.onrender.com/api/v1/webhooks/meta/data-deletion`
  - App Icon (1024×1024 PNG) uploaded.
  - Contact email verified and actively monitored.
- [ ] **Facebook Login → Settings:**
  - Client OAuth Login: `Yes`
  - Web OAuth Login: `Yes`
  - Enforce HTTPS: `Yes`
  - Valid OAuth Redirect URIs: `https://mj-facebook-management.onrender.com/api/v1/pages/oauth/meta/callback`
- [ ] **Webhooks → Page:**
  - Callback URL: `https://mj-facebook-management.onrender.com/api/v1/webhooks/meta`
  - Verify Token matches Render `META_WEBHOOK_VERIFY_TOKEN`
  - Subscribed fields: `feed`, `messages`, `messaging_postbacks`
- [ ] **App Roles:**
  - Confirm Admin/Developer/Tester accounts for internal testing prior to Live Mode.
- [ ] **Data Use Checkup:** Confirm no pending annual checkup or policy alerts.

---

## 5. Draft Permission Use-Case Descriptions (English)

- **`pages_show_list`:** MJ Management lets business owners discover and select which Facebook Pages they manage after completing Facebook Login so those Pages can be connected to their isolated workspace.
- **`pages_read_engagement`:** MJ Management displays connected Page metadata and post captions alongside incoming customer comments so Page admins and AI/auto-reply workflows can provide accurate, post-specific answers.
- **`pages_read_user_content`:** MJ Management retrieves customer comments made on connected Facebook Page posts so businesses can view, manage, and respond to customer inquiries from a single dashboard.
- **`pages_manage_engagement`:** MJ Management enables businesses and authorized workspace moderators to send manual, rule-based, or AI-assisted replies to customer comments directly on their connected Facebook Pages.
- **`pages_messaging`:** MJ Management provides a centralized Messenger Inbox where businesses receive customer messages via webhook, view conversation history, and reply manually or automatically strictly within Meta's 24-hour standard messaging window.
- **`pages_manage_metadata`:** MJ Management subscribes connected Facebook Pages to our verified webhook endpoint (`feed`, `messages`, `messaging_postbacks`) so comments and messages appear in real time without excessive polling.
- **`pages_manage_posts`:** MJ Management allows workspace owners, admins, and moderators to create, schedule, and publish text, link, and photo posts to connected Facebook Pages directly from the dashboard.

---

## 6. Reviewer Testing Instructions Checklist

Before submitting App Review, prepare a dedicated reviewer note containing:
1. Web app login URL: `https://mjfacebookmanagemet.vercel.app/login`
2. Dedicated reviewer account email & password *(stored securely only in Meta's review form, never in Git)*.
3. A real published **Test Facebook Page** connected to that reviewer workspace (or instructions to connect via Facebook Login).
4. Step-by-step path to verify each feature:
   - **Facebook Pages (`/facebook-pages`):** Connect/inspect Page, view permissions & webhook status.
   - **Comment Manager (`/comments`):** View incoming comment + post caption context + send reply.
   - **Messenger Inbox (`/messenger`):** View incoming message + reply within 24-hour window.
   - **Create Post (`/create-post`):** Publish a test text/photo/link post to the test Page.
   - **Scheduled Posts (`/scheduled-posts`):** Schedule a post for a future `Asia/Dhaka` timestamp.
   - **Disconnect Page (`/facebook-pages`):** Disconnect Page and verify tokens are cleared.

---

## 7. Screencast Recording Checklist

Record one clear, narrated/captioned MP4 screencast per permission (1080p, no passwords/secrets visible):
- [ ] Show browser URL bar (`https://mjfacebookmanagemet.vercel.app`).
- [ ] Show full Facebook Login OAuth consent screen (`pages_show_list`, `pages_manage_metadata`, etc.) and Page selection.
- [ ] Show comment arriving on Facebook → visible in MJ Comment Manager → reply sent → reply visible on Facebook (`pages_read_engagement`, `pages_read_user_content`, `pages_manage_engagement`).
- [ ] Show Messenger message sent to test Page → visible in MJ Messenger Inbox → reply sent → received on Messenger (`pages_messaging`).
- [ ] Show post created in MJ Create Post → published → visible on the live Facebook Page (`pages_manage_posts`).
- [ ] Show webhook subscription status on `/facebook-pages`.

---

## 8. Business Verification Document Checklist

Prepare **real, matching legal documents** (never fabricate or alter documents):
- [ ] Official business registration document (e.g., Trade License / Certificate of Incorporation / Tax Registration matching the exact business name in Meta Business Portfolio).
- [ ] Proof of business address / phone number (e.g., utility bill or bank statement showing the legal business name and address).
- [ ] Domain ownership verification for `mjfacebookmanagemet.vercel.app` (or a custom production domain you own — **recommended before Business Verification** because Meta often rejects shared hosting subdomains).
- [ ] Working business email address on your verified domain.

---

## 9. Manual Actions Required Before Submission

1. Resolve Meta Developer Account confirmation (or warm up & verify the new developer account with 2FA enabled).
2. After deploying the updated frontend/backend, enter the live `/terms`, `/deauthorize`, and `/data-deletion` URLs in Meta App Settings → Basic / Facebook Login Settings.
3. Consider purchasing/connecting a **custom domain** (e.g., `mjmanagement.com`) before Business Verification, as `*.vercel.app` subdomains can trigger domain verification friction.
4. Complete Business Verification + Tech Provider verification in Meta Business Portfolio.
5. Record screencasts and create a dedicated reviewer test account/Page.
6. Review everything and submit App Review **manually** once ready.
