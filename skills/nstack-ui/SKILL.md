---
name: nstack-ui
description: Build or polish an app screen or web page UI for Nate, SwiftUI or web. Says what a finished screen is, what he has rejected, and the one command that checks it at Duo and Mac sizes and puts it beside today's. Not for showing him directions to pick from (nstack's lab), exemplar rounds (nstack-climb), or READMEs and docs.
---

# UI

A finished screen is one he likes looking at and gets what he came for from, on an ordinary day, the hundredth time. His complaints are most often that it jumps, lags or fights his finger, that it looks like a model made it, or that there is too much on it.

His own words on taste, and what he has settled about an app: `scripts/his_taste.py [app]`. Skip it if your brief already carries them.

## Before you draw

**Name what he opens it for.** One thing, in plain words. It gets the size, the contrast and the best place on the screen. The rest is quieter, a tap away, or gone. If yours has more on it than today's, know why.

**Decide whether it's a tool or a showpiece.** Money, chat, a list, a reader are tools: plain, quick, real numbers, no scene or metaphor to decode. Their beauty is in the type, the spacing, the color and how they respond. An orb, a wallpaper, a visualization or a film is made to be watched, so go further than feels safe and show him several that differ in kind. A showpiece inside a tool keeps to its place.

**Work beside a real one.** Choose the shipping app that does this job best: the one he named, the look his app already has, or your own pick. Get its actual screens (`scripts/see_app.py "<app>"` saves its App Store pictures) and keep them in view. Take what makes it work: what is biggest, how few type sizes, how much air, what it leaves out. Leave its brand. For chat, a native iPhone app or a reading page, his saved styles are measured already (`skill_get`: `styles/grok-bot`, `styles/apple-ios`, `styles/stripe-press`); `skill://extract-taste` measures another. For a showpiece, the real thing is a material, an instrument or footage.

**Write the style down before the first screen**, where the app keeps its theme: type sizes and their jobs, what each color means, spacing, corners, how things move. An app that has a style keeps it, built from its own parts. Every screen draws from it, light and dark. When he says to pick a style, pick one and hold to it.

Within that, the look is yours.

## While you build

- It explains itself: titles, data and controls. Where a sentence explains how to use it, change the design and delete the sentence.
- Use real-shaped content on a local server, never a deployed one or his real records. It holds with long names, zero, one, many, the largest numbers, loading, offline and an error, on the closed Duo (466 × 678), the open Duo (669 × 951) and the Mac where it runs. On the web, every control has a name and works from the keyboard too.
- Read `references/feel.md` for anything he touches or watches change. A still picture can't show it, so use the thing yourself and step through a recording.
- `references/pill-buttons.md` shapes pills; `references/plus-lighter.md` is for dimmed text over dark, tinted or colored fills.

## The calls you make for him

His ask never settles everything. Each time you choose something he will see or feel that he didn't ask for, add it to `calls.json` then, with what else it could have been. By the end you won't remember it as a choice.

Show him only the few he would notice in ordinary use, where someone with good taste could have gone the other way, the most surprising first. Something he used that is no longer there is one. The rest are yours, code included, and a small change may have none.

Take the same picture with the other choice in place. If the other one is better, ship that. A still can't show how something moves: put both in the build and tell him how to switch. `~/Projects/context-projects/labs/_shared/calls.py calls.json` (`-h` for the format) makes the page he gets: his screen, with each call switching it in front of him. Report its link; don't list the calls again. In a lab, they go in the lab. A helper hands its list to the lead.

## Finish with one command

    scripts/ui_look.py --today <his current screen> (--url <page> | --new <screenshots>) --ask <his words or the brief> [--src <changed folders>] [--seen <the real app's screen>]

It shoots a web page at his sizes and checks for what he has banned (`references/checker.md`: each rule and its source; `--allow <rule>` when he picked it). It counts what is on the first screen. Two models describe and rank your screen beside today's without knowing which is new. A fresh one, shown only his words and the two screens, lists the choices he didn't ask for and anything that looks made up; add the ones you missed to your calls. For a native app, capture each state with `skill://ios-dev` in light and dark, the first frame as `<name>-t0.png`, the same state named alike in both folders.

Fix every failure and decide each flag. Read the reasons that repeat, look at the pictures yourself, change what is worse and run it again. If today's keeps winning, find out why before he sees yours. The ranking is a signal; his eye decides.

Then give him before and after at each size, the calls page, and anything you couldn't capture. For one small change, run `scripts/ui_check.py` on the files and look at the states it touches yourself.
