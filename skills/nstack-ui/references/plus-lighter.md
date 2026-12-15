# Additive-light text

Emil Kowalski (https://x.com/emilkowalski/status/2132510977698783668): "A little design detail I love: using mix-blend-mode: plus-lighter on text over colored backgrounds. Opacity mixes text and background colors which can look muddy. Plus-lighter adds the text color to the background, making it behave more like light."

Nate: "I like this let's do this going forward wherever appropriate" (2026-12-14).

## When

Plus-lighter gives each channel `min(1, background + text × alpha)`; opacity gives `background × (1 − alpha) + text × alpha`. The same alpha therefore reads brighter, and the fill's hue shows through as light instead of grey.

- Use it for secondary or dimmed light text, icons and glyphs over dark, tinted or coloured fills: accent bubbles, coloured buttons and cards, dark-mode surfaces, blurred materials and glass.
- It only brightens. Over a light fill it washes out, so dark text on light fills in light mode needs another approach: `plus-darker` where the platform has it (Safari, SwiftUI), or a real mixed colour. Never muddy opacity.
- Over a neutral black or white page it changes almost nothing; spend it where the fill has colour.
- Press and disabled states that fade a whole control, fill included, are not text over a fill.

## How

**CSS.** `mix-blend-mode: plus-lighter` on the text or icon: Chrome 100, Firefox 99, Safari 9.1 (MDN browser-compat-data). A browser without it drops the declaration and draws the colour as written, so write a colour that also reads plainly (`rgb(255 255 255 / 0.6)`); add `@supports not (mix-blend-mode: plus-lighter)` only if that plain colour needs a different value. The text blends with what its stacking context has painted below it: an ancestor with `isolation: isolate`, `opacity`, `transform`, `filter` or `backdrop-filter` starts a new context, so the fill must be that ancestor's own background or inside it. `plus-darker` is Safari only.

**SwiftUI.** `.blendMode(.plusLighter)` (`.plusDarker` for light fills). It blends with what is drawn below it inside the nearest compositing group: `.compositingGroup()` or `.drawingGroup()` on an ancestor isolates its contents, so the fill must sit inside that group. Put `.compositingGroup()` before `.blendMode` on a view made of several layers, or their overlaps add twice. On system materials, `.foregroundStyle(.secondary)` already draws with vibrancy, Apple's own additive blend; don't stack another.

**React Native.** `mixBlendMode: "plus-lighter"` is a View and Text style from React Native 0.86 on the New Architecture (other blend modes from 0.77); on iOS it sets the layer's Core Animation filter `linearDodgeBlendMode`, which adds. It blends only outside a ScrollView (facebook/react-native#49935) and, on iOS, not with the Liquid Glass it sits in, so it fits overlays and fixed bars, not chat rows. Inside a list, over a known solid fill, draw the pre-computed colour `min(255, fill + text × alpha)` per sRGB channel instead (animate the colour rather than the opacity); over a gradient or image, draw the fill and the text in one Skia canvas with `blendMode="plus"` on the text. Over glass nothing blends; leave it.

Check every changed spot in light and dark on the device or simulator: a blend that finds nothing beneath it in its group draws the plain colour and looks unchanged.
