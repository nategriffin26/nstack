---
name: nstack-zoom-out
description: "Re-aim a whole project that agents built in a burst at Nate's real intent, read from every raw prompt he wrote about it, and cut it down with measured before and after; returns one numbered page he answers in a line. Invoked explicitly: `/nstack zoom-out <project>`, \"zoom out on X\", \"run the master prompt on X\"."
hide: true
---

# Zoom out

Agents build by adding: an ask becomes a feature, a break becomes a patch, and after a few days nobody knows why half of it exists. This skill steps back over a whole project: it recovers what Nate actually wants from everything he said, checks what is real, questions the big decisions, cuts the project down with measured before and after numbers, and returns one page he can answer with "1 yes, 2 drop".

It is gabriel's master prompt ([@gabriel1, "fix any vibecoded project"](https://x.com/gabriel1/status/2130749150522114306), 2026-12-09), fitted to Nate's setup. Its framing holds here: intent is vast and instructions are tiny pointers, so read this as the way of thinking, not a checklist. The bar is his: Nate should look at the result and feel "holy fuck, i get it, this is so much simpler and so much closer to what i actually wanted", and at some point "oh wow, i didn't think about that". The project ends simpler, more real, more correct and closer to the goal, and the page proves it.

## Use when
- A project was built in a burst by several workers and has drifted (Viva: 172 commits and 45k lines in one day).
- "What should we truly be aiming at here?", "it is done but is bad", "fix this vibecoded project", "take it to the true next level".
- Before a rewrite of something whose purpose has blurred.

## Not for
- One diff, PR or plan: `nstack-review`.
- Choosing a look: a lab (`skill://nstack` › Taste), then `nstack-climb`.
- A bug with a known symptom: `skill://nstack` › Fixes.

## 1. Read everything he said, raw, newest first

Summaries lose exactly what matters: Dross's project pages and worker briefs paraphrase him and mix in worker recommendations "not approved by him". Read his own words, and only use the summaries to find them.

- **Dross chat** (one long thread, `cmvfltqxp00084r25wovt2sma`). From `~/Projects/dross` with `set -a; . infra/dross/env; . ~/.dross/secrets.env; set +a`:
  ```sh
  psql "$DATABASE_URL" -Atc "select '## ' || to_char(\"createdAt\" - interval '6 hours','MM-DD HH24:MI') || ' #' || seq || E'\n' || coalesce((select string_agg(b->>'text',' ') from jsonb_array_elements(blocks) b where b->>'kind'='text'),'') from public.messages where \"threadId\"='cmvfltqxp00084r25wovt2sma' and role='user' and trigger='user' and \"createdAt\" >= '<from>' order by seq" > nate-dross.md
  ```
  `trigger='user'` keeps only what he typed; without it 135 of 223 "user" rows in Dec 2–9 were webhook and routine runs. Read every message in the window, not a keyword grep: he names projects loosely ("on learning app", "that lab").
- **omp sessions.** `mcp__dross_memory_sessions -j '{"from":"<date>","to":"<date>"}'` lists every session with directory, title and prompt count; the session where he built a thing often ran in `~/Projects`, not the project folder, so match titles too. His prompts are the `user` messages in `~/.omp/agent/sessions/<dir>/<file>.jsonl`:
  ```sh
  jq -r 'select(.type=="message" and .message.role=="user") | "## " + .timestamp + "\n" + (.message.content | if type=="string" then . else (map(select(.type=="text").text) | join(" ")) end)' ./<dir>/<file>.jsonl
  ```
  Directory names start with `-`, so prefix them with `./`. Messages that begin `[agent-bridge]` are Dross relaying, not him; worker briefs are Dross's wording.
- **Older words**: `mcp__dross_memory_search` for the project's first mentions, bookmarks and notes; `~/Dross/self/WANTS.md` for standing goals; the project page in `~/Dross/self/pages/projects/` as an index of sources.
- **Weight by date.** The newest message wins unless it is clearly a one-off. Old ones are context, not orders. A standing rule he set elsewhere since (Dec 8: no local models) binds the project too.
- **Silence is evidence.** Note when he last said anything about it, and check whether he uses it (step 2) before reading silence as approval.

Then step back and write his real intent in three to five sentences, in his wording, with dates. Most of what he said ("like maybe X or Y") points at a feel, not a spec; list the 10% that carries the goal and let the rest go. When his literal words work against his intent, say so: "your intent is X, so I did X instead of what you wrote." Question the goal itself when it looks wrong.

## 2. Check what is real before judging the design

The obvious checks are a lie detector: something that should be 100% and is not means start there.
- Is it used? Read the real store and logs, not the tests. Viva (2026-12-09): no HTTP request in six days, every daily session untouched, and the phone had never paired, because the code went to a log while the install message told him to read a notification.
- Does it run where he would use it, from a fresh start, as a first-time user? Send a worker with no context through it on the real surface (`skill://nstack-verify`, `skill://ios-dev`).
- For each feature, its origin: **his** (quote), **forced** (cannot work without it), or **invented** by a worker. Trace with `git log -S`, design docs and briefs. A lab's preselected default is not his pick: read the lab's saved state (`GET /labs/<name>/state`) for what he actually tapped. On Viva only 2 of 13 picks were set, neither by his tap.
- Worker rules applied out of context break things: "no notifications on Nate's Mac" turned off the only way to see the pairing code, and the install message still told him to read a notification.
- Mark every claim proven (command and output) or guessed. "No data" beats a guess. Count; don't generalize from one case.

## 3. Zoom out and question

Think as the best person in the world at this exact problem would. Research how the best teams solve it through `skill://nstack-research`, at the size the decision needs; assume most of what you read is fake until it holds up.
- Rank the big-picture decisions he should question: what it is for, who uses it and what they should feel, what we think we have but don't, what should be good but is bad, what nobody mentioned, which abstraction is not earning its place, what a 10x simpler version would lose.
- Write five options from safe to wild and pick. For the orthogonal search use `move-37`'s five axes and kill rules, for AI-speed estimates `be-superintelligent`'s divide-by-30, for what an expert would add `be-ambitious`; take their analysis, skip their stop-and-wait endings. One option should make most of the work disappear ("this is just one model call", "this already exists, wire it up").
- Find the root cause one level up: often the structure, the abstraction or the instructions, not the thing that broke.

## 4. Simplify, with numbers

Assume the core data objects are overbuilt until checked; the burden of proof is on keeping each piece. The cutting rules are `skill://nstack` › Design (Cut what is overbuilt) and `/nstack simplify`; prefer removing, then editing, then adding, and simpler means easier to understand, not just shorter.

- Measure before and after: lines by module, data kinds, routes, settings, dependencies, tests passing, type errors. Every number comes from a command.
- Sort cuts into no-regret (needs no decision from him: a broken path, a rule he already set, dead code) and his calls (anything a worker invented that he might still want).
- Build the no-regret cuts on a branch in a git worktree, with tests first for what he relies on; fix bugs found along the way in separate commits. Never merge, restart a service he uses, or install on his phone until he says yes.
- Apply the same cut to the project's docs, briefs and agent rules: delete what is extra, duplicated, already default, or written for one case.

Three workers in parallel did steps 2 and 4 on Viva in about 20 minutes: a read-only audit that measured every cut, a first-time user on a leased simulator against a scratch copy of the service (its own home folder and port, never the live one), and the no-regret branch. Give each the shared context file: his words, worker inventions, what is proven, and the hard rules.

## 5. The page he answers

Nate reads results as a short Dross text and a link. The first message is a page built with the lab kit (`~/Projects/context-projects/labs/_shared/README.md`; served at tailnet `/labs/<name>/`), checked with its `shot.py` and `pick_check.py`. Example: `/labs/viva-zoom-out/` (`~/Projects/context-projects/viva-zoom-out/lab/content.js`); copy its order, not its words. In order:

1. His real intent, in his words, with dates.
2. The top five things to question, ranked.
3. The gap list: missing; think we have but don't; should be good but is bad; never talked about.
4. Five options and my pick, with why.
5. The simplification plan with measured before and after.
6. The checks run and what they showed, each proven or guessed.
7. Every question in one batch, each a pick with my answer preselected.
8. The last line: "Or should I just go ahead and fix everything?" A yes means use your judgment on every question and go. Leave this pick unselected, since a yes merges and installs on his devices.

Number every item across the page uniquely so he can reply "3 yes, 7 drop, 12 wdym" from Dross. The first sentence says the whole thing. Plain words, bottom up; a technical word comes after its plain meaning, in parentheses. Real numbers and his quotes. Then keep working on everything that does not depend on his answers.

## Light version
For a small project or one screen: read his prompts for it (step 1), run the obvious checks (step 2), and send a short text with his intent, the top three things to question, the no-regret cuts with numbers, and "or should I just go ahead and fix everything?" Skip the options and the page.

## Provenance
- Source: gabriel's post above (full text: `~/Projects/master-prompt-v2/inputs/gabriel-master-prompt.md`). Nate, 2026-12-09: "How should we use/reuse this?"
- First run: Viva (`~/Projects/learn`), 2026-12-09; report and evidence in `~/Projects/master-prompt-v2/`.
