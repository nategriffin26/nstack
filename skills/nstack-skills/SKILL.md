---
name: nstack-skills
description: Write, update, merge or retire an agent skill in nstack, omp, Dross, brain or Claude. Read before skill_create, skill_update, skill_save or editing any SKILL.md, and when a skill loaded wrongly or not at all. Covers checking which requests would select it. Not for using a skill.
---

# Skills

A skill should change what the next agent does. Start from finished work: what Nate asked for, where the agent went wrong, what fixed it and what he accepted. Keep only what a capable agent would otherwise miss.

## Where skills live

| Store | Files | Write with | Old versions | What the router sees |
|---|---|---|---|---|
| nstack and omp | `~/Projects/nstack/skills/<name>/` and other repos, linked into `~/.omp/agent/skills` | edit the source file | git for linked repos, none for plain directories | full descriptions of listed skills |
| Dross | Postgres `agent_skills` (the repo copies in `infra/dross/skills` are seeds) | `skill_create`, `skill_update` | every update and delete keeps the old row in `dross.skill_versions` (commands below) | the full description |
| brain | `~/.brain/context/{skills,styles}` | `skill_save`, after `skill_get {"name":"write-skill"}` for the brain's own steps | git, a signed commit per save | first sentence up to 200 characters, then names alone when the list fills |
| Claude Code | `~/.claude/skills` | edit the file | git for linked repos, none for plain directories | descriptions of listed skills |

In `~/.omp/agent/config.yml`, `skills.includeSkills` and `ignoredSkills` control which installed skills omp can load. `manualSkills`, `hide: true` and `disable-model-invocation: true` keep a skill out of the list but leave `skill://<name>` readable. Check the command or agent that loads a hidden skill directly.

Dross's versions, from `~/Projects/dross` with its environment loaded (`set -a; . infra/dross/env; . ~/.dross/secrets.env; set +a`): `node --import tsx apps/core/scripts/team.ts skill-history <name>` lists them, `skill-history <name> <version>` prints one, `skill-restore <name> <version>` makes it current again.

## Decide what to write

Run `skill-eval catalog <store>` and read the nearest skills. Update the one that already covers the job, preserving its rules. Merge skills that teach the same job. Create one only for distinct work. A one-off belongs in `remember`, a look in a brain style.

Before retiring a skill, check calls by name, links, commands and agent instructions as well as past reads. A missing listing alone says nothing about use. For a replaced skill, move its callers to the replacement. Remove the old file or Dross row where history keeps it, or move an unversioned directory to `~/Projects/nstack/local/backups/`.

## The name and description

Use a lowercase name with hyphens that says what the skill does. Lead the description with the job in the words Nate uses. Say when to load it and what distinguishes it from the nearest skill. Add “Not for …” only where requests cause confusion. Claim only what the body does.

## The body

Start with the finished thing: what Nate has, sees or can do when it's right, and how the agent can tell. That does more than principles or a list of traps. In one test on real reports, 139 words describing a finished message beat a 915-word writing guide on all five models, and adding them to the guide did worse than using them alone (`references/evidence.md`).

Then add only what the finished state can't carry, in the form that fits:

- **A check becomes one command.** Agents run a single named script nearly every time, and a check they have to assemble from flags and files about one time in eight. Put the work inside the script, with output that says what to fix.
- **Steps are for order that matters** or a fragile operation, and for the last look before handing over (compare with the source, cut, confirm). Short steps helped the lighter models most and didn't hurt the strong ones, so one text serves the whole roster. A skill only one light model reads is written for that model.
- **Facts it can look up are a pointer** to the file, table or command that has them, not a copy.
- **His words, his picks and his bans are quoted with their dates.** An example says what transfers and what belonged to that case, and what kind of case it doesn't fit; an example without that becomes a template.

Explain the reason for a rule. Make small tasks easy to do without a larger procedure. Add no limits Nate did not set. His standing rules in `skill://nstack` still apply.

For an outside prompt, preserve the author's words, links and prohibitions. Point to the original or a permitted copy and keep setup instructions separate. Add only what the agent needs to run it here. Do not import the last project's details or prescribe its deliverable.

Use the original request or correction as evidence, not a worker's retelling. Keep the source and date privately when needed. Quote only when the exact words matter and belong in that store. Keep personal details, private messages and session records out of public files. Never put secrets or other people's private details in a skill or its cases.

Put long details in `references/` with a pointer that says when to read them. For a finished example in `examples/`, say what transfers and which values, data or design choices belong only to that project.

## Check routing before saving

Match the proof to the change. A corrected fact needs its source, a script needs a run, a description needs the routing check below. For a body edit that changes how the work is done, give today's text and the draft to the models that read it, on the real task that exposed the problem, on fresh ones the draft wasn't shaped on, and on one he was happy with. Have a model that hasn't seen the draft write the questions from his words, read a few outputs yourself for what the questions missed, and keep the draft only if it does better on the fresh ones. A model's opinion of whether he'd like a look isn't a result: compare with something he has judged.

`skill-eval` shows which skill a model picks from the list, not what a session opened: most sessions that changed a screen without `nstack-ui` had requests that pass it. `skill-use` reads the real sessions. When a skill is being missed, have the brief name it before rewording its description.

For a change to the list an agent sees:

1. Put the original request and a near miss in `~/Projects/nstack/local/evals/skill-routing/cases.jsonl` if missing. Keep one JSON object per line. Label excerpts and synthetic cases as such.
   `{"id":"skill-merge","store":"omp","request":"<original request>","expect":["nstack-skills"],"allow":[],"source":"<private source and date>"}`
   `expect` names required skills (`[]` when none fits). `allow` permits extra listed skills.
2. Keep the draft outside the installed path. Compare `skill-eval catalog <store>` with `skill-eval catalog <store> --propose <store>:<file>` (add `--drop <store>:<name>` for a merge). These commands call no model. Check that the intended skills appear. An unchanged list tells you nothing about a body edit.
3. `skill-eval --propose <store>:<file>` with the same drops tests selection from each list, three calls per eligible case by default. A missing required skill scores zero without a call. Check availability and failed calls separately. The score doesn't tell you what a worker actually read.
4. Keep a change when it preserves the routes that worked and scores at least as well on the same cases. Investigate regressions against the originals rather than tuning to a small sample.

## Save and tell Nate

- nstack and other repos: commit (nstack: push after the personal-information check in its `AGENTS.md`). A skill directory outside git: copy it to `~/Projects/nstack/local/backups/` before editing. Dross: `skill_update`, which keeps the old version. Brain: `skill_save` with the digest you read as `base`.
- Tell Nate in one line: the skill, what it now says or does differently, and how to undo it.

## When a skill misfires

Check the actual session and the skills it could see (`skill-use --skill <name>` lists them). Keep the request as a case. Fix a selection error in the description and a misleading instruction in the body. If the body change alters behavior Nate relies on (what gets built, sent or asked), show him the proposed diff. Dross's `transcript-healthcheck` skill, run when Nate asks, looks for misfires across the bots' chats.

## When he judges the result

His reaction to finished work is the only evidence of taste there is. Whoever hears it saves it: a screen goes in `~/Projects/nstack/local/judged/` as a picture with a line in `judged.jsonl` (date, his exact words, what it was, and whether he praised, rejected or only accepted it), and a request a skill got wrong becomes a case. One reaction is a case, not a rule. Change the skill when the same complaint comes back, and check the change on the saved cases of the same kind, liked ones included.

## References

- `references/evidence.md`: the studies behind each rule, with links. Read it when a rule seems wrong for your case.
