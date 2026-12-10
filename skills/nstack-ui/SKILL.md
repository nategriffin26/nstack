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

1. **References.** Start from Nate's exemplar if he named one, the app's current look and its theme file, or his saved styles (`skill_get` `styles/apple-ios` for native Duo apps, `styles/grok-bot` for chat, `styles/stripe-press` for reading pages). For a visual reference, follow extract-taste (`~/.omp/agent/skills/extract-taste/SKILL.md`; omp does not list it, so `skill://` does not resolve it) to get its measured values instead of eyeballed ones. Galleries are for ideas only: inspora.design, uizze.com, and the component sites beautifului.dev, beui.dev, rareui.com, paneloui.com, affectui.com and transitions.dev. Read their code for technique; never add them, shadcn or any component kit as a dependency.

2. **Build in the app's own system.** SwiftUI: platform primitives and the app's theme (Dynamic Type, SF Symbols, system materials). Web: the project's existing CSS; a lab uses the lab kit. Pill and capsule buttons follow `skill://nstack` › `references/pill-buttons.md` (Nate: "use this for pills going forward", 2026-11-27). Craft detail lives in `references/vendor/` (below); read the part you are touching.

3. **Self-explaining test.** For each piece of text, ask whether the screen needs it to be understood. If a sentence explains how to use the interface (what a control does, "Tap … to", where something will appear, an empty state's instructions), fix the design instead (affordance, placement, grouping, state, motion) and delete the sentence. Labels, data, errors that say what to do next, and the person's own content stay.

4. **Check.** Run `scripts/ui_check.py` directly (its interpreter has Playwright and Pillow): `--src <changed folders>` while building; after capturing, `--shots <dir>`; for a web page, `--url <url>`. Fix every FAIL. A FAIL on a look Nate chose for this project is passed with `--allow <rule>`, citing his pick; a hit that is not the banned pattern gets a `ui-check: allow <rule> <why>` comment. Decide each FLAG yourself, except the text ones: `--report <dir>` writes one checks file per screenshot, and `nstack-climb/scripts/judge.py checks --work <that screenshot> --checks <dir>/<shot>.md --judges astra` (a judge from another company than yours) decides; `source.md` lists strings found only in code, so capture the screen that shows each one and judge it the same way. Delete or redesign what the judge calls explanation.

5. **Break it with worst-case data.** Seed the real app, never a mock, with: a realistic day; empty or first run; the worst case (names near 30 characters, a 300-character free-text field, the largest numbers the server accepts, 0, 1 and many items, the longest durations); loading on a slow network; error and offline. `references/vendor/emilkowalski/break-ui-catalog.md` lists the values. Never touch a deployed server or Nate's real data: local servers and seeds only.

6. **Capture every state, light and dark, and look at each image.** Every screen that uses a component you changed, not only the screen you set out to fix: in the proof run a shared sheet style touched seven sheets, and capturing all of them found a regression and an older overflow. iPhone Duo outer display 466 × 678 pt and inner 669 × 951 pt, both upright; Mac window 1440 × 900. Native iOS: a Duo simulator (`skill://ios-dev`; display 1 is the outer screen, display 3 the inner), headless, launched by one script so every round recaptures the same states. Web: the lab kit's `shot.py` (`~/Projects/context-projects/labs/_shared/`). Take one extra shot of the first drawn frame named `<name>-t0.png` (on the baby log that was 2.6 s after launch; at 0.5 s the simulator still shows the launch screen) so the check sees a jump while loading. Fix clipping, overlap, cut-off numbers, wrapped controls and anything that moves after load; rerun steps 4 and 6 until clean. The checker caught 2 of 15 defects in the proof run; looking at every image found the rest.

7. **Polish.** Run the remaining passes from Emil Kowalski's polish loop on what you changed: layout shift, phone feel, motion, details (`references/vendor/emilkowalski/`: `fix-layout-shift.md`, `mobile-native.md` for web on phones, `review-animations.md` with its standards, `emil-design-eng.md`), and the surfaces, type and motion details in `make-interfaces-feel-better/` (concentric radii, optical alignment, tabular numbers, press scale). For web, `web-interface-guidelines/` covers keyboard, focus, forms and hit targets. They are written for the web; on SwiftUI apply the idea, not the CSS.

8. **Judge before against after.** `judge.py pairwise --work after.png --exemplar before=before.png --dimensions self_explanatory,hierarchy,typography,spacing_rhythm,calm_restraint,overall --judges astra,opus` per crux state, worst-case states included; a verdict counts only when both orders agree. `self_explanatory` means understandable with no explanatory text. Fix the gaps both judges name and judge again; a state where the before still wins is not done. When Nate named an exemplar, continue with `skill://nstack-climb`.

9. **Hand over.** One proof sheet of every state at both Duo sizes (and Mac where it runs), before and after, the checker's counts, and what you could not capture.

## Light version
A small change to one screen: steps 3, 4 on the changed files, and step 6 for the states the change touches at both Duo sizes. Skip the judge.

## What is web-only
`--url` and its Impeccable rules, `shot.py`, `mobile-native.md`, the web guidelines and most CSS values in the vendored text. Native apps get the SwiftUI source rules, the screenshot rules (OCR text, load jump), the worst-case loop and the judges.

## Pitfalls
- A judge's verdict on one string is not a layout decision. In the proof run a checks judge said a cut-off note hid content, the worker showed every note whole, and the pairwise judges then preferred the before on both worst-case History states: a 21-line note pushed the night's feeds off screen. The fix was a three-line note that opens in place on tap.
- A worst-case state can expose real bugs beyond looks: the proof run's 2 h 55 m feed showed that the editor capped a side at 2 h.

## References
- `references/checker.md`: every rule, what it reads, and why it exists. Read when a rule fires or before adding one.
- `references/vendor/`: Emil Kowalski's polish skills, Make Interfaces Feel Better, Vercel's web interface guidelines, unedited, with licences and commits in `UPSTREAM.md`. Read the file for the step you are on.
- `scripts/ui_check.py`, `scripts/ui_check_test.py`: the checker and the bans it must catch and the plain UI it must pass.

## Provenance
- Nate's ask, 2026-12-09, on a four-phase UI workflow post by @EXM7777; his scope note the same evening (quoted above).
- Proof run, 2026-12-09: his baby-log app's Home, History, edit sheet and Settings with worst-case and empty data, three rounds on a branch. Blind pairwise judges (astra and opus, both orders) preferred the after on 5 of 6 worst-case states with both judges agreeing, and on the sixth with one judge while the other split. Evidence: `~/Projects/ui-pipeline/DONE.txt` and `demo/`.
