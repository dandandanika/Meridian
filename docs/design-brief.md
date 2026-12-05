# Meridian — UI Design Brief (v4, Figma-aligned)

Faithful to the Figma style sheet. Editorial fintech: white canvas, fine grey lines, **EB
Garamond** headings, **Inter** body, a single **burgundy** accent, and a four-stop risk ramp.
Layout is fixed: left menu · title (top-left) + action (top-right) · selectable tabs · content,
everything separated by thin grey lines. Soft 6–10px corners. Near-monochrome — colour appears
only on the accent and on risk dots/tags.

---

## Color Palette
- **Background:** `#FFFFFF` — main canvas.
- **Shaded (surface fill):** `#FBFAFA` — nested panels, table headers, summary areas, hovers.
- **Lines / borders:** `#D9D9D9` — every divider, card edge, input outline, tab underline track.
  - hover/emphasis `#C4C4C4`
- **Accent (burgundy):** `#A51E40` — primary buttons, links, active-tab underline, brand mark,
  focus. hover/deep `#8A1936` · tint bg `#FBEEF2` · border `rgba(165,30,64,0.30)`.

**Text**
- **Heading (Newsreader):** `#1A1A1A` (near-black) — page titles, section headers, wordmark.
- **Subheadings (Inter):** `#4D5055` — card/section titles, strong body, model names. (= text-primary)
- **Sub-subheadings (Inter):** `#727889` — labels, meta, captions, helper. (= text-secondary)
- **Hint/placeholder:** `#9BA1AB` (= text-tertiary)
- **Strong numbers** (e.g. "US$0.00", stat values): near-black `#1A1A1A`, Inter, weight 600.

**Risk ramp** (high → low; the four Figma risk-score colours)
- `#AE3856` — High risk / **bias detected**
- `#A55D1E` — Moderate risk (orange)
- `#B7A506` — **Inconclusive / limited power** (mustard)
- `#68A03E` — Low risk / **clear**
- No-data / neutral: grey `#9BA1AB`.

Colour discipline: near-monochrome. Burgundy = interaction only. The risk ramp appears **only
as small dots** on tags/bands and in the diverging evidence chart. No coloured pill fills, no
coloured numbers, no coloured notice boxes — everything else is black-ink / grey / white.

**Dark mode:** canvas `#15171C` · shaded `#1C1F26` · lines `rgba(255,255,255,0.12)` · heading
`#F3F3F2` · subheading `#C2C6CE` · sub-subheading `#8A909B` · accent `#D36A86`. Risk ramp lightens one step.

## Typography
- **Headings:** **Newsreader** (Google Fonts), weight 400–500, near-black `#1A1A1A`,
  normal tracking. Page title ~33–38px; section headers ~22–24px; wordmark ~21px.
- **Subheadings / card titles:** Inter, weight 600, `#4D5055`, 15–16px.
- **Body / UI:** Inter, weight 400, `#4D5055`; `tabular-nums` on all figures.
- **Labels / meta:** Inter, weight 400, `#727889`, 12–13px.
- **Numbers / stat values:** Inter, weight 600, near-black.
- **Weights:** 400 / 500 / 600. Garamond stays 400–500 (never heavy).
- **Size Scale:** 12 / 14 / 16 / 20 / 24 / 32 / 40 / 48px.

## Spacing Scale
4px base: **4, 8, 12, 16, 24, 32, 48, 64px**. Generous whitespace; the design breathes.

## Border Radius (soft, 6–10px)
- **Small** (chips, inputs, dots): `6px`
- **Medium** (buttons): `8px`
- **Large** (cards, modals, drawers): `10px`
- **Full** (status pills, avatars): `9999px`

## Shadows
Flat. Depth = thin `#D9D9D9` lines + the `#FBFAFA` shaded fill + whitespace. Shadow only on
floating layers (popover, drawer, mobile nav): `0 6px 24px rgba(26,26,26,0.10)`.

## Layout (fixed — matches the Figma)
```
┌──────────┬───────────────────────────────────────────────┐
│ MENU BAR │  Title (Garamond, top-left)        [Action btn]│  ← top-right
│ (left)   │  ───────────────────────────────────────────  │
│ logo     │  ◦ Tab   ◦ Tab   ◦ Tab        (active=burgundy │
│ Meridian.│  ────────────────────────────  underline)     │  ← thin grey line full width
│ nav…     │                                                │
│          │  Section header (Garamond)                     │
│ avatar ◦ │  Card ……………………………………… (thin grey line, 10px)   │
└──────────┴───────────────────────────────────────────────┘
```
- **Left menu bar:** white, 1px `#D9D9D9` right border. Wordmark "Meridian**.**" at top
  (Garamond, burgundy period). Nav items below; **avatar circle pinned bottom**. Active nav =
  subtle `#FBFAFA` pill.
- **Header:** page title top-left (Garamond), primary/secondary action top-right.
- **Tabs:** a row of selectable text tabs under the title; active tab has a 2px **burgundy**
  underline + near-black text, inactive `#727889`. A full-width 1px `#D9D9D9` line sits under
  the tab row, dividing header from content.
- **Shaded body:** the whole content column is filled `#FBFAFA` so white cards lift off it.
  The sidebar's vertical 1px `#D9D9D9` line + a horizontal 1px line across the top of the
  content meet at the corner, framing the shaded area.
- **Content:** section headers (Garamond) + cards. Cards = **white**, 1px `#D9D9D9`, radius 10px,
  no shadow — they sit on the shade. Callouts, risk-band pills and the reduce-bias card are
  white too (so they don't disappear into the `#FBFAFA`).
- Apply the tabbed shell to the **Model Report** (tabs: Overview · Evidence · Reduce bias).
  Other pages use the same header + thin divider, without tabs.

## Component Patterns
- **Buttons:** height 38px (sm 32px); radius 8px; Inter 14px/500.
  - Primary: burgundy bg, white text; hover `#8A1936`.
  - Secondary: white bg, 1px `#D9D9D9`, ink text; hover `#FBFAFA`. (Outlined "All Models" style.)
  - Focus-visible: 3px ring `rgba(165,30,64,0.28)`.
- **Inputs:** height 38px; radius 8px; 1px `#D9D9D9`; placeholder `#9BA1AB`. Focus: burgundy
  border + 3px tint ring.
- **Cards:** white; 1px `#D9D9D9`; radius 10px; padding 20–24px; no shadow. Shaded inner
  panels use `#FBFAFA`.
- **Tabs:** see Layout. Text tabs, burgundy underline on active.
- **Tags / state chips:** quiet — a 6px risk-ramp dot + grey label, no fill, no border.
- **Risk band:** `#FBFAFA` pill + a 7px risk-ramp dot + near-black label; click → score explainer.
- **Tables:** 1px `#D9D9D9` row lines; header row Inter normal-case grey; hover `#FBFAFA`.

## Rules
1. Never use colours outside this palette.
2. Always use the spacing scale.
3. Radius per element: chip/input 6–8 · button 8 · card/modal 10 · pill full.
4. When in doubt, add whitespace.
5. Near-monochrome: burgundy = interaction; risk ramp = risk dots only; nothing else coloured.
6. Headings Newsreader / near-black; subheadings Inter `#4D5055`; meta Inter `#727889`.
7. Flat — thin `#D9D9D9` lines + `#FBFAFA` fills carry structure; shadow only on floating layers.

## What changes from v3
- Accent indigo → **burgundy `#A51E40`**.
- Serif Source Serif 4 → **Newsreader**; heading ink → near-black `#1A1A1A`.
- Text greys retuned to `#4D5055` / `#727889`; lines to `#D9D9D9`; shaded fill `#FBFAFA`.
- Risk colours → the four-stop ramp (incl. mustard `#B7A506` for inconclusive).
- Radii 8/6/4 → **10/8/6**.
- **Model Report gains tabs** (Overview · Evidence · Reduce bias) under the title, with the
  thin-line header/content separation from the Figma.
- Sidebar gains the "Meridian." burgundy-period wordmark + a bottom avatar.
