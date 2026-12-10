---
name: nstack-verify
description: "Prove work runs where Nate will use it, fuzz code that takes outside input, and audit numbers. Read when proof needs more than unit tests (phone or Mac app, deploy, render, real data), when a validator, parser or guard needs property or fuzz checks, before reporting or acting on a speed, metric, eval, or cost number, or when speed is the goal."
---

# nstack verify

A check proves only what it can observe: code can pass its unit tests and still fail on the device, in the installed CLI, or on real data.

## Instruments, cheapest first

1. Typecheck and targeted tests that can fail when the change is broken.
2. The real program: start the app, CLI, service, or pipeline and drive the changed path on real inputs.
3. Nate's real surface after the real update path (restart, OTA, reinstall, reload), or the actual file he will open. If you cannot reach it, say so and give him the one step that verifies it.
4. Physical hardware or the bench only for what simulators cannot show (push notifications, haptics, frame timing, motors under load, board signals).

Match the check to the change: run the installed CLI for command changes; walk the running flow for UI changes; replay saved real inputs for parsers, importers, or migrations; compare before and after on identical inputs for speed work; read back persisted state for storage changes; open the rendered output for documents or figures.

Inspect every touched screen or output in every state beside Nate's pick and fix visible defects before he sees it; final taste stays with him. App screens and pages get `skill://nstack-ui`'s checker and its worst-case capture of every state. A lab is checked with the lab kit's `shot.py` (`~/Projects/context-projects/labs/_shared/`), which captures it headless at iPhone Duo outer, Duo inner and Mac widths, light and dark, and fails on any console error or failed request, and its `pick_check.py`, which taps every pick in WebKit and Chromium and fails if the page moved under the tap; then make one pick and one comment and read them back from `GET /<name>/state`.

## Integrity

- Never edit a test, fixture, snapshot, or verifier to make it pass. If a check itself is wrong, fix it explicitly on its own and say why.
- When something looks broken, rule out the observer (polling lag, stale build, wrong target), stale state, and infrastructure before changing product code.
- Monitor long-running jobs by progress and errors, not exit code alone.

## Property and fuzz checks

Code that takes input from outside the process (API validators, parsers, importers, command guards, speech or text matchers) gets a property check with generated inputs, because example tests cover only the inputs someone thought of. On 2026-11-28 a ten-minute harness on an entry-logging server's validation found three server errors its tests missed; one (a start time past year 275760) is accepted, stored, and then fails every later full sync until the row is repaired by hand.

- Write the property first: whatever is accepted can be read back and written back unchanged; rejected input gets the rejection error (a 400, never a 500); a guard refuses every input built to do what it forbids; nothing throws or hangs. A crash-only check misses wrong state.
- Generate what callers can really send: every JSON type in every field, numbers at and past the platform's limits (Date range, integer size), and prototype names (`constructor`, `__proto__`, `toString`) as keys and enum values.
- Use the language's property-test library in the repo's own test runner (fast-check for TypeScript, Hypothesis for Python): it found the worst of those bugs in 14 ms with a shrunk counterexample, with no Docker. Reach for STITCH++ (Docker; install exactly the `stitch_version` its `stitch.toml` pins) only when bugs need sequences of calls on stateful objects, or for C, C++, Swift or Objective-C code where its sanitizers catch memory errors.
- A failing input is a product bug only once it fails on the real program (the local server, the app) or breaks a promise the code makes. A generator that builds wrong examples is a harness bug: all ten of the first failures against a shell-command guard were.
- Commit the property test beside the code, naming the bug it catches. A STITCH++ harness commits as its project folder (`stitch.toml`, `Dockerfile`, `harness/`) without `.stitch/`; in CI, run `stitch fuzz --secs 300 --foreground` and fail the job when `stitch crashes --json | jq '.buckets | length'` is above 0, because `stitch fuzz` exits 0 even when it found crashes.

## Auditing numbers

Before any speed, accuracy, eval, or cost number decides something:
1. Confirm the intended work actually ran: count errors, skipped items, and cache hits. Failing faster is not a speedup.
2. Rule out confounders: wrong input, warm cache, no-op path, or data leakage.
3. For speed work, identify the bottleneck from a profiler or counters—never by guessing from code.
4. When results vary run to run and decide between close options, repeat both sides and report median and range. A gap inside the spread is noise; revert any speed-only change that shows no real gain. (Informational numbers need only steps 1 and 2.)
5. State the end-to-end effect on what Nate waits on or sees.

## Speed loop

When speed is the goal, optimize one real number:
1. Pick the end-to-end time or throughput Nate waits on, measured from real traces/logs or timed on real inputs. Use OpenTelemetry only if the project already exports it or requests cross processes; single processes need a profiler and timers.
2. Each step: profile the bottleneck, make one change, measure both sides (Auditing numbers step 4), and keep or revert. Log one ledger row per step: change, before, after, kept or reverted.
3. Stop at the target, or once the last few steps stay inside the noise spread, and report where the remaining time goes.

## Evidence

Pair each done-check with its proof: command and output, screenshot or artifact path, or live URL. Label anything unreachable **not verified on `<surface>`** with the exact check that would prove it.

For a surface that will be checked repeatedly and lacks a scripted entry point, write a small verify script that launches cleanly, confirms the running build matches what you just built, drives the real path, saves evidence that outlives cleanup, and cleans up after itself. Run it once end to end and name it in the project's `AGENTS.md`.
