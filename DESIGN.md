# Design

## Direction contract

**THESIS.** A field ledger for living language: every word is a specimen with a history, laid on ruled paper under a green desk lamp. It refuses the generic analytics dashboard of rounded cards, metric tiles, and chat bubbles.

**OWN-WORLD.** Forest ink navigation, bone paper surfaces, a chartreuse signal, and a vermilion stamp for unresolved meaning. Libre Caslon Display for the editorial voice; Public Sans for controls and reading; Azeret Mono for timestamps, scores, and evidence. Components are flat, sharply bounded, and measured like a record sheet.

**STORY.** A person opens the ledger and immediately sees language moving: the words rising now, the grid they occupy, the definitions they have outgrown, and the distinctions the system cannot yet make. They capture a word, follow its evidence, and translate it for someone else.

**FIRST VIEWPORT.** A 252 px forest rail sits against a bone canvas. The page opens with a large serif statement, "A living record of how you mean." Under it, an asymmetric spread: a ledger of moving words on the left, and a bordered semantic-grid plate on the right. The primary action, "Capture", sits at the top of the rail and is available on every screen.

**FORM.** Code-led composition built directly from the workbench grammar. No image-gen comp was used. The direction is carried by hierarchy, rules, grid, and actual lexicon content rather than decorative illustration.

**FINISH.** Unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance.

## Modes

- **Operate** is the primary mode: a person is in a task, scanning a large lexicon, reading a word's history, moving between views, and translating.
- **Read** applies to the word detail and agent bridge: evidence and instructions must be easy to follow.
- There is no marketing landing page. The empty state teaches capture and the first word.

## Color

| Token | Value | Role |
| --- | --- | --- |
| `--paper` | `#f1ede2` | Main canvas, warm bone |
| `--paper-2` | `#f8f5ec` | Raised sheets and panels |
| `--paper-3` | `#e8e2d2` | Tinted controls, selected rows |
| `--ink` | `#142019` | Primary text |
| `--ink-2` | `#4b574e` | Secondary text |
| `--ink-3` | `#7a837a` | Metadata, disabled labels |
| `--forest` | `#112a20` | Navigation rail and primary dark surfaces |
| `--forest-2` | `#1d3a2d` | Raised dark control |
| `--signal` | `#d7f25f` | Current selection, live state, primary action |
| `--signal-ink` | `#20300a` | Text on the signal |
| `--leaf` | `#2f6b50` | Positive trends and linked concepts |
| `--stamp` | `#c94c2c` | Ambiguity, destructive action, unresolved state |
| `--rule` | `#cbc5b5` | Hairlines and table rules |
| `--rule-soft` | `#e0dacb` | Quiet dividers |
| `--blue` | `#315c8a` | Agent / model lanes |

The palette is restrained on paper with one committed dark field. Chartreuse
only signals current state or the primary action; vermilion only marks
uncertainty or a destructive choice. No gradients, no glass, no glowing edges.

## Type

Self-hosted families with local fallbacks:

| Role | Family | Weight | Notes |
| --- | --- | --- | --- |
| Display | Libre Caslon Display | 400 | Page theses, word forms, large empty-state statements |
| Interface | Public Sans | 400–700 | Navigation, labels, buttons, tables, prose |
| Data | Azeret Mono | 400–600 | Timestamps, token signatures, scores, IDs, evidence |
| Fallback | Georgia / Segoe UI / Consolas | — | Always present locally |

- Display line-height 0.98–1.08, tracking -0.025em.
- UI line-height 1.45–1.6. Data labels are 11–12 px with modest tracking.
- No fluid type. The page heading is fixed in rem per breakpoint.
- Use tabular numerals for all counts, scores, and dates.

## Layout

- **Desktop:** fixed 252 px rail, 32 px main gutter, content maximum 1480 px.
- **Tablet:** the rail collapses to a 68 px icon rail; controls remain labelled
  through accessible names.
- **Mobile:** the rail becomes a bottom tab bar at 360 px; the top row carries
  the owner and view selectors.
- The primary content is an asymmetric spread, not a grid of equal cards.
- Panels are sheets: square corners, 1 px rules, 12–18 px padding. Nested cards
  are not used. A full-bleed plate (the semantic grid) can sit directly on the
  paper.

## Components

- Buttons: 42 px minimum height, 4 px radius, 1 px border, uppercase 12 px
  label with 0.08em tracking. Primary is solid signal on ink; secondary is a
  paper sheet; danger is outlined stamp.
- Inputs: 44 px height, 1 px rule, 4 px radius, paper-2 fill. Focus is a 2 px
  leaf ring offset by 2 px. Error text is actionable and placed below.
- Table rows: 52 px minimum, hairline dividers, hover tint only, no per-row
  border box. Term is set in the interface face, definitions in readable body
  text, token/score values in mono.
- Tabs: underline on paper, no pill containers.
- Empty states: a short statement, one direct action, and a second path using
  the CLI. Never a decorative illustration standing in for the feature.
- Loading: skeleton rows matching the final table rhythm.
- Toasts: bottom-right, 6 s, dismissible; errors persist until dismissed.
- Dialogs: native `<dialog>` only for capture and destructive confirmation;
  word detail and clarification answers stay inline or in a side sheet.

## Motion

One authored moment: when the semantic grid reflows, cells translate from their
previous positions to their new positions while the new lines settle. All other
motion is state feedback at 150–220 ms. `prefers-reduced-motion` disables the
reflow animation and page transitions. No entrance choreography.

## Signature interaction

The semantic grid is the product's fingerprint: a square-ish plate that grows
with the lexicon, each cell a word, each word's position derived from its
embedding. Selecting a cell opens the word's ledger entry. Reflowing the map
after a definition change visibly slides words to their new semantic positions
without leaving the frame.

## Accessibility

- All controls have visible labels or accessible names and focus states.
- The map has a parallel, keyboard-navigable list of its cells.
- Status is never carried by color alone: trend arrows, text, and position
  accompany color.
- Tables use proper headers and captioning.
- Charts have text summaries. The timestamp token is selectable text.
- Target contrast: body 4.5:1, large 3:1; focus ring 3:1 against the surface.
- The app remains usable with 200% zoom and at 360 px width.
