# MJ Management — Design System (`MJ_DESIGN_SYSTEM.md`)

**Product:** MJ Management — Facebook Page Management SaaS
**Stack (Verified):** React 19 + Vite 8 (JavaScript only, no TypeScript), Tailwind CSS v4 (`@tailwindcss/vite`), React Router v7, Lucide React, Recharts 3, Motion 15, TanStack React Query v5
**Design Intelligence Source:** `ui-ux-pro-max` skill (`--design-system`, `typography`, `chart`, `ux`, `icons`, `html-tailwind`, `react`)
**Status:** Design specification only (no existing components modified)

---

## 1. Design Dials & Architectural Direction

Generated via `ui-ux-pro-max`:

| Dial | Score | Meaning for MJ Management |
|---|---:|---|
| **Variance** | `3/10` | Centered, disciplined Swiss grid — predictable scanning across Customer & Admin screens |
| **Motion** | `3/10` | Subtle, crisp micro-interactions (150–280ms); zero gratuitous bounce or blur |
| **Density** | `8/10` | Dense operational SaaS dashboard — high information clarity with crisp 1px borders |

**Resolved Pattern:** **App Shell** (`Collapsible Sidebar + Filter/Action Toolbar + KPI Strip + Data Table / Card Grid + Detail Modal/Drawer`)
**Resolved Style:** **Minimalism & Swiss Style** — crisp 1px hairline borders, high contrast monochrome surfaces, tabular numeric alignment, generous grouping whitespace, zero visual noise.

### Brand-Specific Overrides vs Generic Skill Defaults
The generic `ui-ux-pro-max` palette search returned slate-navy (`#0F172A`), green (`#22C55E`), and red (`#EF4444`). **MJ Management explicitly overrides those hex values** to preserve its established brand identity:
- **Strict Monochrome Palette:** Black, white, off-white, and neutral zinc grays **only**.
- **Zero Blue Accent:** No blue/indigo/slate-blue cast anywhere in surfaces, buttons, charts, rings, or links.
- **No Unapproved Chromatic Accents:** Status distinction uses **surface polarity + border weight + icon + explicit text label** (never color alone — satisfies WCAG `color-not-only`).
- **Font Continuity:** Keeps existing `Inter` stack (already loaded in `frontend/src/index.css`) paired with `JetBrains Mono` / `Fira Code` tabular monospace strictly for prices (`৳`), IDs (`TrxID`, `MJ-INV-...`), API tokens, and numeric tables. *(Optional upgrade: load `Fira Sans` + `Fira Code` from Google Fonts if desired for sharper technical personality — documented in `MJ_DESIGN_TOKENS.md`.)*

---

## 2. Core Principles

1. **Monochrome Hierarchy First:** Primary action = high-contrast inverse surface (`--bg-inverse` / `--text-inverse`). Secondary = hairline surface (`--bg-surface` / `--border-subtle`). Warnings/Failures = inverted off-white pill with explicit icon and dot indicator (`--bg-offwhite` / `--text-on-offwhite`).
2. **Real Data Only:** Never display hardcoded demo figures, placeholder prices, fake payment accounts, or fake revenue. Empty databases show `0` or a legitimate EmptyState.
3. **One Primary CTA per View:** Each page/section has exactly one inverse-solid primary button; all sibling controls use secondary outline or subtle ghost styles.
4. **No Layout Shift (CLS < 0.1):** Reserve explicit dimensions for skeletons, charts, logos, and modals.
5. **Tabular Numerals Everywhere:** Apply `tabular-nums` on every KPI counter, BDT price (`৳799`), progress percentage, invoice amount, and table numeric column.
6. **Status Never by Color Alone:** Pair every badge, alert, and chart series with an icon, pattern/fill polarity, or clear text label.
7. **Server-Authoritative UX:** Frontend displays limits, eligibility, and roles purely for clarity; backend remains authoritative for `401`, `403`, `409`, `429`, and validation states.

---

## 3. Existing Frontend Audit Summary

### Already Built & Preserved
- **Theme System:** `ThemeContext.jsx` + `[data-theme="dark"]` (default) and `[data-theme="light"]` tokens in `frontend/src/index.css`.
- **Layouts:** `AppLayout.jsx` (20-route collapsible customer sidebar + mobile drawer + notification bell + theme toggle + profile shortcut) and `AdminLayout.jsx` (8-group collapsible Super Admin sidebar including `Business Overview`).
- **Motion System:** `frontend/src/utils/motion.js` (`EASE_SMOOTH`, `TRANSITION_FAST`, `TRANSITION_BASE`, `pageVariants`, `staggerContainer`, `fadeUpItem`, `modalContentVariants`, `toastVariants`) wrapped in `<MotionConfig reducedMotion="user">`.
- **Reusable Primitives (17 components in `src/components/`):** `PageHeader`, `StatCard`, `StatusBadge`, `DataTable`, `TableSkeleton`, `EmptyState`, `Modal`, `ConfirmDialog`, `DetailsDrawer`, `FilterDropdown`, `SearchInput`, `Pagination`, `Tabs`, `Tooltip`, `ThemeToggle`, `MjLogo`, `PageTransition`.
- **Live Pages:** Customer Dashboard (`DashboardPage.jsx`), Customer Billing (`BillingPage.jsx`), Admin Business Overview (`AdminBusinessOverviewPage.jsx`), Admin Billing (`AdminBillingPage.jsx`), Comments, Messenger, AI Settings, Facebook Pages, Audience & Customers.

### Identified Polish Gaps (for Future Implementation Phase)
1. **Focus Rings (HIGH — A11y):** `mj-input:focus` currently sets `outline: none` and relies only on a subtle border-color change. Add a visible `2px` high-contrast focus ring (`focus-visible:outline-2 focus-visible:outline-offset-2`).
2. **Modal Focus Trap & Return Focus (HIGH — A11y):** `Modal.jsx` handles `Escape` and overlay click, but does not yet trap `Tab`/`Shift+Tab` inside or return focus to the opener on close.
3. **Muted Text Contrast (MEDIUM — A11y):** In dark mode, `--text-muted` (`#71717a`) on `--bg-surface` (`#121215`) is `~4.0:1` — slightly below `4.5:1` for small body text. Raise to `#8c8c96` (~5.4:1) for readable metadata/labels in a future pass.
4. **Light Mode Muted Contrast (MEDIUM — A11y):** `#71717a` on `#ffffff` is `~4.8:1` (passes!), on `#f4f4f5` is `~4.3:1` — darken slightly to `#5e5e66` on subtle surfaces.
5. **Recharts in Admin Business Overview:** `AdminBusinessOverviewPage.jsx` currently uses CSS bar flex divs (`MiniBarChart`). Standardizing on `recharts` (`ResponsiveContainer` + `BarChart` / `AreaChart` + `MonoTooltip`) unlocks full keyboard/hover tooltips and responsive axes.
6. **Input Preservation & Field-Level Errors:** Payment submission and admin forms should preserve all user inputs on `400`/`409`/`422` errors and display inline messages with `aria-describedby`.
7. **Live Team & Moderator Backend:** `TeamMembersPage.jsx` is currently a **demo UI** (`DEMO_TEAM_MEMBERS`, roles `Owner/Admin/Manager/Agent/Viewer`). Backend invitation APIs are not implemented yet.
8. **Unused Demo Exports:** `DEMO_PLANS` / `DEMO_INVOICES` still live in `data/saasDemoData.js` (unreferenced by live Billing pages) and `Growth Plan` remains in `data/demoData.js:6`.

---

## 4. Typography System

- **UI Sans:** `Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif` (existing) — crisp geometric legibility on dark and light surfaces.
- **Data / Code Mono:** `ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Fira Code", monospace` — used exclusively for `৳` price columns (optional tabular sans), `TrxID`, `MJ-INV-YYYYMM-NNNNN`, Facebook Post IDs, API key masks, and reference IDs.
- **Bangla Script Fallback:** Add `"Noto Sans Bengali", "Hind Siliguri"` to the fallback stack so Bangla comments, Messenger threads, and AI replies render evenly alongside English UI labels.

| Role | Size | Weight | Line Height | Tracking | Usage |
|---|---:|---:|---:|---:|---|
| Display / Plan Price | `30px` (`1.875rem`) | `600` | `1.15` | `-0.025em` | Pricing card `৳799`, hero KPIs |
| Page Title (`h1`) | `22px–24px` | `600` | `1.25` | `-0.02em` | `PageHeader` title |
| KPI Figure | `24px` (`1.5rem`) | `600` | `1.2` | `-0.02em` | `StatCard` value (`tabular-nums`) |
| Section Heading (`h2`) | `16px` (`1rem`) | `600` | `1.35` | `-0.01em` | Card/panel titles |
| Subheading (`h3`) | `14px` (`0.875rem`) | `600` | `1.4` | `0` | Pricing tier titles, modal headers |
| Body | `14px` (`0.875rem`) | `400` | `1.55` | `0` | Comments, messages, instructions |
| Control / Table Cell | `13px–12px` | `400–500` | `1.45` | `0` | Nav items, buttons, dense tables |
| Micro Label / Badge | `11px` (`0.6875rem`) | `500–600` | `1.25` | `+0.02em` / `+0.08em` uppercase | Table headers, sidebar group labels, status pills |

---

## 5. Responsive Breakpoints & Layout Shell

| Breakpoint | Width | Sidebar | Content Grid | Tables |
|---|---:|---|---|---|
| **Mobile** | `< 640px` (`375px` test) | Slide-over drawer + `56px` sticky top bar | 1-column stack, full-width CTAs | Horizontal scroll inside `.mj-surface overflow-x-auto` OR stacked summary cards |
| **Tablet** | `640px–1023px` (`768px` test) | Slide-over drawer | 2-column KPIs & pricing cards | Scrollable table with sticky first column optional |
| **Desktop** | `1024px–1279px` (`1024px` test) | Sticky collapsible (`68px` ↔ `252px`) | 3–4 col KPIs, 2 col pricing, 12-col split cards | Full multi-column tables |
| **Wide Desktop** | `>= 1280px` (`1440px` test) | Sticky collapsible | Max container `max-w-6xl` (`1152px`, `max-w-7xl` optional on dense Admin tables), 4-col pricing grid | Full tables with zero horizontal scroll |

---

## 6. Motion Guidelines (Subtle Tier `3/10`)

- **Respect Reduced Motion:** `<MotionConfig reducedMotion="user">` wraps the entire app (already implemented).
- **Shared Easing:** `EASE_SMOOTH = [0.22, 1, 0.36, 1]` (smooth deceleration).
- **Durations:** Micro hover/focus `150ms`; fast UI pop/toast `200ms`; modal enter `220ms` / exit `150ms` (exit faster than enter!); page transition `260ms` / exit `160ms`.
- **Stagger:** `30–50ms` per item, capped to 1–2 focal groups per viewport.
- **Performance Rule:** Animate **only** `transform` and `opacity` (never `width`/`height`/`top`/`left`, except sidebar collapse width handled once on desktop).

---

## 7. Accessibility Guidelines (WCAG 2.2 AA Baseline)

1. **Contrast:** `>= 4.5:1` for normal text, `>= 3:1` for large text & UI control borders/focus rings in **both** dark and light themes.
2. **Focus Visibility:** Every interactive control needs a clear `2px` outline with `2px` offset (`focus-visible`), never obscured by sticky headers.
3. **Keyboard Navigation:** Logical tab order, `Escape` closes modals/drawers, focus trapped inside open modals and returned to the opener on close.
4. **Icon Semantics:** Use `lucide-react` exclusively (zero emoji icons). Decorative icons alongside visible labels get `aria-hidden="true"`; icon-only buttons require `aria-label`.
5. **Touch Targets:** Minimum `36–44px` interactive height on mobile (`>= 24×24px` web AA minimum) with `>= 8px` gap between adjacent buttons.
6. **Forms:** Visible `<label htmlFor>` (never placeholder-only), inline error below field linked via `aria-describedby`, preserve inputs on failed submit, disable submit button during pending mutations.
7. **Live Regions:** Announce toast/limit/status updates via `role="status"` / `aria-live="polite"` without stealing focus.

---

## 8. Design Quality Review (Pre-Implementation Checklist)

| Category | Status | Assessment |
|---|---|---|
| Visual Consistency | **PASS** | Strict black/white/off-white palette, zero blue accents, unified `mj-surface` & border tokens |
| Responsive Behavior | **PASS** | Mobile-first grids verified conceptually for `375 / 768 / 1024 / 1440px` |
| Typography Hierarchy | **PASS** | Clear `30px → 24px → 16px → 14px → 12px → 11px` scale with `tabular-nums` & Bangla fallback |
| Spacing Consistency | **PASS** | Strict 4px base scale (`4 / 8 / 12 / 16 / 20 / 24 / 32px`) |
| Information Density | **PASS** | Tuned to `8/10` dense SaaS operations without visual clutter |
| Accessibility | **NEEDS POLISH** | Add focus rings, modal focus trap, and bump dark-mode `--text-muted` from `#71717a` → `#8c8c96` |
| UX Clarity | **PASS** | Clear distinction between live DB features and planned/deferred features (Team API, PDF export, Proof upload) |
