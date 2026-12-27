# How it feels

He complains about how something moves or answers a touch more than about anything else: a chat that jumped when the keyboard closed, a number that left a ghost of the last one, a drag on one thing that scrolled another, a back button that reloaded the page, a pinch that wouldn't start on a marker, a picture that took a moment before it could be closed.

## What he should feel

- **It answers on touch-down.** The pressed state shows as the finger lands. If the work takes longer, the thing he tapped shows it.
- **What he is dragging owns the touch.** Nothing under it or around it scrolls, selects or taps. It follows the finger from where he grabbed it, and a flick carries its speed.
- **A gesture starts anywhere it makes sense,** including on top of a control. A second finger never causes a jump.
- **What he's looking at stays put.** Loading, new data, the keyboard and his own pick never move it. Numbers change in place, in digits of equal width. Going back returns him to the same spot in the same list.
- **One thing changes once.** No flash, ghost, reload, second settle or old frame. What appears comes from where he tapped and leaves the same way.
- **He can interrupt it.** Reverse a movement halfway and it turns from where it is.
- **What he does all day barely moves.** Motion explains where something went or gives a rare moment some delight. A keystroke or a switch he makes a hundred times gets neither.
- **Ambient motion never repeats itself visibly.** Continuous, slow, uneven; no sparkle, blink or loop he can spot.

## Values to start from

- Press: scale 0.97, 100–160 ms. Small menus 150–250 ms. Sheets and drawers up to 500 ms. The rest under 300 ms.
- Arriving or leaving: fast start, soft landing, `cubic-bezier(0.23, 1, 0.32, 1)`. Moving across the screen: `cubic-bezier(0.77, 0, 0.175, 1)`. A drawer: `cubic-bezier(0.32, 0.72, 0, 1)`. Never a slow start.
- After a drag, a spring that keeps the finger's speed: duration 0.5, bounce 0 to 0.2. Past an edge, resistance that grows.
- Entering from 0.95 and transparent, never from nothing. Animate position, scale and opacity, not size or margins.
- Nested corners: outer radius = inner radius + the gap between them. Center an icon by eye, not by its box.
- Reduced motion keeps the fades and drops the travel.

On the platform: SwiftUI's own springs, sheets, scroll anchoring and `.contentTransition(.numericText())` before anything hand-made. On the web: `touch-action` on whatever owns a gesture, `overscroll-behavior: contain` on inner scrollers, hover styles only under `@media (hover: hover) and (pointer: fine)`, inputs at 16px or more, `100dvh`, `env(safe-area-inset-*)`, no tap highlight, no text selection on controls, transitions rather than keyframes for anything he can reverse.

## Seeing it

Do each thing yourself on the running app: press, hold, drag from an awkward spot, flick, pinch, type and dismiss the keyboard mid-scroll, go in and back, do it all again while something loads. Record it and look at the frames around each change:

    xcrun simctl io <device> recordVideo --codec h264 feel.mp4        # stop with Ctrl-C
    ffmpeg -i feel.mp4 -vf "fps=30,scale=320:-1,tile=8x4" feel-%02d.jpg

For a web page, Playwright's `record_video_dir` gives the same file. A jump, a ghost or a blank frame shows up as one odd picture in the strip.

Longer reading on motion and phone feel, with code: [Emil Kowalski's skills](https://github.com/emilkowalski/skills/tree/5feb47473c2b4f0b160c7d82f5361e0669e6864f/skills) (`review-animations`, `mobile-native`, `break-ui`), where the curves and timings above come from, and [Make Interfaces Feel Better](https://github.com/jakubkrehel/make-interfaces-feel-better/tree/10f53d8368fdb7c28c3116ce33dc337d29a3e034). Both MIT.
