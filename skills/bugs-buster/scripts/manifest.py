#!/usr/bin/env python3
"""Run manifest for the bugs-buster skill. Python 3.9+, standard library only.

One JSON file per run (<run-dir>/manifest.json) holds every bug, attempt, check,
review, pull request and temporary resource, so a run survives context
compaction and restarts. The script also enforces the rules that agents tend to
skip under pressure:

  - no fix starts without a proven root cause and file:line evidence,
  - two fixes never edit the same file at the same time,
  - checks and reviews count only on the exact commit they ran on,
  - the agent that wrote a fix cannot be the one that approves it,
  - retries are capped, then the bug is parked for a person,
  - no pull request before the gate and the combined check pass.

It never runs git, never calls a network service and never merges anything.
Only the orchestrator should call it.
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

CLASSIFICATIONS = ("bug", "needs_decision", "needs_repro", "to_implement", "duplicate", "already_fixed")
PRIORITIES = ("P0", "P1", "P2", "P3")
CHECKS = ("fails_before_fix", "regression_test", "scoped_checks")
VERDICTS = ("PASS", "CHANGES", "BLOCK")
IN_FLIGHT = ("running", "failed", "submitted", "changes_requested", "passed")
HAS_PR = ("pr_open", "to_check")
CLOSED = ("to_check", "parked", "needs_decision", "needs_repro", "to_implement", "duplicate", "already_fixed")
MAX_INFRA_RETRIES = 2
EVIDENCE = re.compile(r"^[^\s:]+:\d+")


def die(message):
    raise SystemExit(f"ERROR: {message}")


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def split_list(raw):
    return [part.strip() for part in (raw or "").split(",") if part.strip()]


def norm_path(path):
    return posixpath.normpath(path.strip().replace("\\", "/"))


# --- storage ---------------------------------------------------------------


def manifest_path(args):
    if not args.run_dir:
        die("pass --run-dir or set BUGS_BUSTER_RUN")
    return Path(args.run_dir).expanduser().resolve() / "manifest.json"


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)


def load(args):
    path = manifest_path(args)
    if not path.exists():
        die(f"no manifest at {path} (run init first)")
    return json.loads(path.read_text(encoding="utf-8"))


def save(args, data):
    data["updated_at"] = now()
    write_text(manifest_path(args), json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def get_bug(data, bug_id):
    if bug_id not in data["bugs"]:
        die(f"unknown bug {bug_id!r}")
    return data["bugs"][bug_id]


def need_status(bug, *allowed):
    if bug["status"] not in allowed:
        die(f"bug {bug['id']} is {bug['status']}; expected {' or '.join(allowed)}")


def emit(**fields):
    print(json.dumps({"ok": True, **fields}, indent=2, ensure_ascii=False))


# --- intake, triage, investigation -----------------------------------------


def cmd_init(args):
    path = manifest_path(args)
    if path.exists():
        die(f"manifest already exists at {path}; use status to resume it")
    data = {
        "schema": "bugs-buster/1",
        "repo": str(Path(args.repo).expanduser().resolve()),
        "base": args.base,
        "source": args.source,
        "tracker": args.tracker.strip().lower(),
        "created_at": now(),
        "bugs": {},
        "combined_checks": [],
        "resources": {},
    }
    save(args, data)
    emit(manifest=str(path))


def cmd_add_bug(args):
    data = load(args)
    if args.id in data["bugs"]:
        die(f"bug {args.id!r} already exists")
    data["bugs"][args.id] = {
        "id": args.id,
        "title": args.title,
        "report_text": args.report_text,
        "source_url": args.source_url,
        "classification": "untriaged",
        "status": "open",
        "priority": args.priority,
        "tier": args.tier,
        "area": args.area,
        "duplicate_of": None,
        "decision": None,
        "root_cause": None,
        "evidence": [],
        "touch_files": [],
        "related_tests": [],
        "repro": None,
        "lane": None,
        "approval": None,
        "branch": None,
        "attempts": [],
        "next_action": None,
        "ref": None,
        "checks": [],
        "waived": {},
        "reviews": [],
        "pr_url": None,
        "fix_evidence": None,
        "park_reason": None,
    }
    save(args, data)
    emit(bug=args.id)


def classify(bug, args):
    bug["classification"] = args.classification
    for field in ("priority", "tier", "area", "duplicate_of"):
        if getattr(args, field, None):
            bug[field] = getattr(args, field)
    if args.classification == "needs_decision":
        if not args.decision_prompt:
            die("needs_decision needs --decision-prompt with the options and your recommendation")
        bug["decision"] = {"prompt": args.decision_prompt, "choice": None, "by": None}
    if args.classification == "duplicate" and not bug["duplicate_of"]:
        die("duplicate needs --duplicate-of")
    if args.classification == "bug":
        bug["status"] = "investigated" if bug["root_cause"] else "open"
    else:
        bug["status"] = args.classification


def cmd_triage(args):
    data = load(args)
    bug = get_bug(data, args.id)
    if bug["attempts"]:
        die(f"bug {args.id} already has a fix attempt; park it instead")
    classify(bug, args)
    save(args, data)
    emit(bug=args.id, status=bug["status"])


def cmd_investigate(args):
    """Record a proven root cause. Without proof, triage the bug as needs_repro."""
    data = load(args)
    bug = get_bug(data, args.id)
    if bug["attempts"]:
        die(f"bug {args.id} already has a fix attempt")
    evidence = [item.strip() for item in args.evidence if item.strip()]
    if not any(EVIDENCE.match(item) for item in evidence):
        die("evidence needs at least one 'path/to/file:line reason' entry; without proof use triage --classification needs_repro")
    files = sorted({norm_path(p) for p in split_list(args.touch_files)})
    if not files:
        die("--touch-files must list the files the fix and its test will edit")
    bug.update(
        classification="bug",
        status="investigated",
        root_cause=args.root_cause.strip(),
        evidence=evidence,
        touch_files=files,
        related_tests=[norm_path(p) for p in split_list(args.related_tests)],
        repro={"steps": args.steps, "before": args.before, "after": args.after},
        tier=args.tier or bug["tier"],
    )
    save(args, data)
    emit(bug=args.id, touch_files=files, tier=bug["tier"])


def cmd_decide(args):
    data = load(args)
    bug = get_bug(data, args.id)
    need_status(bug, "needs_decision")
    bug["decision"].update(choice=args.choice, by=args.by)
    bug["classification"] = "bug"
    bug["status"] = "investigated" if bug["root_cause"] else "open"
    save(args, data)
    emit(bug=args.id, status=bug["status"], by=args.by)


# --- lanes -----------------------------------------------------------------


def cmd_plan_lanes(args):
    """Group bugs that share a file into one lane (union-find over touch_files).

    Lanes run in parallel. Bugs inside a lane run one at a time, and each later
    fix is stacked on the previous one, so two agents never edit the same file.
    Tier 3 and P0 bugs wait for approval. Safe to run again for later waves:
    bugs that already started keep their lane.
    """
    data = load(args)
    bugs = data["bugs"].values()
    not_ready = [b["id"] for b in bugs if b["classification"] in ("bug", "untriaged") and b["status"] == "open"]
    if not_ready:
        die(f"triage and investigate these first: {', '.join(sorted(not_ready))}")
    active = [b for b in bugs if b["status"] in ("investigated", "waiting_approval", "planned") + IN_FLIGHT + HAS_PR]

    parent = {b["id"]: b["id"] for b in active}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    owner = {}
    for bug in active:
        for path in bug["touch_files"]:
            if path in owner:
                parent[find(bug["id"])] = find(owner[path])
            else:
                owner[path] = bug["id"]

    groups = {}
    for bug in sorted(active, key=lambda b: (b["priority"], b["id"])):
        groups.setdefault(find(bug["id"]), []).append(bug)

    used = {b["lane"] for b in active if b["attempts"]}
    counter = 0
    lanes = {}
    for group in groups.values():
        lane = next((b["lane"] for b in group if b["attempts"]), None)
        while lane is None:
            counter += 1
            if f"lane-{counter:02d}" not in used:
                lane = f"lane-{counter:02d}"
        for bug in group:
            if bug["attempts"]:
                continue
            bug["lane"] = lane
            gated = bug["tier"] == 3 or bug["priority"] == "P0"
            bug["status"] = "waiting_approval" if gated and not bug["approval"] else "planned"
        lanes[lane] = [{"id": b["id"], "tier": b["tier"], "priority": b["priority"], "status": b["status"]} for b in group]
    save(args, data)
    emit(
        lanes=lanes,
        ready=[b["id"] for b in active if b["status"] == "planned" and not blockers(data, b)],
        waiting_for_approval=[b["id"] for b in active if b["status"] == "waiting_approval"],
    )


def cmd_approve(args):
    data = load(args)
    bug = get_bug(data, args.id)
    need_status(bug, "waiting_approval")
    bug["approval"] = {"by": args.by, "note": args.note}
    bug["status"] = "planned"
    save(args, data)
    emit(bug=args.id, by=args.by)


def blockers(data, bug):
    """Bugs in flight that share this bug's lane or any of its files."""
    files = set(bug["touch_files"])
    return sorted(
        other["id"]
        for other in data["bugs"].values()
        if other["id"] != bug["id"]
        and other["status"] in IN_FLIGHT
        and (other["lane"] == bug["lane"] or files & set(other["touch_files"]))
    )


def stack_base(data, bug):
    """Branch this fix starts from: the last open PR in its lane, or the base branch."""
    earlier = [
        other
        for other in data["bugs"].values()
        if other["id"] != bug["id"] and other["lane"] == bug["lane"] and other["status"] in HAS_PR
    ]
    if not earlier:
        return data["base"]
    return max(earlier, key=lambda other: other["pr_order"])["branch"]


# --- fix attempts and the escalation ladder --------------------------------


def cmd_start(args):
    data = load(args)
    bug = get_bug(data, args.id)
    need_status(bug, "planned", "failed", "changes_requested")
    blocking = blockers(data, bug)
    if blocking:
        die(f"bug {args.id} shares a lane or files with {', '.join(blocking)}; wait until their PRs are open")
    if bug["next_action"] == "fresh_agent" and args.agent in {
        a["agent"] for a in bug["attempts"] if a.get("failure") == "logic"
    }:
        die(f"agent {args.agent!r} already failed this bug; start a fresh agent, on another model if you have one")
    if args.agent in {r["agent"] for r in bug["reviews"]}:
        die(f"agent {args.agent!r} reviewed this bug; a reviewer cannot also write the fix")
    if not bug["branch"]:
        bug["base_branch"] = stack_base(data, bug)
        bug["branch"] = args.branch
    bug["attempts"].append({"n": len(bug["attempts"]) + 1, "agent": args.agent, "model": args.model, "started_at": now()})
    bug["status"] = "running"
    bug["next_action"] = None
    save(args, data)
    emit(bug=args.id, attempt=len(bug["attempts"]), branch=bug["branch"], branch_from=bug["base_branch"])


def cmd_fail(args):
    """Record a failed attempt and print the next step of the ladder."""
    data = load(args)
    bug = get_bug(data, args.id)
    need_status(bug, "running", "pr_open")
    bug["attempts"][-1].update(failure=args.type, signature=args.signature)
    count = sum(1 for a in bug["attempts"] if a.get("failure") == args.type)
    if args.type == "infra":
        step = "retry_same" if count <= MAX_INFRA_RETRIES else "park"
    elif args.type == "logic":
        step = {1: "retry_with_output", 2: "fresh_agent"}.get(count, "park")
    else:
        step = "park"
    if step == "park":
        bug["status"] = "parked"
        bug["park_reason"] = f"{args.type} failure #{count}: {args.signature}"
    else:
        bug["status"] = "failed"
    bug["next_action"] = None if step == "park" else step
    save(args, data)
    dead_ends = [f"attempt {a['n']} ({a['agent']}) [{a['failure']}] {a['signature']}" for a in bug["attempts"] if a.get("failure")]
    emit(bug=args.id, next=step, dead_ends=dead_ends)


def cmd_park(args):
    data = load(args)
    bug = get_bug(data, args.id)
    if bug["status"] in CLOSED:
        die(f"bug {args.id} is already {bug['status']}")
    bug["status"] = "parked"
    bug["park_reason"] = args.reason
    save(args, data)
    emit(bug=args.id, status="parked")


# --- gate: checks, review, combined check, pull request ---------------------


def cmd_submit(args):
    data = load(args)
    bug = get_bug(data, args.id)
    need_status(bug, "running")
    bug["ref"] = args.ref
    bug["attempts"][-1]["ref"] = args.ref
    bug["status"] = "submitted"
    save(args, data)
    emit(bug=args.id, ref=args.ref)


def cmd_check(args):
    data = load(args)
    bug = get_bug(data, args.id)
    if not bug["ref"]:
        die(f"bug {args.id} has no submitted commit")
    bug["checks"].append({"name": args.name, "ref": bug["ref"], "exit_code": args.exit_code, "cmd": args.cmd, "at": now()})
    save(args, data)
    emit(bug=args.id, check=args.name, ref=bug["ref"], counts_as="pass" if check_ok(args.name, args.exit_code) else "fail")


def check_ok(name, exit_code):
    # The new test must FAIL on the code without the fix, so a non-zero exit is the proof.
    return exit_code != 0 if name == "fails_before_fix" else exit_code == 0


def cmd_waive(args):
    data = load(args)
    bug = get_bug(data, args.id)
    names = ("regression_test", "fails_before_fix") if args.name == "regression_test" else (args.name,)
    for name in names:
        bug["waived"][name] = args.reason
    save(args, data)
    emit(bug=args.id, waived=list(names), reason=args.reason)


def cmd_review(args):
    data = load(args)
    bug = get_bug(data, args.id)
    need_status(bug, "submitted")
    if args.ref != bug["ref"]:
        die(f"stale review: {args.ref} is not the current commit {bug['ref']}")
    authors = {a["agent"] for a in bug["attempts"]}
    if args.agent in authors and not args.self_review:
        die("the author cannot review their own fix; use a separate agent (or --self-review if the harness has none)")
    if args.verdict == "PASS" and args.must_fix:
        die("PASS with must-fix items is contradictory; record CHANGES")
    if args.verdict == "CHANGES" and not args.must_fix:
        die("nits and pre-existing problems never send work back; record PASS")
    bug["reviews"].append(
        {
            "round": len(bug["reviews"]) + 1,
            "ref": args.ref,
            "agent": args.agent,
            "model": args.model,
            "self_review": args.self_review,
            "verdict": args.verdict,
            "must_fix": args.must_fix,
            "summary": args.summary,
            "at": now(),
        }
    )
    if args.verdict == "CHANGES":
        bug["status"] = "changes_requested"
    elif args.verdict == "BLOCK":
        bug["status"] = "parked"
        bug["park_reason"] = f"reviewer blocked it: {args.summary}"
    warnings = []
    if (bug["tier"] == 3 or bug["priority"] == "P0") and args.model and args.model == bug["attempts"][-1]["model"]:
        warnings.append("same model wrote and reviewed a high-risk fix; use a different model or provider if you have one")
    save(args, data)
    emit(bug=args.id, round=len(bug["reviews"]), status=bug["status"], warnings=warnings)


def gate_reasons(bug):
    reasons = []
    if not bug["ref"]:
        return ["no submitted commit"]
    for name in CHECKS:
        if name in bug["waived"]:
            continue
        results = [c for c in bug["checks"] if c["name"] == name and c["ref"] == bug["ref"]]
        if not results:
            reasons.append(f"{name}: no result on {bug['ref']}")
        elif not check_ok(name, results[-1]["exit_code"]):
            reasons.append(f"{name}: failed on {bug['ref']} (exit {results[-1]['exit_code']})")
    last = bug["reviews"][-1] if bug["reviews"] else None
    if not last or last["ref"] != bug["ref"]:
        reasons.append(f"review: no review of {bug['ref']}")
    elif last["verdict"] != "PASS":
        reasons.append(f"review: last verdict is {last['verdict']}")
    return reasons


def cmd_gate(args):
    data = load(args)
    bug = get_bug(data, args.id)
    need_status(bug, "submitted", "passed", *HAS_PR)
    reasons = gate_reasons(bug)
    if reasons:
        print(json.dumps({"ok": False, "bug": args.id, "reasons": reasons}, indent=2))
        sys.exit(1)
    if bug["status"] == "submitted":
        bug["status"] = "passed"
    save(args, data)
    emit(bug=args.id, status=bug["status"], ref=bug["ref"])


def cmd_combined(args):
    """Record the check of all passed fixes merged together in a throwaway worktree."""
    data = load(args)
    refs = {}
    for bug_id in split_list(args.ids):
        bug = get_bug(data, bug_id)
        need_status(bug, "passed", *HAS_PR)
        refs[bug_id] = bug["ref"]
    if not refs:
        die("--ids must list the bugs that were merged together")
    data["combined_checks"].append({"refs": refs, "exit_code": args.exit_code, "cmd": args.cmd, "at": now()})
    save(args, data)
    emit(refs=refs, counts_as="pass" if args.exit_code == 0 else "fail")


def cmd_pr(args):
    data = load(args)
    bug = get_bug(data, args.id)
    need_status(bug, "passed")
    covering = [c for c in data["combined_checks"] if c["refs"].get(args.id) == bug["ref"]]
    if not covering or covering[-1]["exit_code"] != 0:
        die(f"bug {args.id} needs a passing combined check on {bug['ref']} before its PR")
    taken = [b["id"] for b in data["bugs"].values() if b["pr_url"] == args.url and b["id"] != args.id]
    if taken:
        die(f"{args.url} already belongs to {taken[0]}; one PR per bug")
    bug["pr_url"] = args.url
    if "pr_order" not in bug:
        bug["pr_order"] = 1 + max(b.get("pr_order", 0) for b in data["bugs"].values())
    bug["status"] = "pr_open"
    save(args, data)
    emit(bug=args.id, pr=args.url)


# --- evidence, report, resources, audit -------------------------------------


def cmd_evidence(args):
    """Four parts: PR link, root cause, fix, how to verify. Recorded after the live check."""
    data = load(args)
    bug = get_bug(data, args.id)
    need_status(bug, *HAS_PR)
    bug["fix_evidence"] = {
        "pr": bug["pr_url"],
        "root_cause": args.root_cause,
        "fix": args.fix,
        "how_to_verify": args.how_to_verify,
        "observed": args.observed,
        "synced": args.synced,
    }
    bug["status"] = "to_check"
    save(args, data)
    emit(bug=args.id, status="to_check")


def markdown(data):
    bugs = sorted(data["bugs"].values(), key=lambda b: (b["priority"], b["id"]))
    lines = ["# Bug tracker", "", f"Base branch: `{data['base']}`. Updated: {data['updated_at']}", ""]
    lines += ["| ID | Priority | Tier | Status | Title | PR |", "|---|---|---|---|---|---|"]
    for bug in bugs:
        title = bug["title"].replace("|", "/")
        lines.append(f"| {bug['id']} | {bug['priority']} | {bug['tier']} | {bug['status']} | {title} | {bug['pr_url'] or ''} |")
    ready = [b for b in bugs if b["fix_evidence"]]
    if ready:
        lines += ["", "## Ready to check"]
    for bug in ready:
        ev = bug["fix_evidence"]
        lines += ["", f"### {bug['id']}: {bug['title']}", f"- **PR:** {ev['pr']}", f"- **Root cause:** {ev['root_cause']}"]
        lines += [f"- **Fix:** {ev['fix']}", f"- **How to verify:** {ev['how_to_verify']}"]
    waiting = [b for b in bugs if b["status"] in ("needs_decision", "parked", "needs_repro")]
    if waiting:
        lines += ["", "## Needs a person", ""]
    for bug in waiting:
        reason = bug["park_reason"] or (bug["decision"] or {}).get("prompt") or "needs a reliable way to reproduce it"
        lines.append(f"- **{bug['id']}** ({bug['status']}): {bug['title']}. {reason}")
    return "\n".join(lines) + "\n"


def cmd_report(args):
    data = load(args)
    path = Path(args.file).expanduser().resolve() if args.file else manifest_path(args).with_name("evidence-report.md")
    write_text(path, markdown({**data, "updated_at": now()}))
    if data["tracker"] == "markdown":
        for bug in data["bugs"].values():
            if bug["fix_evidence"]:
                bug["fix_evidence"]["synced"] = True
    save(args, data)
    emit(report=str(path))


def cmd_add_resource(args):
    data = load(args)
    data["resources"][args.id] = {"kind": args.kind, "location": args.location, "cleaned": False}
    save(args, data)
    emit(resource=args.id)


def cmd_clean_resource(args):
    data = load(args)
    if args.id not in data["resources"]:
        die(f"unknown resource {args.id!r}")
    data["resources"][args.id]["cleaned"] = True
    save(args, data)
    emit(resource=args.id, cleaned=True)


def cmd_audit(args):
    data = load(args)
    errors = []
    for bug in data["bugs"].values():
        if bug["status"] not in CLOSED:
            errors.append(f"{bug['id']} is still open ({bug['status']})")
        if bug["status"] == "to_check":
            errors += [f"{bug['id']} gate no longer holds: {r}" for r in gate_reasons(bug)]
            if data["tracker"] not in ("none", "file") and not bug["fix_evidence"]["synced"]:
                errors.append(f"{bug['id']} evidence is not in the tracker yet")
    errors += [f"resource {rid} not cleaned ({r['kind']} at {r['location']})" for rid, r in data["resources"].items() if not r["cleaned"]]
    bugs = data["bugs"].values()
    result = {
        "ok": not errors,
        "errors": errors,
        "ready_to_check": [{"bug": b["id"], "pr": b["pr_url"]} for b in bugs if b["status"] == "to_check"],
        "needs_a_person": [{"bug": b["id"], "status": b["status"], "reason": b["park_reason"]} for b in bugs if b["status"] in ("parked", "needs_decision", "needs_repro")],
        "defaults_taken": [b["id"] for b in bugs if "default" in ((b["approval"] or {}).get("by"), (b["decision"] or {}).get("by"))],
        "self_reviewed": [b["id"] for b in bugs if b["reviews"] and b["reviews"][-1]["self_review"]],
        "waived_checks": {b["id"]: b["waived"] for b in bugs if b["waived"]},
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if errors:
        sys.exit(1)


def next_step(data, bug):
    status = bug["status"]
    if status == "planned":
        blocking = blockers(data, bug)
        return f"wait for {', '.join(blocking)}" if blocking else "start a fixer"
    return {
        "open": "triage and investigate",
        "investigated": "plan-lanes",
        "waiting_approval": "approve",
        "running": "wait for the fixer, then submit or fail",
        "failed": bug["next_action"],
        "submitted": "; ".join(gate_reasons(bug)) or "gate",
        "changes_requested": "same fixer fixes the must-fix list, then submit",
        "passed": "combined check, then open the PR",
        "pr_open": "live check, then evidence",
    }.get(status, "nothing")


def cmd_status(args):
    data = load(args)
    print(f"Repo: {data['repo']} | base: {data['base']} | tracker: {data['tracker']}")
    for bug in data["bugs"].values():
        print(f"- {bug['id']} [{bug['priority']} tier {bug['tier']}] {bug['status']} | lane {bug['lane'] or '-'} | next: {next_step(data, bug)}")
    dirty = [rid for rid, r in data["resources"].items() if not r["cleaned"]]
    print(f"Resources to clean: {', '.join(dirty) or 'none'}")


# --- command line -----------------------------------------------------------


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, func, *required, **optional):
        cmd = sub.add_parser(name)
        cmd.add_argument("--run-dir", default=os.environ.get("BUGS_BUSTER_RUN"))
        for flag in required:
            cmd.add_argument(f"--{flag}", required=True)
        for flag, default in optional.items():
            cmd.add_argument(f"--{flag.replace('_', '-')}", default=default)
        cmd.set_defaults(func=func)
        return cmd

    add("init", cmd_init, "source", repo=".", base="main", tracker="none")
    c = add("add-bug", cmd_add_bug, "id", "title", report_text="", source_url="", area="general")
    c.add_argument("--priority", choices=PRIORITIES, default="P2")
    c.add_argument("--tier", type=int, choices=(1, 2, 3), default=2)
    c = add("triage", cmd_triage, "id", area=None, duplicate_of=None, decision_prompt=None)
    c.add_argument("--classification", choices=CLASSIFICATIONS, required=True)
    c.add_argument("--priority", choices=PRIORITIES)
    c.add_argument("--tier", type=int, choices=(1, 2, 3))
    c = add("investigate", cmd_investigate, "id", "root-cause", "touch-files", "before", "after", steps="", related_tests="")
    c.add_argument("--evidence", action="append", required=True, help="'path/to/file:line reason'; repeat for more")
    c.add_argument("--tier", type=int, choices=(1, 2, 3))
    c = add("decide", cmd_decide, "id", "choice")
    c.add_argument("--by", choices=("owner", "default"), default="owner")
    add("plan-lanes", cmd_plan_lanes)
    c = add("approve", cmd_approve, "id", note="")
    c.add_argument("--by", choices=("owner", "default"), default="owner")
    add("start", cmd_start, "id", "agent", "branch", model="")
    c = add("fail", cmd_fail, "id", "signature")
    c.add_argument("--type", choices=("infra", "logic", "scope"), required=True)
    add("park", cmd_park, "id", "reason")
    add("submit", cmd_submit, "id", "ref")
    c = add("check", cmd_check, "id", "cmd")
    c.add_argument("--name", choices=CHECKS, required=True)
    c.add_argument("--exit-code", type=int, required=True)
    c = add("waive", cmd_waive, "id", "reason")
    c.add_argument("--name", choices=CHECKS, required=True)
    c = add("review", cmd_review, "id", "ref", "agent", model="", summary="")
    c.add_argument("--verdict", choices=VERDICTS, required=True)
    c.add_argument("--must-fix", type=int, default=0)
    c.add_argument("--self-review", action="store_true")
    add("gate", cmd_gate, "id")
    c = add("combined", cmd_combined, "ids", "cmd")
    c.add_argument("--exit-code", type=int, required=True)
    add("pr", cmd_pr, "id", "url")
    c = add("evidence", cmd_evidence, "id", "root-cause", "fix", "how-to-verify", "observed")
    c.add_argument("--synced", action="store_true", help="the evidence is already posted in the tracker")
    add("report", cmd_report, file=None)
    add("add-resource", cmd_add_resource, "id", "kind", "location")
    add("clean-resource", cmd_clean_resource, "id")
    add("status", cmd_status)
    add("audit", cmd_audit)
    return parser


def main():
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
