"""Offline tests for brief_eval.py: python3 -m unittest brief_eval_test"""
import contextlib
import io
import itertools
import tempfile
import unittest
from pathlib import Path

import brief_eval as b


RUBRIC = {"criteria": [{"id": name, "kind": name} for name in ("must", "should", "must_not")]}


def verdict(field, values):
    return {"criteria": [{"id": c["id"], field: v} for c, v in zip(RUBRIC["criteria"], values)],
            "satisfaction": 7, "unasked_orders": []}


class Scoring(unittest.TestCase):
    def test_only_json_booleans_can_pass_or_fail_a_criterion(self):
        for a, b1, c in itertools.product((True, False, "false", 0, 1, None, [], {}), repeat=3):
            v = verdict("pass", (a, b1, c))
            if all(type(x) is bool for x in (a, b1, c)):
                expected = max(0, round((2 * a + b1) * 100 / 3 - 15 * (not c), 1))
                self.assertEqual(b.score(RUBRIC, v), (expected, int(not c)))
            else:
                with self.assertRaises(ValueError, msg=str(v)):
                    b.score(RUBRIC, v)

    def test_duplicate_json_keys_cannot_overwrite_a_failure(self):
        with self.assertRaises(ValueError):
            b.last_json('```json\n{"criteria":[{"id":"must","pass":false,"pass":true}]}\n```')

    def test_missing_extra_or_repeated_ids_cannot_change_the_score(self):
        for score, field, value in ((b.score, "pass", True), (b.brief_score, "verdict", "covered")):
            v = verdict(field, [value] * 3)
            entries = v["criteria"]
            for bad in (entries + entries, entries + [{"id": "other", field: value}], entries[:-1], [], None):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    score(RUBRIC, dict(v, criteria=bad))
            for bad in ([], RUBRIC["criteria"] * 2):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    score({"criteria": bad}, v)

    def test_omitted_or_unknown_order_effects_do_not_mean_harmless(self):
        v = verdict("verdict", ["covered"] * 3)
        del v["unasked_orders"]
        for invalid in (v, dict(v, unasked_orders=[{}]), dict(v, unasked_orders=[{"effect": "hurt"}])):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                b.brief_score(RUBRIC, invalid)


class Reporting(unittest.TestCase):
    def test_only_shared_fully_judged_tasks_decide_the_comparison(self):
        with tempfile.TemporaryDirectory() as directory:
            self.addCleanup(setattr, b, "DATA", b.DATA)
            b.DATA = Path(directory)
            for i, (task, arm, score) in enumerate([("both", "direct", 20), ("both", "direct", 80),
                    ("both", "brief:b", 60), ("one", "direct", 100), ("one", "brief:b", None)]):
                d = b.DATA / "meta" / str(i)
                d.mkdir(parents=True)
                metrics = dict(exit=0, cost_usd=0.23, tokens=500, wall_s=60, subagents=0)
                row = dict(id=str(i), kind="run", status="done", task=task, arm=arm, rep=1, executor=metrics)
                if arm != "direct":
                    row["briefer"] = metrics
                    (d / "brief.md").write_text("Brief")
                if score is not None:
                    row.update(score=score, satisfaction=7)
                b.save(d, row)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                b.report(None, None)
            table = out.getvalue()
            self.assertIn("| direct | 1 | 50.0 |", table)
            self.assertIn("| brief:b | 1 | 60.0 |", table)
            self.assertIn("| one | brief:b | 0/1 |", table)
            self.assertIn("0.23 (0.23-0.23)", table)

    def test_excluded_run_cannot_trigger_another_judge_call(self):
        self.assertFalse(b.unjudged(dict(status="done", kind="run", arm="direct", excluded="leak")))

    def test_missing_arm_and_artifacts_do_not_produce_a_one_arm_comparison(self):
        with tempfile.TemporaryDirectory() as directory:
            self.addCleanup(setattr, b, "DATA", b.DATA)
            b.DATA = Path(directory)
            d = b.DATA / "meta" / "one"
            d.mkdir(parents=True)
            b.save(d, dict(id="one", kind="run", status="done", task="sample", arm="brief:b", rep=1,
                           executor={"exit": 0}, briefer={}, score=80, satisfaction=7))
            with contextlib.redirect_stdout(io.StringIO()) as out:
                b.report(None, ["direct", "brief:b"])
            self.assertIn("No task fully judged in every arm.", out.getvalue())
            self.assertIn("| sample | brief:b | 0/1 | - | - | - | - | - |", out.getvalue())
