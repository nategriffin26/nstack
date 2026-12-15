---
name: nstack-ui
description: Build or polish an app screen or web page UI for Nate, SwiftUI or web. Every UI worker runs it in order - references, build, a script that refuses his banned patterns, then a worst-case-data polish loop with every state screenshotted at Duo and Mac sizes. Not for showing him directions to pick from (nstack's lab), exemplar rounds (nstack-climb), or READMEs and docs.
---

# UI pipeline

One order for every UI change Nate gets: steal from real references, build in the app's own system, run a script that refuses what he has rejected, then break the screen with worst-case data and fix it until every state holds at his sizes. The pipeline sets floors, not a look: palette, type, layout, motion, components and how bold to go stay with you and the references.

## Use when
- Building a new screen, page, sheet, widget or app UI, native or web.
- "Make it feel better", "polish this", "this looks off", "clean up the UI".
- A redesign after Nate picked a direction in a lab.

## Not for
- Choosing among looks while the look is unsettled: show him directions in a lab first (`skill://nstack` › Taste and design), then run this on the pick.
- Climbing toward exemplars he named: `skill://nstack-climb`, after step 4 here.
- Reviewing a diff for what to cut: `skill://nstack-review`.

## The bar
- "Make sure it's not overly prescriptive and allows creativity but also yeah doesn't allow bad stuff like eyebrow text and text that explains the interface. Interfaces should be self explanatory by their nature you know?" (2026-12-09)
- Restraint: titles, data and controls; no eyebrow labels, explainer text or busy cards. All-caps letter-spaced labels, boxed cards and heavy black pills read to him as vibe-coded (design-taste, 2026-11-07 and 2026-12-07).
- shadcn's UI SDK, seen in a lab: "Oh I don't like that let's revert" (2026-11-29). No component kit becomes a dependency of his apps.

## What stays open
Look, palette, type, layout, density, motion and components. References and exemplars are things to steal from, not templates to match. A bold or unusual design is welcome once it clears the floors below. The floors are bans Nate stated, plus defects every adopted guide agrees on; nothing in them prescribes a style.

## Hard floors
`scripts/ui_check.py` exits 1 on any of these (sources and examples in `references/checker.md`):
- an eyebrow: a small, tracked, capitalised or accent label above a title
- an all-caps letter-spaced label
- a heavy black or primary-filled pill on a chip or small button; a toast or a screen's main button is not one (Nate, 2026-12-09) and takes an allow comment
- placeholder people or text (Sarah Chen, John Doe, Lorem ipsum, `{{token}}`)
- a shadcn dependency
- web only: zoom disabled, `transition: all`, a focus outline removed with no `:focus-visible`, content wider than the window, text spilling out of or hidden under its box, a script error on load

Everything else the script finds is a FLAG for judgment, and text that explains the interface is decided by a judge, so real content is never blocked by a pattern match.

## Steps

1. **References.** Start from Nate's exemplar, the app's own theme or his saved styles (`skill_get` for `styles/apple-ios`, `styles/grok-bot` or `styles/stripe-press`). Measure a named visual reference with `skill://extract-taste`. Study galleries for technique, not dependencies.

2. **Build in the app's own system.** SwiftUI: platform primitives and the app's theme (Dynamic Type, SF Symbols, system materials). Web: the project's existing CSS. Pill and capsule buttons follow `skill://nstack` › `references/pill-buttons.md` (Nate: "use this for pills going forward", 2026-11-27). Dimmed text and icons over dark, tinted or coloured fills blend additively, not by opacity, per `references/plus-lighter.md` (Emil Kowalski's post, https://x.com/emilkowalski/status/2132510977698783668; Nate: "I like this let's do this going forward wherever appropriate", 2026-12-14). Craft detail lives in `references/vendor/` (below); read the part you are touching.

3. **Self-explaining test.** For each piece of text, ask whether the screen needs it to be understood. If a sentence explains how to use the interface (what a control does, "Tap … to", where something will appear, an empty state's instructions), fix the design instead (affordance, placement, grouping, state, motion) and delete the sentence. Labels, data, errors that say what to do next, and the person's own content stay.

4. **Check.** Run `scripts/ui_check.py` directly with `--src <changed folders>`, then `--shots <dir> --report <dir>` and, for web, `--url <url>`. Fix every FAIL. For a look Nate chose use `--allow <rule>` and cite his pick. For a false match use `ui-check: allow <rule> <why>` at the source. Decide flags yourself except for text. Capture strings listed only in `source.md`. For each screenshot's checks, use `nstack-climb/scripts/judge.py checks --work <shot> --checks <checks.md> --context <purpose> --out <result.json> --judges <judge>` with a permitted judge from another company. Redesign what needs explanation.

5. **Break it with worst-case data.** Seed the real app, never a mock, with: a realistic day; empty or first run; the worst case (names near 30 characters, a 300-character free-text field, the largest numbers the server accepts, 0, 1 and many items, the longest durations); loading on a slow network; error and offline. `references/vendor/emilkowalski/break-ui-catalog.md` lists the values. Never touch a deployed server or Nate's real data: local servers and seeds only.

6. **Capture every affected state in light and dark and inspect each image**, including other screens using a shared component. Use Duo outer (466 × 678) and inner (669 × 951), upright, and Mac (1440 × 900) where the UI runs. Use `skill://ios-dev` for headless Duo capture and the lab kit's `shot.py` for labs. Automate recapture. Save the first drawn frame as `<name>-t0.png`, not the launch screen. Fix clipping, overlap, cut-off numbers, wrapped controls and jumps, then recheck.

7. **Polish.** Run the remaining passes from Emil Kowalski's polish loop on what you changed: layout shift, phone feel, motion, details (`references/vendor/emilkowalski/`: `fix-layout-shift.md`, `mobile-native.md` for web on phones, `review-animations.md` with its standards, `emil-design-eng.md`), and the surfaces, type and motion details in `make-interfaces-feel-better/` (concentric radii, optical alignment, tabular numbers, press scale). For web, `web-interface-guidelines/` covers keyboard, focus, forms and hit targets. They are written for the web; on SwiftUI apply the idea, not the CSS.

8. **Compare before and after.** For each decisive state, including the worst cases, use `judge.py pairwise --work after.png --exemplar before=before.png --context <purpose> --out <result.json> --dimensions self_explanatory,hierarchy,typography,spacing_rhythm,calm_restraint,overall --judges <judges>`. Use two permitted judges. Count only verdicts that agree in both orders. Fix shared findings and judge again if the old screen still wins. `self_explanatory` means clear without instructions. For named exemplars continue with `skill://nstack-climb`.

9. **Hand over.** One proof sheet of every state at both Duo sizes (and Mac where it runs), before and after, the checker's counts, and what you could not capture.

## Light version
A small change to one screen: steps 3, 4 on the changed files, and step 6 for the states the change touches at both Duo sizes. Skip the judge.

## What is web-only
`--url` and its Impeccable rules, `shot.py`, `mobile-native.md`, the web guidelines and most CSS values in the vendored text. Native apps get the SwiftUI source rules, the screenshot rules (OCR text, load jump), the worst-case loop and the judges.

One verdict about a string doesn't settle a layout. Check whether the fix pushes the main content off screen.

## References
- `references/checker.md`: every rule, what it reads, and why it exists. Read when a rule fires or before adding one.
- `references/plus-lighter.md`: when additive text fits and how to write it in CSS, SwiftUI and React Native. Read before dimming text or icons over a fill.
- `references/vendor/`: Emil Kowalski's polish skills, Make Interfaces Feel Better, Vercel's web interface guidelines, unedited, with licences and commits in `UPSTREAM.md`. Read the file for the step you are on.
- `scripts/ui_check.py`, `scripts/ui_check_test.py`: the checker and the bans it must catch and the plain UI it must pass.
