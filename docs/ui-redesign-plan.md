# SalesPilot UI redesign plan

Status: **waiting for approval**. Nothing in `apps/web` changes until this plan is approved.

Scope: the signed-in app (`apps/web/src/app/(app)`), the auth pages, and the public pages
(`/book/[token]`, `/unsubscribe/[token]`). No API or behaviour changes. Every screen keeps its
current data, permissions and routes.

---

## 1. Where the UI is today

What helps:

- Styling is fully token-driven. `globals.css` holds every color, radius, shadow and duration,
  and `features/` hard-codes no colors. If we change the tokens and the primitives in
  `components/ui`, most of the app changes with them.
- Shared pieces are already in use: `Card` (359 uses), `StatusBadge` (111), `EmptyState` (94),
  `DataTable` (59).

What makes it feel basic:

| Problem | Evidence |
|---|---|
| A stock look | Inter + Poppins, the stock Tailwind green `#16A34A`, the same 2px radius on every surface |
| No visual hierarchy | Cards, inputs, dialogs and buttons share one radius and one shadow, so nothing reads as more important |
| Almost no motion | `motion.` appears 0 times in `features/`. Opening, saving and deleting give no visual feedback |
| Duplicated building blocks | 300 raw `<Table>` uses against 59 `<DataTable>`. `MetricCard`, `StatCard` and `DashboardWidget` overlap |
| Navigation doesn't match the product | The sidebar is a flat list of 15+ links. Outreach pages (Outbox, Inbox, Meetings) sit in between CRM pages |
| Page layouts are improvised | Every detail page and settings page lays itself out differently |
| The logo sits in a grey box | `logo.png` has a baked-in grey glow, so it looks pasted onto white |

---

## 2. Design direction: "the route"

The product has one idea: a person moves along a route, **found → organized → contacted →
replied → meeting**. The logo already draws this: nodes joined by a line, ending in an arrow.
The redesign is built around that route.

- **The signature (the one bold element):** a **stage rail**, a thin line of connected nodes in
  the logo's style. It shows where a lead, a campaign or the whole pipeline stands. It appears
  on the dashboard, on lead, contact and campaign headers, and in the sidebar's group order.
  Nothing else on the screen is decorative.
- **Everything else is quiet and precise.** It's a working tool used all day: dense tables,
  clear type, restrained color. Color carries meaning (status, AI, the route) and is never
  decoration.
- **AI content gets its own color.** Anything the AI wrote or decided (drafts, reply labels,
  research, ICP scores) carries one amber mark, so users always know what to review.

### Checked against generic defaults (what changed from the first draft)

- First draft: "keep Inter, add gradient KPI cards, glassy sidebar." That would fit any SaaS
  product, so I dropped it. The dashboard now opens with the stage rail funnel, not a row of
  big-number cards.
- List pages are **one full-width table panel**, not a grid of identical rounded cards.
- No all-caps labels above headings. Nav group names and section titles are sentence case.
  The current `overline` usages will be replaced.
- No monospace labels, no `→` in button text, no dot-separated meta strings.
- The radius varies by layer (section 3) instead of one value everywhere.

---

## 3. Tokens

### Color: light theme

| Name | Hex | Use |
|---|---|---|
| Canvas | `#F3F5F4` | App background behind panels |
| Surface | `#FFFFFF` | Panels, tables, dialogs |
| Ink | `#15211C` | Main text, sidebar background |
| Slate | `#5C6B66` | Secondary text, icons |
| Line | `#DFE5E2` | Borders, dividers, table rules |
| Route green | `#168A4A` | Brand: primary buttons, links, active nav, rail progress (white text checked for ≥ 4.5:1) |
| Signal green | `#2BD46E` | The logo's glow color: only the rail's "current" node and live indicators |
| AI amber | `#B7741A` text / `#FFF3DC` background | Anything the AI generated or classified |

Status colors stay semantic and are re-tuned to sit with this palette: success uses route green,
warning `#C2410C`, danger `#C42B2B`, info `#2563A8`.

### Color: dark theme (its own palette, not an inversion)

Canvas `#0E1512` · Surface `#141D19` · Raised `#1B2621` · Line `#26332D` · Text `#E6EEEA` ·
Slate `#93A39C` · Route green `#3DDC84` · AI amber `#F0B455`.

### Sidebar

The sidebar is **Ink in both themes**. The logo's green glow belongs on a dark ground, so the
mark finally looks right, and the app gets a firm structure on the left.

### Type

| Role | Family | Why |
|---|---|---|
| UI, body, tables | **IBM Plex Sans** (400 / 500 / 600) | Built for dense business UIs; clear at 13px; true tabular figures for numbers in tables |
| Page titles, big numbers | **Schibsted Grotesk** (600 / 700) | A sturdy, slightly condensed grotesque with a newsroom feel: gives titles weight without being playful |

Scale (14px base for app density, ratio ≈ 1.2): `12 · 13 · 14 · 16 · 19 · 23 · 28 · 34`.
Body line height 1.5. Table text is 13px with `tabular-nums`. Line length stays under 75
characters for any running text (descriptions, help text, email previews).

Both fonts load through `next/font/google`, as Inter and Poppins do today.

### Radius (by layer, not one value)

| Layer | Radius |
|---|---|
| Inputs, buttons, menu items | 6px |
| Panels, tables, cards | 10px |
| Dialogs, drawers, popovers | 14px |
| Status pills, avatars, switches | full |

### Elevation

Panels are flat with a 1px line border. Shadows only on things that float above the page:
dropdowns, popovers, dialogs, drawers and toasts. Three steps: `raised`, `overlay`, `modal`.

### Motion tokens

```css
--ease-out: cubic-bezier(0.22, 1, 0.36, 1);   /* default for things appearing */
--ease-in-out: cubic-bezier(0.65, 0, 0.35, 1); /* moving between two states */
--dur-fast: 160ms;   /* hover, press, toggles */
--dur-base: 240ms;   /* menus, tabs, bulk bar, row insert/remove */
--dur-slow: 420ms;   /* drawers, dialogs, the dashboard rail */
--stagger: 40ms;
```

`src/motion/tokens.ts` mirrors these for Framer Motion (already installed: `framer-motion` v11).
No GSAP: the app doesn't need scroll-driven choreography.

---

## 4. Layout

### App shell

```
┌────────────┬──────────────────────────────────────────────────────────┐
│ [logo]     │  Leads / Ada Lovelace            [⌘K Search]  🔔  (AL)  │  top bar: breadcrumb,
│            ├──────────────────────────────────────────────────────────┤  command palette,
│ Dashboard  │                                                          │  notifications, user
│            │  Page title                          [Secondary] [Primary]│
│ Find       │  One-line description                                    │
│  Leads     │  ───────────────────────────────────────────────────────  │
│  Sources   │  Tabs: Overview  Timeline  Lists                          │
│            │                                                          │
│ Organize   │  ┌──────────────────────────────────────────────────────┐│
│  Contacts  │  │ content panel                                        ││
│  Companies │  │                                                      ││
│  Lists ... │  └──────────────────────────────────────────────────────┘│
│            │                                                          │
│ Engage     │                                                          │
│  Campaigns │                                                          │
│  Outbox    │                                                          │
│  Inbox     │                                                          │
│  Meetings  │                                                          │
│            │                                                          │
│ Measure    │                                                          │
│  Reports   │                                                          │
│ ────────── │                                                          │
│ AI · Settings (pinned at the bottom, open as sub-nav)                 │
└────────────┴──────────────────────────────────────────────────────────┘
```

- Nav groups follow the route: **Find → Organize → Engage → Measure**. AI and Settings sit at
  the bottom because they're configuration, not daily work.
- The sidebar collapses to icons (state remembered), and becomes a drawer below 1024px.
- The ⌘K command palette (`cmdk`, already a dependency) jumps to any page or record and runs
  common actions (create lead, import CSV, new campaign).
- Content is left-aligned. The max width is 1440px for forms and detail pages; tables use the
  full width.

### Page patterns (every page uses one of four)

**List page:** Leads, Contacts, Companies, Campaigns, Lists, Segments, Outbox, Meetings
```
Title + description                                  [Import] [Create]
┌─ Filter bar: search · filters · saved views ──────────── density ─┐
│ ☐  Name            Status      Owner     ICP    Last activity      │
│ ☐  ...                                                             │
└────────────────────────────── pagination ─────────────────────────┘
          ┌ 3 selected · Add to list · Verify · Enrich · Export ┐   ← slides up on select
```

**Record page:** lead, contact, company, campaign
```
(AL) Ada Lovelace  · Interested           [Log call] [Send email] [⋯]
     Found ─●─ Organized ─●─ Contacted ─●─ Replied ─◉─ Meeting ─○     ← stage rail
Tabs: Overview  Timeline  Companies  Lists & segments  Audit
┌ main column (2/3) ──────────────────┐ ┌ properties (1/3) ──────────┐
│ timeline / tab content              │ │ Email      ada@acme.com ✓  │
│                                     │ │ Company    Acme (primary)  │
│                                     │ │ ICP score  82  [AI]        │
└─────────────────────────────────────┘ └────────────────────────────┘
```

**Settings page:** a sub-nav on the left, one form per section, a save bar that appears only
when something has changed.

**Focus page:** Inbox and the Outbox review queue. Two panes, list on the left and reading or
review pane on the right, with keyboard shortcuts (`j`/`k` to move, `a` to approve, `e` to
edit).

### Dashboard

The top is the **pipeline rail**: the route's five stages with counts and conversion between
them, read left to right. Below it: "Needs you" (drafts waiting for review, interested replies,
enrichment conflicts), then the campaign table and activity charts. No row of gradient
big-number cards.

---

## 5. Reusable components

Everything lives in `src/components`. Feature code composes these and doesn't style its own
layout.

### New

| Component | What it does |
|---|---|
| `AppSidebar`, `NavGroup`, `NavItem` | The grouped, collapsible sidebar; the active item has a sliding indicator |
| `TopBar` | Breadcrumb, command palette trigger, notifications, user menu |
| `StageRail` | The signature: stage nodes with states (done, current, upcoming, skipped); sizes `sm` (table cell), `md` (record header), `lg` (dashboard) |
| `RecordHeader` | Avatar or logo, name, status, stage rail, actions, tabs |
| `PropertyList` | Label / value pairs with inline edit and copy |
| `FilterBar` | Search, filter chips, saved views, density toggle |
| `BulkActionBar` | Floating bar that appears when table rows are selected |
| `KpiStat` | Replaces `MetricCard`, `StatCard` and `DashboardWidget`: value, change, sparkline, animated count |
| `AiMark`, `AiPanel` | The amber AI marker, and a panel for AI output with "generating" and "needs review" states |
| `SettingsLayout`, `SaveBar` | Sub-nav and the save bar that appears on unsaved changes |
| `SplitPane` | The two-pane layout for Inbox and Outbox |
| `motion/` set | `Reveal`, `Presence`, `AnimatedNumber`, `LayoutGroup` helpers: thin wrappers so features never write raw transition objects |

### Restyled (same API, so call sites don't change)

`Button`, `IconButton`, `Input`, `Textarea`, `Select`, `Combobox`, `MultiSelect`, `Checkbox`,
`Switch`, `Tabs` (sliding underline), `Badge`, `StatusBadge`, `Card` (becomes the flat panel),
`Table`, `DataTable` (sticky header, skeleton rows, row-insert animation), `Dialog`, `Drawer`,
`DropdownMenu`, `Popover`, `Tooltip`, `Toast`, `Skeleton`, `EmptyState` (small route
illustration + one clear action), `ErrorState`, `Timeline`, `PageHeader` (adds breadcrumbs, a
tabs slot and a meta line).

### Consolidated

- Raw `<Table>` list views move to `DataTable`. Small key/value tables inside detail panels
  become `PropertyList`.
- `MetricCard`, `StatCard` and `DashboardWidget` merge into `KpiStat`. The old names stay as
  re-exports until every call site has moved, then are removed.

---

## 6. Motion

Two rules from the motion guidance: **one orchestrated moment**, and **motion that answers
what the user did**.

The orchestrated moment: the **dashboard's first load in a session**. The pipeline rail draws
left to right, nodes light in order, and the counts tick up. Under 1.2 seconds in total, once
per session.

Motion that answers the user:

| Trigger | Motion |
|---|---|
| Navigate to a page | Content fades in with a 6px rise, 160ms. The shell never moves |
| Switch a nav item or tab | The active indicator slides to the new item (`layoutId`) |
| Select table rows | The bulk bar slides up from the bottom; the count updates in place |
| Create or delete a row | The row expands in or collapses out; other rows move into place |
| Open a drawer or dialog | Drawer slides from the right; dialog fades and scales from 0.97 |
| Save | Button shows a spinner, then a check for 600ms; toast slides in |
| AI generating | An amber shimmer runs across the draft until text arrives, then the text fades in |
| Data loading | Skeletons shaped like the real content, with a slow shimmer |
| Stage change on a record | The rail's progress line extends to the new node |

Rules:

- Only `transform` and `opacity` are animated, never width, height or position. Row
  insert and remove use Framer's `layout`.
- `MotionConfig reducedMotion="user"` wraps the app. With reduced motion on, every movement
  becomes a plain fade or an instant change. The existing global CSS rule stays.
- No scroll-triggered reveals in the app. Content is always visible without JavaScript
  animation finishing.

---

## 7. Phases

Each phase ends with typecheck, lint and tests passing and a screenshot check (light, dark,
mobile). Each phase is its own commit, so we can review or roll back one step.

| Phase | Work | What you'll see after it |
|---|---|---|
| 1. Foundations | New tokens in `globals.css` and `tailwind.config.ts`, fonts, motion tokens, `MotionConfig` | The whole app changes palette, type and radius at once |
| 2. Primitives | Restyle the `components/ui` set from section 5 | Every button, input, table, dialog and menu looks new |
| 3. Shell | `AppSidebar`, `TopBar`, command palette, route-ordered nav, logo on Ink | New navigation and frame |
| 4. Patterns | `PageHeader` v2, `RecordHeader`, `StageRail`, `PropertyList`, `FilterBar`, `BulkActionBar`, `KpiStat`, `AiMark`, `SettingsLayout`, `SplitPane`, motion helpers | Building blocks ready |
| 5. Pages | Move pages onto the patterns, in this order: Dashboard → Leads → Contacts → Companies → Campaigns → Outbox → Inbox → Meetings → Lists & Segments → Duplicates & Enrichment review → Reports → AI → Settings → Auth → public pages | Each page redesigned in turn |
| 6. Clean-up and QA | Remove the old stat components and leftover raw tables; contrast check; keyboard pass; reduced-motion pass; mobile pass at 375px | Finished |

Not changed: API calls, React Query hooks, form validation, permissions and guards, route
paths, test IDs that tests rely on.

---

## 8. Decisions needed before I start

1. **Landing page.** It was redone recently (`Merge main into feature/crm-experience (landing
   hero)`). Should I leave it as it is, or bring it onto the new tokens and fonts at the end?
2. **Branch.** I suggest a new branch `feature/ui-redesign`, cut from `feature/crm-experience`.
3. **Logo.** Keep `logo.png`, or let me redraw the same mark as a clean SVG with a transparent
   background, so it's sharp at every size and works on light and dark surfaces?
4. **Dark sidebar in light mode.** The plan puts the sidebar on Ink in both themes. Fine, or
   do you want a light sidebar in light mode?
