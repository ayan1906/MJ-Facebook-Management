# MJ Management — Page Design Specifications (`MJ_PAGE_DESIGN_SPEC.md`)

Page-by-page layout, responsive behavior, state matrices, and **real verified API bindings** for all 7 required surfaces.
*(Note: No pricing reference image was attached in this session; Section B follows the `ui-ux-pro-max` Minimalism & Swiss Style 4-column BDT pricing layout aligned with MJ's monochrome palette.)*

---

## A. Customer Dashboard (`/dashboard`)

**Layout:** `AppLayout` (`max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6`).

**Sections (top → bottom):**
1. **Welcome & Toolbar Row:** Greeting (`Welcome back, {full_name}.`), live connection badge (`Live · 15s` / `Reconnecting`), range filter (`Today`, `7d`, `30d`, `All`), Page selector dropdown, `Refresh` button.
2. **Subscription Snapshot Banner (Planned Enhancement):** Compact 2-part monochrome card linking to `/billing`:
   - Left: Current plan name + `StatusBadge` (`active` / `Free tier` / `expired`) + expiry date + days remaining (`GET /api/v1/billing/subscription`).
   - Right: Inline mini progress bars for **Daily Comments** & **Daily Messenger** + **Monthly Scheduled Posts** (`GET /api/v1/billing/usage`) + **`Upgrade Plan`** CTA (`mj-btn-primary`).
3. **KPI Strip (`grid-cols-2 lg:grid-cols-4 gap-3`):** Connected Pages, Comments Received, Successful Replies, Failed Replies, Pending Comments, Active Automations, Messenger Messages, Reply Success Rate (`GET /api/v1/dashboard`).
4. **Charts Row (`grid-cols-1 lg:grid-cols-12 gap-4`):**
   - `col-span-8`: Recharts `AreaChart` (Comments vs Messenger daily volume, dashed secondary line).
   - `col-span-4`: Quick Actions card (Connect Page, Configure AI, Reply Rules, View Billing).
5. **Recent Activity & Alerts:** Recent failed comments/messages, Page reauth warnings, announcements (`GET /api/v1/dashboard/alerts`, `GET /api/v1/announcements`).

**States:** `TableSkeleton` on cold load; `keepPreviousData` on filter changes; `0` shown when empty; `AlertTriangle` banner with `Retry` on network failure.

---

## B. Customer Billing Page (`/billing`) — *Live*

**Real APIs:**
- `GET /api/v1/billing/plans` (public catalog, DB-driven)
- `GET /api/v1/billing/subscription`
- `POST /api/v1/billing/subscription/select`
- `GET /api/v1/billing/subscription/history`
- `GET /api/v1/billing/usage`
- `GET /api/v1/billing/payment-methods` *(returns ONLY enabled & configured methods)*
- `POST /api/v1/billing/payments/submit`
- `GET /api/v1/billing/payments`
- `GET /api/v1/billing/invoices` & `GET /api/v1/billing/invoices/{invoice_id}`
- `GET /api/v1/billing/renewal`

**Sections:**
1. **Top Row (`grid-cols-1 lg:grid-cols-12 gap-4`):**
   - `col-span-5`: **Current Subscription Card** — plan name, `৳/month`, status badge, start/expiry/remaining days (`Asia/Dhaka`), **`Upgrade / Change Plan`** CTA, conditional **`Renew Plan`** button (disabled when `has_pending_renewal_payment`), and queued in-app **Renewal Reminder** box (`delivery_status: queued`).
   - `col-span-7`: **Usage Summary** — all 6 real progress meters (`Comments / Day`, `Messenger Replies / Day`, `Connected Pages`, `Team Members`, `Scheduled Posts / Month`, `Automation Rules`), displaying `Unlimited` for `-1`.
2. **Pricing Comparison Grid (`grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4`):**

   | Tier | Monthly Price (BDT) | Pages | Comments / Day | Messenger / Day | Team | Scheduled / Mo | Rules | History | AI Reply |
   |---|---:|---:|---:|---:|---:|---:|---:|---:|---|
   | **Free** | `৳0/month` | 1 | 100 | 50 | 1 | 10 | 2 | 7 days | BYOK |
   | **Pro** | `৳799/month` | 5 | 1,000 | 500 | 3 | 100 | 10 | 30 days | BYOK |
   | **Ultra** | `৳1,499/month` | 10 | 3,000 | 1,500 | 5 | Unlimited (`-1`) | 30 | 90 days | BYOK + Priority |
   | **Business** | `৳2,999/month` | 25 | 10,000 | 5,000 | 15 | Unlimited (`-1`) | 100 | 365 days | BYOK + Priority |

   *All values rendered dynamically from `GET /api/v1/billing/plans` — never hardcoded.* Current plan highlighted with `--border-focus` + `Current` badge.
3. **Plan Selection Confirmation Modal:**
   - Free plan explains eligibility (active paid plans are NOT downgraded mid-cycle).
   - Paid plan explicitly states it **will not activate automatically** and proceeds into the manual payment modal.
4. **5-Step Manual Payment Modal:**
   - Shows **exact server amount** (`checkoutPlan.monthly_price`) — non-editable!
   - Step 1: Radio/button grid of **enabled methods only** (`bKash`, `Nagad`, `IFIC Bank Transfer`). If `items` is empty, displays honest *"No payment methods configured yet"* state — zero fake accounts.
   - Step 2: Real `account_identifier` (`font-mono`) + `instructions`.
   - Step 3: Required `Transaction ID` (`font-mono`).
   - Step 4: Optional `Sender Reference / Mobile`. Honest note that screenshot upload is deferred & **never enter PIN/OTP/passwords**.
   - Step 5: Submit → **Pending Verification** confirmation state showing reference ID, TrxID, amount, and plan.
5. **Payment History Table:** Reference, Plan, Method, Amount (`৳`), Transaction ID, Submitted Date, Status badge, customer-visible `rejection_reason` when rejected. *(Never shows `admin_note` or `reviewed_by`.)*
6. **Invoices Table + Detail Modal:** Invoice `#` (`MJ-INV-YYYYMM-NNNNN`), Plan, Amount, Billing Period, Issued Date, View Details modal (`pdf_supported: false` disclosed honestly).
7. **Subscription History Table:** Plan, Status, Cycle (`monthly`), Start, Expiry.

---

## C. Main Admin Business Overview (`/admin/business-overview`) — *Live*

**Authorization:** `SuperAdminRoute` + backend `require_super_admin` (`403` for customers).
**Real API:** `GET /api/v1/admin/billing/business-overview`.

**Sections (Tabs inside single shell):**
1. **Overview & Revenue Tab:**
   - 12 KPI `StatCard`s (`grid-cols-2 lg:grid-cols-4`): Registered Users, Workspaces, Connected Pages, Active Subscriptions, Free Plan Users, Pro, Ultra, Business, Expired, Pending Payments, Approved Payments, Rejected Payments.
   - 4 Revenue KPIs (`grid-cols-2 lg:grid-cols-4`): Total Verified Revenue (`৳`), Current Month Revenue, Previous Month Revenue, MRR (Active Paid). *(Approved payments ONLY.)*
   - Charts Row (`lg:grid-cols-12`): 6-month Monthly Verified Revenue `BarChart` (`col-span-6`), Revenue by Plan list (`col-span-3`), Revenue by Payment Method list (`col-span-3`).
2. **Customer Management Tab:** Search (email/name/workspace) + Plan filter; table showing Customer, Workspace, Plan, Subscription Status, Expiry, Connected Pages, Registered Date, `Manage` action.
3. **Subscription Management Tab:** Plan/Status filters; table of all `WorkspaceSubscription` rows + `Manage` action (see Section D).
4. **Platform Usage Tab:** 5 KPIs (Comments Processed, Messenger Replies, AI Replies, Automation Runs, Scheduled Posts) + 14-day Daily Activity chart + Top Workspaces + Workspaces by Plan.
5. **Operations Tab:** Computed System Alerts (no payment methods enabled, pending approvals count, expiring subs), Pending Approvals list, Expiring Subscriptions (7 days), Recent Registrations, Recent Subscription Events, Queued Renewal Reminders count.

---

## D. Main Admin Subscription Management *(Integrated in `/admin/business-overview` → Subscription Management & Customer Management tabs)*

**Real APIs:**
- `GET /api/v1/admin/billing/subscriptions` (filters: `plan`, `status`, `search`, paginated)
- `GET /api/v1/admin/billing/subscriptions/{workspace_id}/history`
- `POST /api/v1/admin/billing/subscriptions/manage` (`activate_complimentary`, `extend`, `suspend`, `cancel` — mandatory audit `reason`)

**Table Columns:** Workspace, Plan, Status badge, Start, Expiry, Actions (`Manage` / `History`).
**Audited Action Modal:**
- Action selector: `Extend (+1 Month)`, `Activate Complimentary Override (Audited)`, `Suspend`, `Cancel`.
- Plan dropdown (required for `activate_complimentary`).
- Mandatory **Audit Reason** textarea (`minLength={3}`).
- Note: *Upgrade / Downgrade / Reactivate with verified payment always flows through Payment Approval (Section G); complimentary override explicitly flags `complimentary: true` in `SubscriptionEvent` and `AdminAuditLog`.*

---

## E. Team & Moderator Management (`/team-members`) — *Planned Backend*

> **Implementation Status:** Current `TeamMembersPage.jsx` is a **demo UI only**. Backend invitation/RBAC endpoints (`team_members` invite, revoke, permission matrix) are **not yet implemented** in FastAPI. `usage_service.py` already supports `enforce_usage_limit(db, ws_id, "team_members")`.

**Target Design Spec:**
1. **Header & Capacity Indicator:** Page title + monochrome capacity meter (`Used / Plan Limit Team Members`, e.g., `1 / 1 on Free` → `Upgrade` link if full).
2. **Overview Strip (`grid-cols-2 lg:grid-cols-4`):** Active Members, Pending Invitations, Available Seats, Assigned Roles.
3. **Member List Table:** Member (Name + Email), Role badge (`Owner`, `Admin`, `Moderator`, `Viewer`), Assigned Pages, Status (`active`), Last Active, Actions (`Edit Role`, `Remove` via `ConfirmDialog`).
4. **Pending Invitations Section:** Email, Invited Role, Sent Date, Expires, Actions (`Resend`, `Revoke`).
5. **Invite Member Modal:** Email input, Role selector (`Owner`, `Admin`, `Moderator`, `Viewer`) with concise permission summary table, Page scope checkboxes (optional). Disabled with Limit Reached prompt when seats = `0`.
6. **Role Permission Matrix (Compact Reference Card):**
   - **Owner:** Full billing, team, pages, AI, automation, delete workspace.
   - **Admin:** Pages, AI, automation, inbox, team invites (cannot delete workspace).
   - **Moderator:** Comment/Messenger replies, customer leads, post rules.
   - **Viewer:** Read-only dashboard, analytics, history.

---

## F. Usage Limit Experience (Cross-App Pattern)

- **Meters:** Daily (`comments_per_day`, `messenger_per_day` — resets midnight `Asia/Dhaka`), Monthly (`scheduled_posts_per_month` — resets per billing cycle), Resource (`pages`, `team_members`, `automation_rules` — current live count).
- **Threshold Messaging:**
  - `< 80%`: normal neutral meter.
  - `80–99%`: striped monochrome meter + inline `"Approaching limit — X remaining"`.
  - `100%` or `0 allowed`: **Limit Reached Modal** showing exact `{used}/{limit}`, current plan, reset date/timezone (`Asia/Dhaka`), and primary **`Upgrade Plan`** CTA → `/billing#available-plans`.
- **Expired / Pending States:** Expired paid plan immediately shows `Free tier` fallback limits; pending renewal payment shows `Pending verification` and **does not** unlock paid quotas.

---

## G. Payment Management (`/admin/payments`) — *Live*

**Real APIs:**
- `GET /api/v1/admin/billing/payments` (filters: `status`, `payment_method`, `search` TrxID)
- `GET /api/v1/admin/billing/payments/{payment_id}`
- `POST /api/v1/admin/billing/payments/{payment_id}/approve` (`admin_note` required)
- `POST /api/v1/admin/billing/payments/{payment_id}/reject` (`rejection_reason` required)
- `GET /api/v1/admin/billing/payment-methods` & `PATCH /api/v1/admin/billing/payment-methods/{method_code}`
- `GET /api/v1/admin/billing/invoices` & `GET /api/v1/admin/billing/invoices/{invoice_id}`
- `GET /api/v1/admin/billing/plans`

**Layout:**
1. **KPI Strip (`grid-cols-2 lg:grid-cols-6`):** Pending, Approved, Rejected, Verified Revenue (`৳`), Active Subs, Expired Subs.
2. **Tabs:**
   - **Payment Queue:** TrxID search + Status/Method filters; table with Workspace/Customer, Plan, Amount, Method, TrxID (`font-mono`), Proof (`Key attached` / `None`), Submitted Date, Status, `Review` / `Details` button.
   - **Invoices:** Search (`invoice_number`, `transaction_id`, workspace); immutable invoice snapshot table + detail modal (`pdf_supported: false`).
   - **Payment Methods:** 3 cards (`bKash`, `Nagad`, `IFIC Bank Transfer`). Shows `Enabled` / `Disabled`, `account_identifier` (or `Not configured`), `instructions`, `sort_order`, `Configure` modal. **Backend enforces account + instructions before enabling.**
   - **Plan Overview:** Read-only 4-card grid displaying live `SubscriptionPlan` prices, limits, and active subscriber counts.
3. **Transaction Verification Modal (Review):**
   - Read-only grid: Workspace, Customer, Plan & Amount, Method, TrxID, Sender Ref, Status, Proof Key.
   - For `pending` payments: **Admin Review Note** (required for Approve) + **Rejection Reason** (required for Reject — customer-visible). Both buttons mutually disable while either mutation is pending to prevent double-clicks.
   - For reviewed payments: read-only audit timestamp, reviewer email, admin note, rejection reason.
