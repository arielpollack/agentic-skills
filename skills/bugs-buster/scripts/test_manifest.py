#!/usr/bin/env python3
"""Tests for manifest.py. Run: python3 -B test_manifest.py"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import manifest  # noqa: E402


class Refused(Exception):
    pass


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run_cmd("init", "--source", "list", "--tracker", "none")

    def run_cmd(self, *argv):
        args = manifest.build_parser().parse_args([argv[0], "--run-dir", self.tmp.name, *argv[1:]])
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                args.func(args)
        except SystemExit as exc:
            raise Refused(f"{exc} {out.getvalue()}") from None
        text = out.getvalue()
        return json.loads(text) if text.startswith("{") else text

    def refused(self, pattern, *argv):
        with self.assertRaisesRegex(Refused, pattern):
            self.run_cmd(*argv)

    def data(self):
        return json.loads((Path(self.tmp.name) / "manifest.json").read_text(encoding="utf-8"))

    def bug(self, bug_id, files, **extra):
        self.run_cmd("add-bug", "--id", bug_id, "--title", f"Bug {bug_id}")
        argv = ["investigate", "--id", bug_id, "--root-cause", "off by one", "--evidence", "src/a.py:12 wrong bound"]
        argv += ["--touch-files", files, "--before", "crash", "--after", "no crash"]
        for key, value in extra.items():
            argv += [f"--{key}", str(value)]
        self.run_cmd(*argv)

    def fix(self, bug_id, ref, agent="fixer-1"):
        self.run_cmd("start", "--id", bug_id, "--agent", agent, "--branch", f"bug-buster/{bug_id}")
        self.submit(bug_id, ref)

    def submit(self, bug_id, ref):
        self.run_cmd("submit", "--id", bug_id, "--ref", ref)
        for name, code in (("fails_before_fix", "1"), ("regression_test", "0"), ("scoped_checks", "0")):
            self.run_cmd("check", "--id", bug_id, "--name", name, "--exit-code", code, "--cmd", "<test command>")

    def review(self, bug_id, ref, verdict="PASS", *extra):
        return self.run_cmd("review", "--id", bug_id, "--ref", ref, "--agent", "reviewer-1", "--verdict", verdict, *extra)

    def open_pr(self, bug_id, ref):
        self.review(bug_id, ref)
        self.run_cmd("gate", "--id", bug_id)
        self.run_cmd("combined", "--ids", bug_id, "--exit-code", "0", "--cmd", "make test")
        self.run_cmd("pr", "--id", bug_id, "--url", f"https://example.com/pr/{bug_id}")

    def test_root_cause_needs_file_and_line(self):
        self.run_cmd("add-bug", "--id", "A", "--title", "t")
        self.refused(
            "evidence needs", "investigate", "--id", "A", "--root-cause", "x", "--evidence", "I think it is the cache",
            "--touch-files", "a.py", "--before", "b", "--after", "a",
        )
        self.refused("triage and investigate", "plan-lanes")

    def test_shared_files_share_a_lane_and_never_run_together(self):
        self.bug("A", "src/a.py,src/shared.py")
        self.bug("B", "./src/shared.py")
        self.bug("C", "src/c.py")
        plan = self.run_cmd("plan-lanes")
        self.assertEqual(sorted(len(v) for v in plan["lanes"].values()), [1, 2])
        self.fix("A", "sha-a")
        self.refused("shares a lane or files with A", "start", "--id", "B", "--agent", "fixer-2", "--branch", "b")
        self.run_cmd("start", "--id", "C", "--agent", "fixer-3", "--branch", "c")
        self.open_pr("A", "sha-a")
        started = self.run_cmd("start", "--id", "B", "--agent", "fixer-2", "--branch", "bug-buster/B")
        self.assertEqual(started["branch_from"], "bug-buster/A")

    def test_high_risk_waits_for_approval(self):
        self.bug("A", "a.py", tier=3)
        self.assertEqual(self.run_cmd("plan-lanes")["waiting_for_approval"], ["A"])
        self.refused("waiting_approval", "start", "--id", "A", "--agent", "f", "--branch", "b")
        self.run_cmd("approve", "--id", "A", "--by", "default")
        self.fix("A", "sha")
        self.assertEqual(self.data()["bugs"]["A"]["status"], "submitted")

    def test_gate_is_pinned_to_the_exact_commit(self):
        self.bug("A", "a.py")
        self.run_cmd("plan-lanes")
        self.fix("A", "sha-1")
        self.refused("no review of sha-1", "gate", "--id", "A")
        self.refused("stale review", "review", "--id", "A", "--ref", "old", "--agent", "r", "--verdict", "PASS")
        self.review("A", "sha-1", "CHANGES", "--must-fix", "1")
        self.run_cmd("start", "--id", "A", "--agent", "fixer-1", "--branch", "ignored")
        self.run_cmd("submit", "--id", "A", "--ref", "sha-2")
        self.refused("regression_test: no result on sha-2", "gate", "--id", "A")

    def test_new_test_must_fail_before_the_fix(self):
        self.bug("A", "a.py")
        self.run_cmd("plan-lanes")
        self.fix("A", "sha")
        self.run_cmd("check", "--id", "A", "--name", "fails_before_fix", "--exit-code", "0", "--cmd", "<test command>")
        self.review("A", "sha")
        self.refused("fails_before_fix: failed", "gate", "--id", "A")

    def test_author_cannot_review(self):
        self.bug("A", "a.py")
        self.run_cmd("plan-lanes")
        self.fix("A", "sha")
        self.refused("author cannot review", "review", "--id", "A", "--ref", "sha", "--agent", "fixer-1", "--verdict", "PASS")
        self.refused("contradictory", "review", "--id", "A", "--ref", "sha", "--agent", "r", "--verdict", "PASS", "--must-fix", "1")
        self.refused("never send work back", "review", "--id", "A", "--ref", "sha", "--agent", "r", "--verdict", "CHANGES")

    def test_ladder_caps_retries_then_parks(self):
        self.bug("A", "a.py")
        self.run_cmd("plan-lanes")
        steps = []
        for agent in ("fixer-1", "fixer-1", "fixer-2"):
            self.run_cmd("start", "--id", "A", "--agent", agent, "--branch", "b")
            steps.append(self.run_cmd("fail", "--id", "A", "--type", "logic", "--signature", "still red")["next"])
            if steps[-1] == "fresh_agent":
                self.refused("already failed this bug", "start", "--id", "A", "--agent", "fixer-1", "--branch", "b")
        self.assertEqual(steps, ["retry_with_output", "fresh_agent", "park"])
        self.assertEqual(self.data()["bugs"]["A"]["status"], "parked")

    def test_pr_needs_gate_and_combined_check(self):
        self.bug("A", "a.py")
        self.bug("B", "b.py")
        self.run_cmd("plan-lanes")
        self.fix("A", "sha-a")
        self.refused("expected passed", "pr", "--id", "A", "--url", "u")
        self.review("A", "sha-a")
        self.run_cmd("gate", "--id", "A")
        self.refused("combined check", "pr", "--id", "A", "--url", "u")
        self.run_cmd("combined", "--ids", "A", "--exit-code", "0", "--cmd", "make test")
        self.run_cmd("pr", "--id", "A", "--url", "u")
        self.fix("B", "sha-b", agent="fixer-2")
        self.review("B", "sha-b")
        self.run_cmd("gate", "--id", "B")
        self.run_cmd("combined", "--ids", "A,B", "--exit-code", "0", "--cmd", "make test")
        self.refused("one PR per bug", "pr", "--id", "B", "--url", "u")

    def test_audit_needs_evidence_and_cleanup(self):
        self.bug("A", "a.py")
        self.run_cmd("plan-lanes")
        self.run_cmd("add-resource", "--id", "wt", "--kind", "worktree", "--location", "../wt")
        self.fix("A", "sha")
        self.open_pr("A", "sha")
        self.refused("still open", "audit")
        self.run_cmd("evidence", "--id", "A", "--root-cause", "r", "--fix", "f", "--how-to-verify", "h", "--observed", "o")
        self.refused("not cleaned", "audit")
        self.run_cmd("clean-resource", "--id", "wt")
        self.assertEqual(self.run_cmd("audit")["ready_to_check"][0]["bug"], "A")
        report = Path(self.run_cmd("report")["report"]).read_text(encoding="utf-8")
        self.assertIn("**How to verify:** h", report)
        self.assertIn("next: nothing", self.run_cmd("status"))


if __name__ == "__main__":
    unittest.main()
