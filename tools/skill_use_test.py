#!/usr/bin/env python3
"""skill_use over a made-up session folder: what counts as opening a skill or running its script, and what is left out."""
import itertools, json, subprocess, sys, tempfile, unittest
from pathlib import Path

TOOL = Path(__file__).with_name("skill_use.py")
IDS = itertools.count()


def line(kind, **kw):
    return json.dumps({"type": kind, "timestamp": "2026-01-05T18:00:00Z", **kw})


def call(tool, failed=False, **args):
    i = f"call{next(IDS)}"
    return "\n".join([line("message", message={"role": "assistant", "content": [{"type": "toolCall", "id": i, "name": tool, "arguments": args}]}),
                      line("message", message={"role": "toolResult", "toolCallId": i, "isError": failed, "content": []})])


def ask(text):
    return line("message", message={"role": "user", "content": [{"type": "text", "text": text}]})


class SkillUse(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root, self.skills = Path(self.tmp.name) / "sessions", Path(self.tmp.name) / "skills"
        for name in ("paint", "paint-more", "idle"):
            (self.skills / name / "scripts").mkdir(parents=True)
            (self.skills / name / "SKILL.md").write_text("x")
        (self.skills / "paint/scripts/look.py").write_text("x")
        (self.skills / "paint/scripts/look_test.py").write_text("x")
        self.session("a/one", "/work/app", [ask("Do it. Read skill://paint"), call("read", path="skill://paint")])

    def tearDown(self):
        self.tmp.cleanup()

    def session(self, name, cwd, lines):
        p = self.root / f"{name}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join([line("session", cwd=cwd), *lines]) + '\n{"type":"mess')

    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOL, "--since", "2026-01-01", "--root", self.root, "--skills", self.skills, *args],
                              capture_output=True, text=True)

    def rows(self):
        return {r["skill"]: r for r in json.loads(self.run_tool("--json").stdout)["skills"]}

    def test_a_helpers_run_counts_for_the_lead_that_opened_the_skill_even_when_the_check_found_something(self):
        self.session("a/one/Helper", "/work/app", [ask("part"), call("bash", failed=True, command="cd x && P=1 python3 scripts/look.py --new a.png")])
        self.assertEqual(self.rows()["paint"]["ran"], {"look.py": 1})

    def test_reading_or_searching_a_script_is_not_running_it(self):
        self.session("a/one/Helper", "/work/app", [ask("part"), call("bash", command="grep -n rank scripts/look.py | head; cat scripts/look.py"),
                                                   call("eval", code="print(open('look.py').read())"), call("read", path="scripts/look.py")])
        self.assertEqual(self.rows()["paint"]["ran"], {"look.py": 0})

    def test_naming_a_skill_in_a_brief_is_not_opening_it(self):
        self.session("a/two", "/work/app", [ask("hi"), call("bash", command="cat > brief.md <<'E'\nRead skill://paint first\nE"), call("bash", command="rg paint /x/skills/paint/SKILL.md")])
        self.session("a/three", "/work/app", [ask("hi"), call("bash", command="sed -n 1,40p /x/skills/paint/SKILL.md")])
        self.assertEqual(self.rows()["paint"]["work"], 2)

    def test_a_script_run_from_an_eval_cell_counts(self):
        self.session("a/one/Helper", "/work/app", [ask("part"), call("eval", code="subprocess.run(['./look.py', '--new', 'a'])")])
        self.assertEqual(self.rows()["paint"]["ran"], {"look.py": 1})

    def test_evals_are_left_out_and_a_longer_name_is_another_skill(self):
        self.session("a/three", "/tmp/trial", [ask("eval"), call("read", path="skill://paint")])
        self.session("a/five", "/tmp", [ask("eval"), call("read", path="skill://paint")])
        self.session("a/four", "/work/app", [ask("hi"), call("read", path="skill://paint-more")])
        self.assertEqual((self.rows()["paint"]["work"], self.rows()["paint-more"]["work"]), (1, 1))

    def test_a_named_skill_that_failed_to_open_was_asked_for_and_not_opened(self):
        self.session("a/two", "/work/app", [ask("Follow skill://paint please"), call("read", failed=True, path="skill://paint")])
        r = self.rows()["paint"]
        self.assertEqual((r["asked"], r["asked_loaded"], r["work"]), (2, 1, 1))

    def test_work_on_the_skill_itself_is_not_use(self):
        self.session("a/two", "/work/tools", [ask("fix it"), call("read", path="skill://paint"), call("edit", input="[/x/skills/paint/SKILL.md#A1B2]\nCUT 1")])
        r = self.rows()["paint"]
        self.assertEqual((r["work"], r["edited"]), (1, 1))

    def test_an_unused_skill_is_listed_and_an_unknown_one_is_an_error(self):
        self.assertEqual(self.rows()["idle"]["work"], 0)
        bad = self.run_tool("--skill", "nope")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("no skill named nope", bad.stderr)


if __name__ == "__main__":
    unittest.main()
