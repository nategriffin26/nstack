#!/usr/bin/env python3
"""his_taste: his words arrive whole and without source tags, and one app's choices never reach another."""
import os, pathlib, subprocess, sys, tempfile, unittest

SCRIPT = pathlib.Path(__file__).resolve().parent / "his_taste.py"
NATE = """## How he decides
- Not taste. [source: a; added: 2026-12-01]

## His taste (work and personal alike)
Holds everywhere. [source: a; added: 2026-12-01]

### The look
- One style: "stick with it" (Dec 24). [source: b, c; added: 2026-12-24; subject: x; kind: choice]
- An old rule. [source: b; added: 2026-11-01; history: true]

## Writing
- Not this either. [source: a; added: 2026-12-01]
"""
READER = """## How it looks
- Clock top left. [source: d; added: 2026-12-21]

## Battery
- 83% less. [source: e; added: 2026-12-24]
"""


class Taste(unittest.TestCase):
    def run_in(self, *args, nate=NATE):
        with tempfile.TemporaryDirectory() as tmp:
            notes = pathlib.Path(tmp)
            (notes / "pages/projects").mkdir(parents=True)
            (notes / "NATE.md").write_text(nate)
            (notes / "pages/projects/reader.md").write_text(READER)
            (notes / "pages/projects/chat.md").write_text("## Shape\n- A chat. [source: f; added: 2026-12-01]\n")
            return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env={**os.environ, "NATE_NOTES": tmp})

    def test_taste_alone(self):
        self.assertEqual(self.run_in().stdout, 'Holds everywhere.\n### The look\n- One style: "stick with it" (Dec 24).\n')

    def test_an_app_adds_only_its_own_choices(self):
        out = self.run_in("reader").stdout
        self.assertIn("### Settled for reader\n- Clock top left.\n", out)
        self.assertNotIn("83%", out)
        self.assertNotIn("Clock", self.run_in("chat").stdout)
        self.assertIn("Nothing settled for chat yet.\n", self.run_in("chat").stdout)
        self.assertIn("Apps with choices of his: reader.", self.run_in("raeder").stdout)
        self.assertEqual(self.run_in("--apps").stdout, "reader\n")

    def test_a_missing_section_is_an_error_not_silence(self):
        r = self.run_in(nate="## Taste\n- moved\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no “His taste”", r.stderr)


if __name__ == "__main__":
    unittest.main()
