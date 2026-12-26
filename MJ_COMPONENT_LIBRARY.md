# MJ Management — Component Library (`MJ_COMPONENT_LIBRARY.md`)

Complete behavioral and visual specification for every UI primitive in MJ Management, mapped directly to existing components in `frontend/src/components/` and monochrome CSS tokens from `MJ_DESIGN_TOKENS.md`.

---

## 1. Buttons (`mj-btn-primary`, `mj-btn-secondary`)

| Variant | Style | Hover / Active | Disabled / Loading |
|---|---|---|---|
| **Primary** | `--bg-inverse` fill, `--text-inverse` label, `rounded-lg`, `text-xs font-medium`, `px-3.5 py-2` | `--bg-inverse-hover`, `whileTap={{ scale: 0.97 }}` | `opacity-50`, `cursor-not-allowed`, inline spinner (`Loader2 animate-spin`) |
| **Secondary** | `--bg-surface`, `1px solid --border-subtle`, `--text-primary` | `--bg-surface-hover`, `--border-strong` | `opacity-50`, `cursor-not-allowed` |
| **Destructive (Monochrome)** | `--bg-offwhite` fill, `--text-on-offwhite` text, `1px solid --border-strong` (used inside ConfirmDialog / irreversible actions) | `opacity-90` | `opacity-50` |
| **Ghost / Icon-Only** | Transparent background, `h-8 w-8` desktop / `h-9 w-9` mobile, `rounded-lg` | `--bg-surface-hover` | Mandatory `aria-label` |

**Rule:** Never use more than **one** Primary button inside the same card/toolbar action group.

---

## 2. Inputs, Textareas & Dropdowns (`mj-input`, `FilterDropdown`)

- **Anatomy:** Visible `<label htmlFor>` above (`text-xs font-medium --text-secondary`), input (`mj-input rounded-lg px-3 py-2 text-sm` on mobile / `text-xs` in dense toolbars), optional helper text below (`text-[11px] --text-muted`), inline error below linked with `aria-describedby`.
- **Focus:** `2px solid --focus-ring`, `outline-offset: 2px` (recommended upgrade over current `outline: none`).
- **Validation Behavior:** Preserve **all** user input values after failed submit (`400`/`409`/`422`). Never call `form.reset()` on error.
- **Currency & TrxID Inputs:** Monospace (`font-mono`) for Transaction IDs and account identifiers. Never ask for PINs, OTPs, passwords, or card numbers.
- **Select / `FilterDropdown`:** Native `<select className="mj-input">` for simple single-value filters; custom popover listbox only when icons/multi-select are required.

---

## 3. Dialogs, Modals & Drawers (`Modal.jsx`, `ConfirmDialog.jsx`, `DetailsDrawer.jsx`)

- **Existing Props (`Modal.jsx`):** `open`, `onClose`, `title`, `subtitle`, `children`, `footer`, `maxWidthClass` (`max-w-lg` default).
- **Behavior:**
  - Backdrop `--overlay-backdrop` closes on click (unless mutation is actively pending).
  - `Escape` closes dialog.
  - Enter animation: `modalContentVariants` (`220ms` scale `0.97→1` + fade); exit `150ms`.
  - **Recommended A11y upgrade:** Focus trap (`Tab`/`Shift+Tab` stays inside dialog), auto-focus first meaningful element on open, return focus to triggering button on close.
- **ConfirmDialog:** Used for destructive/irreversible actions (disconnect page, delete AI key, cancel/suspend subscription, remove team member).
- **DetailsDrawer:** Right slide-over panel for inspecting full payment details, customer records, or invoice snapshots without losing table scroll context.

---

## 4. Cards (`StatCard.jsx`, `.mj-surface`, `.mj-surface-subtle`)

- **Standard Card:** `.mj-surface rounded-xl p-4 sm:p-5`.
- **Nested Panel:** `.mj-surface-subtle rounded-lg p-3` (e.g., billing period summary, payment account instructions box, renewal reminder banner).
- **KPI `StatCard` (Existing):** Props `label`, `value`, `helper`, `icon`. Uses `tabular-nums`, `24px semibold`, optional subtle hover lift `y: -2`.
- **Pricing Card:** Equal-height flex column (`flex flex-col justify-between`), `p-5`, `rounded-xl`. Active/current plan uses `borderColor: var(--border-focus)` (`1.5–2px` border) + `Current` badge (never neon glow).

---

## 5. Data Tables (`DataTable.jsx`, `Pagination.jsx`)

- **Existing Props (`DataTable.jsx`):** `columns`, `rows`, `rowKey`, `onRowClick`, `emptyIcon`, `emptyTitle`, `emptyDescription`.
- **Rules:**
  - Always wrap in `.mj-surface overflow-x-auto rounded-xl` so mobile scrolls cleanly without overflowing the viewport.
  - Stable React keys: `rowKey={(row) => row.id}` (never array index!).
  - Header row: `--bg-subtle`, `11px` uppercase semibold `--text-muted`, `whitespace-nowrap`.
  - Row hover: `--bg-surface-hover`, `150ms` transition.
  - Long tokens (Transaction IDs, Post IDs, emails): `font-mono` with `overflow-wrap: anywhere` where needed.
  - Numeric columns: right-align or `tabular-nums`.
- **Pagination:** Server-side `page` + `page_size` controls below table with `Showing X–Y of Z`.

---

## 6. Tabs (`Tabs.jsx`)

- Horizontal bar with `border-b --border-subtle pb-3 flex flex-wrap gap-2`.
- Active tab: `mj-btn-primary` (`--bg-inverse` / `--text-inverse`). Inactive: `mj-btn-secondary`.
- Keyboard: support arrow-key / `Tab` switching; expose `role="tablist"`, `role="tab"`, `aria-selected`.

---

## 7. Status Badges (`StatusBadge.jsx`)

Existing monochrome 3-tier system (zero blue, zero color-only meaning):

| Tier | Trigger Values | Surface / Text | Icon / Dot |
|---|---|---|---|
| **High-Contrast Positive** | `connected`, `active`, `approved`, `replied`, `success`, `sent`, `delivered`, `ai_reply`, `auto` | `--bg-inverse` / `--text-inverse` | Solid label (`whitespace-nowrap`) |
| **Inverted Attention / Failure** | `failed`, `expired`, `needs_reauthorization`, `permission_missing`, `rejected`, `suspended`, `cancelled` | `--bg-offwhite` / `--text-on-offwhite` + `--border-strong` | Leading `6px` dot + explicit text label |
| **Neutral / Pending / Meta** | `pending`, `queued`, `skipped`, `draft`, `free_fallback`, `neutral`, rule names | `--bg-subtle` / `--text-secondary` + `--border-subtle` | Explicit text label |

**Overflow Rule (from `ui-ux-pro-max`):** Wrap badge collections with `flex flex-wrap gap-2`; single badges use `whitespace-nowrap min-w-0 truncate` (never clip inside fixed-height rows).

---

## 8. Tooltips (`Tooltip.jsx`)

- Used on collapsed sidebar icons (`68px` rail), icon-only controls, and truncated IDs/captions.
- Styled `--bg-offwhite` / `--text-on-offwhite` with `--shadow-elevated`, `rounded-md`, `text-[11px] font-medium`.
- Reveal on **both** mouse hover and keyboard `:focus-visible`.

---

## 9. Progress Bars / Usage Meters

- Track: `h-2 rounded-full` `--bg-subtle`, `overflow-hidden`.
- Fill: `--bg-inverse` with `role="progressbar"`, `aria-valuenow`, `aria-valuemin={0}`, `aria-valuemax={limit}`.
- **States:**
  - `0–79%`: Solid `--bg-inverse` fill.
  - `80–99%`: Striped monochrome `--meter-warning-pattern` + explicit `"X left"` helper text.
  - `100%` (limit reached): Full `--bg-inverse` bar + `"Limit reached"` badge + `Upgrade` link.
  - **Unlimited (`-1`):** `25%` opacity full-width subtle band + explicit **`Unlimited`** label (never divide by `-1`!).
  - **Zero Limit (`0`):** Empty track + **`0 allowed on current plan`** caption.

---

## 10. Charts (Recharts — Monochrome Only)

Use `recharts` (`ResponsiveContainer`) instead of ad-hoc CSS flex bars wherever hover tooltips and responsive axes help:
- **AreaChart / LineChart:** Daily comment & Messenger activity, 14-day platform usage trends. Series 1: `--chart-series-1` (`2px` stroke + subtle 12% opacity gradient); Series 2: `--chart-series-2` dashed (`strokeDasharray="4 4"`) so series stay distinguishable without color!
- **BarChart:** 6-month verified BDT revenue, top workspaces by usage, plan subscriber breakdown.
- **Gridlines:** Horizontal only, dashed `--chart-grid`.
- **Tooltip:** `MonoTooltip` (`--bg-offwhite` / `--text-on-offwhite`, `--shadow-elevated`, `tabular-nums`).
- **A11y Fallback:** Always display visible KPI totals or summary table beside each chart.

---

## 11. Empty States, Loading Skeletons, Error States & Toasts

- **EmptyState (`EmptyState.jsx`):** Centered monochrome icon (`32px`, `--text-muted`, `aria-hidden="true"`), concise title, 1-line explanation, optional single action CTA. Never fabricate fake placeholder rows.
- **Loading Skeleton (`TableSkeleton.jsx`):** Neutral pulsing `--bg-subtle` blocks matching real column/card dimensions (prevents CLS). Show spinner only on pending submit buttons.
- **Error Banner:** `--bg-offwhite` / `--text-on-offwhite`, `AlertTriangle` icon, human-readable message, optional `Retry` + `Dismiss` buttons (`role="alert"`). Map structured backend errors cleanly:
  - `401`: redirect/prompt re-login.
  - `403` (RBAC): clear `"Super Admin access required"` screen.
  - `403`/`429` (`subscription_limit_exceeded`): trigger **Limit Reached Modal** (see below).
  - `409`: conflict notice (e.g. duplicate TrxID or active paid subscription conflict).
- **Toast Notification:** Compact transient feedback pill (`toastVariants`, `role="status"`, `aria-live="polite"`), auto-dismiss `2.5–4s`, positioned cleanly without obscuring focused inputs.

---

## 12. Limit Reached Modal *(Spec for Reusable Upgrade Prompt)*

- Triggered automatically whenever backend returns `error: "subscription_limit_exceeded"`.
- Displays:
  - Metric label (e.g., `Comments / Day`, `Connected Pages`, `Automation Rules`).
  - Usage ratio: `used / limit` (`100 / 100 · 0 remaining`).
  - Current plan name + reset info (`Resets daily at 12:00 AM Asia/Dhaka` for daily quotas; `Resets on billing cycle start` for monthly quotas; `Free up capacity or upgrade` for resources).
  - Primary CTA: **`View Upgrade Plans`** → navigates to `/billing#available-plans`.
  - Secondary CTA: **`Close`** (`Escape` supported).
