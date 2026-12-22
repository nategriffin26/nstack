# Evidence behind nstack-skills

Each rule in SKILL.md, the finding behind it, and where to read it. Writing rules gathered 2026-10-20 (from nbrain's write-skill); routing rules from the skill-refine Wave, 2026-11-03 (`SYNTHESIS.md` in `~/Projects/skill-refine`).

## Write after the work, from its trace

- **Self-generated skills hurt.** Agents that wrote their own skill pack before a task, then solved with it, landed below no skills at all: −8.1 (Claude Code + Opus 4.7), −11.3 (Codex + GPT-5.5), −11.5 points (Gemini CLI). Curated skills added +18.2 to +24.8 on the same setups. The authors attribute it to packs never found, authoring displacing the work, and confidently wrong content. SkillsBench, https://arxiv.org/html/2602.12670
- **Skills distilled from execution traces help.** Trace2Skill gained +17.5 to +21.5 points from consolidated trajectories; a draft from parametric knowledge alone scored about the same as no skill (26.17% vs 27.67%). https://arxiv.org/html/2603.25158v3
- Corroborated by AWM (+51.1% relative on WebArena) https://arxiv.org/pdf/2409.07429 and SkillWeaver (+31.8% / +39.8%) https://arxiv.org/pdf/2504.07079.

## Descriptions that route

- **Neighbour-aware rewriting.** Skill++ rewrote only each new skill's name and description against its most similar existing skill (a body-grounded description leading with what the neighbour lacks, then "Does not cover" exclusions, 298 characters at most). With Claude Haiku 4.5 routing, full selection at 731 skills went from 36.4% to 76.3%. Without differentiation it fell to 56.6%, without name clarification to 61.6%, without exclusions to 64.6%. Contrast with the nearest skill beat contrast with a random one by 9.5 points. With randomly sampled additions the original metadata degraded much less (97.0% to 84.3%) and the gain was 8.9 points: the method fixes interference between similar skills. 18 of 85 audited descriptions overclaimed their body. https://arxiv.org/html/2611.00544v1
- **What reaches the agent.** omp [19.4.2](https://github.com/can1357/oh-my-pi/pull/21105) restored full descriptions. Check the `<skills>` block in a recent worker's `session_init.systemPrompt` against `skill-eval catalog omp`. nbrain's MCP instructions list the first sentence, cut at 200 characters, then names alone when space runs out. Codex shortens descriptions first, so its docs say to lead with the key use case. https://learn.chatgpt.com/docs/build-skills
- **Agents under-load skills.** A skill was never invoked in 56% of Vercel's eval cases; explicit trigger wording raised its pass rate from 53% to 79%. https://vercel.com/blog/agents-md-outperforms-skills-in-our-agent-evals. Anthropic's skill-creator: "Claude has a tendency to undertrigger skills". https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md

## Merge same-job skills

- A skill's rules were followed 93 to 99% of the time loaded alone and 61 to 62% beside a same-job skill; telling the model which has priority did not help. One merged file with a worked example restored 96 to 99% of the achievable rules. https://arxiv.org/html/2610.25064
- AutoSkill compares each candidate with its single most similar skill and keeps, merges (with a version bump) or discards it. Selm admits an update only if a held-out selection set improves. (SelfEvolving dossier, skill-refine Wave.)

## Routing check without tuning to it

- Anthropic's trigger evals: about 20 queries, half near misses that should not trigger, 3 runs each, a 0.5 trigger-rate threshold, a 60/40 train and held-out split. https://github.com/anthropics/skills/blob/main/skills/skill-creator/SKILL.md
- Keep-if-better loops on small sets overstate: with 16 selection items the final score ran 13 to 20 points above held-out accuracy (1 to 5 points at 256). https://arxiv.org/html/2610.09239. Hence one check per change, not a rewording loop.

## Compact core, boundaries, a light path

- Compact and standard skills gained +19.0 and +21.5 points; comprehensive documentation +0.7. SkillsBench, https://arxiv.org/html/2602.12670
- 68.8% of 125 skill-induced functional failures came from on-topic skills prescribing wrong specifics, and 62.6% of efficiency regressions from excess procedure. https://arxiv.org/html/2608.11888v1
- About 80% of 49 public coding skills changed nothing (+1.2 points on average). https://arxiv.org/html/2603.15401v1
- The format recommends keeping the body under 500 lines and loading supporting files on demand. https://agentskills.io/specification

## Update by merging, not rewriting

- ACE: incremental updates beat monolithic rewrites; one rewrite collapsed a context from 18,282 to 122 tokens and accuracy from 66.7 to 57.1, below the no-adaptation baseline. https://proceedings.iclr.cc/paper_files/paper/2026/file/8a94ff6f922d995d7d3f4ebf4143e442-Paper-Conference.pdf

## Exemplars anchor

- Agents copied a template's concrete values verbatim instead of adapting them. https://arxiv.org/html/2603.15401v1
- Craft transfers as an articulated why plus an exact value. https://emilkowal.ski/ui/agents-with-taste

## Say what finished looks like (measured here, December 2026)

Real tasks, with model judges blind to which text produced what. Small samples: read the direction, not the decimals.

- **A finished state beats principles, for this kind of task.** Four worker reports turned into a message for the person who asked, five models (Opus 5.6, GPT-6.3 Astra, Sonnet 5.6, DeepSeek V4.1 Flash, Gemini 4 Neon), six yes/no checks: the 915-word writing guide scored 2.5, 139 words describing the finished message 4.3, both together 4.0. With a short order of work added, 4.9. The steps raised DeepSeek by 1.3 and Opus by 0.1. No sign that this roster needs a version per model.
- **Your own questions flatter your own draft.** Graded on questions a model wrote from the reader's own words, before seeing any draft, the first rewrite was level on messages and worse on commits. After one revision it was preferred on 48 of 64 fresh comparisons, over eight texts. Questions also miss things: four briefs that scored well had dropped a decision the reader keeps for himself, which only reading them showed.
- **One command gets run.** Over a month of real sessions, a linter and a UI checker that are one command ran nearly every time their skill was opened. A comparison assembled from six flags and several files ran about one time in eight. Folded into the one command it ran in 4 of 4 trial builds, against 1 of 4. The skill text changed too, so the command isn't shown to be the only cause.
- **A critic can't stand in for the person's taste.** On seven design pages he had already judged, critics couldn't tell liked from rejected with the current review skill, two rewritten ones or none. Showing a critic his other verdicts didn't help. Describing every page and then ranking them together agreed with him on 72 to 83% of twelve pairs, with a question written after the complaint, and it still missed one page he praised. On fresh builds the ranking changed with the judge and the wording.
- **Picking from a list is not opening it in a session.** Most sessions that changed a screen without the UI skill had requests that pass the routing check. A skill the request names is opened nearly every time.

What others measured since the November Wave:

- The same guidance helps weaker models more and can cost strong ones: a skill library took GPT-6.2 Sol from 65.5% to 54.8% on 42 coding issues and Luna from 27.4% to 34.5% (one test, no interval given, by an OpenAI employee). https://www.randalolson.com/2026/12/12/superpowers-plugin-coding-agent/
- A skill written for a strong model did worse than none in six of eight weak-model setups. https://arxiv.org/html/2611.18624v2
- A new way of editing plus replaying five sets of past tasks cut regressions from 10.6% to 5.1%. Replaying only the tasks the old version passed wasn't enough: 18 of 22 unsafe edits got through. https://arxiv.org/html/2612.13341v1
- Principles against a checklist, for the same skill, made no reliable difference on GPT-5.5 and DeepSeek V4-Flash. https://arxiv.org/abs/2605.31408 That fits the small gain from steps above and argues against rewriting skills for style alone.
- Vendors now say to prune: OpenAI, "overly specific guidance can now hinder results where it previously helped", https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra; Anthropic ties how specific to be to how fragile the task is, https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices
