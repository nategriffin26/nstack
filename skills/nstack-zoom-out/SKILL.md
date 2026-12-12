---
name: nstack-zoom-out
description: "Run the master prompt on a whole project to find the best way to solve Nate's problem. Explicit only: `/nstack zoom-out <project>`, “zoom out on X” or “run the master prompt on X”. Use nstack-review for a diff or plan."
hide: true
---

# Zoom out

Read [gabriel’s master prompt, adapted for Nate](skill://nstack-zoom-out/references/master-prompt.md) in full. “I” is Nate.

Find his own words across the project, newest first. Read original exchanges, including the proposal behind an answer. In Dross Postgres use `messages` with `trigger='user'`, excluding tests. For omp use nbrain’s `sessions`, `session_search` and `fetch` (check parent folders too); `search` for older notes. Briefs, bridge messages and memory summaries are leads. A default isn't his pick. Approval authorizes what he agreed to. It doesn't mean the design was the best possible.

Give him a short text through Dross linking to a lab. Lead with the change that matters most. Let him try the same real situation under the strongest designs and see what his choice changes. A few big things he can steer, never a numbered inventory.
