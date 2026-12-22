---
name: nstack-writing
description: "Write prose anyone reads beyond a few lines without AI tropes, working-dialect shorthand, or verbified nouns. Covers reports, DONE.txt, research notes, docs, READMEs, commit messages, briefs, and product copy, with an offline linter and one edit pass. Avoid when brevity suffices; not for code or site reviews."
---

# Writing

Someone who wasn't there reads it once, usually on a phone, and comes away knowing what is different for them, how sure you are, and what they have to do. Everything below serves that.

## What a finished one looks like

**A message or report to Nate** (chat, `DONE.txt`, a status page). The first sentence says what is different for him now. If he has to do or decide something, that comes next, before any proof. Then whether it works, from what was seen to happen, and what nobody has checked yet. Things are called what he calls them: an app, a screen, a button. What he asked for comes with its link or file. Job names, branches, commits and test counts are there only when he would act on them; in a `DONE.txt` they go below the outcome, for the agent who needs them.

**A research note.** The answer to the question he asked, then why, with each claim linked to the page it came from. Vendor claims, single reports and your own inferences are marked as such. What the evidence can't settle is a finding.

**A brief for another agent.** The outcome and why, in Nate's words where you have them, what is settled, what is open, exact inputs, and what proof to bring back. The agent can tell his decisions from his asides and from your guesses.

**Docs and a README.** The reader can do the thing by following it, in order, with commands that run. What it is and who it's for come first.

**A commit message.** A subject that names the change. Then what was wrong, its cause, the reason for a choice that isn't obvious, with its evidence, and the exact conditions the change holds under. Every claim comes from the diff or a source you can name.

**Copy inside a product.** The words a control or a state needs and no more. If a sentence explains how the interface works, the design is what needs changing.

**Public prose under Nate's name.** Start from a brief of real facts, numbers and stories with no style in it. For his essay voice load `styles/clear-human` from nbrain.

Every kind: each thing is said once, and each claim carries its name, number or cause. Ordinary words are used the ordinary way, so nouns stay nouns and team shorthand stays in your notes. A technical term stays when it is the exact one, explained once if the reader may not know it. Quotes, Nate's own words, code, commands and required formats are never edited for style. Break any of this before writing something awkward.

## Before you hand it over

1. Check each sentence against its source. If the source doesn't say it, or says it less firmly, fix the sentence.
2. Read it as the person who never saw the work. Cut what they'd skip and what they already know.
3. For anything saved or longer than a few lines, run `python3 ~/Projects/nstack/skills/nstack-writing/scripts/prose_lint.py <file>`. A `[flag]` is nearly always worth fixing: put the fact underneath it in its place, or delete the sentence. A `[review]` is your call.
4. Check that no fact, number, link, qualification or required section was lost.

One pass of this. Polishing in loops flattens the voice.

## References

- `references/catalog.md`: 28 habits that read as generated, with plain replacements. Read it when the linter flags something you can't see, or for public prose.
- `references/genres.md`: more on each kind, including documentation structure and the copy test.
