# Design

## Direction contract

**THESIS.** Two runs of one migration. The public site is a dark desk with two
bone record panels: the left keeps three private definitions and no shared
event, the right keeps the record, the 409, and the current definition. The page
proves the difference rather than naming an enemy and a weapon. The app is the
instrument that keeps the record. Dark is the default; the light app theme is the
day alternate.

**OWN-WORLD.** A near-black dot-grid desk; bone record panels with ink text and
1px rules; Public Sans for the page voice; Azeret Mono for data, timestamps,
agents, events, and the 409; Libre Caslon only for the word `safe` and the
wordmark. Ember is the signal, rose the private/no-shared-event state, iris the
agent lane, cyan the synced state. Flat panels, 10-12px radius, no gradients,
halftone, glow, or glass. The one gradient is the shared brand ring.

**STORY.** The visitor sees the same migration run twice. The left run has three
private definitions and stops at `no shared event`. The right run has #412, the
409, the sync, the challenge, the confirm, and the current definition. The
visitor then sees the word ledger and the map, the handoff use cases, and the
install.

**FIRST VIEWPORT.** A side rail reads `three agents / one word`; the headline is
`Same migration. Twice.` in Public Sans, with `Twice.` as a lighter italic. One
product line and two actions sit below. Two bone panels fill the width:
`without` and `with ATWINtology`. The panels begin inside the first viewport.

**FORM.** Persuade. A product demonstration with two-panel comparisons: the hero
runs, the record and map, the handoff table, the install. The authored motion is
the two-run sequence. The site ships no GIF.

**FINISH.** "unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance"

## Modes and surfaces

- **Site, Persuade:** the same migration twice, the record, the handoff, install.
  `site/`.
- **App, Operate:** the word ledger, map, lexicons, translate, bridge.
  `src/atwintology/web/`.
- **Read:** word detail, API docs, agent bridge.
- The README front is a sales surface and uses a still from the site. There is no
  GIF in the repository.

## Color

| Role | Site | App dark | App light | Meaning |
| --- | --- | --- | --- | --- |
| Desk | `#08090a` | `--forest #08131a` | `--forest #08131a` | Page and rail ground |
| Bone | `#f3efe6` | `--paper #070b0e` | `--paper #f4f2ec` | Record panel / working surface |
| Ink | `#0b0c0d` | `--ink #eef4f1` | `--ink #111920` | Reading text |
| Signal | `#ff7a45` | `--signal #80b7ba` | `--signal #0b7a80` | Signal and primary action |
| Signal ink | `--ember-ink #9c3308` | `--signal-ink #071012` | `--signal-ink #ffffff` | Text on the signal fill |
| Rose | `#ff5c6c` | `--stamp #ff7a8a` | `--stamp #c2412d` | Blocked, private, unresolved |
| Rose ink | `--rose-ink #961c32` | — | — | Text on the bone panel |
| Iris | `#9b6bff` | `--blue #7aa8de` | `--blue #2b6da2` | Agent lane and map |
| Iris ink | `--iris-ink #382ba8` | — | — | Text on the bone panel |
| Cyan | `#3ee0c8` | `--leaf #7dd3c7` | `--leaf #0e7a72` | Synced and linked |
| Cyan ink | `--cyan-ink #0a5b54` | — | — | Text on the bone panel |
| Quiet | `--light-3 #87857f` | `--ink-3 #8fa2ab` | `--ink-3 #5c6b71` | Metadata |
| Quiet ink | `--ink-3 #55595b` | — | — | Metadata on the bone panel |

The site is dark only. The app default is dark; light is a deliberate day-ledger
alternate with a teal signal. The site's on-bone accents are darker than the
dark-mode accents so the small labels pass contrast. The site brand mark is the
only gradient.

## Type

| Role | Family | Weight | Notes |
| --- | --- | --- | --- |
| Page voice | Public Sans | 400-700 | Site headings, claims, buttons, reading |
| Data | Azeret Mono | 400-600 | Agents, events, timestamps, 409, labels |
| Accent | Libre Caslon Display | 400 | `safe`, the wordmark, the brand |
| Fallback | Segoe UI / Consolas / Georgia | — | Always present locally |

- The site's H1 is Public Sans 700 with `Twice.` in Public Sans 400 italic. No
  serif display headline.
- The app keeps Libre Caslon for word entries, definitions and the brand; view
  titles and panel headings use Public Sans 600. The instrument has its own
  voice without making every page a headline.
- Mono is for data, timestamps, event ids, the 409, and code. It is not costume.
- No gradient text. On the site, no functional text below 11px and body is
  14-16px. The app keeps its existing dense 9-11px instrument labels; both
  themes pass axe and the UI smoke.
- Counts, timestamps, and event ids use tabular numerals.

## Layout

- **Site:** content maximum 1280px, gutter `clamp(20px, 4vw, 48px)`. A 140px
  side rail runs beside the hero and each section on desktop. The hero's two
  panels use a 1:1 grid; the record's two panels use a 1:1 grid. The record band
  is bone; the hero, handoff, install, and footer are dark. On mobile the side
  rail is hidden and the panels stack.
- **App:** fixed 232 px rail at wide sizes, a 78 px icon rail from 1220 px down,
  and a bottom tab bar below 760 px. Content maximum 1480 px. Panels are
  rounded-12 sheets; no nested cards.
- **No eyebrow above a heading.** The side rails sit to the left of the heading
  and are hidden on mobile. The panels' `without` / `with ATWINtology` labels are
  part of the panel chrome, not section eyebrows.

## Components

- **Site buttons:** 44 px minimum height, 6 px radius, bone fill on ink. Secondary
  is a 1px outline. Sentence case.
- **Site panels:** bone, 1px border, 12px radius, no shadow. The header bar is
  mono 11px; the body uses 15px Public Sans. The `safe` word is the only large
  serif in the panel.
- **Two runs:** the left panel has three definition rows and a dashed private
  path ending at `no shared event`; the right has the ordered event list ending
  at `current · reversible and no data loss`. The 409 row is a soft rose field.
  The live step is a row background, not a side border.
- **Record band:** bone; the word ledger and the map are dark 1px panels. The
  ledger keeps its revisions and 30-day use bars; the map is the canvas grid.
- **Install:** a dark terminal with the two install lines and a Copy action.
- **Motion control:** a header icon button, `aria-pressed` reflects motion-on.
  The same control pauses the two-run step and the map growth.
- **App:** 40-42 px controls, 10-12 px radius, fine rules; the brand glyph is a
  flat teal ring. The light theme is the day ledger. View titles are Public Sans
  600; the ledger's word entries keep Libre Caslon.
- **Mobile menu:** the header action toggles a fixed panel; Escape closes it,
  links close it, and the body does not scroll behind it.

## Motion

- **Site:** one authored moment, the two-run sequence. The live step advances
  through the left definition rows and the right event rows, then rests on the
  current definition. The map grows as its own product mechanism. Both pause
  offscreen, by `prefers-reduced-motion`, and by the Motion control.
- **App:** the semantic grid reflow is the authored moment.
- No entrance choreography. No GIF is a state carrier.

## Signature interactions

- **Site, the two runs:** the left panel keeps three private meanings with no
  shared event; the right keeps #412, the 409, the sync, the challenge, the
  confirm, and the current definition. The live step moves through both.
- **Site, the record:** every use is stamped and every definition revision is
  kept. The word ledger and the expanding map sit side by side.
- **App, the grid:** the semantic grid grows through
  `1x1 → 1x2 → 2x2 → 3x2 → 3x3 → 4x3 → 4x4 → …` and moves words to their new
  semantic positions.

## Accessibility

- Site axe at 1280, 390, and 360: zero WCAG A/AA violations. Both app themes:
  zero.
- Impeccable detector on `site/index.html`: zero primary findings. The single
  advisory is the gradient brand mark, where the A sits on the dark center of
  the ring.
- The two-run highlight never hides content; the panels are readable at any step.
  The mobile panels stack and remain complete.
- Canvas art is `aria-hidden`; the map has an accessible label. The timestamp
  token is selectable text.
- Status is never carried by color alone: the labels say `no shared event`,
  `current`, `409`, `sync`, `challenge`, and `confirm`.
- All controls have visible labels and focus states. The site remains usable at
  360px with no horizontal overflow.
- Target contrast: body 4.5:1, large 3:1; focus ring 3:1 against the surface.
