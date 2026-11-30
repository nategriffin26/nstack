# Pill buttons

Use this for every pill or capsule button, chip and tag, in CSS or SwiftUI. Source: Haz (@diegohaz), Nov 27 2026, https://x.com/diegohaz/status/2126399656791822658.

Two defects in the usual `padding: 0.5em 1em; border-radius: 999px`:

1. The round ends eat into the side padding, so the text looks crowded at the ends. Give the text back the area the curve removed: a quarter circle of radius `r` cuts `r·(1 − π/4)` (about `0.2146·r`) off the corner's square.
2. A leading icon sits off-center in the round end. Make it concentric: the icon's side inset equals the vertical padding, so it has the same space all around.

The gap between icon and text should look like the side padding. Text has empty space above the cap height, so subtract half of `1lh − 1cap` from it.

## CSS

```css
button {
  --py: 0.5em;
  --px: 1em;
  --pill: calc(var(--py) + 0.5lh);   /* half the button's height */
  --r: var(--pill);                  /* full pill; a smaller radius also works */
  display: inline-flex;
  align-items: center;
  padding: var(--py) var(--px);
  gap: max(var(--py), var(--px) - (1lh - 1cap) / 2);
  border-radius: var(--r);
}
.icon {
  width: 1lh;
  height: 1lh;
  --edge: calc(var(--py) - var(--px));                      /* concentric */
}
.label {
  --edge: calc(var(--r) * (1 - pi / 4) * var(--r) / var(--pill)); /* area lost to the curve */
}
button > :first-child { margin-inline-start: var(--edge); }
button > :last-child  { margin-inline-end: var(--edge); }
```

The `r / pill` factor scales the text correction down for radii smaller than a full pill and makes it zero for square corners.

## SwiftUI

With `Capsule()`, `r` is half the height. Let `py` and `px` be the base paddings and `h = lineHeight + 2·py`.

- Text at a round end: horizontal inset `px + 0.2146·(h/2)`.
- Icon at a round end: horizontal inset `py`, with the icon frame `lineHeight` square.
- Icon-to-text spacing: `max(py, px − (lineHeight − capHeight)/2)`, using the font's `lineHeight` and `capHeight` (`UIFont`).

Check it on the real surface: the icon looks centered in its round end, and the text's side space reads the same as the icon's.
