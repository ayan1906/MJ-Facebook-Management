# MJ Management — Design Tokens (`MJ_DESIGN_TOKENS.md`)

Single source of truth mapping **existing verified tokens** (`frontend/src/index.css` & `frontend/src/utils/motion.js`) plus **recommended additive tokens** for accessibility, spacing, radius, z-index, and typography.

> Strict rule: **Zero blue accents.** All surfaces, borders, rings, and chart fills stay strictly black, white, off-white, and neutral zinc grays.

---

## 1. Color Tokens (Dark & Light Themes)

### Existing Tokens (Verified in `frontend/src/index.css`)

| Semantic Token | Dark Mode (`[data-theme="dark"]`, default) | Light Mode (`[data-theme="light"]`) | Purpose |
|---|---|---|---|
| `--bg-app` | `#09090b` | `#f7f7f7` | Page canvas background |
| `--bg-sidebar` | `#0e0e11` | `#f2f2f3` | Collapsible navigation sidebar |
| `--bg-surface` | `#121215` | `#ffffff` | Primary cards, tables, modals, inputs |
| `--bg-surface-elevated` | `#18181c` | `#ffffff` | Active nav pill, elevated popovers |
| `--bg-surface-hover` | `#1e1e23` | `#f4f4f5` | Hover row & secondary button hover |
| `--bg-subtle` | `#16161a` | `#f4f4f5` | Nested panels, table headers, meter tracks |
| `--bg-offwhite` | `#f5f5f4` | `#f5f5f4` | High-attention alert banners, failed/error pills, tooltips |
| `--bg-inverse` | `#fafafa` | `#09090b` | Primary button fill, active toggle, high-contrast badges, chart primary bar |
| `--bg-inverse-hover` | `#e4e4e7` | `#27272a` | Primary button hover fill |
| `--text-primary` | `#fafafa` | `#09090b` | Headings, KPI figures, primary body text |
| `--text-secondary` | `#a1a1aa` | `#52525b` | Descriptions, metadata, inactive nav items |
| `--text-muted` | `#71717a` *(see note)* | `#71717a` | Captions, placeholders, timestamps |
| `--text-inverse` | `#09090b` | `#fafafa` | Text on `--bg-inverse` |
| `--text-on-offwhite` | `#18181b` | `#18181b` | Text on `--bg-offwhite` |
| `--border-subtle` | `rgba(255, 255, 255, 0.08)` | `#e4e4e7` | Default 1px card/table/divider borders |
| `--border-strong` | `rgba(255, 255, 255, 0.16)` | `#d4d4d8` | Emphasized controls, toggle tracks, alert borders |
| `--border-focus` | `rgba(255, 255, 255, 0.36)` | `#52525b` | Focused input / highlighted current plan card |

> **Recommended A11y Adjustment (non-breaking):** For strict WCAG 2.2 AA (`>= 4.5:1`) on dark surfaces, bump `--text-muted` in dark mode from `#71717a` (`~4.0:1` on `#121215`) to **`#8c8c96`** (`~5.4:1`). Keep `#71717a` or darken to `#5e5e66` on light `#f4f4f5` subtle panels.

### Recommended Additive Semantic Tokens

| Token | Dark Mode | Light Mode | Purpose |
|---|---|---|---|
| `--focus-ring` | `#fafafa` | `#09090b` | `2px` `outline` color for `:focus-visible` |
| `--chart-series-1` | `#fafafa` | `#09090b` | Primary series (e.g., Comments / Verified Revenue) |
| `--chart-series-2` | `#a1a1aa` | `#52525b` | Secondary series (e.g., Messenger / Successful Replies) |
| `--chart-series-3` | `#52525b` | `#a1a1aa` | Tertiary series (e.g., Pending / Free Tier) |
| `--chart-grid` | `rgba(255, 255, 255, 0.06)` | `#e4e4e7` | Horizontal dashed gridlines |
| `--overlay-backdrop` | `rgba(0, 0, 0, 0.65)` | `rgba(9, 9, 11, 0.45)` | Modal & mobile drawer backdrop |
| `--meter-warning-pattern` | `repeating-linear-gradient(45deg, #fafafa, #fafafa 4px, #a1a1aa 4px, #a1a1aa 8px)` | `repeating-linear-gradient(45deg, #09090b, #09090b 4px, #52525b 4px, #52525b 8px)` | Non-color visual distinction at `>= 80%` usage |

---

## 2. Typography Tokens

```css
--font-sans: Inter, "Noto Sans Bengali", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
--font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Fira Code", monospace;

--text-2xs: 0.625rem;   /* 10px — sidebar uppercase group headers only */
--text-xs:  0.6875rem;  /* 11px — badges, table headers, micro helper text */
--text-sm:  0.75rem;    /* 12px — dense table cells, compact buttons */
--text-md:  0.8125rem;  /* 13px — sidebar nav links */
--text-base: 0.875rem;  /* 14px — body copy, inputs, card headings */
--text-lg:  1rem;       /* 16px — section headings */
--text-xl:  1.25rem;    /* 20px — secondary KPI / plan prices */
--text-2xl: 1.5rem;     /* 24px — PageHeader h1, primary KPI */
--text-3xl: 1.875rem;   /* 30px — hero plan price (৳799) */
```

*Optional Google Font pairing from `ui-ux-pro-max`:* `Fira Sans` + `Fira Code` (if upgrading typography beyond `Inter`).

---

## 3. Spacing Scale (Dense Dashboard `8/10`, 4px Base)

| Token | Value | Tailwind | Typical Usage |
|---|---:|---|---|
| `--space-1` | `4px` | `p-1 / gap-1` | Icon-to-text micro gap |
| `--space-2` | `8px` | `p-2 / gap-2` | Adjacent buttons, badge clusters |
| `--space-3` | `12px` | `p-3 / gap-3` | Dense KPI grid gap, toolbar gap, nested subtle boxes |
| `--space-4` | `16px` | `p-4 / gap-4` | Standard card padding, grid gap |
| `--space-5` | `20px` | `p-5 / gap-5` | Pricing card padding, modal body, major section gap |
| `--space-6` | `24px` | `p-6 / gap-6` | Page vertical rhythm (`space-y-6`) |
| `--space-8` | `32px` | `px-8 / py-8` | Desktop shell horizontal padding |

---

## 4. Border Radius Scale

| Token | Value | Tailwind | Component |
|---|---:|---|---|
| `--radius-sm` | `6px` | `rounded-md` | Status badges, micro action buttons, sidebar icon box |
| `--radius-md` | `8px` | `rounded-lg` | Buttons, inputs, selects, tooltips, nested boxes |
| `--radius-lg` | `12px` | `rounded-xl` | Cards, tables, alert banners, KPI cards |
| `--radius-xl` | `16px` | `rounded-2xl` | Modals, slide-over drawers |
| `--radius-full` | `9999px` | `rounded-full` | Progress meters, toggle switches, avatars, status dots |

---

## 5. Elevation & Shadow Tokens

| Token | Dark Mode | Light Mode | Usage |
|---|---|---|---|
| `--shadow-card` | `0 1px 2px rgba(0, 0, 0, 0.45)` | `0 1px 2px rgba(9, 9, 11, 0.04)` | `.mj-surface` cards and tables |
| `--shadow-elevated` | `0 10px 30px rgba(0, 0, 0, 0.55)` | `0 10px 30px rgba(9, 9, 11, 0.08)` | Modals, dropdowns, chart tooltips, notification popover |

---

## 6. Z-Index Layers

| Layer | Z-Index | Element |
|---|---:|---|
| Base | `0` | Page content, cards, tables |
| Sticky Bar | `20` | Sticky desktop top bar, sticky table header |
| Popover / Dropdown | `30` | Notification bell, filter menus, tooltips |
| Overlay / Drawer | `50` | Mobile sidebar drawer, modals, confirm dialogs |
| Toast | `60` | Transient live-region feedback banners |

---

## 7. Motion Tokens (Verified in `frontend/src/utils/motion.js`)

- `EASE_SMOOTH`: `[0.22, 1, 0.36, 1]`
- `TRANSITION_FAST`: `{ duration: 0.2, ease: EASE_SMOOTH }`
- `TRANSITION_BASE`: `{ duration: 0.28, ease: EASE_SMOOTH }`
- **Exit ratio:** `150–160ms` (faster than enter `200–280ms`)
- **Stagger:** `0.05s` per child (`delayChildren: 0.03s`)

---

## 8. W3C DTCG Token Export (Dark Default Semantic Snapshot)

```json
{
  "$description": "MJ Management Monochrome Design Tokens (Dark default; light theme overrides surface/text pairs via [data-theme='light']).",
  "color": {
    "bg": {
      "app": { "$value": "#09090b", "$type": "color" },
      "sidebar": { "$value": "#0e0e11", "$type": "color" },
      "surface": { "$value": "#121215", "$type": "color" },
      "elevated": { "$value": "#18181c", "$type": "color" },
      "subtle": { "$value": "#16161a", "$type": "color" },
      "offwhite": { "$value": "#f5f5f4", "$type": "color" },
      "inverse": { "$value": "#fafafa", "$type": "color" }
    },
    "text": {
      "primary": { "$value": "#fafafa", "$type": "color" },
      "secondary": { "$value": "#a1a1aa", "$type": "color" },
      "muted": { "$value": "#8c8c96", "$type": "color", "$description": "Recommended AA contrast bump over current #71717a" },
      "inverse": { "$value": "#09090b", "$type": "color" },
      "onOffwhite": { "$value": "#18181b", "$type": "color" }
    },
    "border": {
      "subtle": { "$value": "rgba(255, 255, 255, 0.08)", "$type": "color" },
      "strong": { "$value": "rgba(255, 255, 255, 0.16)", "$type": "color" },
      "focus": { "$value": "rgba(255, 255, 255, 0.36)", "$type": "color" }
    }
  },
  "font": {
    "sans": { "$value": "Inter, \"Noto Sans Bengali\", -apple-system, BlinkMacSystemFont, \"Segoe UI\", Roboto, sans-serif", "$type": "fontFamily" },
    "mono": { "$value": "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, \"Fira Code\", monospace", "$type": "fontFamily" }
  },
  "radius": {
    "sm": { "$value": "6px", "$type": "dimension" },
    "md": { "$value": "8px", "$type": "dimension" },
    "lg": { "$value": "12px", "$type": "dimension" },
    "xl": { "$value": "16px", "$type": "dimension" },
    "full": { "$value": "9999px", "$type": "dimension" }
  }
}
```
