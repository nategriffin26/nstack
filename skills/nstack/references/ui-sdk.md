# Web components: UI SDK

For web UI (labs, prototypes, HTML pages, web apps), get interactive controls from UI SDK (ui-sdk.dev, shadcn / Vercel Labs, Apache-2.0) instead of hand-rolling them. It ships the hard parts agents get wrong: keyboard, focus, popups in the top layer, selection, drag and reorder, pan and zoom, screen-reader wiring. Adapted from @shadcn's rule via @sethrose, Nov 29 2026.

## When
- New web UI that needs a control beyond a plain button or link: select, combobox, menu, dialog, popover, tabs, segmented control, slider, number input, switch, calendar, resizable panes, tree, command palette, toast.
- Not native apps. SwiftUI, React Native and Expo keep platform controls.
- A repo that already has a component library (shadcn/ui, Radix, Base UI) keeps it. Add UI SDK only for components it lacks; never migrate one without Nate's OK.
- Don't add a second component library.

## Version
It's a beta. Pin one exact version for every `@ui-sdk/*` package and build from the docs shipped with that version, not from memory.
- Resolve the current one: `https://data.jsdelivr.com/v1/packages/npm/@ui-sdk/web/resolved?specifier=latest` (0.1.0-beta.20 on Nov 29 2026).

## No build step (labs, prototypes, single pages)
- Load `@ui-sdk/web` from `https://cdn.jsdelivr.net/npm/@ui-sdk/web@<version>/`.
- Read `docs/components.md` there first (`docs/llms.txt` if missing). It says how to load `browser/web.js` (module script) and `browser/web.css`. Read `docs/components/<name>.md` only for a component's examples.
- A page that must be one file inlines `web.css`.
- Components define themselves when their tag first appears. Wait for `customElements.whenDefined(...)` before screenshotting.

## Build step (React / Next.js)
- `@ui-sdk/react` and `@ui-sdk/core`, pinned. Read `node_modules/@ui-sdk/react/docs/llms.txt` first.
- Skip `@ui-sdk/core/web.css` in a repo with shadcn/ui; it restyles shadcn's own parts.

## Look
The library's default look is a starting point, never the design. Each app or lab keeps its own look and Nate's taste rules (restraint, sentence case, no boxed cards, no heavy pills; pills per `pill-buttons.md`).
- Theme by pointing the `--ui-*` tokens (`--ui-background`, `--ui-foreground`, `--ui-primary`, `--ui-border`, `--ui-radius`, `--ui-font-sans`, …) at the page's own theme tokens, and style `[data-slot=...]` selectors. Don't build a second token set.
- `web.css` sits in the `ui-sdk` cascade layer, so page styles win.
