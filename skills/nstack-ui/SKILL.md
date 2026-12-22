---
name: nstack-ui
description: Build or polish an app screen or web page UI for Nate, SwiftUI or web. Says what a finished screen is, what he has rejected, and the one command that checks it at Duo and Mac sizes and puts it beside today's. Not for showing him directions to pick from (nstack's lab), exemplar rounds (nstack-climb), or READMEs and docs.
---

# UI

## What he should have at the end

A screen he likes looking at and gets what he came for from, on an ordinary day, the hundredth time. You can tell it's done when:

- It's better than today's version beside it, at the same size, as a still picture. Most of what he has said about finished screens is that there is too much on them or that they're ugly, so if yours has more on it than today's, know why.
- What he opens it for is the biggest, clearest thing. The rest is quieter or gone.
- It explains itself: titles, data and controls. "Interfaces should be self explanatory by their nature." Where a sentence explains how to use it, change the design and delete the sentence.
- It holds with real and worst-case data (long names, zero, one, many, the largest numbers, loading, offline, an error), light and dark, on the closed Duo (466 × 678), the open Duo (669 × 951) and the Mac where it runs.
- It moves like the platform, keeps its place under his finger, and belongs to its own app.

Look, palette, type, layout, density, motion and how bold to go are yours. He wants creative work, "not overly prescriptive".

## What he has rejected

`scripts/ui_check.py` fails on these: eyebrow labels, all-caps letter-spaced labels, heavy black or filled pills on chips and small buttons, placeholder people or text, a shadcn dependency, and on the web a disabled zoom, `transition: all`, a missing focus style, overflow and clipped text. A look he picked is allowed with `--allow <rule>` and his pick cited; a false match with `ui-check: allow <rule> <why>` at the source. `references/checker.md` has the source of each.

## Start from something real

His exemplar, the app's own theme, or a saved style (`skill_get` for `styles/apple-ios`, `styles/grok-bot`, `styles/stripe-press`); measure a named reference with `skill://extract-taste`. Build in the app's own system: SwiftUI primitives and its theme, or the project's existing CSS. Seed the real app with real-shaped data on a local server, never a deployed one or his real records.

## Finish with one command

    scripts/ui_look.py --today <his current screen> (--url <page> | --new <screenshots>) [--src <changed folders>] [--about "<what the screen is for>"]

It shoots a web page at his sizes, from the first drawn frame to the finished one, and runs the floors on the page, the pictures and the source. It counts what is on the first screen, and has two models describe and rank your screen beside today's without knowing which is new. For a native app, capture each state with `skill://ios-dev` in light and dark, the first frame as `<name>-t0.png`, and give the same state the same name in both folders. Include the worst-case states. Fix every failure and decide each flag; a flagged line that explains the interface goes, unless the screen can't be understood without it. Read the reasons that repeat, look at both pictures yourself, change what is worse, and run it again. When today's keeps winning, find out why before he sees yours. If you still think yours is better, show both and say what the judges liked about today's. The ranking is a signal; his eye decides.

Then show him: before and after at each size, and anything you couldn't capture.

For one small change (a label, a color, a spacing fix), run `scripts/ui_check.py` on the files and look yourself at the states it touches, at both Duo sizes. Skip the ranking.

## References, for the part you are touching

- `references/pill-buttons.md`: pill and capsule buttons ("use this for pills going forward").
- `references/plus-lighter.md`: dimmed text and icons over dark, tinted or coloured fills.
- `references/vendor/emilkowalski/`: motion (`review-animations.md`, `emil-design-eng.md`), layout shift, phone feel, and `break-ui-catalog.md` for worst-case values. `references/vendor/make-interfaces-feel-better/`: radii, optical alignment, numbers, press states. `references/vendor/web-interface-guidelines/`: keyboard, focus, forms. Written for the web; on SwiftUI take the idea, not the CSS.
- `references/checker.md`: each rule, what it reads and why.
