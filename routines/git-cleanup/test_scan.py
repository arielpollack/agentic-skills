#!/usr/bin/env python3
"""Tests for scan.py, on throwaway repos in a temp folder."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCAN = Path(__file__).resolve().parent / "scan.py"
ME = "me@example.com"


class ScanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "home").mkdir()
        # The worst case for tags: git is set to prune them on every fetch.
        (self.tmp / "home/.gitconfig").write_text(
            f"[user]\n name = Me\n email = {ME}\n[fetch]\n prune = true\n pruneTags = true\n[init]\n defaultBranch = main\n")
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=str(self.tmp / "home"), GIT_CONFIG_NOSYSTEM="1")
        self.env.pop("XDG_CONFIG_HOME", None)
        self.code = self.tmp / "code"
        self.repo = self.code / "app"
        self.code.mkdir()
        self.git("init", "-q", "--bare", str(self.tmp / "remote.git"), cwd=self.tmp)
        self.git("clone", "-q", str(self.tmp / "remote.git"), str(self.repo), cwd=self.tmp)
        self.commit("README", "base\n")
        self.git("push", "-qu", "origin", "main")

    def git(self, *args, cwd=None, env=None):
        p = subprocess.run(["git", *args], cwd=cwd or self.repo, env={**self.env, **(env or {})}, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def commit(self, name, text, cwd=None, env=None):
        ((cwd or self.repo) / name).write_text(text)
        self.git("add", "-A", cwd=cwd)
        self.git("commit", "-qm", f"{name}: {text[:20].strip()}", cwd=cwd, env=env)

    def branch(self, name, env=None):
        """A pushed branch with two commits, in its own worktree."""
        path = self.tmp / "worktrees" / name
        self.git("worktree", "add", "-q", "-b", name, str(path), "main")
        self.commit(f"{name}-1", "one\n", path, env)
        self.commit(f"{name}-2", "two\n", path, env)
        self.git("push", "-q", "origin", name, cwd=path)
        return path

    def squash(self, name):
        self.git("merge", "-q", "--squash", name)
        self.git("commit", "-qm", f"squash {name}")
        self.git("push", "-q", "origin", "main")

    def merge(self, name):
        self.git("merge", "-q", "--no-ff", "-m", f"merge {name}", name)
        self.git("push", "-q", "origin", "main")

    def scan(self, *flags):
        out = self.tmp / "report.json"
        p = subprocess.run([sys.executable, "-B", str(SCAN), str(self.code), "--json", str(out), *(flags or ("--idle-days", "0"))],
                           env=self.env, cwd=self.tmp, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.text, self.report = p.stdout, json.loads(out.read_text())
        return self.report["repos"][0]

    def assertVerdict(self, name, verdict, reason="", kinds=("worktrees", "local_branches", "remote_branches")):
        for kind in kinds:
            item = next(i for i in self.report["repos"][0][kind] if i["branch"] == name)
            self.assertEqual(item["verdict"], verdict, (kind, item))
            # A local branch checked out in a kept worktree is kept for that reason.
            if item["reason"] != "checked out in a worktree that stays":
                self.assertIn(reason, item["reason"])

    def test_normal_merge_is_safe(self):
        self.branch("normal")
        self.merge("normal")
        self.scan()
        self.assertVerdict("normal", "safe", "its commits are in origin/main")

    def test_squash_merge_is_safe(self):
        self.branch("squash")
        self.squash("squash")
        self.scan()
        self.assertVerdict("squash", "safe", "squashed")

    def test_squash_merge_is_safe_after_main_moved_on(self):
        self.branch("squash")
        self.squash("squash")
        for i in range(3):
            self.commit("squash-1", f"rewritten {i}\n")
        self.git("push", "-q", "origin", "main")
        self.scan()
        self.assertVerdict("squash", "safe", "squashed")

    def test_rebase_merge_is_safe(self):
        self.branch("rebase")
        self.commit("other", "other\n")
        self.git("cherry-pick", "main..rebase")
        self.git("push", "-q", "origin", "main")
        self.scan()
        self.assertVerdict("rebase", "safe", "rebased")

    def test_unmerged_branch_is_kept(self):
        self.branch("open")
        self.scan()
        self.assertVerdict("open", "keep", "not proven")

    def test_partly_merged_branch_is_kept(self):
        self.branch("partly")
        self.git("cherry-pick", "partly~1")
        self.git("push", "-q", "origin", "main")
        self.scan()
        self.assertVerdict("partly", "keep", "not proven")

    def test_dirty_worktree_is_kept(self):
        path = self.branch("dirty")
        self.merge("dirty")
        (path / "new-file").write_text("not committed\n")
        self.scan()
        self.assertVerdict("dirty", "keep", "uncommitted", ("worktrees",))
        self.assertVerdict("dirty", "keep", "", ("local_branches", "remote_branches"))

    def test_hidden_change_is_kept(self):
        path = self.branch("hidden")
        self.merge("hidden")
        self.git("update-index", "--assume-unchanged", "README", cwd=path)
        (path / "README").write_text("changed\n")
        self.scan()
        self.assertVerdict("hidden", "keep", "hidden", ("worktrees",))

    def test_new_commits_after_squash_merge_are_kept(self):
        path = self.branch("later")
        self.squash("later")
        self.commit("later-3", "three\n", path)
        self.scan()
        self.assertVerdict("later", "keep", "not proven", ("worktrees",))
        self.assertVerdict("later", "keep", "", ("local_branches", "remote_branches"))

    def test_merge_only_in_local_main_is_kept(self):
        self.branch("local")
        self.git("merge", "-q", "--no-ff", "-m", "merge", "local")
        self.scan()
        self.assertVerdict("local", "keep", "not proven")

    def test_failed_fetch_means_nothing_is_safe(self):
        self.branch("normal")
        self.merge("normal")
        (self.tmp / "remote.git").rename(self.tmp / "gone.git")
        repo = self.scan()
        self.assertFalse(repo["fetch_ok"])
        for kind in ("worktrees", "local_branches", "remote_branches"):
            self.assertTrue(repo[kind])
            self.assertFalse([i for i in repo[kind] if i["verdict"] == "safe"])
        self.assertIn("fetch failed", self.text)

    def test_in_use_is_kept(self):
        for name in ("locked", "busy", "rebasing"):
            path = self.branch(name)
            self.merge(name)
            if name == "locked":
                self.git("worktree", "lock", str(path))
            elif name == "busy":
                p = subprocess.Popen(["sleep", "60"], cwd=path)
                self.addCleanup(p.wait)
                self.addCleanup(p.kill)
            else:
                self.git("rebase", "-q", "-i", "--root", cwd=path, env={"GIT_SEQUENCE_EDITOR": "sed -i.bak '1s/^pick/edit/'"})
        self.scan()
        self.assertVerdict("locked", "keep", "locked", ("worktrees",))
        self.assertVerdict("busy", "keep", "process", ("worktrees",))
        local = next(b for b in self.report["repos"][0]["local_branches"] if b["branch"] == "rebasing")
        self.assertEqual(local["reason"], "checked out in a worktree that stays")

    def test_recent_work_is_kept_by_default(self):
        self.branch("recent")
        self.merge("recent")
        self.scan("--idle-days", "2")
        self.assertVerdict("recent", "keep", "used recently", ("worktrees",))

    def test_detached_commit_without_a_branch_is_kept(self):
        path = self.tmp / "worktrees/detached"
        self.git("worktree", "add", "-q", "--detach", str(path), "main")
        self.commit("lonely", "only here\n", path)
        repo = self.scan()
        self.assertEqual(repo["worktrees"][1]["verdict"], "keep")
        self.assertIn("detached", repo["worktrees"][1]["reason"])

    def test_remote_branches_of_others_are_left_out(self):
        self.branch("theirs", {"GIT_AUTHOR_EMAIL": "someone@example.com"})
        self.merge("theirs")
        self.assertEqual([b["branch"] for b in self.scan()["remote_branches"]], ["main"])

    def test_pull_requests(self):
        """With a fake gh: a merged head is proof, and an open pull request always stays."""
        tools = self.tmp / "tools"
        tools.mkdir()
        merged = self.branch("merged")
        self.branch("open-pr")
        self.merge("open-pr")
        old = self.branch("pushed-after")
        prs = {"merged": [{"headRefName": n, "headRefOid": self.git("rev-parse", "HEAD", cwd=p), "baseRefName": "main"}
                          for n, p in (("merged", merged), ("pushed-after", old))],
               "open": [{"headRefName": "open-pr", "headRefOid": "", "baseRefName": "main"}]}
        self.commit("extra", "extra\n", old)
        for state, data in prs.items():
            (tools / state).write_text(json.dumps(data))
        (tools / "gh").write_text(f'#!/bin/sh\ncase "$*" in *"state open"*) cat "{tools}/open";; *) cat "{tools}/merged";; esac\n')
        (tools / "gh").chmod(0o755)
        self.env["PATH"] = f"{tools}:{self.env['PATH']}"
        # A local remote whose path looks like a GitHub address.
        fake = self.tmp / "github.com/example"
        fake.mkdir(parents=True)
        (self.tmp / "remote.git").rename(fake / "app.git")
        self.git("remote", "set-url", "origin", str(fake / "app.git"))
        self.scan()
        self.assertVerdict("merged", "safe", "pull request")
        self.assertVerdict("open-pr", "keep", "open pull request")
        self.assertVerdict("pushed-after", "keep", "not proven", ("worktrees",))

    def test_ignored_files_are_listed(self):
        self.commit(".gitignore", ".env\n*.db\nnode_modules\n")
        self.git("push", "-q", "origin", "main")
        path = self.branch("ignored")
        self.merge("ignored")
        (path / "node_modules").mkdir()
        for name in (".env", "local.db", "node_modules/x.db"):
            (path / name).write_text("x")
        repo = self.scan()
        self.assertEqual(sorted(repo["worktrees"][1]["ignored_files"]), [".env", "local.db"])
        self.assertIn("WILL BE LOST", self.text)

    def test_nested_repo_is_kept_unless_a_build_made_it(self):
        self.commit(".gitignore", "clone\n.build\n")
        self.git("push", "-q", "origin", "main")
        for name, folder in (("own-clone", "clone"), ("build-clone", ".build/checkouts/lib")):
            path = self.branch(name)
            self.merge(name)
            self.git("clone", "-q", str(self.tmp / "remote.git"), str(path / folder))
        self.scan()
        self.assertVerdict("own-clone", "keep", "another git repo", ("worktrees",))
        self.assertVerdict("build-clone", "safe", "", ("worktrees",))

    def test_scan_changes_nothing(self):
        """Branches, tags, worktrees, files and git objects are the same after a scan."""
        self.branch("squash")
        self.squash("squash")
        self.commit("squash-1", "changed\n")
        self.git("push", "-q", "origin", "main")
        self.git("tag", "only-local")

        def state():
            files = sorted(str(p) for p in self.tmp.rglob("*") if p.name != "report.json")
            return self.git("for-each-ref"), self.git("worktree", "list"), files
        before = state()
        self.scan()
        self.assertVerdict("squash", "safe")
        self.assertEqual(state(), before)
        self.assertIn("only-local", self.git("tag"))


if __name__ == "__main__":
    unittest.main()
