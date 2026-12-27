#!/Library/Frameworks/Python.framework/Versions/3.14/bin/python3
"""One command that finishes a screen: shoot it at Nate's sizes, run the floors, put it beside what he has today.

  ui_look.py --today TODAY [--url URL | --new PNG_OR_DIR] --ask WORDS_OR_FILE [--src DIR ...] [--seen FILE_OR_DIR ...] [--out DIR] [--about TEXT] [--allow RULE ...]

--url    a web page: shot headless at Mac 1440 x 900, Duo open 669 x 951 and closed 466 x 678, light and dark.
--new    screenshots you already have (a native app: capture them with skill://ios-dev).
--today  the screen he uses now: a URL, one picture or a folder. Name pictures of the same state alike in both
         folders, light ones with "light" in the name, and they are compared state by state.
--ask    what he asked for: his words, or the file with them. A BRIEF.md is read up to the notes core adds to it.
--seen   other screens to rank among: the real app you worked beside, or ones he has judged. Never tell the judges
         which he liked.
--about  one neutral sentence on what the screen is for.

It prints:
  floors   what ui_check.py finds in the pages, the pictures and the source. A FAIL exits 1; a FLAG is your call.
  counts   controls, words and text colours visible on the first screen, new beside today (web only). Facts, no limit.
  rank     two models describe every screen, then rank them, dark and light, each in both orders, without being
           told which is new. The reasons that repeat are the ones worth acting on.
  unasked  with --ask: what a reader who never saw your notes finds in the new screen that his words don't settle,
           most surprising first, and anything that looks made up. Your own list only has the choices you noticed.

A rank is a signal for the person building. On seven labs Nate had judged, this way of asking agreed with him about
three pairs in four; asking one critic for a verdict agreed no better than chance. It never replaces his look.
Run it directly, not through `python3`: its interpreter has Playwright and Pillow.
"""
import argparse, concurrent.futures as cf, json, pathlib, random, re, shutil, subprocess, sys, tempfile, tomllib

HERE = pathlib.Path(__file__).resolve().parent
ROSTER = HERE.parents[2] / "roster.toml"
SIZES = {"mac": (1440, 900), "open": (669, 951), "closed": (466, 678)}
SHUFFLES = 4  # dark in both orders, then light in both
COUNT = """() => {
  const seen = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 4 && r.height > 4 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth
      && s.visibility != 'hidden' && s.display != 'none' && +s.opacity > .05 };
  let controls = 0, words = 0; const colours = new Set();
  const walk = root => { for (const e of root.querySelectorAll('*')) {
    if (e.shadowRoot) walk(e.shadowRoot);
    if (!seen(e)) continue;
    if (e.matches('button,a[href],input,select,textarea,summary,[role=button],[role=tab],[role=radio],[role=slider],[role=switch]')) controls++;
    const t = [...e.childNodes].filter(n => n.nodeType == 3).map(n => n.textContent.trim()).join(' ').trim();
    if (t) { words += t.split(/\\s+/).length; colours.add(getComputedStyle(e).color) } } };
  walk(document); return { controls, words, colours: colours.size } }"""
ASK = """These are screens of an app one person uses many times a day{about}. For each file, name it and say plainly what \
you see: layout, how many separate things compete for attention, type, colour, spacing, texture, what is hard to read. \
Then judge like a top product designer: does it look good, would he want to use it every day, and what exactly is wrong \
or right, by region. No diplomacy, no padding. Do not use any tools.

End with one line of JSON, best first, file names without extension, and for each the one change that would help most:
{{"rank": ["a", ...], "fix": {{"a": "...", ...}}}}"""

UNASKED = """Someone asked for a change to a screen he uses many times a day. His words, or the brief that quotes them:

<ask>
{ask}
</ask>

today.jpg is the screen he has now. new.jpg is what was made for him, one or more states or sizes side by side. You \
don't know what the maker was thinking. Do not use any tools.

Find the choices in new.jpg that neither his words nor today's screen settles, and that he would see or feel in ordinary \
use: what was put first, what was taken away or moved, something new he didn't ask for, a word, an order, a color that \
means something, a shape. Keep one only if he would notice it within a day and a designer with good taste could well \
have gone the other way. Leave out what is too small for that, and anything his words already decide. His screens follow \
the phone's light and dark setting, so a dark or light picture isn't a choice.

Then look for content that seems made up: a name, number, date or claim that is in neither his words nor today's screen \
and that he'd take as true.

End with one line of JSON, the choice that would surprise him most first, plain short words he would use himself:
{{"calls": [{{"what": "what it's about", "chose": "what new.jpg does", "other": "the strongest other way"}}], "made_up": ["..."]}}"""


def shoot(url, out):
    """Every size, dark and light: the finished screen, and its first drawn frame as `-t0.png` so ui_check sees a jump."""
    from playwright.sync_api import sync_playwright
    counts = {}
    with sync_playwright() as p:
        browser = p.webkit.launch()
        for size, (w, h) in SIZES.items():
            for scheme in ("dark", "light"):
                page = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=2,
                                           color_scheme=scheme).new_page()
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                page.screenshot(path=str(out / f"{size}-{scheme}-t0.png"))
                page.wait_for_load_state("load", timeout=30000)
                page.wait_for_timeout(2500)
                page.screenshot(path=str(out / f"{size}-{scheme}.png"))
                if scheme == "dark":
                    counts[size] = page.evaluate(COUNT)
                page.context.close()
    return counts


def pictures(path):
    p = pathlib.Path(path).expanduser()
    if not p.exists():
        sys.exit(f"ui_look: {p} does not exist")
    files = [p] if p.is_file() else sorted(f for f in p.iterdir() if f.suffix.lower() in (".png", ".jpg", ".jpeg"))
    return files or sys.exit(f"ui_look: no pictures in {p}")


def as_png(files, out):
    """ui_check reads PNG only; a JPEG handed to it would pass unread."""
    from PIL import Image
    made = []
    for f in files:
        if f.suffix.lower() != ".png":
            out.mkdir(parents=True, exist_ok=True)
            Image.open(f).convert("RGB").save(out / f"{f.stem}.png")
            f = out / f"{f.stem}.png"
        made.append(f)
    return made


def matched(new, today):
    """The same states of both, so neither version is judged on more screens than the other."""
    a, b = ({f.stem: f for f in files if not f.stem.endswith("-t0")} for files in (new, today))
    same = [k for k in a if k in b]
    if same:
        return [a[k] for k in same], [b[k] for k in same]
    if len(b) == 1:
        from PIL import Image

        def shape(f):
            with Image.open(f) as i:
                return i.width / i.height
        t = next(iter(b.values()))
        dark = [f for f in a.values() if "light" not in f.stem] or list(a.values())
        return [min(dark, key=lambda f: abs(shape(f) - shape(t)))], [t]
    if len(a) == 1:
        n, t = matched(today, new)
        return t, n
    sys.exit("ui_look: name the pictures of the same state alike in --new and --today, so they are compared state by state")


def in_scheme(pairs, light):
    keep = [(n, t) for n, t in zip(*pairs) if ("light" in n.stem) == light]
    return tuple(map(list, zip(*keep))) if keep else pairs


def sheet(files, dest):
    """One picture per version, its screens side by side at one height, so each file the judge sees is a whole version."""
    from PIL import Image
    ims = [Image.open(f).convert("RGB") for f in files]
    ims = [i.resize((max(1, round(i.width * 1000 / i.height)), 1000)) for i in ims]
    canvas = Image.new("RGB", (sum(i.width for i in ims) + 20 * (len(ims) - 1), 1000), (128, 128, 128))
    x = 0
    for i in ims:
        canvas.paste(i, (x, 0))
        x += i.width + 20
    canvas.save(dest, quality=82)


def ask_model(model, pictures, prompt):
    """One call with pictures and nothing else: no tools, skills, rules or history."""
    r = subprocess.run(["omp", "-p", "--model", model, "--no-session", "--no-skills", "--no-rules", "--no-context-files",
                        "--no-tools", "--no-extensions", "--no-title", "--thinking", "medium", *[f"@{p}" for p in pictures], prompt],
                       capture_output=True, text=True, timeout=900)
    if r.returncode:
        raise ValueError(r.stderr[-300:] or f"exit {r.returncode}")
    return r.stdout


def asked(value):
    """His words, from the argument or a file. What core appends to a brief is about Nate in general, not this ask."""
    p = pathlib.Path(value).expanduser()
    try:
        text = p.read_text() if p.is_file() else value
    except OSError:  # words too long to be a file name
        text = value
    return text.split("\n## How Nate works")[0].strip()


def unasked(model, ask, new, today):
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        shutil.copy(new, tmp / "new.jpg")
        shutil.copy(today, tmp / "today.jpg")
        out = ask_model(model, [tmp / "today.jpg", tmp / "new.jpg"], UNASKED.format(ask=ask))
        d = json.loads(re.search(r'\{\s*"calls".*\}', out, re.S).group(0))
        return {"calls": [{k: c[k] for k in ("what", "chose", "other")} for c in d["calls"]], "made_up": d.get("made_up", [])}
    except Exception as e:
        return {"error": str(e) or type(e).__name__}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def rank(model, sheets, about, seed):
    names = sorted(sheets)
    random.Random(seed // 2).shuffle(names)
    if seed % 2:  # each order is also judged reversed, so no version is first more often
        names.reverse()
    tmp = pathlib.Path(tempfile.mkdtemp())
    try:
        alias = {f"screen{k + 1}": n for k, n in enumerate(names)}
        for a, n in alias.items():
            shutil.copy(sheets[n], tmp / f"{a}.jpg")
        out = ask_model(model, [tmp / f"{a}.jpg" for a in alias], ASK.format(about=about))
        d = json.loads(re.search(r'\{\s*"rank".*\}', out, re.S).group(0))
        order = [alias[a.removesuffix(".jpg")] for a in d["rank"]]
        if sorted(order) != sorted(sheets):
            raise ValueError(f"ranked {order}, not each version once")
        return order, {alias[a.removesuffix(".jpg")]: f for a, f in d.get("fix", {}).items()}
    except Exception as e:  # a failed judge is reported, never counted as a vote
        return None, str(e)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url")
    ap.add_argument("--new")
    ap.add_argument("--today", required=True)
    ap.add_argument("--ask")
    ap.add_argument("--seen", nargs="*", default=[])
    ap.add_argument("--src", nargs="*", default=[])
    ap.add_argument("--allow", nargs="*", default=[])
    ap.add_argument("--about", default="")
    ap.add_argument("--out", default="local/look")
    ap.add_argument("--judges", default="astra,sonnet", help="roster agents, one of them from another company than the author")
    a = ap.parse_args()
    if bool(a.url) == bool(a.new):
        ap.error("give --url for a web page or --new for screenshots")
    out = pathlib.Path(a.out)
    shutil.rmtree(out / "new", ignore_errors=True)
    shots, before = out / "new", out / "today"
    shots.mkdir(parents=True)
    counts = shoot(a.url, shots) if a.url else {}
    new = pictures(shots if a.url else a.new)
    if a.today.startswith(("http://", "https://", "file://")):
        shutil.rmtree(before, ignore_errors=True)
        before.mkdir()
        was = shoot(a.today, before)
        today = pictures(before)
    else:
        was, today = {}, pictures(a.today)

    check = [str(HERE / "ui_check.py"), "--shots", *map(str, as_png(new, out / "png"))]
    check += ["--src", *a.src] if a.src else []
    check += ["--url", a.url] if a.url else []
    check += ["--allow", *a.allow] if a.allow else []
    c = subprocess.run(check, capture_output=True, text=True)
    found = c.stdout.splitlines()
    fails = [l for l in found if l.startswith("FAIL")]
    if c.returncode > 1 or (c.returncode and not fails):
        sys.exit(f"ui_look: ui_check.py did not run: {c.stderr[-400:]}")
    print(f"floors   {'clear' if not fails else f'{len(fails)} to fix'}" + ("" if a.src else "   (source not read: pass --src <changed folders>)"))
    print(*[f"  {l}" for l in found if l.strip()], sep="\n") if found else None  # flags too: they are the builder's call
    for size, n in counts.items():
        then = f"   today {was[size]['controls']}, {was[size]['words']}, {was[size]['colours']}" if size in was else ""
        print(f"counts   {size}: {n['controls']} controls, {n['words']} words, {n['colours']} text colours{then}")

    pairs, seen = matched(new, today), {f"seen:{f.stem}": f for s in a.seen for f in pictures(s)}
    versions = {}
    for light in (False, True):
        tag = "light" if light else "dark"
        n, t = in_scheme(pairs, light)
        versions[light] = {"new": out / f"new-{tag}.jpg", "today": out / f"today-{tag}.jpg", **seen}
        sheet(n, versions[light]["new"])
        sheet(t, versions[light]["today"])
    roster = tomllib.loads(ROSTER.read_text())["agents"]
    about = f", for {a.about}" if a.about else ""
    jobs = [(j, s) for j in a.judges.split(",") for s in range(SHUFFLES)]
    first = a.judges.split(",")[0]
    with cf.ThreadPoolExecutor(6) as ex:
        cold = ex.submit(unasked, roster[first]["model"], asked(a.ask), versions[False]["new"], versions[False]["today"]) if a.ask else None
        res = dict(zip(jobs, ex.map(lambda k: rank(roster[k[0]]["model"], versions[k[1] >= 2], about, k[1]), jobs)))
    done = {k: v for k, v in res.items() if v[0]}
    failed = f" ({len(res) - len(done)} judges failed)" if len(done) < len(res) else ""
    (out / "look.json").write_text(json.dumps({"floors": found, "counts": counts, "today": was, "unasked": cold and cold.result(), "looks": {f"{j}.{s}": {"rank": r, "fix": f} for (j, s), (r, f) in res.items()}}, indent=1))
    if not cold:
        print("unasked  not read: pass --ask <his words or the brief>")
    elif "error" in cold.result():
        print(f"unasked  the reader failed: {cold.result()['error'][:200]}")
    else:
        print("unasked  what his words don't settle, most surprising first. Is each on your calls list, or too small for it?")
        print(*[f"  {c['what']}: {c['chose']}  (or: {c['other']})" for c in cold.result()["calls"]], sep="\n")
        print(*[f"  made up?  {m}" for m in cold.result()["made_up"]], sep="\n")
    if not done:
        sys.exit(f"ui_look: no ranking, every judge failed: {next(iter(res.values()))[1][:200]}")
    beat = sum(r.index("new") < r.index("today") for r, _ in done.values())
    print(f"rank     new above today in {beat} of {len(done)} looks{failed}")
    if seen:
        print(f"         new placed {sum(r.index('new') + 1 for r, _ in done.values()) / len(done):.1f} of {len(seen) + 2} on average")
    for (j, s), (r, fix) in done.items():
        print(f"  {j}: {fix.get('new', '')}")
    print(f"         look at {versions[False]['new']} beside {versions[False]['today']} yourself")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
