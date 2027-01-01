---
name: nstack-zoom-out
description: "Run the master prompt on a whole project to find the best way to solve Nate's problem. Explicit only: `/nstack zoom-out <project>`, “zoom out on X” or “run the master prompt on X”. Use nstack-review for a diff or plan."
hide: true
---

# Zoom out

Read [gabriel’s master prompt, adapted for Nate](skill://nstack-zoom-out/references/master-prompt.md) in full. “I” is Nate.

Find his own words across the project, newest first. Read original exchanges, including the proposal behind an answer. In Dross Postgres use `messages` with `trigger='user'`, excluding tests. For omp use nbrain’s `sessions`, `session_search` and `fetch` (check parent folders too); `search` for older notes. Briefs, bridge messages and memory summaries are leads. A default isn't his pick. Approval authorizes what he agreed to. It doesn't mean the design was the best possible.

Follow `skill://nstack` › Taste and design on when to use a lab. For an internal proposal, show the change and how you'd measure and undo it instead.

When a lab fits, send its link alone through Dross, so it arrives as the lab's card (`skill://lab` › One lab per decision). Lead with the biggest change. Show where the current design fails and let him test the strongest alternatives on that case. Keep the evidence within reach of the claim. Give him a few decisions he can steer, never a numbered inventory: the forks he'd see, hear, pay for or wait on, with the calls you made listed as decided.
