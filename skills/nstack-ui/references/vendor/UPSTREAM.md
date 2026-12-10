# Upstream

Text vendored unedited so a worker reads a pinned copy offline. Each folder keeps its licence. Only the file names
changed: an upstream `SKILL.md` is saved as `<skill>.md`, so omp never loads it as a skill of its own, and a
skill's `CATALOG.md` or `STANDARDS.md` as `<skill>-catalog.md` or `<skill>-standards.md`. A file that says "see
CATALOG.md" means that renamed file.

| Folder | Source | Commit | Licence |
|---|---|---|---|
| `emilkowalski/` | https://github.com/emilkowalski/skills, `skills/{break-ui,fix-layout-shift,mobile-native,review-animations,emil-design-eng}` (the five steps of his polish workflow, https://aiforui.dev/polish) | 5feb47473c2b4f0b160c7d82f5361e0669e6864f | MIT, Emil Kowalski |
| `make-interfaces-feel-better/` | https://github.com/jakubkrehel/make-interfaces-feel-better, `skills/make-interfaces-feel-better` | 10f53d8368fdb7c28c3116ce33dc337d29a3e034 | MIT, Jakub Krehel |
| `web-interface-guidelines/` | https://github.com/vercel-labs/web-interface-guidelines, `command.md` | 434b7f91364665f2f733b310ec54809bf8f37937 | MIT, Vercel Labs |

Not vendored, fetched at run time: Impeccable's in-page detector (https://github.com/pbakaus/impeccable,
Apache-2.0, Paul Bakaus), `crates/live/assets/detect-antipatterns-browser.js` at commit
c0ae45fa57f093938c506571bb9de28b636353ca, checked against its SHA-256 by `scripts/ui_check.py` before use and cached
in `~/.cache/nstack-ui/`. Only that single file is used: its WASM is embedded, and it makes no network request once
injected. Impeccable's CLI is not used, because it can sign in, upload and check for updates.

Read and not adopted: Impeccable's 24 commands (most are design advice nstack already covers; `live` and
`generate` are web-only), taste-skill by Leonxlnx (web-only; prescribes one house look, against Nate's ask that the
pipeline leave the look open).

Updating: download the new commit, read the diff and any new network code, copy the same files, update this table.
