#!/usr/bin/env python3
"""Tests for scan.py, on made-up logs in a temp folder. Run: python3 -B test_scan.py"""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scan  # noqa: E402

SCRIPT = Path(__file__).resolve().parent / "scan.py"


def stamp(age=3600):
    return datetime.fromtimestamp(time.time() - age, timezone.utc).isoformat().replace("+00:00", "Z")


class ScanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.n = 0

    def run_scan(self, *args, ok=True):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "SESSION_SCAN_HOME")}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home))
        p = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode == 0, ok, p.stderr)
        return p.stdout + p.stderr

    def id_of(self, report, text):
        return next(line.split()[0] for line in report.split("\n") if text in line)

    def write(self, path, rows):
        path = self.home / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")

    def claude(self, name, calls=(), said=(), sub="", age=3600, project="app", **extra):
        rows = [{**extra, "type": "user", "uuid": f"{name}{sub}u{i}", "timestamp": stamp(age), "cwd": f"/Users/someone/{project}", "message": {"content": t}} for i, t in enumerate(said)]
        for tool, args, *error in calls:
            self.n += 1
            call = f"t{self.n}"
            rows.append({"type": "assistant", "timestamp": stamp(age), "cwd": f"/Users/someone/{project}", "message": {"content": [{"type": "tool_use", "id": call, "name": tool, "input": args}]}})
            if error:
                rows.append({"type": "user", "timestamp": stamp(age), "message": {"content": [{"type": "tool_result", "tool_use_id": call, "is_error": True, "content": error[0]}]}})
        path = self.home / ".claude/projects/p" / (f"{name}/subagents/{sub}.jsonl" if sub else f"{name}.jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n")

    def codex(self, name, rows, meta=None):
        base = [{"type": "session_meta", "timestamp": stamp(), "payload": {"id": name, "cwd": "/home/someone/app", "source": "cli", **(meta or {})}}]
        path = self.home / ".codex/sessions/2026/01/01" / f"rollout-{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps({"timestamp": stamp(), **r}, separators=(",", ":")) for r in base + rows) + "\n")

    def bash(self, *commands):
        return [("Bash", {"command": c}) for c in commands]

    def test_repeated_steps_across_agents_and_subagents(self):
        steps = ["docker build -t app .", "docker push app", "kubectl apply -f k8s"]
        self.claude("a", self.bash(*steps))
        self.claude("b", self.bash("ls"))
        self.claude("b", self.bash(*steps), sub="agent-1")
        self.codex("c", [{"type": "response_item", "payload": {"type": "function_call", "name": "exec_command", "call_id": f"c{i}", "arguments": json.dumps({"cmd": c})}} for i, c in enumerate(steps)])
        out = self.run_scan("report")
        self.assertIn("3 sessions: Claude Code 2, Codex 1", out)
        self.assertIn("$ docker build > $ docker push > $ kubectl apply", out)
        self.assertIn("~6 calls saved, Claude Code 2 Codex 1", out)
        shown = self.run_scan("show", self.id_of(out, "docker build"))
        self.assertIn("docker push app", shown)

    def test_ordinary_editing_is_not_a_finding(self):
        for s in "abcd":
            self.claude(s, [("Read", {}), ("Edit", {}), *self.bash("cat x", "git diff", "ls")])
        self.assertNotIn("Repeated runs", self.run_scan("report"))

    def test_codex_command_logged_twice_counts_once(self):
        for s in "abc":
            rows = []
            for i, c in enumerate(["make lint", "make test", "make ship"]):
                rows.append({"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "call_id": f"{s}{i}", "input": "await tools.exec_command({cmd: \"" + c + "\"})"}})
                rows.append({"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": f"i{s}{i}", "command": ["/bin/zsh", "-lc", c], "exit_code": 2 if "ship" in c else 0, "aggregated_output": "Error: no registry login"}}})
            self.codex(s, rows)
        out = self.run_scan("report")
        self.assertIn("$ make lint > $ make test > $ make ship\n           3 sessions, 3 runs, last seen", out)

    def test_polling_needs_no_edit_in_between(self):
        self.claude("a", self.bash(*["gh run view 123"] * 9))
        self.claude("b", [x for _ in range(9) for x in [("Edit", {}), *self.bash("pytest -q")]])
        out = self.run_scan("report")
        self.assertIn("gh run view N", out)
        self.assertNotIn("pytest", out)

    def test_only_lines_inside_the_window(self):
        for s in "abc":
            self.claude(s, self.bash("make a", "make b", "make c"), age=20 * 86400)
        self.assertIn("0 sessions", self.run_scan("report"))
        self.assertIn("$ make a > $ make b > $ make c", self.run_scan("report", "--days", "30"))

    def test_a_tool_s_context_block_is_not_a_shared_prompt(self):
        for s in "abc":
            self.claude(s, self.bash("make a", "make b", "make c"), ["<session_context>Same for everyone</session_context>", f"Look at the {s * 4} screen"])
        self.assertNotIn("one routine", self.run_scan("report"))

    def test_last_seen_and_a_stopped_routine(self):
        steps = self.bash("make a", "make b", "make c")
        other = self.bash("npm run x", "npm run y", "npm run z")
        for i in range(3):
            self.claude(f"old{i}", steps, [f"Nightly check number {i}, please"], age=4 * 86400)
            self.claude(f"new{i}", other, [f"Morning report number {i}, please"], age=(5 * 86400 if i else 3600))
        out = self.run_scan("report")
        found = {k: out.split(k)[1].split("\n")[1] for k in ("$ make a > $ make b > $ make c", "$ npm run x > $ npm run y > $ npm run z")}
        old, new = found.values()
        self.assertIn(f"last seen {stamp(4 * 86400)[:10]}", old)
        self.assertIn("STOPPED: all from one routine with no sessions since", old)
        self.assertIn(f"last seen {stamp()[:10]}", new)
        self.assertIn("3 from one routine", new)
        self.assertNotIn("STOPPED", new)

    @unittest.skipUnless(os.name == "posix", "POSIX permissions")
    def test_folder_and_files_are_owner_only(self):
        folder = self.home / ".session-scan"
        folder.mkdir()
        (folder / "PROMPT.md").write_text("x")
        folder.chmod(0o2775)
        (folder / "PROMPT.md").chmod(0o664)
        old = os.umask(0)
        try:
            self.run_scan("report")
            self.run_scan("done")
        finally:
            os.umask(old)
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual({p.name: p.stat().st_mode & 0o777 for p in folder.iterdir()}, dict.fromkeys(("PROMPT.md", "last-report.json", "state.json"), 0o600))

    def test_done_decide_and_past_builds(self):
        steps = self.bash("make a", "make b", "make c")
        for i in range(12):
            self.claude(f"old{i}", steps if i < 6 else self.bash("ls"), age=7200)
        out = self.run_scan("report")
        fid = self.id_of(out, "$ make a")
        self.run_scan("decide", fid, "built", "--uses", "ship-all")
        self.run_scan("done")
        self.assertIn("already closed", self.run_scan("done", ok=False))
        state = json.loads((self.home / ".session-scan/state.json").read_text())
        state["runs"][-1]["through"] = time.time() - 5400  # as if that run was before the next sessions
        (self.home / ".session-scan/state.json").write_text(json.dumps(state))
        for i in range(12):
            self.claude(f"new{i}", steps if i < 1 else self.bash("ship-all prod"), age=600)
        out = self.run_scan("report")
        self.assertIn("dropped: 6 of 12 sessions before, 1 of 12 now; ship-all used in 11 sessions", out)
        self.assertNotIn("Repeated runs", out)

    def test_rejected_stays_hidden_when_it_shifts_a_little(self):
        for s in "abc":
            self.claude(s, self.bash("make a", "make b", "make c"))
        self.run_scan("decide", self.id_of(self.run_scan("report"), "$ make a"), "rejected", "--note", "on purpose")
        for s in "abc":
            self.claude(s, self.bash("make a", "make b", "make c", "make d"))
        out = self.run_scan("report")
        self.assertNotIn("$ make a", out)
        self.assertIn("1 rejected", out)
        self.assertIn("on purpose", self.run_scan("decisions"))

    def test_only_tool_calls_are_reported(self):
        for s in "abc":
            self.claude(s, [("Bash", {"command": "npm run deploy"}, "Exit code 1\nError: port 4000 is already in use"), ("Agent", {"prompt": "Check the login page and list what is broken"})], ["Always run the formatter after you edit a file"])
        self.run_scan("report", "--export", str(self.home / "counts.json"))
        out = self.run_scan("report") + (self.home / "counts.json").read_text() + (self.home / ".session-scan/last-report.json").read_text()
        for absent in ("formatter", "login page", "already in use"):
            self.assertNotIn(absent, out)

    def test_state_from_an_older_version(self):
        folder = self.home / ".session-scan"
        folder.mkdir()
        old = {"id": "IN12345", "kind": "instruction", "key": "x", "sessions": 3, "of": 9, "status": "built", "note": "", "uses": "", "at": "2026-01-01 00:00 UTC"}
        (folder / "decisions.json").write_text(json.dumps([old]))
        (folder / "state.json").write_text(json.dumps({"runs": [{"through": time.time() - 86400, "since": 0, "sessions": 9, "unused": ["y"], "findings": [{"id": "IN12345", "kind": "instruction", "sessions": 3, "runs": 3}]}]}))
        for s in "abc":
            self.claude(s, self.bash("make a", "make b", "make c"))
        out = self.run_scan("report")
        self.assertIn("$ make a > $ make b > $ make c", out)
        self.assertNotIn("IN12345", out)
        self.run_scan("done")
        self.assertIn("IN12345", self.run_scan("decisions"))

    def test_two_machines_and_projects(self):
        for s in "ab":
            self.claude(s, self.bash("make a", "make b", "make c"))
        self.claude("other", self.bash("make a", "make b", "make c"), project="elsewhere")
        file = str(self.home / "counts.json")
        self.run_scan("report", "--projects", "elsewhere", "--export", file)
        out = self.run_scan("report", "--projects", "app", "--merge", file)
        self.assertIn("3 sessions: Claude Code 3, from 2 machines", out)
        self.assertIn("$ make a > $ make b > $ make c", out)

    def test_nothing_secret_is_printed_or_saved(self):
        secrets = ["hunter2hunter2", "sk-abcdefghijklmnop1234", "ghp_abcdefghijklmnopqrst12", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIi", "Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MA", "someone", "jane@corp.example", "10.1.2.3", "s3cr3tvalue"]
        cmd = "API_TOKEN=hunter2hunter2 curl -H 'Authorization: Bearer sk-abcdefghijklmnop1234' https://bob:s3cr3tvalue@api.example.com/v1/deploy/everything?key=s3cr3tvalue /Users/someone/x"
        for s in "abc":
            self.claude(s, [("Bash", {"command": cmd}, "Error: denied for jane@corp.example at 10.1.2.3 token eyJhbGciOiJIUzI1NiJ9.eyJzdWIi")] + self.bash(*["deploy --password hunter2hunter2 --to prod"] * 5, "notify --key Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MA --to jane@corp.example --host 10.1.2.3 --region somewhere", "GH=ghp_abcdefghijklmnopqrst12 publish ghp_abcdefghijklmnopqrst12 eyJhbGciOiJIUzI1NiJ9.eyJzdWIi --everything --to production-server"),
                        ["Use the password hunter2hunter2 and key Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MA for every single deploy", "My token is ghp_abcdefghijklmnopqrst12 so please use that one"])
        out = self.run_scan("report")
        for line in out.split("\n"):
            if line[:2] == "  " and line[2:4].isupper() and line[4:9].strip():
                out += self.run_scan("show", line.split()[0])
        saved = "".join(p.read_text() for p in (self.home / ".session-scan").iterdir())
        for command in ("deploy", "notify", "publish"):
            self.assertIn(command, out)
        for secret in secrets:
            self.assertNotIn(secret, out)
            self.assertNotIn(secret, saved)
        if os.name == "posix":
            self.assertEqual((self.home / ".session-scan/last-report.json").stat().st_mode & 0o777, 0o600)

    def test_shell_parsing(self):
        for text, step in {
            "cd /x && git -C /y push origin main": "$ git push",
            "FOO=1 sudo env -u BAR npm run test:unit -- --x": "$ npm run test:unit",
            "cat notes.txt && gh pr view 3": "$ gh pr view",
            "python3 - <<'EOF'\nprint(1)\nEOF": "$ inline script",
            "timeout 30 ./scripts/deploy.sh prod | tail -5": "$ deploy.sh",
            'echo "a && b"; docker compose up -d': "$ docker compose up",
            "cat <<EOF > f\nrm -rf x && docker push\nEOF\nmake ship": "$ make ship",
        }.items():
            self.assertEqual(scan.shell_steps(text)[0], step, text)


if __name__ == "__main__":
    unittest.main()
