#!/Library/Frameworks/Python.framework/Versions/3.14/bin/python3
"""Refuse the UI Nate has rejected; flag what needs a judge. Deterministic, offline, headless.

  ui_check.py [--src DIR|FILE ...] [--shots DIR|PNG ...] [--url URL ...] [--json] [--report DIR] [--allow RULE ...]

--src    SwiftUI (.swift) and web source (.html .css .scss .js .jsx .ts .tsx .vue .svelte, package.json).
--shots  Screenshots of any app (SwiftUI included): reads their text with the `ocr` command (Apple Vision, on
         this Mac). A pair `<name>-t0.png` / `<name>.png` is compared for a jump while loading.
--url    A rendered web page: computed styles and layout in headless Chromium at iPhone Duo outer (466 x 678),
         inner (669 x 951) and a 1440 x 900 Mac window.

Two levels:
  FAIL  a hard floor: something Nate rejected, or a defect three adopted guides agree on. Exit 1.
  FLAG  needs judgment (is this line explanation or content?). Never fails the run. `--report DIR` writes the
        text FLAGs as judge.py checks, one file per screenshot (`<shot>.md`) plus `source.md` for strings found
        in code, which need a screenshot of the screen that shows them before a judge can decide.
Run it directly, not through `python3`: its interpreter has Playwright and Pillow.
Rule ids and their sources are in references/checker.md.
"""
import argparse, json, re, subprocess, sys
from pathlib import Path

FAIL, FLAG = "FAIL", "FLAG"
WEB = {".html", ".htm", ".css", ".scss", ".js", ".jsx", ".ts", ".tsx", ".vue", ".svelte", ".astro"}
SKIP_DIRS = {"node_modules", ".git", "build", "dist", "DerivedData", ".next", "Pods", "Tests", "tests", "test",
             "__tests__", "fixtures", "vendor", ".build"}

# Strings that only explain how to use the interface. A judge decides; most real hits start with a verb of touch.
EXPLAIN_START = re.compile(
    r"^(tap|double[- ]tap|swipe|press|hold|long[- ]press|drag|pinch|click|select|choose|use the|enter|type|scroll|"
    r"pull|toggle|turn (on|off)|add your|start by|get started|here you|this (screen|page|view|section|shows|is where)|"
    r"you can|to (start|add|begin|change|edit|see|get|use))\b", re.I)
EXPLAIN_ANY = re.compile(r"(will (appear|show up) here|lets you|allows you to|helps you|\b(tap|click|press)\b.{0,40}\bto\b|"
                         r"\bno \w+( \w+)? yet\b.{0,20}\b(tap|add|start|create)\b)", re.I)
PLACEHOLDER = re.compile(r"\b(Sarah Chen|Marcus Chen|John Doe|Jane Doe|Lorem ipsum|Acme (Corp|Inc)|\[Company Name\]|"
                         r"Your Name Here)\b|\{\{\s*\w+\s*\}\}", re.I)
EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002700-\U000027BF\U0001F000-\U0001F2FF\u2600-\u26FF]")
CAPS_WORD = re.compile(r"\b[A-Z]{2,}\b")
# FLAGs about words go to a judge with the screenshot they came from: `--report` writes one true/false line each
# for `judge.py checks`. True means the line stays.
JUDGE_CHECK = {
    "explainer": 'The text "{}" is content the person needs, not a sentence explaining how to use the interface '
                 "that a clearer design would make unnecessary.",
    "caps-text": 'The all-caps text "{}" is an acronym, code or name, not a label styled in capitals.',
    "truncated": 'The cut-off text "{}" leaves its line readable, and the whole text is on screen or one tap away.',
    "emoji": 'The emoji in "{}" is the person\'s own content, not decoration.',
}


def ui_string_findings(text, where, out, prose=False):
    """Rules that read a string the person sees, from source or from a screenshot. `prose`: a web page, where
    sentences are content, so only phrases that explain the interface are flagged."""
    s = re.sub(r"\\\([^)]*\)|\$\{[^}]*\}|\{[^}]*\}", "x", text).strip()
    if len(s) < 2:
        return
    if PLACEHOLDER.search(s):
        out.append((FAIL, "placeholder-data", where, s))
    words = s.split()
    if (EXPLAIN_START.search(s) and len(words) >= 3) or EXPLAIN_ANY.search(s):
        out.append((FLAG, "explainer", where, s))
    elif not prose and len(words) >= 10 and s.endswith("."):
        out.append((FLAG, "explainer", where, s))
    letters = re.sub(r"[^A-Za-z]", "", s)
    caps = CAPS_WORD.findall(s)
    if len(letters) >= 6 and letters.isupper() and len(caps) >= 2:
        out.append((FLAG, "caps-text", where, s))
    if EMOJI.search(s):
        out.append((FLAG, "emoji", where, s))
    if "..." in s and re.search(r"[A-Za-z]{2}", s):
        out.append((FLAG, "ellipsis-dots", where, s))


# ---------- SwiftUI source ----------
SWIFT_STRING = re.compile(r'\b(?:Text|Button|Label|Toggle|Section|TextField|SecureField|Link|Menu|Picker|'
                          r'navigationTitle|confirmationDialog|alert)\(\s*"((?:[^"\\]|\\.)*)"')
TITLE_FONT = re.compile(r"\.font\(\.(largeTitle|title|title2|title3)\b|\.font\(\.system\(size:\s*(2[4-9]|[3-9]\d|\d{3})")
SMALL_FONT = re.compile(r"\.font\(\.(caption|caption2|footnote)\b|\.font\(\.system\(size:\s*([5-9]|1[0-3])\b")


def chain(lines, i, n=7):
    """The view's modifier chain: this line and the following lines that start with a dot."""
    out = [lines[i]]
    for line in lines[i + 1:i + 1 + n]:
        if line.strip().startswith("."):
            out.append(line)
        else:
            break
    return "\n".join(out)


def swift_file(path, out):
    lines = path.read_text(errors="replace").splitlines()
    preview = False
    texts = []  # (line index, chain) for each Text, in order, to find eyebrows
    for i, line in enumerate(lines):
        if re.match(r"\s*#Preview\b", line):
            preview = True  # previews hold sample data; skip the rest of the file's strings
        where = f"{path}:{i + 1}"
        if line.strip().startswith("//"):
            continue
        if not preview:
            for m in SWIFT_STRING.finditer(line):
                ui_string_findings(m.group(1).encode().decode("unicode_escape", "ignore") if "\\u" in m.group(1) else m.group(1), where, out)
        if re.search(r"\bText\(", line):
            texts.append((i, chain(lines, i)))
        c = chain(lines, i) if re.search(r"\.textCase\(\.uppercase\)", line) else ""
        if c and re.search(r"\.(tracking|kerning)\(\s*[1-9]|\.(tracking|kerning)\(\s*0\.[1-9]", c):
            out.append((FAIL, "caps-tracked", where, line.strip()))
        # heavy-pill bans dark capsules on chips and small buttons only (Nate, 2026-12-09). Source cannot tell a chip
        # from a toast or a screen's main button, so those trip it and take a `ui-check: allow heavy-pill` comment.
        dark = r"(Color\.)?\.?\b(black|primary|ink|label)\b(?!\d)"
        behind = re.search(r"\.background", "\n".join(lines[max(0, i - 2):i + 1]))  # a shape behind content, not a bar
        if (behind and re.search(rf"Capsule\(\)\s*\.fill\([^)]*{dark}", line)) or \
                re.search(rf"background\([^)]*{dark}[^)]*,\s*in:\s*(\.capsule|Capsule\(\))", line):
            out.append((FAIL, "heavy-pill", where, line.strip()))
        if re.search(r"\.buttonStyle\(\.borderedProminent\)", line):
            c = "\n".join(lines[max(0, i - 4):i + 6])
            if re.search(r"\.tint\(\s*(Color\.)?(black|\.primary)\b", c) and re.search(r"capsule", c, re.I):
                out.append((FAIL, "heavy-pill", where, line.strip()))
        if re.search(r"\.overlay\([^)]*(RoundedRectangle|Capsule)\([^)]*\)\s*\.(stroke|strokeBorder)", line) or \
                re.search(r"\.(stroke|strokeBorder)\(", line) and re.search(r"RoundedRectangle", "\n".join(lines[max(0, i - 2):i + 1])):
            near = "\n".join(lines[max(0, i - 6):i + 6])
            if re.search(r"\.background\(|\.fill\(", near):
                out.append((FLAG, "boxed-card", where, line.strip()))
        if re.search(r".shadow\(\s*color:(?!\s*(Color)?\.(black|clear)\b)\s*[^,]+,\s*radius:\s*(\d+)", line):
            r = int(re.search(r"radius:\s*(\d+)", line).group(1))
            if r >= 8:
                out.append((FLAG, "glow", where, line.strip()))
        if re.search(r"\.symbolEffect\(\.(pulse|bounce|breathe|variableColor)|repeatForever", line):
            out.append((FLAG, "pulse", where, line.strip()))
        if re.search(r"(Linear|Angular|Radial)Gradient", line) and re.search(r"\.(purple|indigo)\b|Color\.(purple|indigo)", "\n".join(lines[i:i + 4])):
            out.append((FLAG, "purple-gradient", where, line.strip()))
    for (i, c), nxt in zip(texts, texts[1:]):
        j, c2 = nxt
        if j - i <= 8 and SMALL_FONT.search(c) and TITLE_FONT.search(c2) and \
                re.search(r"textCase\(\.uppercase\)|\.(tracking|kerning)\(|\.foregroundStyle\(\.(tint|accent)", c):
            out.append((FAIL, "eyebrow", f"{path}:{i + 1}", lines[i].strip()))


# ---------- web source ----------
def css_blocks(text):
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        yield m.start(), m.group(1).strip(), m.group(2)


def web_file(path, out):
    text = path.read_text(errors="replace")
    line_of = lambda pos: text.count("\n", 0, pos) + 1
    where = lambda pos: f"{path}:{line_of(pos)}"
    if path.name == "package.json":
        if re.search(r'"(shadcn|@shadcn/[^"]+)"\s*:', text):
            out.append((FAIL, "shadcn", f"{path}", "shadcn dependency"))
        return
    if path.name == "components.json" and "ui.shadcn.com" in text:
        out.append((FAIL, "shadcn", f"{path}", "shadcn components.json"))
        return
    for m in re.finditer(r"user-scalable\s*=\s*no|maximum-scale\s*=\s*1(\.0)?\b", text):
        out.append((FAIL, "zoom-disabled", where(m.start()), m.group(0)))
    for m in re.finditer(r"transition(-property)?\s*:\s*all\b|\btransition-all\b", text):
        out.append((FAIL, "transition-all", where(m.start()), m.group(0)))
    if not re.search(r"focus-visible", text):
        for m in re.finditer(r"outline\s*:\s*(none|0)\b|\boutline-none\b", text):
            out.append((FAIL, "outline-removed", where(m.start()), m.group(0)))
    for m in re.finditer(r"class(Name)?=[\"'{`]([^\"'`}]*)", text):
        cls = m.group(2)
        if re.search(r"\b(eyebrow|kicker|overline|pretitle|pre-title|supertitle)\b", cls):
            out.append((FAIL, "eyebrow", where(m.start()), cls[:80]))
        if re.search(r"\buppercase\b", cls) and re.search(r"\btracking-(wide|wider|widest|\[0?\.[0-9]+em\])", cls):
            out.append((FAIL, "caps-tracked", where(m.start()), cls[:80]))
        if re.search(r"\brounded-full\b", cls) and re.search(r"\bbg-(black|(neutral|zinc|gray|slate|stone)-9[05]0)\b", cls):
            out.append((FAIL, "heavy-pill", where(m.start()), cls[:80]))
        if re.search(r"\banimate-(pulse|ping|bounce)\b", cls):
            out.append((FLAG, "pulse", where(m.start()), cls[:80]))
    for pos, sel, body in css_blocks(text):
        if re.search(r"\b(eyebrow|kicker|overline|pretitle|supertitle)\b", sel):
            out.append((FAIL, "eyebrow", where(pos), sel[:80]))
        ls = re.search(r"letter-spacing\s*:\s*([0-9.]+)(em|px|rem)", body)
        if re.search(r"text-transform\s*:\s*uppercase", body) and ls and float(ls.group(1)) > (0.02 if ls.group(2) != "px" else 0.3):
            out.append((FAIL, "caps-tracked", where(pos), sel[:80]))
        if re.search(r"text-shadow\s*:[^;]*\d+px\s+\d+px\s+([89]|\d\d)px", body) or re.search(r"box-shadow\s*:\s*0\s+0\s+(\d\d)px[^;]*(rgba?\([^)]*[1-9]\d\d|#[0-9a-f]{3,8})", body, re.I):
            out.append((FLAG, "glow", where(pos), sel[:80]))
        if re.search(r"gradient\([^;]*(purple|violet|#[89a][0-9a-f]{1}[0-4][0-9a-f]{1}[ef][0-9a-f]|#7c3aed|#8b5cf6|#a855f7|#6d28d9)", body, re.I):
            out.append((FLAG, "purple-gradient", where(pos), sel[:80]))
        if re.search(r"(^|\s)border\s*:\s*[1-9]", body) and re.search(r"border-radius", body) and re.search(r"background", body) and re.search(r"padding", body):
            out.append((FLAG, "boxed-card", where(pos), sel[:80]))
    if path.suffix in {".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte", ".astro"}:
        clean = re.sub(r"<(script|style)\b.*?</\1>", "", text, flags=re.S | re.I)
        for m in re.finditer(r">([^<>{}]*[A-Za-z][^<>{}]*)<", clean):
            s = " ".join(m.group(1).split())
            if s and not re.match(r"^[\w.$]+\)?;?$", s):
                ui_string_findings(s, f"{path}:{clean.count(chr(10), 0, m.start()) + 1}", out, prose=True)
        for m in re.finditer(r"\b(placeholder|aria-label|title)=\"([^\"]+)\"", clean):
            ui_string_findings(m.group(2), f"{path}:{clean.count(chr(10), 0, m.start()) + 1}", out, prose=True)


def walk(paths):
    for p in map(Path, paths):
        if p.is_file():
            yield p
            continue
        for f in sorted(p.rglob("*")):
            if f.is_file() and not (set(f.relative_to(p).parts[:-1]) & SKIP_DIRS):
                yield f


def check_src(paths, out):
    found = []
    for f in walk(paths):
        if f.suffix == ".swift":
            swift_file(f, found)
        elif f.suffix in WEB or f.name in {"package.json", "components.json"}:
            if f.suffix in {".js", ".ts"} and re.search(r"\.(min|test|spec|config)\.", f.name):
                continue
            web_file(f, found)
    # `ui-check: allow <rule> <why>` in a comment on the line or the line above drops that one hit: a mock of a
    # system element (the Dynamic Island is a black capsule) is not the banned pattern.
    lines = {}
    for finding in found:
        m = re.match(r"(.+):(\d+)$", finding[2])
        if m:
            text = lines.setdefault(m.group(1), Path(m.group(1)).read_text(errors="replace").splitlines())
            n = int(m.group(2))
            if any(f"ui-check: allow {finding[1]}" in text[k] for k in (n - 2, n - 1) if 0 <= k < len(text)):
                continue
        out.append(finding)


# ---------- screenshots ----------
def check_shots(paths, out):
    pngs = [f for f in walk(paths) if f.suffix.lower() == ".png"]
    if not pngs:
        return
    res = json.loads(subprocess.run(["ocr", "--json", *map(str, pngs)], capture_output=True, text=True, check=True).stdout)
    for r in res:
        for line in r["text"].splitlines():
            line = line.strip()
            where = Path(r["image"]).name
            found = []
            ui_string_findings(line, where, found)
            out += [f for f in found if f[1] != "ellipsis-dots"]  # OCR reads … as ...
            if line.endswith("…") or line.endswith("..."):
                out.append((FLAG, "truncated", where, line))
    from PIL import Image, ImageChops
    for t0 in (f for f in pngs if f.stem.endswith("-t0")):
        final = t0.with_name(t0.stem[:-3] + t0.suffix)
        if final.exists():
            a, b = Image.open(t0).convert("L"), Image.open(final).convert("L")
            if a.size == b.size:
                diff = ImageChops.difference(a, b).point(lambda v: 255 if v > 24 else 0)
                share = sum(diff.histogram()[255:]) / (a.size[0] * a.size[1])
                if share > 0.02:
                    out.append((FLAG, "load-jump", f"{t0.name} -> {final.name}", f"{share:.1%} of pixels changed after load"))


# ---------- rendered DOM ----------
DOM_JS = r"""() => {
  const out = [], vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0; };
  const text = e => [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(' ').replace(/\s+/g, ' ').trim();
  const lum = c => { const m = c.match(/[\d.]+/g); if (!m || (m[3] !== undefined && +m[3] < 0.5)) return null;
    const [r, g, b] = m.slice(0, 3).map(v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const bodyLum = lum(getComputedStyle(document.body).backgroundColor) ?? lum(getComputedStyle(document.documentElement).backgroundColor) ?? 1;
  const path = e => { let p = []; for (; e && e.nodeType === 1 && p.length < 4; e = e.parentElement)
    p.unshift(e.tagName.toLowerCase() + (e.id ? '#' + e.id : e.classList[0] ? '.' + e.classList[0] : '')); return p.join(' > '); };
  if (document.documentElement.scrollWidth > innerWidth + 1) out.push(['FAIL', 'page-overflow', 'document', `content ${document.documentElement.scrollWidth}px wide in a ${innerWidth}px window`]);
  for (const e of document.querySelectorAll('body *')) {
    if (!vis(e) || ['SCRIPT', 'STYLE', 'svg', 'path'].includes(e.tagName)) continue;
    const s = getComputedStyle(e), t = text(e), r = e.getBoundingClientRect(), fs = parseFloat(s.fontSize);
    const ls = s.letterSpacing === 'normal' ? 0 : parseFloat(s.letterSpacing) / fs;
    if (t) out.push(['TEXT', '', path(e), t]);
    if (t.length > 1 && /[A-Za-z]{2}/.test(t) && s.textTransform === 'uppercase' && ls > 0.02) out.push(['FAIL', 'caps-tracked', path(e), t.slice(0, 80)]);
    if (/^H[1-3]$/.test(e.tagName)) {
      const prev = e.previousElementSibling;
      if (prev && vis(prev) && text(prev) && text(prev).split(' ').length <= 6) {
        const ps = getComputedStyle(prev), pfs = parseFloat(ps.fontSize), pls = ps.letterSpacing === 'normal' ? 0 : parseFloat(ps.letterSpacing) / pfs;
        if (pfs <= fs * 0.6 && (ps.textTransform === 'uppercase' || pls > 0.04 || /^[^a-z]+$/.test(text(prev))))
          out.push(['FAIL', 'eyebrow', path(prev), text(prev)]);
      }
    }
    const bg = lum(s.backgroundColor);
    if (t && bg !== null && bodyLum > 0.5 && bg < 0.03 && parseFloat(s.borderTopLeftRadius) >= r.height / 2 - 1 && +s.fontWeight >= 600 && r.height < 72)
      out.push(['FAIL', 'heavy-pill', path(e), t.slice(0, 60)]);
    if ((e.matches('button, [role=button], input:not([type=hidden]), select, a.button')) && innerWidth < 900 && (r.width < 44 || r.height < 44) && r.width * r.height < 44 * 44)
      out.push(['FLAG', 'hit-target', path(e), `${Math.round(r.width)}x${Math.round(r.height)} ${(t || e.getAttribute('aria-label') || '').slice(0, 40)}`]);
  }
  const boxes = [...document.querySelectorAll('body *')].filter(e => { if (!vis(e)) return false; const s = getComputedStyle(e);
    return parseFloat(s.borderTopWidth) >= 1 && s.borderTopStyle !== 'none' && parseFloat(s.borderTopLeftRadius) >= 6 && parseFloat(s.paddingTop) >= 12 && e.innerText.trim().length > 20; });
  for (const e of boxes) { const sib = [...(e.parentElement?.children || [])].filter(x => boxes.includes(x));
    if (sib.length >= 2 && sib[0] === e) out.push(['FLAG', 'boxed-card', path(e), `${sib.length} bordered boxes side by side`]); }
  return out;
}"""
SIZES = {"duo-outer": (466, 678, True), "duo-inner": (669, 951, True), "mac": (1440, 900, False)}

# Impeccable's in-page detector (Paul Bakaus, Apache-2.0): 62 rules over the rendered page, its WASM embedded, no
# network once loaded. Fetched once at a pinned commit and checked, never run from an unpinned copy.
IMPECCABLE = ("https://raw.githubusercontent.com/pbakaus/impeccable/c0ae45fa57f093938c506571bb9de28b636353ca/"
              "crates/live/assets/detect-antipatterns-browser.js",
              "ff72f873f4444c017138e77b040207b5ae538183c9c8e188eb038cc4532aa6fa")
# Its rules that are Nate's rejections or a broken page; every other rule is a FLAG.
IMPECCABLE_FAIL = {"kicker-above-heading": "eyebrow", "hero-eyebrow-chip": "eyebrow", "text-overflow": "text-overflow",
                   "text-occlusion": "text-occlusion", "script-error": "script-error",
                   "content-hidden-at-rest": "content-hidden-at-rest"}


def impeccable_bundle():
    import hashlib, urllib.request
    path = Path.home() / ".cache/nstack-ui/impeccable-c0ae45f.js"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        data = urllib.request.urlopen(IMPECCABLE[0], timeout=60).read()
        if hashlib.sha256(data).hexdigest() != IMPECCABLE[1]:
            sys.exit(f"impeccable bundle checksum mismatch: {IMPECCABLE[0]}")
        path.write_bytes(data)
    return path


def check_url(urls, out):
    from playwright.sync_api import sync_playwright
    bundle = str(impeccable_bundle())
    shells = sorted(Path.home().glob("Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell"),
                    key=lambda p: int(p.parts[-3].rsplit("-", 1)[1]))
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--mute-audio"], executable_path=str(shells[-1]) if shells else None)
        for url in urls:
            seen = set()
            for name, (w, h, touch) in SIZES.items():
                page = browser.new_page(viewport={"width": w, "height": h}, is_mobile=touch, has_touch=touch, bypass_csp=True)
                page.goto(url, wait_until="networkidle")
                page.wait_for_timeout(300)
                found = page.evaluate(DOM_JS)
                page.route("**/*", lambda route: route.abort())  # the detector runs with the page cut off
                page.evaluate("() => { window.__IMPECCABLE_CONFIG__ = {autoScan: false}; }")
                page.add_script_tag(path=bundle)
                for g in page.evaluate("() => window.impeccableDetect()"):
                    for f in g["findings"]:
                        rule = IMPECCABLE_FAIL.get(f["type"])
                        found.append([FAIL if rule else FLAG, rule or f"impeccable/{f['type']}", g["selector"][-90:], f["detail"] or f["name"]])
                for level, rule, where, detail in found:
                    key = (rule, where, detail) if rule != "TEXT" else ("TEXT", detail)
                    if key in seen:
                        continue
                    seen.add(key)
                    if level == "TEXT":
                        ui_string_findings(detail, f"{url} {where}", out, prose=True)
                    else:
                        out.append((level, rule, f"{url} [{name}] {where}", detail))
                page.close()
        browser.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", nargs="*", default=[])
    ap.add_argument("--shots", nargs="*", default=[])
    ap.add_argument("--url", nargs="*", default=[])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--report", metavar="DIR", help="write the text FLAGs as judge.py checks files, one per screenshot")
    ap.add_argument("--allow", nargs="*", default=[], metavar="RULE",
                    help="rule ids Nate picked for this project (cite the pick in the commit); their hits are dropped")
    a = ap.parse_args()
    if not (a.src or a.shots or a.url):
        ap.error("give --src, --shots or --url")
    out = []
    check_src(a.src, out)
    check_shots(a.shots, out)
    if a.url:
        check_url(a.url, out)
    out = [f for f in dict.fromkeys(out) if f[1] not in a.allow]
    out.sort(key=lambda f: (f[0] != FAIL, f[1], f[2]))
    if a.json:
        print(json.dumps([dict(zip(("level", "rule", "where", "detail"), f)) for f in out], indent=1, ensure_ascii=False))
    else:
        flags = {}
        for level, rule, where, detail in out:
            if level == FAIL:
                print(f"FAIL {rule:16} {where}  {detail[:120]}")
            else:
                flags.setdefault(rule, []).append(f"{where}  {detail[:100]}")
        for rule, hits in sorted(flags.items(), key=lambda kv: -len(kv[1])):
            print(f"FLAG {rule:16} x{len(hits)}" + "".join(f"\n       {h}" for h in hits[:4]) + ("\n       …" if len(hits) > 4 else ""))
        fails = sum(f[0] == FAIL for f in out)
        print(f"\n{fails} FAIL, {len(out) - fails} FLAG", file=sys.stderr)
    if a.report:
        files = {}
        for lv, r, w, d in out:
            if lv == FLAG and r in JUDGE_CHECK:
                shot = w.endswith(".png")
                files.setdefault(Path(w).stem if shot else "source", []).append(
                    f"- {JUDGE_CHECK[r].format(d[:160])}" + ("" if shot else f" ({w})") + "\n")
        Path(a.report).mkdir(parents=True, exist_ok=True)
        for name, lines in files.items():
            (Path(a.report) / f"{name}.md").write_text("".join(dict.fromkeys(lines)))
    sys.exit(1 if any(f[0] == FAIL for f in out) else 0)


if __name__ == "__main__":
    main()
