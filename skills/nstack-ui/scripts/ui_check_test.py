#!/Library/Frameworks/Python.framework/Versions/3.14/bin/python3
"""Each case is a bug the checker must catch (a ban that slips through) or must not cause (a floor that blocks
plain, legitimate UI). Run: python3 ui_check_test.py"""
import json, subprocess, sys, tempfile
from pathlib import Path

CHECK = Path(__file__).with_name("ui_check.py")

BANNED_SWIFT = {
    "caps-tracked": 'Text("Due next")\n    .textCase(.uppercase)\n    .tracking(1.5)\n',
    "eyebrow": 'Text("Tonight")\n    .font(.caption)\n    .textCase(.uppercase)\nText("Feeds")\n    .font(.largeTitle)\n',
    "heavy-pill": 'Text("Start").padding().background(Capsule().fill(Color.black))\n',
    # The baby log's picked chips passed the first version of this rule through a theme colour (2026-12-09)
    "heavy-pill#theme": 'Text("L").background(on ? Theme.ink : Theme.raised, in: .capsule)\n',
    "placeholder-data": 'Text("Sarah Chen")\n',
}
BANNED_WEB = {
    "caps-tracked": ".label { text-transform: uppercase; letter-spacing: 0.12em; }\n",
    "eyebrow": '<p class="eyebrow">New</p><h1>Feeds</h1>\n',
    "heavy-pill": '<button class="rounded-full bg-black text-white px-4">Go</button>\n',
    "transition-all": ".a { transition: all 200ms; }\n",
    "zoom-disabled": '<meta name="viewport" content="width=device-width, user-scalable=no">\n',
    "outline-removed": "button:focus { outline: none; }\n",
}
FLAGGED = {  # a judge decides; these must be FLAGs, never FAILs
    "explainer": 'Text("Tap the plus button to add a feed")\n',
}
LEGIT_SWIFT = '''Text("Next feed")
    .font(.largeTitle)
Text("2:40 PM").font(.title).monospacedDigit()
Button("Set alarm") { }
    .buttonStyle(.borderedProminent)
Text("Left side").font(.caption).foregroundStyle(.secondary)
Text(timerInterval: a...b, countsDown: false)
Text("R").background(Theme.ink2, in: .capsule)
// ui-check: allow heavy-pill a mock of the Dynamic Island
HStack { }.background(.black, in: Capsule())
.shadow(color: .black.opacity(0.2), radius: 12, y: 6)
'''
LEGIT_WEB = '''<style>h2 { font-size: 15px; letter-spacing: -0.01em; } button:focus-visible { outline: 2px solid; }
button:focus:not(:focus-visible) { outline: none; } .row { transition: opacity 150ms; }</style>
<h2>Feeds</h2><button class="rounded-full bg-white">Done</button>
'''


def run(files):
    with tempfile.TemporaryDirectory() as d:
        for name, text in files.items():
            (Path(d) / name).write_text(text)
        p = subprocess.run([sys.executable, str(CHECK), "--src", d, "--json"], capture_output=True, text=True)
        return [(f["level"], f["rule"]) for f in json.loads(p.stdout)], p.returncode


failures = []
for rule, src in BANNED_SWIFT.items():
    found, code = run({"View.swift": src})
    if ("FAIL", rule.split("#")[0]) not in found or code != 1:
        failures.append(f"swift {rule} not refused: {found}")
for rule, src in BANNED_WEB.items():
    found, code = run({"page.html" if "<" in src else "page.css": src})
    if ("FAIL", rule) not in found or code != 1:
        failures.append(f"web {rule} not refused: {found}")
for rule, src in FLAGGED.items():
    found, code = run({"View.swift": src})
    if ("FLAG", rule) not in found or code != 0:
        failures.append(f"{rule} should be a FLAG and exit 0: {found} exit {code}")
found, code = run({"View.swift": LEGIT_SWIFT, "page.html": LEGIT_WEB})
if code != 0 or found:
    failures.append(f"legitimate UI was flagged: {found}")
print("\n".join(failures) or "all cases pass")
sys.exit(1 if failures else 0)
