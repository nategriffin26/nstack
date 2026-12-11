---
name: nstack-zoom-out
description: "Re-aim a whole project that agents built in a burst at Nate's real intent, read from every raw prompt he wrote about it, and cut it down with measured before and after; returns a lab of the few big things he can explore and steer. Invoked explicitly: `/nstack zoom-out <project>`, \"zoom out on X\", \"run the master prompt on X\"."
hide: true
---

# Zoom out

This skill runs gabriel's master prompt ([@gabriel1, "the master prompt (fix any vibecoded project)"](https://x.com/gabriel1/status/2130749150522114306), 2026-12-09). Read it whole before anything else, in `references/master-prompt.md` (`skill://nstack-zoom-out/references/master-prompt.md`), word for word: it is the method. "i" and "me" in it are Nate. The rest of this file says only where Nate's setup changes how it runs.

## On Nate's setup

Where his words are (step 1):
- Dross chat: the `messages` table in Dross's Postgres (`~/Projects/dross`). Only rows with `trigger='user'` are what he typed; most other user rows are webhooks and scheduled runs.
- omp sessions: nbrain's `sessions`, `session_search` and `fetch`, or the transcripts under `~/.omp/agent/sessions`. The session where he built a project often ran in a parent folder.
- Older words, bookmarks and notes: nbrain's `search`.
- Not his words, even when labelled as his: worker briefs and `[agent-bridge]` messages (Dross wrote them), Dross's memory and project pages (its summaries of him), and a lab's preselected picks he never changed. Use these only to find what he said.

What he gets back (steps 8 and 9): he reads results as a short text from Dross with a link to a lab where he can see what's wrong and explore and steer it: a few big things, not a long numbered list. His words, Dec 10: "Numbering like 50 things and just throwing them all at me is not great. I want a much better digestible and clear lab to see what's wrong and actually explore and direct."

## Not for
- One diff, PR or plan: `nstack-review`.
- Choosing a look: `skill://nstack` › Taste and design, then `nstack-climb`.
- A bug with a known symptom: `skill://nstack` › Fixes.

## Provenance
- Nate, 2026-12-09, sharing the post: "How should we use/reuse this?" Saved in nbrain as `x:2130749150522114306`.
- First version: nstack 17d418b. Cut back the same day after Nate read it: "there's quite a few places where it is letting stuff leak in (viva details) or overly prescribing scaffolding around the prompt (or even putting in lab details)". The prompt carries the method; this file adds only what his setup forces.
