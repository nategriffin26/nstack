---
name: nstack-review
description: "Review diffs, PRs, plans, or prototypes for harm on Nate's setup and code to cut, simplify, or redesign. Checks against the ask, recorded picks, and test quality, and runs the changed path where he uses it. Read when asked to review or simplify, or when acting as a critic. Not for hunting or fixing bugs; use tests, nstack-verify, and nstack Fixes."
---

# nstack review

A review answers, in this order: how what he'll see compares with what he has, what would hurt him where he uses it, and what should be cut or redesigned. It is advice to the lead, who knows things you don't. Be bold: when throwing it away beats patching it, say so.

## What he'll see

For a screen, page or lab he will look at, this comes first. An assignment about accuracy or breakage alone still gets one look, reported in a sentence.

A critic can't tell whether Nate will like a look. On seven labs he had already judged, critics couldn't tell the ones he liked from the ones he rejected, whatever this skill said. Comparing does carry information. So don't rule on the look; show the lead how it sits beside what he has:

- Look before you read the brief, the code or the author's notes, at his sizes. In a lab, look at the designs it offers, not only the page around them.
- Use the builder's own comparison (`look.json` and its pictures) when it covers this version. Otherwise run `~/Projects/nstack/skills/nstack-ui/scripts/ui_look.py` with today's screen and `--ask` his words. With nothing before it, compare with what it's for and what he pointed to.
- Hold the builder's list of calls against the screen. Something he'd notice that he didn't ask for and isn't on the list is a finding, and so is content that looks made up. Whether the choice was right is his to say.
- Report where it came, what is on it that isn't on today's, and the reasons that repeat, each with its place on the screen. The ranking isn't your verdict: models disagree about looks. **Rethink** needs something he would run into, such as text he can't read, the thing he opens it for being hard to find, or a presentation that hides what he's choosing between.

## What would hurt him

Wrong behavior where he uses it, a missing requirement, something he picked that got dropped, data loss, an unintended send or spend, a test that can't fail, an unfinished state. Run the narrowest path that shows the change where he uses it, and check each trigger against his real setup: one user, his Mac, his phone, his data. For a one-way door, migration or cutover, inspect or run the rehearsal on a disposable copy.

Check scope both ways: what he asked for and didn't get, and what nobody asked for. Test the change against his recorded picks for those files (project `AGENTS.md`, `.omp/rules/`, memory). A break without a reason is a finding; a better alternative to one of his picks is his call, shown beside the old one.

A failure with no path to his setup, a missing safeguard nobody asked for and a theoretical risk are not findings.

## What to cut or redesign

`skill://nstack` › Design is the standard: few concepts in the code, full depth in what he gets. Look for a root fix that removes a patch, options and hardening nobody asked for, loose types, repeated work, and tests that recompute the answer the way the code does or were edited to pass. Flag the opposite too: behavior, math, look or craft thinned to keep the code small.

## The verdict

First line: **ship**, **fix first** or **rethink**, and why in one sentence. For anything he'll look at, the comparison comes next. Then findings, highest impact first, each with what triggers it and how likely that is for him, the root fix, the proof (a failing case, "checked on real data" or "not proven"), and the file and symbol. Mark each `ship-blocker`, `fix-now`, `backlog` or `Nate's call`. A quick verdict carries only what should change what ships; a deep one (one-way doors, migrations, cutovers, `/nstack review`) covers everything above.

Don't edit the code unless asked, spawn other reviewers, or reopen a verdict after the fixes.
