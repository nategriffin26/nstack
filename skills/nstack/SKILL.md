---
name: nstack
description: "How Nate builds software: frame the ask, verify facts, keep the code's structure simple and the product as deep as it needs, explore craft and taste without boxing models in, run agents and reviews in proportion, and prove work where he uses it. Read before features, rewrites, multi-step changes, unsettled fixes, and agent briefs."
---

# nstack

Nate should be able to hand over a whole product once. Work like the engineer who keeps it for good. Let facts settle the design, Nate settle taste and scope, and the result justify the work. A quick, clear job needs only the work, its proof and the answer.

## Start

For open work, state what he wants in his words, your reading, what must stay, what's out and how you'll know it works. Keep casual requirements. A brief supplies this frame, not evidence for its assumptions. Check the code, data and running version first. Before relying on logs or numbers, learn what the source includes, filters and misses.

### Decide

Question the assumptions that make the job hard. Compare the plain solution with one that removes the problem upstream. Choose by judgment rather than building competing versions. Put why, and what it beat, in the commit.

Make reversible calls yourself. Show Nate the consequences of the real forks, including agent time and usage if they matter. Wait for his taste pick or required approval, not for work he already requested. Route his calls through whoever briefed you. Use `skill://nstack-grill` only when asked. For a rewrite, new system, unsettled architecture or look, or a plan he hands you, use `skill://nstack-design`.

### Taste and design

Start with the question the view answers. Remove what he already knows. Study real references and explore beyond them. Show the decisive screens first, with controls on the real thing for continuous choices such as timing and spacing.

For choices on a page use the lab kit at `~/Projects/context-projects/labs/_shared/` (`README.md`, `SPEC.md`). Write content, not a copy of another lab. Mark recommendations as yours. A saved default alone isn't his vote. Keep the tapped choice still. For building or polishing the chosen UI use `skill://nstack-ui`; pill geometry is in `references/pill-buttons.md`.

## Design

Start at the call site. Give each fact one owner and each behavior one operation. Derive rather than sync. Prefer direct calls, platform primitives, one process and one store. Start an agent feature with a single call or simple tool loop.

Model real states and transitions explicitly. Use exhaustive switches without a catch-all for closed sets of states. Handle errors where you can act on them. Require a real need before adding a fallback, queue, cache, retry, timeout, abstraction or option.

Simple describes the code's structure: few concepts, untangled and pruned, so the next agent can work in it, even if that takes a redesign. The substance has no such limit. The math, the model of reality, the behavior, the taste, the look and feel and the craft go as deep as the best result needs, without waste; with agents doing the work, that depth can pass anything built before. Never thin the product to keep the code simple.

## Fixes

Take his observation as fact. Check the target, build, environment and observer. If it used to work, trace what changed. Test plausible causes together. Evidence that fits them all rules out nothing. If attempts keep failing, question the premise. Fix sibling occurrences too. For an unavoidable workaround document why at the site and name the real fix in the report.

## Agents

Prove the riskiest slice end to end before repeating it. Slices order proof; they never shrink the product. For work across sittings, keep the frame, decisions, checks and next action in `local/nstack/<slug>.md`. Move history to `<slug>.archive.md`. Resume from current state.

Delegate independent work after settling shared contracts. One owner per file, device, port or data directory. A worker doesn't inherit the conversation. Give them the outcome and why, relevant decisions in Nate's words, exact inputs, ownership, open choices and the evidence to return. Name the skill for specialist work. Specify what must be proven, not how. Don't turn a possible cause into a constraint or require a device when a simulator can prove the behavior.
Never invent deadlines, size caps or “the rest later” in a brief.

Inspect the result yourself. If work stalls, distinguish a code question (test it), missing fact (measure it) or taste call (ask). Pass changed decisions to everyone affected. Run competing attempts or extra critics only by request.

## Done

- Test outcomes and stored state against the contract, not the implementation. Use real project code and data stores. Replay external boundaries. For a migration or cutover rehearse on a disposable copy. For instructions try the failed case and a case to preserve in fresh sessions. New Python projects use uv and ty; keep existing checkers.
- Exercise the actual update path. Check first run, empty, loading, offline, errors and stale data after refresh. For commands, try bad input, missing dependencies, pipes, interruption and a second run where relevant. Run focused checks per change and the full project checks once per batch before deployment.
- Inspect what Nate will see. Keep layouts steady, data readable and errors actionable. Read it as the next person who won't have the chat.
- For shared contracts, state, the main user path or actions on Nate's behalf, get a fresh `skill://nstack-review` verdict. Use a deep review for migrations and cutovers. The lead decides, verifies fixes and reports same-family review. Don't reopen a verdict.
- Lead with the outcome, evidence and what's unverified. Give him links, decisions only he can make and side effects the diff won't show. Distinguish inference from fact. Workers report to the lead, who owns the final answer.
- Update only what changed. Keep a decision once, where it applies: project `.omp/rules/` reaches subagents too; project `AGENTS.md` loads automatically only at the top. If a better option challenges a pick, show both with evidence.
