#!/Library/Frameworks/Python.framework/Versions/3.14/bin/python3
"""ui_look: a vote maps back to the right screen, a failed judge is not a vote, and bad input says what is wrong."""
import importlib.util, os, pathlib, stat, subprocess, sys, tempfile, unittest

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("ui_look", HERE / "ui_look.py")
ui_look = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui_look)

# Stands in for omp: puts the attached picture that is brightest first, or fails.
OMP = """#!{python}
import json, os, sys
from PIL import Image
if os.environ.get("OMP_FAILS"): sys.exit(3)
files = [a[1:] for a in sys.argv if a.startswith("@")]
order = sorted(files, key=lambda f: -Image.open(f).convert("L").getpixel((1, 1)))
names = [os.path.basename(f)[:-4] for f in order]
if "<ask>" in sys.argv[-1]:
    seen = "the brief" if "wants it calmer" in sys.argv[-1] and "his rules" not in sys.argv[-1] else "something else"
    print("prose", json.dumps({{"calls": [{{"what": "Clock", "chose": "top right", "other": "top left"}}], "made_up": [f"read {{seen}} with {{' and '.join(names)}}"]}}))
    sys.exit()
if os.environ.get("OMP_DROPS"): names = names[:-1]
print("words first", json.dumps({{"rank": names, "fix": {{n: "fix " + n for n in names}}}}))
"""


class Look(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)
        omp = self.dir / "omp"
        omp.write_text(OMP.format(python=sys.executable))
        omp.chmod(omp.stat().st_mode | stat.S_IEXEC)
        self.path = os.environ["PATH"]
        os.environ["PATH"] = f"{self.dir}:{self.path}"
        self.sheets = {}
        for name, grey in (("new", 250), ("today", 120), ("seen:old", 10)):
            self.sheets[name] = self.dir / f"{name.replace(':', '_')}.jpg"
            Image.new("L", (40, 40), grey).save(self.sheets[name])

    def tearDown(self):
        os.environ["PATH"] = self.path
        for k in ("OMP_FAILS", "OMP_DROPS"):
            os.environ.pop(k, None)
        self.tmp.cleanup()

    def test_every_shuffle_maps_the_votes_back_to_the_same_screens(self):
        for seed in range(5):
            order, fix = ui_look.rank("any/model", self.sheets, "", seed)
            self.assertEqual(order, ["new", "today", "seen:old"])
            self.assertTrue(fix["new"].startswith("fix screen"))

    def test_a_judge_that_fails_is_not_a_vote(self):
        os.environ["OMP_FAILS"] = "1"
        self.assertIsNone(ui_look.rank("any/model", self.sheets, "", 0)[0])

    def test_a_ranking_that_leaves_a_screen_out_is_not_a_vote(self):
        os.environ["OMP_DROPS"] = "1"
        self.assertIsNone(ui_look.rank("any/model", self.sheets, "", 0)[0])

    def test_each_order_is_also_judged_reversed(self):
        orders = []
        real = ui_look.shutil.copy
        for seed in (0, 1):
            seen = []
            ui_look.shutil.copy = lambda src, dst: (seen.append(pathlib.Path(src).stem), real(src, dst))
            try:
                ui_look.rank("any/model", self.sheets, "", seed)
            finally:
                ui_look.shutil.copy = real
            orders.append(seen)
        self.assertEqual(orders[0], orders[1][::-1])

    def picture(self, name, size=(466, 678), grey=20, text=""):
        from PIL import Image, ImageDraw, ImageFont
        im = Image.new("RGB", size, (grey,) * 3)
        if text:
            ImageDraw.Draw(im).text((30, 200), text, fill="white", font=ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 30))
        f = self.dir / name
        f.parent.mkdir(exist_ok=True)
        im.save(f)
        return f

    def look(self, *args):
        return subprocess.run([str(HERE / "ui_look.py"), *map(str, args), "--out", str(self.dir / "out")], capture_output=True, text=True)

    def test_the_same_states_are_compared_and_never_more_of_one_version(self):
        new = [self.picture(f"n/{n}.png") for n in ("closed-dark", "closed-light", "extra-dark")]
        today = [self.picture(f"t/{n}.png") for n in ("closed-dark", "closed-light")]
        self.assertEqual([[f.stem for f in side] for side in ui_look.matched(new, today)], [["closed-dark", "closed-light"]] * 2)
        one = [self.picture("t1/whatever.png", (669, 951))]
        a, b = ui_look.matched([*new, self.picture("n/open-dark.png", (669, 951))], one)
        self.assertEqual(([f.stem for f in a], b), (["open-dark"], one))

    def test_a_placeholder_in_a_jpeg_fails_and_light_only_screens_still_rank(self):
        r = self.look("--new", self.picture("n/home-light.jpg", grey=60, text="Lorem ipsum dolor sit"), "--today", self.picture("t/home-light.jpg"))
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("FAIL", r.stdout)
        self.assertIn("new above today in 8 of 8", r.stdout)

    def test_no_working_judge_is_an_error_not_a_clean_pass(self):
        os.environ["OMP_FAILS"] = "1"
        r = self.look("--new", self.picture("n/a.png"), "--today", self.picture("t/a.png"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("every judge failed", r.stderr)

    def test_a_reader_sees_his_words_and_both_screens_and_lists_what_they_dont_settle(self):
        brief = self.dir / "BRIEF.md"
        brief.write_text("He wants it calmer.\n\n## How Nate works (from Dross's notes)\n- his rules\n")
        r = self.look("--new", self.picture("n/a.png", grey=90), "--today", self.picture("t/a.png", grey=20), "--ask", brief)
        self.assertIn("Clock: top right  (or: top left)", r.stdout)
        self.assertIn("made up?  read the brief with new and today", r.stdout)
        self.assertIn("unasked  not read", self.look("--new", self.picture("n/a.png"), "--today", self.picture("t/a.png")).stdout)

    def test_a_long_ask_is_words_not_a_path(self):
        words = "wants it calmer " * 200
        self.assertEqual(ui_look.asked(words), words.strip())

    def test_bad_input_says_what_is_wrong(self):
        for args, said in ((["--today", "x"], "give --url"), (["--new", str(self.dir / "none"), "--today", "x"], "does not exist")):
            r = subprocess.run([str(HERE / "ui_look.py"), *args, "--out", str(self.dir / "out")], capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn(said, r.stderr)
            self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
