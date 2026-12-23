# Design

## Direction contract

**THESIS.** A living record for language that moves. The public site is a signal
field at night: the same word splitting across agents, drawn as halftone light.
The app is the instrument that keeps the record. Dark is the default; the cream
day ledger is an alternate, not the identity. The chartreuse/cream default is
retired.

**OWN-WORLD.** Near-black ink, warm paper text, and four chromatic roles: ember
for the live signal, rose for the blocked or unresolved, iris for agent lanes and
the map, cyan for synced. Libre Caslon Display carries the argument; Public Sans
carries the interface; Azeret Mono carries timestamps, event ids, and code. The
site uses printed halftone dots, grain, and controlled gradient depth. The app is
matte and ruled, with no decorative gradient or glass. The one shared gradient is
the brand mark: a ring with the A.

**STORY.** On the site, the visitor sees "safe" mean three things to three
agents, names the private tunnel that keeps those meanings apart, then sees the
record keep the revisions and the mesh refuse a stale write. In the app, the
person sees the same movement as data: moving words, the grid, the word ledger,
the bridge.

**FIRST VIEWPORT.** Site: the thesis "The same word. Three meanings." and one
primary action on the left; a halftone tunnel with the word "safe" and three
definitions in ember, iris, and cyan on the right. App: the dark rail, the
owner/scope selectors, the title "The same word. Three meanings.", and the
asymmetric moving-words / semantic-grid spread.

**FORM.** The site is Persuade: a scroll of argument and evidence with one
interactive comparison, private context against recorded. The app is Operate: a
dense ledger with an asymmetric spread. The site draws state directly and ships
no GIF.

## Modes and surfaces

- **Operate** is the app: a person scans a lexicon, reads a word's history,
  moves between views, and translates.
- **Read** applies to the word detail and agent bridge: evidence and instructions
  are easy to follow.
- **Persuade** is the public site: the problem, the enemy, the weapon, the use
  cases, and the command.
- The public site is `site/`. The app is `src/atwintology/web/`. The README front
  is a sales surface and uses a still from the site, not a GIF.

## Color

| Role | Site | App dark | App light | Meaning |
| --- | --- | --- | --- | --- |
| Ink | `--ink #07060b` | `--forest #050409` | `--forest #112a20` | Page and rail ground |
| Paper | `--surface #13101b` | `--paper #0a0810` | `--paper #f1ede2` | Raised or working surface |
| Text | `--text #f4ede4` | `--ink #f4ede4` | `--ink #142019` | Primary reading |
| Ember | `--ember #ff7a45` | `--signal #ff7a45` | `--signal #c2410c` | Live signal, primary action |
| Ember ink | `--ink #07060b` | `--signal-ink #1b0b05` | `--signal-ink #fff8f0` | Text on ember |
| Rose | `--rose #ff4f8b` | `--stamp #ff5c6c` | `--stamp #c94c2c` | Blocked, unresolved, destructive |
| Iris | `--iris #9b6bff` | `--blue #9b6bff` | `--blue #315c8a` | Agent lanes, map highlights |
| Cyan | `--cyan #3ee0c8` | `--leaf #3ee0c8` | `--leaf #2d6b4e` | Synced, positive, linked |
| Quiet text | `--text-3 #8e8389` | `--ink-3 #8e8389` | `--ink-3 #7a837a` | Metadata and data labels |

The site is dark only. The app default is dark; light is a deliberate day-ledger
alternate with a burnt-orange signal. Chartreuse is gone from both. The dark rail
keeps ember, `--rail-signal #ff7a45`, in both modes so the light-mode signal can
stay readable on paper. The site's gradients are in the hero field, the against
band, and the map; the app uses gradient only for the brand mark.

## Type

Self-hosted families with local fallbacks:

| Role | Family | Weight | Notes |
| --- | --- | --- | --- |
| Display | Libre Caslon Display | 400 | Page theses, word forms, large statements |
| Interface | Public Sans | 400–700 | Navigation, labels, buttons, tables, prose |
| Data | Azeret Mono | 400–600 | Timestamps, event ids, code, evidence |
| Fallback | Georgia / Segoe UI / Consolas | — | Always present locally |

- Site display is fluid with `clamp()`; the hero is 0.9 line-height and -0.045em
  tracking. Section theses are 0.92 line-height.
- App display is fixed in rem per breakpoint; body/UI line-height is 1.45–1.6.
- Mono is not decoration. It is used for data, timestamps, event ids, and code.
- Use tabular numerals for counts, scores, and dates.
- No gradient text. Color is carried by solid roles, rules, and surfaces.

## Layout

- **Site:** content maximum 1440 px, gutter `clamp(20px, 4.4vw, 68px)`. Sections
  are a scroll of argument and evidence, not a grid of equal cards. Panels are
  24 px radius, matte, with a 1 px border and real shadow. The hero is a 1.04 /
  0.96 split; the mesh is a full-width interactive stage.
- **App:** fixed 252 px rail, 32 px main gutter, content maximum 1480 px. Below
  760 px the rail becomes a bottom tab bar. Panels are sheets: square corners,
  1 px rules, 12–18 px padding, no nested cards. The primary content is an
  asymmetric spread.
- **Mobile:** the site collapses to one column and uses a menu panel. The app
  keeps the owner and view selectors in the top row, with the tab bar at the
  bottom.

## Components

- **Site buttons:** 48 px minimum height, capsule, cream fill on ink. Primary
  text is sentence case. Secondary actions are text links with a mono arrow.
- **Site panels:** matte dark surface, fine border, 24 px radius, no glass.
  Data labels are 11 px mono uppercase; functional text never below 11 px and
  body text never below 12 px.
- **Site motion control:** a visible icon button in the header, `aria-pressed`
  reflects motion-on. The same control is the pause/skip mechanism for all
  looping canvas and sequence motion.
- **Site mobile menu:** the header action toggles a fixed panel; Escape closes it,
  links close it, and the body does not scroll behind it.
- **App buttons:** 42 px minimum height, 4 px radius, 1 px border. Primary is
  solid signal on ink; secondary is a paper sheet; danger is outlined stamp.
- **App inputs:** 44 px height, 1 px rule, 4 px radius, paper-2 fill. Focus is a
  2 px ember ring offset by 2 px. Errors are actionable below the field.
- **App table rows:** 52 px minimum, hairline dividers, hover tint only. Terms
  are display serif; definitions are body text; tokens and scores are mono.
- **App tabs:** underline on paper, no pill containers.
- **Empty states:** a short statement, one direct action, and a second path using
  the CLI. Never a decorative illustration in place of the feature.
- **Loading:** skeleton rows matching the final table rhythm.
- **Dialogs:** native `<dialog>` for capture, owner creation, token reveal, and
  destructive confirmation.

## Motion

- **Site:** one authored focal interaction, the mesh's private/recorded
  comparison, plus ambient halftone motion in the hero, the meaning highlight,
  the revision cycle, and the map growth. Each loop is paused offscreen, by
  `prefers-reduced-motion`, and by the visible Motion control.
- **App:** the semantic grid reflow is the authored moment: cells translate from
  their previous positions as the new lines settle. Other motion is state
  feedback at 150–220 ms.
- No entrance choreography. No GIF is a state carrier; the site draws DOM,
  canvas, and CSS directly.

## Signature interactions

- **Site, the mesh:** toggle between private context and recorded. Private shows
  the same word split across three lanes with no shared event. Recorded shows the
  event, the cursor, the `409` gate, the sync, and the typed challenge/confirm.
- **App, the grid:** the semantic grid grows in the sequence
  `1x1 → 1x2 → 2x2 → 3x2 → 3x3 → 4x3 → 4x4 → …` and slides words to their new
  semantic positions. Selecting a cell opens the word ledger; the timestamp token
  expands into a 30-day use line.
- **Site, the record:** every use is stamped and every definition revision is
  kept, so the current meaning can be read against the one it replaced.

## Accessibility

- Site axe check at 1280, 390, and 360: zero WCAG A/AA violations after the
  redesign. Both app themes also return zero axe violations.
- Impeccable detector on `site/index.html`: zero primary findings. Four narrow
  inline waivers cover the hero stage's absolute inset, the illustrated
  stage/definition layering, and the display leading in the pull quote and the
  against band. The remaining advisory is the gradient brand glyph, where the A
  sits on the dark center of the ring, not on the bright gradient.
- All moving content has a visible pause/play control and a reduced-motion path.
- Canvas art is `aria-hidden`; the same word, definitions, map, and feed content
  is in the DOM. The map canvas has an accessible label; the feed is an ordered
  list.
- Status is never carried by color alone: text labels accompany ember, rose,
  iris, and cyan.
- Buttons, links, the menu, and the logo have visible focus states. The site
  remains usable at 360 px with no horizontal overflow.
- The app map has a parallel, keyboard-navigable list of its cells. Tables use
  proper headers. The timestamp token is selectable text.
- Target contrast: body 4.5:1, large 3:1; focus ring 3:1 against the surface.
- The app remains usable with 200% zoom and at 360 px width.
