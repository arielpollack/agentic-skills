#!/usr/bin/env python3
"""Find git worktrees and branches whose code is already merged. Report only.

It never deletes a worktree, a branch or a file of yours. It does run `git
fetch --prune`, so your remote-tracking branches are up to date. Tags are left
alone. Anything it cannot prove safe is kept, with the reason.

Usage:
  python3 scan.py [FOLDER ...] [--idle-days N] [--json FILE]

With no folders, they are read from ~/.git-cleanup/config.json:
  {"roots": ["~/code"], "idle_days": 2, "emails": [], "protected": []}
"""
import argparse
import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

CONFIG = "~/.git-cleanup/config.json"
SKIP_DIRS = {"node_modules", "vendor", "__pycache__"}
PROTECTED = ["main", "master", "trunk", "develop", "dev", "staging", "stable", "production", "prod",
             "gh-pages", "release", "release/*", "release-*", "releases/*", "hotfix/*"]
# Ignored files that no install or build brings back.
PRECIOUS = [".env", ".env.*", "*.env", ".envrc", "*.db", "*.sqlite", "*.sqlite3", "*.pem", "*.key"]
# Folders that an install or a build fills. Package managers clone whole git repos into some of them.
GENERATED = {"node_modules", ".venv", "venv", "site-packages", "__pycache__", ".next", ".turbo",
             ".build", "SourcePackages", "DerivedData"}
IN_PROGRESS = ["MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "rebase-merge", "rebase-apply", "sequencer"]
# No hooks, no background cleanup, no file watcher: the scan must not change anything by accident.
QUIET = ["-c", "core.hooksPath=/dev/null", "-c", "gc.auto=0", "-c", "maintenance.auto=false", "-c", "core.fsmonitor=false"]
MAX_SQUASH_CANDIDATES = 40
PR_LIMIT = 1000


class GitError(Exception):
    pass


def run(cmd, cwd=None, env=None, timeout=300):
    """Run without a terminal, so nothing can stop and ask for a password."""
    e = {k: v for k, v in os.environ.items()
         if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX")}
    e.update(LC_ALL="C", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never",
             SSH_ASKPASS_REQUIRE="never", GH_PROMPT_DISABLED="1")
    e.update(env or {})
    try:
        p = subprocess.Popen(cmd, cwd=cwd, env=e, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, errors="surrogateescape", start_new_session=True)
    except OSError as ex:
        return 127, "", str(ex)
    try:
        so, se = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return 124, "", f"timed out after {timeout} seconds"
    return p.returncode, so, se


def last_line(text):
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    useful = [l for l in lines if l.startswith(("fatal:", "error:", "ERROR:"))]
    return re.sub(r"//[^/@\s]+@", "//", (useful or lines or ["unknown error"])[0])[:200]


def try_git(cwd, *args, env=None, timeout=300):
    return run(["git", *QUIET, *args], cwd, env, timeout)


def git(cwd, *args, env=None, timeout=300):
    """A failed command raises. It must never look like an empty, clean answer."""
    rc, so, se = try_git(cwd, *args, env=env, timeout=timeout)
    if rc != 0:
        raise GitError(f"git {args[0]}: {last_line(se)}")
    return so


def yes_no(cwd, *args):
    """For commands that answer with exit code 0 or 1."""
    rc, _, se = try_git(cwd, *args)
    if rc not in (0, 1):
        raise GitError(f"git {args[0]}: {last_line(se)}")
    return rc == 0


def inside(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


# ---------- finding repos ----------

def find_repos(roots):
    """Return {git folder: a path inside the repo}, and the problems met."""
    repos, notes = {}, []

    def add(path):
        rc, so, se = try_git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if rc == 0:
            repos.setdefault(os.path.realpath(so.strip()), path)
        else:
            notes.append(f"{path}: not readable as a git repo ({last_line(se)})")

    for root in roots:
        root = os.path.abspath(os.path.expanduser(root))
        if not os.path.isdir(root):
            notes.append(f"{root}: folder not found")
            continue
        for path, dirs, files in os.walk(root):
            if ".git" in dirs or ".git" in files:
                add(path)
                dirs[:] = []
            elif path.endswith(".git") and "HEAD" in files and "objects" in dirs:
                add(path)
                dirs[:] = []
            else:
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
    return repos, notes


def list_worktrees(path):
    items = []
    for block in git(path, "worktree", "list", "--porcelain", "-z").split("\0\0"):
        w = {}
        for line in block.strip("\0").split("\0"):
            key, _, value = line.partition(" ")
            w[key] = value
        if "worktree" in w:
            items.append(w)
    return items


# ---------- remotes and pull requests ----------

def fetch(path, remotes):
    for r in remotes:
        # --no-prune-tags matters: with fetch.pruneTags set, git would delete local tags.
        rc, _, se = try_git(path, "fetch", "--prune", "--no-prune-tags", "--no-tags", "--no-recurse-submodules",
                            "--no-write-fetch-head", r, f"+refs/heads/*:refs/remotes/{r}/*", timeout=900)
        if rc != 0:
            return f"{r}: {last_line(se)}"
    return None


def default_branch(path, remotes):
    """Return (full ref, branch name). The remote is asked, since the local copy of this answer can be old."""
    if remotes:
        r = "origin" if "origin" in remotes else remotes[0]
        m = re.search(r"^ref: refs/heads/(\S+)\s+HEAD$", git(path, "ls-remote", "--symref", r, "HEAD"), re.M)
        names, prefix = ([m.group(1)] if m else []), f"refs/remotes/{r}/"
    else:
        names, prefix = ["main", "master", "trunk"], "refs/heads/"
    for n in names:
        if try_git(path, "rev-parse", "-q", "--verify", f"{prefix}{n}^{{commit}}")[0] == 0:
            return prefix + n, n
    return None, None


def pull_requests(path, remotes, base):
    """Return (merged heads, open branch names, note). Only for GitHub remotes, through the gh command."""
    merged, opened, notes = set(), set(), []
    for r in remotes:
        url = git(path, "remote", "get-url", r).strip()
        m = re.search(r"github\.com[^/:]*(?::\d+)?[/:]([^/]+)/(.+?)(?:\.git)?/?$", url)
        if not m:
            continue
        if not shutil.which("gh"):
            return merged, opened, "gh is not installed, so pull requests were not checked"
        for state in ("open", "merged"):
            rc, so, se = run(["gh", "pr", "list", "-R", f"{m.group(1)}/{m.group(2)}", "--state", state, "--limit",
                              str(PR_LIMIT), "--json", "headRefName,headRefOid,baseRefName"], path, timeout=180)
            if rc != 0:
                notes.append(f"{state} pull requests of {r} could not be read ({last_line(se)})")
                continue
            for pr in json.loads(so):
                if state == "open":
                    opened.update((pr["headRefName"], pr["baseRefName"]))
                elif pr["baseRefName"] == base:
                    merged.add(pr["headRefOid"])
    return merged, opened, "; ".join(notes)


# ---------- is the code merged? ----------

class Proof:
    """Answers one question: is the code of this commit in the default branch?"""

    def __init__(self, path, main, merged_heads, tmp):
        self.path, self.main, self.merged_heads = path, main, merged_heads
        self.main_sha = git(path, "rev-parse", main + "^{commit}").strip()
        self.label = main.split("/", 2)[2]
        self.cache = {}
        # merge-tree writes the merged files as git objects. They go to a temp folder, not into the repo.
        objects = git(path, "rev-parse", "--path-format=absolute", "--git-path", "objects").strip()
        self.env = {"GIT_OBJECT_DIRECTORY": tmp, "GIT_ALTERNATE_OBJECT_DIRECTORIES": objects, "GIT_NO_LAZY_FETCH": "1"}
        # A custom merge driver can drop changes without a conflict. Make those files conflict instead.
        names = try_git(path, "config", "--name-only", "--get-regexp", r"^merge\..*\.driver$")[1].split("\n")
        self.no_drivers = [x for n in names if n for x in ("-c", n + "=false")]

    def __call__(self, sha):
        if sha not in self.cache:
            self.cache[sha] = self.find(sha)
        return self.cache[sha]

    def find(self, sha):
        p, main = self.path, self.main_sha
        if yes_no(p, "merge-base", "--is-ancestor", sha, main):
            return f"merged: its commits are in {self.label}"
        if sha in self.merged_heads:
            return f"merged: its pull request into {self.label} was merged at this exact commit"
        rc, base, _ = try_git(p, "merge-base", main, sha)
        base = base.strip()
        if rc != 0 or not base:
            return None
        if not git(p, "rev-list", "--merges", "-n1", f"{main}..{sha}").strip():
            marks = git(p, "cherry", main, sha).split("\n")
            marks = [m for m in marks if m]
            if marks and all(m.startswith("-") for m in marks):
                return f"rebased: every commit has the same patch in {self.label}"
        return self.squashed(sha, base)

    def squashed(self, sha, base):
        """Merging the branch into a commit that already has its changes gives that same commit back."""
        files = set(filter(None, git(self.path, "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", base, sha).split("\0")))
        if not files:
            return None
        if self.adds_nothing(self.main_sha, sha):
            return f"squashed: all of its changes are in {self.label}"
        # The default branch may have changed those files since. Try the commits that touch most of the same files.
        overlap = Counter()
        log = git(self.path, "log", "--first-parent", "--no-renames", "--name-only", "-z", "--format=%x01%H", f"{base}..{self.main_sha}")
        for entry in log.split("\x01")[1:]:
            commit, _, names = entry.partition("\0")
            n = len(files.intersection(x.lstrip("\n") for x in names.split("\0")))
            if n:
                overlap[commit.strip()] = n
        for commit, _ in overlap.most_common(MAX_SQUASH_CANDIDATES):
            if self.adds_nothing(commit, sha):
                return f"squashed: all of its changes were in {self.label} at {commit[:10]}"
        return None

    def adds_nothing(self, commit, sha):
        rc, so, _ = try_git(self.path, *self.no_drivers, "merge-tree", "--write-tree", "--no-messages", commit, sha, env=self.env)
        return rc == 0 and so.strip() == git(self.path, "rev-parse", commit + "^{tree}").strip()


# ---------- is it in use? ----------

def busy_folders():
    """Working folder of every running process, or None if that can't be checked."""
    if os.path.isdir("/proc/self"):
        found = set()
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                found.add(os.readlink(f"/proc/{pid}/cwd"))
            except OSError:
                pass
        return found
    _, so, _ = run(["lsof", "-w", "-d", "cwd", "-Fn"], timeout=120)
    return {os.path.realpath(l[1:]) for l in so.splitlines() if l.startswith("n/")} or None


def reflog_time(path):
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - 8192))
            last = f.read().strip().split(b"\n")[-1]
        return int(re.search(rb"> (\d+) [+-]\d{4}", last).group(1))
    except (OSError, AttributeError):
        return 0


def mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0


def days(seconds):
    return f"{seconds / 86400:.0f} days"


def precious_files(path):
    """Ignored files worth a warning, and nested git repos. Both are lost when the worktree is removed."""
    found, nested = [], []
    for name in git(path, "ls-files", "-z", "--others", "--ignored", "--exclude-standard").split("\0"):
        if not name or GENERATED.intersection(name.split("/")):
            continue
        if name.endswith("/"):  # git lists a repo inside the worktree as a folder
            nested.append(name)
        elif any(fnmatch.fnmatch(os.path.basename(name), g) for g in PRECIOUS):
            found.append(name)
    return found, nested


def hidden_changes(path):
    """Tracked files that git was told not to report as changed."""
    for entry in git(path, "ls-files", "-v", "-z").split("\0"):
        if entry and (entry[0].islower() or (entry[0] == "S" and os.path.lexists(os.path.join(path, entry[2:])))):
            return True
    return False


def size_kb(path):
    _, so, _ = run(["du", "-sk", path], timeout=900)
    return int(so.split()[0]) if so.split() else 0


# ---------- one repo ----------

class Repo:
    def __init__(self, git_dir, path, opts, tmp):
        self.git_dir, self.path, self.opts, self.tmp = git_dir, path, opts, tmp
        self.worktrees, self.local, self.remote, self.notes = [], [], [], []
        self.fetch_error = None

    def report(self):
        return {"repo": self.path, "git_dir": self.git_dir, "default_branch": getattr(self, "main", None),
                "fetch_ok": self.fetch_error is None, "notes": self.notes,
                "worktrees": self.worktrees, "local_branches": self.local, "remote_branches": self.remote}

    def scan(self, pool):
        try:
            self.scan_all(pool)
        except (GitError, ValueError) as ex:
            self.notes.append(f"scan stopped, nothing here is safe: {ex}")
            for item in self.worktrees + self.local + self.remote:
                item.update(verdict="keep", reason="the scan of this repo did not finish")
        return self.report()

    def scan_all(self, pool):
        listed = list_worktrees(self.path)
        self.path = listed[0]["worktree"]  # git always lists the main checkout first
        remotes = git(self.git_dir, "remote").split()
        self.fetch_error = fetch(self.git_dir, remotes)
        self.main = self.main_name = self.proof = None
        self.merged, self.opened = set(), set()
        blocked = None
        if self.fetch_error:
            blocked = "fetch failed, so nothing in this repo is safe"
            self.notes.append(f"{blocked} ({self.fetch_error})")
        else:
            self.main, self.main_name = default_branch(self.git_dir, remotes)
            if not self.main:
                blocked = "no default branch found"
                self.notes.append(blocked)
            else:
                self.merged, self.opened, note = pull_requests(self.git_dir, remotes, self.main_name)
                if note:
                    self.notes.append(note)
                self.proof = Proof(self.git_dir, self.main, self.merged, self.tmp)
        if not remotes:
            self.notes.append("no remote, compared with the local default branch")
        self.blocked = blocked

        self.paths = [os.path.realpath(w["worktree"]) for w in listed]
        self.worktrees = list(pool.map(lambda iw: self.judge(self.worktree, iw[1], iw[0]), enumerate(listed)))
        self.by_branch = {}
        for w in self.worktrees:
            for b in (w["branch"], w.pop("rebasing", None)):
                if b and (b not in self.by_branch or w["verdict"] == "keep"):
                    self.by_branch[b] = w
        self.local = list(pool.map(lambda r: self.judge(self.local_branch, r), self.refs("refs/heads/")))

        emails = {e.lower() for e in self.opts["emails"]}
        emails.add(try_git(self.git_dir, "config", "user.email")[1].strip().lower())
        emails.discard("")
        if remotes and not emails:
            self.notes.append("user.email is not set, so remote branches were not checked")
        kept_local = {b["branch"] for b in self.local if b["verdict"] == "keep"}
        for r in remotes:
            mine = [x for x in self.refs(f"refs/remotes/{r}/") if x[3].lower() in emails and x[0] != "HEAD"]
            self.remote += pool.map(lambda x: self.judge(self.remote_branch, x, r, kept_local), mine)

    def refs(self, prefix):
        """(name, sha, commit time, author email) of every branch under prefix."""
        fmt = "%(refname)%00%(objectname)%00%(committerdate:unix)%00%(authoremail:trim)%00%(symref)"
        rows = [l.split("\0") for l in git(self.git_dir, "for-each-ref", "--format=" + fmt, prefix).splitlines()]
        return [(r[0][len(prefix):], r[1], int(r[2] or 0), r[3]) for r in rows if not r[4]]

    def judge(self, check, *args):
        """check fills in the item and returns (verdict, reason). Any error means keep."""
        item = {"branch": None}
        try:
            item["verdict"], item["reason"] = check(item, *args)
        except (GitError, OSError) as ex:
            item.update(verdict="keep", reason=f"could not be checked ({ex})")
        return item

    def recent(self, when):
        return self.opts["now"] - when < self.opts["idle_days"] * 86400

    def worktree(self, item, w, index):
        path, branch = w["worktree"], w.get("branch", "")[len("refs/heads/"):] or None
        item.update(path=path, branch=branch, sha=w.get("HEAD"))
        if index == 0:
            item["main_checkout"] = True
            return "keep", "main checkout"
        if "locked" in w:
            return "keep", "locked"
        if not os.path.isdir(path):
            return "keep", "its folder is missing, git worktree prune clears the entry"
        own = git(path, "rev-parse", "--path-format=absolute", "--git-dir").strip()
        for name in ("rebase-merge", "rebase-apply"):
            try:
                with open(os.path.join(own, name, "head-name")) as f:
                    item["rebasing"] = f.read().strip()[len("refs/heads/"):]
            except OSError:
                pass
        if any(os.path.exists(os.path.join(own, n)) for n in IN_PROGRESS):
            return "keep", "a merge, rebase or similar is in progress"
        changes = git(path, "status", "--porcelain", "-z", "--untracked-files=normal", "--ignore-submodules=none")
        if changes:
            return "keep", "uncommitted changes"
        if hidden_changes(path):
            return "keep", "has files that git was told to skip, so changes could be hidden"
        real, busy = self.paths[index], self.opts["busy"]
        if busy is None:
            return "keep", "could not check whether a process is running inside"
        if any(inside(b, real) for b in busy):
            return "keep", "a process is running inside"
        used = max(mtime(path), mtime(os.path.join(own, "index")), mtime(os.path.join(own, "HEAD")),
                   reflog_time(os.path.join(own, "logs", "HEAD")))
        if self.recent(used):
            return "keep", "used recently"
        if self.blocked:
            return "keep", self.blocked
        if branch and self.protected(branch):
            return "keep", "default or protected branch"
        if branch in self.opened:
            return "keep", "an open pull request uses its branch"
        if not branch and not git(self.git_dir, "for-each-ref", "--count=1", "--contains", w["HEAD"], "refs/heads", "refs/remotes").strip():
            return "keep", "detached, and no branch has its commit"
        proof = self.proof(w["HEAD"])
        if not proof:
            return "keep", f"not proven to be in {self.main_name}"
        if os.path.isdir(os.path.join(own, "modules")):
            return "keep", "has submodules"
        if any(p != real and inside(p, real) for p in self.paths):
            return "keep", "another worktree is inside it"
        ignored, nested = precious_files(path)
        if nested:
            return "keep", f"another git repo is inside it ({nested[0]})"
        item.update(kb=size_kb(path), ignored_files=ignored)
        return "safe", f"{proof}, unused for {days(self.opts['now'] - used)}"

    def protected(self, name):
        return name == self.main_name or any(fnmatch.fnmatch(name, g) for g in PROTECTED + self.opts["protected"])

    def branch_verdict(self, name, sha):
        if self.blocked:
            return "keep", self.blocked
        if self.protected(name):
            return "keep", "default or protected branch"
        if name in self.opened:
            return "keep", "an open pull request uses it"
        proof = self.proof(sha)
        return ("safe", proof) if proof else ("keep", f"not proven to be in {self.main_name}")

    def local_branch(self, item, ref):
        name, sha, when, _ = ref
        item.update(branch=name, sha=sha)
        w = self.by_branch.get(name)
        if w and w["verdict"] == "keep":
            return "keep", "checked out in a worktree that stays"
        if self.recent(reflog_time(os.path.join(self.git_dir, "logs", "refs", "heads", name)) or when):
            return "keep", "used recently"
        if w:
            item["worktree"] = w["path"]  # must be removed first
        return self.branch_verdict(name, sha)

    def remote_branch(self, item, ref, remote, kept_local):
        name, sha, when, _ = ref
        item.update(branch=name, remote=remote, sha=sha)
        if self.recent(when):
            return "keep", "used recently"
        verdict, reason = self.branch_verdict(name, sha)
        if verdict == "safe" and name in kept_local:
            return "keep", "the local branch with this name stays"
        return verdict, reason


# ---------- report ----------

KINDS = [("worktrees", "worktree"), ("local_branches", "local branch"), ("remote_branches", "remote branch")]


def label(kind, item):
    if kind == "worktrees":
        return f"{item['path']} ({item['branch'] or 'detached'})"
    return f"{item['remote']}/{item['branch']}" if kind == "remote_branches" else item["branch"]


def gigabytes(kb):
    return f"{kb * 1024 / 1e9:.1f} GB"


def summarize(report):
    """Number the safe items, add the totals, and return the text."""
    safe, kept, n = [], [], 0
    totals = {"repos": len(report["repos"]), "fetch_failed": sum(not r["fetch_ok"] for r in report["repos"]), "safe_kb": 0}
    for kind, _ in KINDS:
        totals[kind] = {"safe": 0, "total": 0}
    for repo in report["repos"]:
        safe_here, kept_here = [], Counter()
        for kind, word in KINDS:
            for item in repo[kind]:
                if item.get("main_checkout"):
                    continue
                totals[kind]["total"] += 1
                if item["verdict"] != "safe":
                    kept_here[f"{word}: {item['reason']}"] += 1
                    continue
                n += 1
                item["id"] = n
                totals[kind]["safe"] += 1
                totals["safe_kb"] += item.get("kb", 0)
                size = f", {gigabytes(item['kb'])}" if "kb" in item else ""
                safe_here.append(f"  {n}. {word} {label(kind, item)}{size}\n     {item['reason']}")
                if item.get("ignored_files"):
                    safe_here.append("     WILL BE LOST (ignored by git): " + ", ".join(item["ignored_files"]))
        if safe_here:
            safe += [repo["repo"], *safe_here, ""]
        if kept_here or repo["notes"]:
            kept += [repo["repo"], *(f"  note: {x}" for x in repo["notes"]), *(f"  {c} x {k}" for k, c in kept_here.most_common()), ""]
    report["totals"] = totals
    t = totals
    head = ["Git cleanup scan. Report only, nothing was deleted.",
            f"{t['repos']} repos, {t['fetch_failed']} with a failed fetch.",
            f"Safe to delete: {t['worktrees']['safe']} of {t['worktrees']['total']} worktrees (about {gigabytes(t['safe_kb'])}), "
            f"{t['local_branches']['safe']} of {t['local_branches']['total']} local branches, "
            f"{t['remote_branches']['safe']} of {t['remote_branches']['total']} remote branches that are yours.", ""]
    notes = [f"note: {x}" for x in report["notes"]]
    return "\n".join(head + notes + ["SAFE TO DELETE", ""] + (safe or ["nothing", ""]) + ["KEPT", ""] + (kept or ["nothing"])) + "\n"


def load_config():
    try:
        with open(os.path.expanduser(CONFIG)) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def main():
    ap = argparse.ArgumentParser(description="Find git worktrees and branches whose code is already merged. Report only.")
    ap.add_argument("roots", nargs="*", metavar="FOLDER", help="folders with git repos (default: roots in " + CONFIG + ")")
    ap.add_argument("--idle-days", type=float, help="keep anything used in the last N days (default 2)")
    ap.add_argument("--json", metavar="FILE", help="also write the full report, with every commit SHA")
    args = ap.parse_args()
    try:
        cfg = load_config()
    except ValueError as ex:
        sys.exit(f"{CONFIG} is not valid JSON: {ex}")
    roots = args.roots or cfg.get("roots")
    if not roots:
        ap.error(f"name a folder, or set roots in {CONFIG}")
    opts = {"idle_days": args.idle_days if args.idle_days is not None else cfg.get("idle_days", 2),
            "emails": cfg.get("emails", []), "protected": cfg.get("protected", []),
            "busy": busy_folders(), "now": time.time()}
    repos, notes = find_repos(roots)
    with tempfile.TemporaryDirectory(prefix="git-cleanup-") as tmp, \
            ThreadPoolExecutor(4) as outer, ThreadPoolExecutor(8) as inner:
        scans = [outer.submit(Repo(d, p, opts, tmp).scan, inner) for d, p in sorted(repos.items(), key=lambda x: x[1])]
        results = []
        for i, s in enumerate(scans, 1):
            results.append(s.result())
            print(f"[{i}/{len(scans)}] {results[-1]['repo']}", file=sys.stderr, flush=True)
    report = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "roots": roots, "idle_days": opts["idle_days"],
              "notes": notes, "repos": results}
    text = summarize(report)
    if args.json:
        with open(os.path.expanduser(args.json), "w", encoding="utf-8", errors="surrogateescape") as f:
            json.dump(report, f, indent=1)
    sys.stdout.reconfigure(errors="replace")
    print(text, end="")


if __name__ == "__main__":
    main()
