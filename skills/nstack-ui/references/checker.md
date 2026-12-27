# ui_check.py rules

Read this when a rule fires and you need to know why it exists, or before adding one. A FAIL is a ban Nate stated or
a defect every adopted guide agrees on; it exits 1. A FLAG needs judgment and never fails the run. Add a FAIL only
for something Nate rejected in his own words (date it here) or a page that is objectively broken; never for a style.

## FAIL

| Rule | Catches | Reads | Why |
|---|---|---|---|
| `eyebrow` | a small label above a title: tracked, uppercase or accent-coloured small text right before a title (SwiftUI); class names `eyebrow`, `kicker`, `overline`, `pretitle` (web source); a small tracked or uppercase line before an h1–h3, and Impeccable's `kicker-above-heading` and `hero-eyebrow-chip` (rendered page) | source, DOM | Nate: no eyebrow labels (design-taste, 2026-11-07); "doesn't allow bad stuff like eyebrow text" (2026-12-09) |
| `caps-tracked` | uppercase text with letter-spacing: `.textCase(.uppercase)` with `.tracking`/`.kerning`; CSS or Tailwind uppercase with tracking; computed styles | source, DOM | Nate reads all-caps letter-spaced labels as vibe-coded (Dross chat, 2026-12-07) |
| `heavy-pill` | a black, primary or ink-filled capsule on a chip or small button: `Capsule().fill(.black)` inside a background, `.background(Theme.ink, in: .capsule)` (theme names `black`, `primary`, `ink`, `label`), `.borderedProminent` tinted black in a capsule; `rounded-full bg-black`; a dark, bold, fully rounded control on a light page. The source rules cannot tell a chip from a toast, so a toast or a screen's main button trips them and takes an allow comment | source, DOM | heavy black pills read as vibe-coded (same); the ban covers chips and small buttons only, not a dark toast or a screen's main button (Nate, 2026-12-09) |
| `placeholder-data` | Sarah Chen, Marcus Chen, John Doe, Jane Doe, Lorem ipsum, Acme Corp, `[Company Name]`, `{{token}}` in UI strings or on screen | source, shots, DOM | sample residue; the post's ban list. Test folders and `#Preview` blocks are skipped |
| `shadcn` | a shadcn dependency or `components.json` | source | "Oh I don't like that let's revert" (2026-11-29) |
| `zoom-disabled` | `user-scalable=no`, `maximum-scale=1` | web source | [Vercel's guidelines](https://github.com/vercel-labs/web-interface-guidelines) and [Emil Kowalski's](https://github.com/emilkowalski/skills) mobile-native agree |
| `transition-all` | `transition: all`, `transition-all` | web source | Vercel, [Make Interfaces Feel Better](https://github.com/jakubkrehel/make-interfaces-feel-better) and Emil agree |
| `outline-removed` | `outline: none` in a file with no `:focus-visible` | web source | Vercel: never remove focus without a replacement |
| `page-overflow` | content wider than the window at a Duo or Mac size | DOM | a broken page |
| `text-overflow`, `text-occlusion`, `script-error`, `content-hidden-at-rest` | Impeccable's rules of those names | DOM | a broken page |

## FLAG

| Rule | Catches | Decided by |
|---|---|---|
| `explainer` | a string that explains how to use the interface ("Tap … to", "will appear here", "lets you", "No X yet. Tap +"); in apps and screenshots also any sentence of ten words or more | a judge: `--report` then `judge.py checks` |
| `caps-text` | an all-caps string of two or more words | a judge |
| `truncated` | a screenshot line ending in an ellipsis | a judge |
| `emoji` | emoji in a UI string | a judge |
| `ellipsis-dots` | `...` where `…` belongs | the worker |
| `boxed-card` | a filled shape with a stroked border (SwiftUI); border, radius, background and padding together (CSS); two or more bordered boxes side by side (DOM) | the worker, against the screenshot |
| `glow`, `pulse`, `purple-gradient` | a coloured shadow of radius 8 or more; a repeating or pulsing animation; a purple gradient | the worker |
| `hit-target` | a control smaller than 44 × 44 at a phone width | the worker (Make Interfaces Feel Better, Vercel) |
| `load-jump` | `<name>-t0.png` and `<name>.png` differ in more than 2% of pixels | the worker: is it data arriving, or the layout moving? |
| `impeccable/<id>` | every other Impeccable rule (contrast, line length, tiny text, nested cards, side-tab, …) | the worker; Impeccable's own descriptions are in its registry |

Impeccable is [pbakaus/impeccable](https://github.com/pbakaus/impeccable) (Apache-2.0). `ui_check.py` fetches one file of it, `crates/live/assets/detect-antipatterns-browser.js` at commit c0ae45fa57f093938c506571bb9de28b636353ca, checks its SHA-256 and keeps it in `~/.cache/nstack-ui/`. It makes no network request once on the page. Its CLI isn't used, because it can sign in, upload and check for updates.

## Exceptions

- `--allow <rule>` drops a rule for a whole project when Nate chose the look it bans. Cite the pick where you call it. Known: nategriffin.dev's drawing-sheet title block and figure labels are uppercase and tracked by design (his SITE direction, 2026-11-03), so its checks run with `--allow caps-tracked`.
- `ui-check: allow <rule> <why>` in a code comment on the line or the line above drops one source hit that is not the banned pattern: a mock of the Dynamic Island (a black capsule), a dark toast (an Undo), or a screen's main button.

## Measured precision (2026-12-09)

Source rules over five of his apps, one of them React Native: 4 FAILs, all `heavy-pill`. One app's picked chips (a real heavy pill; the polish worker replaced it), its Undo toast and another app's primary button (not the banned pattern, Nate ruled on 2026-12-09; the toast now carries an allow comment), and a Dynamic Island mock (wrong). A first `timer-digits` FLAG was wrong 3 of 3 times (the call sites add `.monospacedDigit()` elsewhere) and was removed.

## Coverage

| Input | SwiftUI and React Native | Web |
|---|---|---|
| `--src` | SwiftUI `.swift` rules; React Native `.tsx` gets the web source rules, which see class names and strings but not StyleSheet values | full |
| `--shots` | text rules through Apple Vision OCR, load jump | same |
| `--url` | none | own DOM rules and Impeccable's 62 |

Not seen anywhere: concentric radii, optical alignment, how it moves and answers a touch, colour contrast in native
screenshots. Those take your own eye and hand (`feel.md`).
