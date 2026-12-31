#!/usr/bin/env python3
"""Find the work your coding agents, and you, keep repeating.

Reads the session logs that Claude Code, Codex and Gemini CLI already keep on this
machine and prints compact counts. No AI, no network, no dependencies (Python 3.9+).

  scan.py report                 everything since the last finished run (first run: 7 days)
  scan.py report --days 30       a fixed window
  scan.py show ID                one finding in detail: where it happens and example commands
  scan.py done                   close the last report, so the next one starts after it
  scan.py decide ID STATUS       STATUS: rejected, covered, built or reopen
  scan.py decisions              list what was decided

State lives in ~/.session-scan (change it with SESSION_SCAN_HOME). Log text is redacted
before it is printed or saved.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

HOME = Path.home()
STATE = Path(os.environ.get("SESSION_SCAN_HOME") or HOME / ".session-scan")
DAY = 86400
AGENTS = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini"}
KINDS = {
    "sequence": "Repeated runs of steps (3+ sessions): one script or command could do them in one call",
    "chain": "The same commands chained by hand in one call (3+ sessions): a script",
    "retyped": "Long commands typed again and again: a short command, an alias or a config entry",
    "poll": "The same command 4+ times in a row with no edit in between: a wait-until script",
    "process": "Processes looked up and killed by hand (3+ sessions): a restart or cleanup command",
    "instruction": "Instructions you keep repeating (3+ sessions): a hook, or a line in your agent's instructions file",
    "prompt": "The same long prompt in 3+ sessions: a skill, if you paste it yourself (a routine's own prompt shows up here too)",
    "brief": "Near-identical subagent briefs (5+ across 3+ sessions): a saved brief or a skill",
    "failure": "The same failure (3+ sessions): fix the cause, or add one line that prevents it",
}
LIMITS = {"sequence": 12, "chain": 6, "retyped": 8, "poll": 8, "process": 6, "instruction": 12, "prompt": 5, "brief": 6, "failure": 10}

# ---------------------------------------------------------------- redaction

SECRET_WORD = r"(?:api[-_ ]?key|access[-_ ]?key|private[-_ ]?key|token|secret|passw(?:or)?d|passcode|passphrase|authorization|cookie|credentials?)"
REDACT = [
    (re.compile(r"-----BEGIN [^-]+-----.*?(?:-----END [^-]+-----|$)", re.S), "[redacted]"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[\w.~+/=-]{8,}"), r"\1 [redacted]"),
    (re.compile(r"(?i)([\w-]*" + SECRET_WORD + r"[\w-]*[\"']?\s*(?:=|:|\bis\b)\s*)(?:\"[^\"]*\"|'[^']*'|\S+)"), r"\1[redacted]"),
    (re.compile(r"(?i)(\b(?:key|pin|pwd|" + SECRET_WORD + r")\s+)(?=\S*\d)(?=\S*[A-Za-z])\S{6,}"), r"\1[redacted]"),
    (re.compile(r"(?i)(--?[\w-]*" + SECRET_WORD + r"[\w-]*\s+)(?!-)\S+"), r"\1[redacted]"),
    (re.compile(r"\b(?:sk|pk|rk|ghp|gho|ghu|ghs|ghr|github_pat|glpat|npm|xox[a-z]|hf|whsec|dop_v1)[-_][\w-]{8,}"), "[redacted]"),
    (re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{12,}|\bAIza[\w-]{20,}|\beyJ[\w-]{8,}(?:\.[\w-]*)*"), "[redacted]"),
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^\s/@\"']+@"), r"\1"),
    (re.compile(r"(\bhttps?://[^\s?#\"'<>)]+)[?#][^\s\"'<>)]*"), r"\1"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "[ip]"),
    (re.compile(r"(?:/Users|/home|[A-Za-z]:\\+Users)[/\\]+[^/\\\s\"':]+"), "~"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{12,}\b", re.I), "[id]"),
    (re.compile(r"(?<![\w/.-])(?=[\w+/=-]*\d)(?=[\w+/=-]*[A-Za-z])[\w+=-]{24,}"), "[id]"),
]


def redact(text):
    for pattern, to in REDACT:
        text = pattern.sub(to, text)
    return text


def flat(text, limit):
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def normal(text, limit=110, quotes=True):
    """A command or an error without the parts that change between runs."""
    text = redact(text[:2000])
    text = re.sub(r"\b([A-Za-z_]\w*)=(?:\"[^\"]*\"|'[^']*'|\$\([^)]*\)|[^\s;&|]*)", r"\1=…", text)
    if quotes:
        text = re.sub(r"\"(?:[^\"\\]|\\.)*\"|'[^']*'", '"…"', text)
    text = re.sub(r"(?<![\w:/])~?/(?:[^\s/;|&:\"'()]+/)+([^\s/;|&:\"'()]*)", r"…/\1", text)
    text = re.sub(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b", "[id]", text)
    text = re.sub(r"\d{2,}", "N", text)
    return flat(text, limit)


# ---------------------------------------------------------------- shell commands

SUBCOMMANDS = set("git gh glab bun bunx npm npx pnpm yarn deno docker kubectl helm terraform cargo go uv uvx pip poetry make just gcloud aws az fly vercel wrangler supabase brew systemctl python python3 node ruby perl swift xcrun adb".split())
SETUP = set("cd set export source . trap umask unset mkdir echo printf true false if then else elif fi for while until do done case esac { } ( ) [ [[ ! exit return local wait pushd popd".split())
PREFIX = set("sudo time env nohup exec command builtin".split())
# Ordinary reading and editing. A run made only of these is just coding.
ROUTINE = set("""Read Edit Write MultiEdit Grep Glob LS TodoWrite ToolSearch NotebookEdit apply_patch view_image update_plan write_stdin wait
read_file read_many_files list_directory glob grep_search write_file replace write_todos update_topic""".split()) | {
    "$ " + c for c in "cat sed awk ls grep rg head tail find fd wc nl jq sort uniq cut tr tee xargs rm cp mv touch chmod sleep pwd which test diff stat du file date basename dirname tree".split()
} | {"$ git " + c for c in "grep show log diff status blame branch rev-parse ls-files".split()} | {"$ inline script"}
EDITS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch", "write_file", "replace"}
SHELL = {"Bash", "exec_command", "shell", "local_shell", "run_shell_command"}
QUIET = {"$ grep", "$ rg", "$ diff", "$ test", "$ pgrep", "$ git grep", "$ git diff", "$ cmp", "$ which"}


def drop_heredocs(text):
    out, end = [], None
    for line in text.split("\n"):
        if end is not None:
            end = None if line.strip() == end else end
            continue
        out.append(line)
        m = re.search(r"<<-?\s*[\"']?(\w+)[\"']?", line)
        end = m.group(1) if m else None
    return "\n".join(out)


@lru_cache(5000)
def pipelines(text):
    """Split a shell command on && || ; & newline, and each part on |, respecting quotes and $( )."""
    out, stages, cur, quote, depth, i = [], [], "", "", 0, 0
    text = drop_heredocs(text).replace("\\\n", " ")

    def end(pipeline):
        nonlocal cur, stages
        if cur.strip():
            stages.append(cur.strip())
        cur = ""
        if pipeline:
            if stages:
                out.append(stages)
            stages = []

    while i < len(text):
        ch, nxt = text[i], text[i + 1 : i + 2]
        if ch == "\\" and quote != "'":
            cur += ch + nxt
            i += 1
        elif quote:
            quote = "" if ch == quote else quote
            cur += ch
        elif ch in "'\"`":
            quote = ch
            cur += ch
        elif depth or (ch == "$" and nxt == "("):
            depth += (ch == "(") - (ch == ")")
            if ch == "$" and nxt == "(":
                depth += 1
                cur += "$"
                i += 1
                ch = "("
            cur += ch
        elif ch in "\n;":
            end(True)
        elif ch in "&|" and nxt == ch:
            end(True)
            i += 1
        elif ch == "|":
            end(False)
        elif ch == "&" and nxt != ">" and text[i - 1 : i] != ">":
            end(True)
        else:
            cur += ch
        i += 1
    end(True)
    return out


def words_of(stage):
    words = [w.strip("\"'") for w in re.findall(r"\$\([^)]*\)|\"(?:[^\"\\]|\\.)*\"|'[^']*'|[^\s\"']+", stage)]
    while words and (re.match(r"^\w+=", words[0]) or words[0] in PREFIX or words[0] == "timeout"):
        first = words.pop(0)
        while first in ("timeout", "env", "sudo") and words and (words[0].startswith("-") or re.match(r"^[\d.]+[smh]?$", words[0])):
            if words.pop(0) in ("-u", "-k", "-s") and words:  # flags with a value
                words.pop(0)
    return words


@lru_cache(20000)
def head_of(stage):
    """The command and its subcommand ("git push", "npm run test"), never its arguments."""
    words = words_of(stage)
    if not words or re.search(r"[$(){}]", words[0]):  # a variable or a shell function, not a command
        return ""
    cmd = words[0].rstrip("/").split("/")[-1]
    rest = []
    if cmd in SUBCOMMANDS:
        skip = False
        for w in words[1:]:
            if skip:
                skip = False
            elif w in ("-C", "-c", "--prefix", "--cwd", "--filter", "-n", "--namespace", "--context") and cmd not in ("python", "python3", "node"):
                skip = True
            elif "$" in w:
                break
            elif not w.startswith("-"):
                rest.append(w.split("/")[-1])
                if w not in ("run", "exec", "x", "compose") and not (cmd in ("gh", "gcloud", "aws", "az") and len(rest) < 2):
                    break
    head = " ".join([cmd, *rest[:3]])
    head = re.sub(r"[^\w .:@+-]", "", redact(head) if len(head) > 12 else head).strip()[:48]
    return "" if re.search(r"\w{28,}|^\W*$|^\w$|^\w ", head) else head


@lru_cache(5000)
def shell_steps(text):
    """(the step this call counts as, all its command heads)."""
    lines = pipelines(text)
    first = next((p[0] for p in lines if words_of(p[0]) and words_of(p[0])[0] not in SETUP), "")
    if re.match(r"^(python3?|node|bun|deno|ruby|perl|osascript)\b", " ".join(words_of(first))) and re.search(r"<<|\s-(?:c|e|)(?:\s|$)|\s--eval\b", first):
        return "$ inline script", ["inline script"]
    heads = [h for h in (head_of(p[0]) for p in lines) if h and h.split()[0] not in SETUP]
    if not heads:
        return "", []
    # `cat notes && gh pr view` is about the pull request, not the cat.
    return "$ " + next((h for h in heads if "$ " + h not in ROUTINE), heads[0]), heads


def processes_of(text):
    """Processes a command looks up or kills, by name or port only."""
    out = []
    for stages in pipelines(text):
        words = words_of(stages[0])
        cmd = words[0].split("/")[-1] if words else ""
        label = ""
        if cmd in ("pkill", "killall", "pgrep", "pidof"):
            label = next((w for w in words[1:] if not w.startswith("-") and not w.isdigit()), "")
        elif cmd == "lsof":
            m = re.search(r":(\d{2,5})\b", " ".join(words))
            label = "port " + m.group(1) if m else ""
        elif cmd == "ps":
            grep = next((words_of(s) for s in stages[1:] if re.match(r"^(e?grep|rg)\b", s) and " -v" not in s), [])
            label = next((w for w in grep[1:] if not w.startswith("-")), "")
        elif cmd == "kill":
            m = re.search(r"(?:pgrep|pidof)\s+(?:-\w+\s+)*[\"']?([\w./-]+)|lsof[^)]*:(\d{2,5})", stages[0])
            label = (m.group(1) or "port " + m.group(2)) if m else ""
        if not label:
            continue
        label = label if label.startswith("port ") else re.sub(r"[^\w.@+ -]", "", redact(label.replace("[", "").replace("]", "")).split("|")[0].split("/")[-1])[:32]
        if len(label) > 1:
            kills = cmd in ("pkill", "killall", "kill") or any("xargs" in s and "kill" in s for s in stages[1:])
            out.append((label, kills))
    return out


# ---------------------------------------------------------------- what you typed

NOT_TYPED = re.compile(
    r"^(?:<|\[request interrupted|\[t3 code: |this session is being continued|base directory for this skill|caveat: the messages below|update on pull request|pull request #\d+ |heartbeat\b|user steering update|internal instruction|"
    r"\[[^\]\n]{0,60}\b(?:this message (?:came|was sent)|the agent|scheduled)\b|the preceding assistant response|note: the [\w ]{0,30}server restarted|"
    r"delegated task|scheduled (?:run|task|weekly|daily)|context handoff|you are (?:a|an|the)\b|act as (?:a|an|the) [\w -]{0,30}sub-?agent|# agents\.md instructions)", re.I)
# Tools that hand text to another agent. What they send can arrive in another session looking like a message you typed.
SENDS = re.compile(r"agent|task|delegate|spawn|launch|handoff|(?:send|post)_?(?:input|message|prompt)|thread_?send|sendmessage", re.I)
RELAY = 3600  # seconds between sending a message and it arriving
WRAPPED = re.compile(r"<([a-z][a-z0-9]*[_-][a-z0-9_-]+)(?:\s[^>]*)?>.*?</\1>", re.S)
ACK = set("yes yeah yep no nope ok okay go ahead do it continue please thanks thank you sure proceed try again next what now great good perfect nice cool done keep going more that this the all of them and it's looks lets let's so i is a to on hi hey hello".split())
STOP = set("the a an and or to of in on for with that this it is are be as at by from i you we my your me so if not do don't can".split())


def tokens(text):
    return frozenset(w for w in re.findall(r"[^\W_][\w'-]*", text.lower()) if w not in STOP and not w.isdigit())


def similar(a, b):
    return len(a & b) / (len(a | b) or 1)


def typed_text(text):
    text = WRAPPED.sub(" ", text)
    text = re.sub(r"```.*?(?:```|$)", " ", text, flags=re.S)
    text = re.sub(r"\[(?:Image|Pasted text|Attached|assistant[- ]quote)[^\]]*\](?:\([^)]*\))?", " ", text)
    return "" if NOT_TYPED.match(text.strip()) else text.strip()


def sentences(text):
    for part in re.split(r"\n+|(?<=[.!?])\s+", text):
        part = part.strip(" \t-*•>#").strip()
        words = part.split()
        if 2 <= len(words) <= 40 and not part.endswith(":") and not re.match(r"^[`$/{<|]|^https?:|^\d+[.)]?$", part) and not all(w.strip(",.!?").lower() in ACK for w in words):
            yield flat(redact(part), 160)


def said_key(sentence):
    return " ".join(re.findall(r"[^\W_]+", sentence.lower()))


def strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from strings_in(v)


# ---------------------------------------------------------------- reading logs

def epoch(value):
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and isinstance(b.get("text"), str))
    return ""


MAX_LINE = 32 << 20


def typed_of(content):
    """A message without the parts a tool added: when there are several, a part that opens with a tag isn't yours."""
    parts = [text_of([b]) for b in content] if isinstance(content, list) else [text_of(content)]
    return "\n".join(p for p in parts if len(parts) == 1 or not re.match(r"\s*<[a-z][\w-]*[_-][\w-]*[\s>]", p))


def lines_with(path, needles):
    """Stream a log: most lines are skipped before any JSON is parsed, so huge files stay cheap."""
    try:
        with open(path, "rb") as f:
            while line := f.readline(MAX_LINE):
                if len(line) == MAX_LINE:  # embedded images, not work: skip to the next line
                    while line and not line.endswith(b"\n"):
                        line = f.readline(MAX_LINE)
                    continue
                # Gemini also rewrites its history in {"$patch": ...} lines. The turns are logged on their own too.
                if not line.startswith(b'{"$') and any(n in line for n in needles):
                    try:
                        o = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(o, dict):
                        yield o
    except OSError:
        return


BRIEF = re.compile(r"^(?:Agent|Task)$|delegate_task$|spawn_agent$")


def slim(name, args):
    """Only what gets counted: file contents and page text are never kept."""
    args = args if isinstance(args, dict) else {"input": str(args)}
    if name in SHELL:
        return {"command": shell_text(args)[:20000]}
    if BRIEF.search(name):
        return {"brief": max((v for v in args.values() if isinstance(v, str)), key=len, default="")[:2000]}
    return {k: str(args[k])[:300] for k in ("skill", "name", "file_path", "path") if k in args}


class Session:
    """What one session did, as counts and redacted text. This is all that is ever kept."""

    def __init__(self, agent, sid):
        self.agent, self.sid, self.cwd, self.at = agent, sid, "", 0.0
        self.streams, self.calls = [], []
        self.typed, self.sent, self.slash, self.opener = [], [], [], ""
        self.said, self.prompts = [], []
        self.failures = Counter()
        self.agent_started = self.is_scan = False

    def new_stream(self):
        self.calls = []
        self.streams.append(self.calls)

    def call(self, name, args, at):
        if SENDS.search(name) or (name in SHELL and re.search(r"\b(?:claude|codex|gemini)\b.*\s(?:-p|--print|exec)\s", shell_text(args)[:2000], re.S)):
            self.sent += [(said_key(x), at) for text in strings_in(args) for x in sentences(re.sub(r"[\"']", "\n", text) if name in SHELL else text)]
        self.calls.append((name, slim(name, args)))
        self.at = max(self.at, at)

    def user(self, text, at):
        # The first message, typed or not, tells a routine's sessions apart. Numbers and dates don't count, nor does a relay note in front.
        start = re.sub(r"^\[(?![^\]]*scheduled)[^\]]{40,}\]\s*", "", typed_text(text) or WRAPPED.sub(" ", text)).strip()
        self.opener = self.opener or start and hashlib.sha1(re.sub(r"\d+", "", flat(start, 200)).encode()).hexdigest()[:10]
        text = typed_text(text)
        if not text:
            return
        self.at = max(self.at, at)
        if not self.agent_started:
            self.typed.append((text, at))

    def keep_typed(self, sent):
        """Keep what you wrote. A message that another session's agent sent shortly before is that agent's, not yours."""
        for text, at in self.typed:
            lines = list(sentences(text))
            if lines and 2 * sum(any(-5 <= at - t <= RELAY and sid != self.sid for t, sid in sent.get(said_key(x), ())) for x in lines) >= len(lines):
                continue
            if len(text) > 500:
                self.prompts.append(flat(redact(text), 160))
            if len(text) <= 2000:
                self.said += [x for x in lines if x not in self.said]

    def failed(self, step, text, code=None):
        text = re.sub(r"^(?:<tool_use_error>|Error:\s*)?Exit code \d+\s*", "", re.sub(r"</?tool_use_error>", "", text).strip())
        if re.search(r"doesn't want to (?:proceed|take this action)|request interrupted|user rejected|permission to use", text[:400], re.I):
            return
        if text.startswith("{"):  # an API error: its message says more than its shape
            m = re.search(r'"(?:message|error|detail|reason)"\s*:\s*"((?:[^"\\]|\\.){3,})"', text)
            text = m.group(1) if m else text
        lines = [ln.strip() for ln in text.split("\n") if re.search(r"[A-Za-z]{3}", ln)]
        if not lines and (step in QUIET or code in (None, 1)):
            return
        bad = re.compile(r"error|fail|not found|no such|denied|cannot|can't|fatal|exception|timed? ?out|unexpected|invalid|refused|must ", re.I)
        at = next((i for i, ln in enumerate(lines) if bad.search(ln)), 0)
        line = lines[at] if lines else f"exit code {code}"
        if line.endswith(":"):  # "Validation errors:" says nothing without the line after it
            line = " ".join(lines[at : at + 2])
        self.failures[step + ": " + normal(line, 110, quotes=False)] += 1


def step_name(name, args):
    if name in SHELL:
        return shell_steps(shell_text(args))[0]
    m = re.match(r"^mcp__(.+?)__(.+)$", name)
    return f"{m.group(1)}:{m.group(2)}" if m else name


def shell_text(args):
    cmd = args.get("command", args.get("cmd", args.get("input", "")))
    if isinstance(cmd, list):
        return str(cmd[-1]) if len(cmd) == 3 and re.search(r"(?:sh|bash|zsh|fish)$", str(cmd[0])) else " ".join(map(str, cmd))
    if not isinstance(cmd, str):
        return ""
    m = re.match(r"""^\s*(?:/\S*/)?(?:ba|z)?sh\s+-l?c\s+(?:"((?:[^"\\]|\\.)*)"|'([^']*)')\s*$""", cmd, re.S)
    return (m.group(1) or m.group(2) or "").replace('\\"', '"') if m else cmd


def recent(files, since):
    out = []
    for f in files:
        try:
            st = f.stat()
        except OSError:
            continue
        if st.st_mtime >= since:
            out.append((st.st_mtime, f))
    return [f for _, f in sorted(out)]


def read_claude(since, until, seen):
    root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude") / "projects"
    parents = {}
    # Subagents work for the session that started them, so they count with it, as separate streams.
    files = recent(root.glob("*/*.jsonl"), since) + recent(root.glob("*/*/subagents/**/*.jsonl"), since)
    for f in files:
        sub = "subagents" in f.parts
        sid = f.parts[f.parts.index("subagents") - 1] if sub else f.stem
        s = parents.setdefault(sid, Session("claude", sid))
        s.new_stream()
        names = {}
        for o in lines_with(f, (b'"tool_use"', b'"is_error":true', b'"type":"user"')):
            kind, at = o.get("type"), epoch(o.get("timestamp"))
            if kind not in ("assistant", "user") or not since < at <= until:
                continue
            s.cwd = s.cwd or o.get("cwd") or ""
            s.agent_started = s.agent_started or str(o.get("entrypoint") or "").startswith("sdk-")  # started by a script, not in the app
            content = (o.get("message") or {}).get("content")
            blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
            if kind == "assistant":
                for b in blocks:
                    if b.get("type") == "tool_use" and b.get("name") and b.get("id") not in seen:
                        seen.add(b.get("id"))
                        names[b.get("id")] = (b["name"], b.get("input") or {})
                        s.call(b["name"], b.get("input") or {}, at)
                continue
            results = [b for b in blocks if b.get("type") == "tool_result"]
            for b in results:
                if b.get("is_error") and b.get("tool_use_id") in names:
                    s.failed(step_name(*names.pop(b["tool_use_id"])), text_of(b.get("content")))
            if results or sub or o.get("isMeta") or o.get("isSidechain") or o.get("isCompactSummary") or o.get("uuid") in seen:
                continue
            seen.add(o.get("uuid"))
            text = typed_of(content)
            s.slash += re.findall(r"<command-name>/?([\w:.-]+)</command-name>", text)
            if o.get("promptSource") != "system" and o.get("rowSource") not in ("harness", "hook", "recorded"):
                s.user(text, at)
    return list(parents.values())


JS_CALL = re.compile(r"tools\.(\w+)\(\s*(\{.*?\})?\s*\)", re.S)
JS_CMD = re.compile(r"\bcmd\s*:\s*(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|`[^`]*`)", re.S)


def read_codex(since, until, seen):
    root = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
    out = []
    for f in recent([*root.glob("sessions/**/rollout-*.jsonl"), *root.glob("archived_sessions/**/rollout-*.jsonl")], since):
        s = Session("codex", f.stem)
        executed, asked, names, meta, typed = [], [], {}, None, []
        for n, o in enumerate(lines_with(f, (b'"session_meta"', b'function_call', b'custom_tool_call', b'"CommandExecution"', b'"UserMessage"', b'"user_message"'))):
            p, at = o.get("payload"), epoch(o.get("timestamp"))
            if not isinstance(p, dict):
                continue
            if o.get("type") == "session_meta":
                if meta is None:  # a fork repeats its parent's header after its own
                    meta, s.cwd = p, p.get("cwd") or ""
                    s.agent_started = bool(p.get("parent_thread_id")) or "subagent" in str([p.get("source"), p.get("thread_source")]) or p.get("source") == "exec"
                continue
            if not since < at <= until:
                continue
            kind, item = p.get("type"), p.get("item") if isinstance(p.get("item"), dict) else {}
            if kind in ("function_call", "custom_tool_call") and p.get("name"):
                if p.get("call_id") in seen:
                    continue
                seen.add(p.get("call_id"))
                raw = str(p.get("input") or p.get("arguments") or "")
                if p["name"] == "exec":  # code mode: one call runs JavaScript that calls several tools
                    for m in JS_CALL.finditer(raw):
                        cmd = JS_CMD.search(m.group(2) or "")
                        asked.append((n, m.group(1), {"cmd": re.sub(r"\\([\"'])", r"\1", cmd.group(1)[1:-1]).replace("\\n", "\n")} if cmd else {"input": (m.group(2) or "").replace("\\n", "\n")}, at))
                    continue
                try:
                    args = json.loads(raw)
                except ValueError:
                    args = raw
                args = args if isinstance(args, dict) else {"input": raw}
                asked.append((n, p["name"], args, at))
                names[p.get("call_id")] = (p["name"], args)
            elif kind == "function_call_output" and p.get("call_id") in names:
                text = p.get("output") if isinstance(p.get("output"), str) else text_of(p.get("output"))
                m = re.search(r"exited with code (\d+)|\"exit_code\":\s*(\d+)", text[:600])
                code = int(m.group(1) or m.group(2)) if m else 0
                if code:
                    names[p["call_id"]] += (text.split("Output:", 1)[-1], code)
            elif item.get("type") == "CommandExecution" and item.get("id") not in seen:
                seen.add(item.get("id"))
                executed.append((n, "shell", {"command": item.get("command")}, at, item.get("exit_code"), item.get("aggregated_output") or ""))
            elif (kind == "user_message" or item.get("type") == "UserMessage") and not s.agent_started:
                text = p.get("message") if kind == "user_message" else typed_of(item.get("content"))
                key = item.get("id") or f"{flat(text or '', 200)}|{int(at)}"
                if text and key not in seen and flat(text, 200) not in typed[-1:]:
                    seen.add(key)
                    typed.append(flat(text, 200))
                    s.user(text, at)
        # A shell command can be logged twice, as asked and as executed. The executed record has the exit code.
        s.new_stream()
        for c in sorted([c[:4] for c in executed] + [c for c in asked if not executed or c[1] not in SHELL], key=lambda c: c[0]):
            s.call(*c[1:])
        for _, name, args, _, code, output in executed:
            if code:
                s.failed(step_name(name, args), output, code)
        if not executed:
            for name, args, *bad in names.values():
                if bad and name in SHELL:
                    s.failed(step_name(name, args), *bad)
        out.append(s)
    return out


def read_gemini(since, until, seen):
    out = []
    for f in recent((HOME / ".gemini" / "tmp").glob("*/chats/session-*.jsonl"), since):
        s, turns = Session("gemini", f.stem), {}
        s.new_stream()
        try:
            s.cwd = (f.parent.parent / ".project_root").read_text().strip()
        except OSError:
            pass
        for o in lines_with(f, (b'"toolCalls"', b'"type":"user"')):
            at = epoch(o.get("timestamp"))
            if not since < at <= until:
                continue
            if o.get("type") == "user" and o.get("id") not in seen:
                seen.add(o.get("id"))
                s.user(typed_of(o.get("content")), at)
            elif isinstance(o.get("toolCalls"), list):  # a turn is written again whenever a call changes status
                turns[o.get("id") or len(turns)] = (at, [(c["name"], slim(c["name"], c.get("args") or {})) for c in o["toolCalls"] if isinstance(c, dict) and c.get("name")])
        for at, calls in turns.values():
            for name, args in calls:
                s.call(name, args, at)
        out.append(s)
    return out


# ---------------------------------------------------------------- one session as counts

def summarize(s):
    steps, commands, chains, heads, briefs, fired, procs = [], {}, Counter(), Counter(), [], Counter(), {}
    for calls in s.streams:
        run, streak = [], Counter()
        for name, args in calls:
            text = shell_text(args) if name in SHELL else ""
            if re.search(r"session-scan[/\\]scan\.py[\"']?\s+(?:report|show|done|decide)", text):
                s.is_scan = True
            step = step_name(name, args)
            if name in EDITS:
                streak.clear()
            if text:
                _, all_heads = shell_steps(text)
                heads.update(all_heads)
                key = normal(re.sub(r"^\s*cd\s+\S+\s*(?:&&|;)\s*", "", drop_heredocs(text)))
                exact = hash(re.sub(r"\d+|\s+", " ", text))
                c = commands.setdefault(key, [0, 0, step])
                streak[exact] += 1
                c[0] += 1
                c[1] = max(c[1], streak[exact])
                useful = list(dict.fromkeys(all_heads))
                if len(useful) >= 3 and sum("$ " + h not in ROUTINE for h in useful) >= 2:
                    chains[" && ".join(useful[:6])] += 1
                for label, kills in processes_of(text):
                    p = procs.setdefault(label, [0, 0])
                    p[kills] += 1
                for skill in re.findall(r"skills/([\w.-]+)/SKILL\.md", text):
                    fired[skill] += 1
            else:
                heads[step] += 1
                if name in ("Skill", "activate_skill"):
                    fired[str(args.get("skill") or args.get("name") or "")] += 1
                m = re.search(r"skills/([\w.-]+)/SKILL\.md$", str(args.get("file_path") or args.get("path") or ""))
                if m:
                    fired[m.group(1)] += 1
                if BRIEF.search(name):
                    if len(args["brief"]) >= 80:
                        briefs.append(flat(redact(args["brief"]), 600))
            # A repeated step, or a two-step loop going round again, counts once.
            if not step or (run and step == run[-1][0]) or (len(run) >= 3 and step == run[-2][0] and run[-1][0] == run[-3][0]):
                continue
            run.append([step, normal(text, 90) if text else ""])
        if run:
            steps.append(run[:1500])
    fired.update(s.slash)
    return {
        "id": hashlib.sha1(s.sid.encode()).hexdigest()[:10], "agent": s.agent, "cwd": redact(s.cwd), "at": s.at, "opener": s.opener,
        "steps": steps, "commands": commands, "chains": chains, "heads": heads, "briefs": briefs[:40], "fired": fired, "procs": procs,
        "said": s.said[:300], "prompts": s.prompts[:50], "failures": s.failures,
    }


def project(s):
    parts = [p for p in re.split(r"[/\\]", s["cwd"]) if p]
    if "worktrees" in parts[:-1]:  # a worktree belongs to its repo
        return parts[parts.index("worktrees") + 1]
    return parts[-1] if parts else "?"


def collect(since, until, wanted, exclude):
    seen, out, skipped = set(), [], 0
    sessions = [s for read in (read_claude, read_codex, read_gemini) for s in read(since, until, seen)]
    sent = defaultdict(list)
    for s in sessions:
        for key, at in s.sent:
            sent[key].append((at, s.sid))
    for s in sessions:
        s.keep_typed(sent)
        if not (any(s.streams) or s.typed) or s.sid in exclude:
            continue
        if wanted and not any(w.lower() in s.cwd.lower() for w in wanted):
            continue
        row = summarize(s)
        if s.is_scan:
            skipped += 1
        else:
            out.append(row)
    return out, skipped


# ---------------------------------------------------------------- skills

def frontmatter(path):
    try:
        m = re.match(r"^---\r?\n(.*?)\r?\n---", path.read_text(errors="replace"), re.S)
    except OSError:
        return ""
    return m.group(1) if m else ""


def codex_disabled(root):
    """Skill paths and names that Codex's config.toml turns off. The last matching entry wins."""
    try:
        text = (root / "config.toml").read_text(errors="replace")
    except OSError:
        return {}
    state = {}
    for block in re.findall(r"^\[\[skills\.config\]\]\s*\n((?:(?!\s*\[).*\n?)*)", text, re.M):
        values = dict(re.findall(r"^\s*(path|name|enabled)\s*=\s*[\"']?([^\"'#\n]+)", block, re.M))
        for k in ("path", "name"):
            if k in values:
                state[os.path.realpath(values[k].strip()) if k == "path" else values[k].strip()] = values.get("enabled", "true").strip() == "false"
    return state


def installed_skills():
    """{name: {agents, chars}} for the skills each agent loads into every session."""
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME / ".claude")
    codex = Path(os.environ.get("CODEX_HOME") or HOME / ".codex")
    off, found = codex_disabled(codex), {}

    def add(root, agents, prefix=""):
        for f in sorted(root.glob("*/SKILL.md")) if root.is_dir() else []:
            head = frontmatter(f)
            name = (re.findall(r"^name:\s*[\"']?(.+?)[\"']?\s*$", head, re.M) or [f.parent.name])[0]
            active = [a for a in agents if not (a == "codex" and (off.get(os.path.realpath(f)) or off.get(name)))]
            if active:
                row = found.setdefault(prefix + f.parent.name, {"agents": [], "chars": len(head)})
                row["agents"] = sorted(set(row["agents"] + active))

    add(claude / "skills", ["claude"])
    add(codex / "skills", ["codex"])
    add(HOME / ".agents" / "skills", ["codex", "gemini"])
    add(HOME / ".gemini" / "skills", ["gemini"])
    try:
        plugins = json.loads((claude / "plugins" / "installed_plugins.json").read_text())["plugins"]
        enabled = json.loads((claude / "settings.json").read_text()).get("enabledPlugins", {})
        for pid, entry in plugins.items():
            entry = entry[0] if isinstance(entry, list) and entry else entry
            if enabled.get(pid) and isinstance(entry, dict) and entry.get("installPath"):
                add(Path(entry["installPath"]) / "skills", ["claude"], pid.split("@")[0] + ":")
    except (OSError, ValueError, KeyError, AttributeError):
        pass
    return found


# ---------------------------------------------------------------- grouping

ARROW = " > "


def group(sessions):
    """kind -> key -> {session index: runs}. Only step runs need 3 sessions here; the rest is cut later, in find()."""
    g = {k: defaultdict(Counter) for k in KINDS}
    common = None
    for n in range(3, 13):  # a run can only be common if both runs one step shorter are, which keeps memory small
        grams = defaultdict(Counter)
        for i, s in enumerate(sessions):
            for stream in s["steps"]:
                names, last = [st[0] for st in stream], {}
                for k in range(len(names) - n + 1):
                    gram = tuple(names[k : k + n])
                    if common is not None and (gram[1:] not in common or gram[:-1] not in common):
                        continue
                    if last.get(gram, -1) < k:  # overlapping copies count once
                        last[gram] = k + n - 1
                        grams[gram][i] += 1
        common = {gram: ids for gram, ids in grams.items() if len(ids) >= 3}
        for gram, ids in common.items():
            if len(set(gram)) >= 3 and len(set(gram) - ROUTINE) >= 2:
                g["sequence"][ARROW.join(gram)] = ids
    for i, s in enumerate(sessions):
        for key, (runs, streak, step) in s["commands"].items():
            if streak >= 4 and step not in ROUTINE:
                g["poll"][key][i] += streak
            if len(key) >= 60 and step not in ROUTINE:
                g["retyped"][key][i] += runs
        for key, runs in s["chains"].items():
            g["chain"][key][i] += runs
        for label, (looked, killed) in s["procs"].items():
            g["process"][label][i] += looked + killed
        for key, runs in s["failures"].items():
            g["failure"][key][i] += runs
    for kind, field, limit in (("instruction", "said", 0.6), ("prompt", "prompts", 0.6), ("brief", "briefs", 0.5)):
        cluster(sessions, field, limit, g[kind])
    return g


def cluster(sessions, field, limit, out):
    """Texts that share most of their words. An index by word keeps this fast on thousands of sentences."""
    reps, index = [], defaultdict(set)
    for i, s in enumerate(sessions):
        for text in s[field]:
            words = tokens(text)
            if not words:
                continue
            near = Counter(c for w in words for c in index[w])
            need = 1.0 if len(words) < 4 else limit
            hit = next((c for c, _ in near.most_common(20) if similar(reps[c][0], words) >= need), None)
            if hit is None:
                hit = len(reps)
                reps.append((words, text))
                for w in words:
                    index[w].add(hit)
            out[reps[hit][1]][i] += 1


def fid(kind, key):
    return kind[0:2].upper() + hashlib.sha1(f"{kind}|{key}".encode()).hexdigest()[:5]


def steps_of(key):
    return key.split(ARROW)


def overlap(a, b):
    a, b = set(steps_of(a)), set(steps_of(b))
    return len(a & b) / min(len(a), len(b))


def same_thing(kind, a, b):
    """Is finding `a` the same work as the decided finding `b`? Runs and wording shift a little from week to week."""
    if a == b:
        return True
    if kind == "sequence":
        return f"{ARROW}{a}{ARROW}" in f"{ARROW}{b}{ARROW}" or f"{ARROW}{b}{ARROW}" in f"{ARROW}{a}{ARROW}" or similar(set(steps_of(a)), set(steps_of(b))) >= 0.75
    if kind in ("instruction", "prompt", "brief"):
        return similar(tokens(a), tokens(b)) >= 0.6
    return False


def find(sessions, g, until):
    findings = []
    openers = Counter(s["opener"] for s in sessions if s["opener"])
    alive = defaultdict(float)
    for s in sessions:
        alive[s["opener"]] = max(alive[s["opener"]], s["at"])
    killed = {label for s in sessions for label, p in s["procs"].items() if p[1]}
    for kind, groups in g.items():
        rows = []
        for key, ids in groups.items():
            n, runs = len(ids), sum(ids.values())
            if kind == "poll":
                ok = n >= 2 or runs >= 8
            elif kind == "retyped":
                ok = (n >= 3 or runs >= 12) and key not in g["poll"]
            elif kind == "process":
                ok = n >= 3 and key in killed
            else:
                ok = n >= 3 and (kind != "brief" or runs >= 5)
            if ok:
                size = len(steps_of(key)) if kind == "sequence" else 2
                rows.append((n * (size - 1), runs, size, key, ids))
        if kind == "sequence":  # longest first: a shorter run inside a longer one that is nearly as common adds nothing
            keep = []
            for row in sorted(rows, key=lambda r: (-r[2], -len(r[4]))):
                if not any(f"{ARROW}{row[3]}{ARROW}" in f"{ARROW}{k[3]}{ARROW}" and len(k[4]) >= 0.8 * len(row[4]) for k in keep):
                    keep.append(row)
            rows = keep
        kept = []
        for row in sorted(rows, key=lambda r: (-r[0], -r[1], r[3])):
            if kind == "sequence" and any(overlap(row[3], k[3]) >= 0.8 and row[0] / (row[2] - 1) < 1.5 * k[0] / (k[2] - 1) for k in kept):
                continue
            kept.append(row)
            if len(kept) >= 40:
                break
        for _, runs, size, key, ids in kept:
            opener, times = Counter(sessions[i]["opener"] for i in ids if sessions[i]["opener"]).most_common(1)[0] if any(sessions[i]["opener"] for i in ids) else ("", 0)
            findings.append({
                "id": fid(kind, key), "kind": kind, "key": key, "seen": max(sessions[i]["at"] for i in ids), "sessions": len(ids), "runs": runs,
                "saves": runs * (size - 1) if kind == "sequence" else 0,
                "top": round(100 * max(ids.values()) / runs),
                "routine": times if openers[opener] >= 3 and times >= max(3, 0.6 * len(ids)) else 0,
                "verbatim": kind == "instruction" and len(key.split()) > 6 and all(key in sessions[i]["said"] for i in ids),
                "stopped": alive[opener] if times == len(ids) and openers[opener] >= 3 and until - alive[opener] > 2 * DAY else 0,
                "agents": Counter(sessions[i]["agent"] for i in ids),
                "projects": Counter(project(sessions[i]) for i in ids),
                "where": [[sessions[i]["agent"], project(sessions[i]), sessions[i]["at"], n] for i, n in ids.most_common(8)],
                "examples": examples(kind, key, [sessions[i] for i in list(ids)[:3]]),
            })
    return sorted(findings, key=lambda f: f["verbatim"])  # stable: only moves pasted lines after typed ones


def examples(kind, key, sessions):
    out = []
    want = steps_of(key)
    for s in sessions:
        if kind == "sequence":
            for stream in s["steps"]:
                k = next((k for k in range(len(stream) - len(want) + 1) if [st[0] for st in stream[k : k + len(want)]] == want), None)
                if k is not None:
                    out.append([st[1] or st[0] for st in stream[k : k + len(want)]])
                    break
        elif kind in ("instruction", "brief"):
            words = tokens(key)
            out += [t for t in s["said" if kind == "instruction" else "briefs"] if similar(words, tokens(t)) >= 0.5][:1]
    return out


# ---------------------------------------------------------------- state

def load(name, default):
    try:
        return json.loads((STATE / name).read_text())
    except (OSError, ValueError):
        return default


OURS = ("scan.py", "PROMPT.md", "README.md", "state.json", "decisions.json", "last-report.json", "proposals.log")


def tighten():
    """Only you can open the folder and its files, whatever the parent folder or the umask gave them."""
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    for path, mode in [(STATE, 0o700), *((STATE / name, 0o600) for name in OURS)]:
        try:
            if path.stat().st_mode & 0o077:
                path.chmod(mode)
        except OSError:
            pass


def write_private(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def day(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if ts else "?"


# ---------------------------------------------------------------- commands

def count(n, word):
    return f"{n} {word}" + ("" if n == 1 else "s")


def cmd_report(a):
    until = time.time()
    state = load("state.json", {"runs": []})
    last = state["runs"][-1] if state["runs"] else None
    since = until - a.days * DAY if a.days else max(last["through"], until - 35 * DAY) if last else until - 7 * DAY
    sessions, skipped = collect(since, until, [p.strip() for p in a.projects.split(",") if p.strip()], set(a.exclude))
    skills, machines = installed_skills(), 1
    if a.export:
        write_private(Path(a.export), {"since": since, "until": until, "sessions": sessions, "skills": skills})
        print(f"Saved the redacted counts of {len(sessions)} sessions to {a.export}. Copy it to the machine that runs the report and pass it with --merge.")
        return
    for path in a.merge:
        other = json.loads(Path(path).read_text())
        have = {s["id"] for s in sessions}
        sessions += [s for s in other["sessions"] if s["id"] not in have and s["at"] > since]
        for name, row in other["skills"].items():
            mine = skills.setdefault(name, row)
            mine["agents"] = sorted(set(mine["agents"]) | set(row["agents"]))
        machines += 1

    total, by_agent = len(sessions), Counter(s["agent"] for s in sessions)
    g = group(sessions)
    findings = find(sessions, g, until)
    decisions = load("decisions.json", [])
    hidden = [d for d in decisions if d["status"] != "reopen"]
    fired = Counter()
    for s in sessions:
        fired.update(s["fired"])
    used = set(fired) | {n.split(":")[-1] for n in fired}
    unused = [n for n in skills if n not in used and n.split(":")[-1] not in used and not any(d["kind"] == "skill" and d["key"] == n for d in hidden)]
    if total < 5:  # a quiet week says nothing about skills
        unused, skills = [], {}
    streaks = {}
    for n in unused:  # how many finished runs in a row it has been unused, this one included
        streaks[n] = 1
        for r in reversed(state["runs"]):
            if r["unused"] is None:
                continue
            if n not in r["unused"]:
                break
            streaks[n] += 1

    open_findings = [f for f in findings if not any(d["kind"] == f["kind"] and same_thing(f["kind"], f["key"], d["key"]) for d in hidden)]
    before = {f["id"]: f for f in last["findings"]} if last else {}
    out = [
        f"Session scan: {day(since)} to {day(until)}" + (" (since the last finished run)" if last and not a.days else ""),
        f"{total} sessions: " + (", ".join(f"{AGENTS[k]} {n}" for k, n in by_agent.most_common()) or "none")
        + (f", from {machines} machines" if machines > 1 else "") + (f". Left out {skipped} sessions that ran this scan" if skipped else ""),
    ]
    routine = Counter(s["opener"] for s in sessions if s["opener"]).most_common(1)
    if routine and routine[0][1] >= max(3, total * 0.2):
        out.append(f"Note: {routine[0][1]} of them start with the same prompt, probably one routine.")
    for kind, title in KINDS.items():
        rows = [f for f in open_findings if f["kind"] == kind]
        if not rows:
            continue
        out += ["", title]
        for f in rows[: LIMITS[kind]]:
            notes = [count(f["sessions"], "session"), count(f["runs"], "run"), f"last seen {day(f['seen'])[:10]}"]
            if f["saves"]:
                notes.append(f"~{f['saves']} calls saved")
            if f["top"] >= 50 and f["runs"] > f["sessions"]:
                notes.append(f"{f['top']}% in one session")
            if f["verbatim"]:
                notes.append("always word for word, so maybe pasted or added by a tool")
            if f["stopped"]:
                notes.append(f"STOPPED: all from one routine with no sessions since {day(f['stopped'])[:10]}")
            elif f["routine"]:
                notes.append(f"{f['routine']} from one routine")
            if len(by_agent) > 1:
                notes.append(" ".join(f"{AGENTS[k]} {n}" for k, n in f["agents"].most_common()))
            if last:
                old = before.get(f["id"])
                notes.append(f"last run {old['sessions']} of {last['sessions']} sessions" if old else "new")
            out.append(f"  {f['id']}  {f['key']}\n           {', '.join(notes)}")
        if len(rows) > LIMITS[kind]:
            out.append(f"  and {len(rows) - LIMITS[kind]} smaller ones")

    built = [d for d in decisions if d["status"] == "built"]
    if built:
        out += ["", "Past builds: did the repetition drop?"]
    for d in built:
        now = len(g[d["kind"]].get(d["key"], {})) if d["kind"] in g else 0
        if d["kind"] == "sequence":
            now = sum(any(f"{ARROW}{d['key']}{ARROW}" in ARROW + ARROW.join(st[0] for st in stream) + ARROW for stream in s["steps"]) for s in sessions)
        if d["kind"] in ("instruction", "prompt", "brief"):
            now = len({i for key, ids in g[d["kind"]].items() if same_thing(d["kind"], key, d["key"]) for i in ids})
        was, of = d["sessions"], d["of"]
        rate, old_rate = now / (total or 1), was / (of or 1)
        verdict = "gone" if not now else "dropped" if rate <= old_rate * 0.6 else "NOT dropped"
        if total < 10:
            verdict += ", but too few sessions to judge"
        uses = ""
        if d.get("uses"):
            n = sum(any(d["uses"] in (h, *h.split()) or d["uses"] in h.split(":") for h in [*s["heads"], *s["fired"]]) for s in sessions)
            uses = f"; {d['uses']} used in {n} sessions" + ("" if n else " (nobody uses it: do your agents know it exists?)")
        out.append(f"  {d['id']}  {flat(d['key'], 90)}\n           {verdict}: {was} of {of} sessions before, {now} of {total} now{uses}")

    if skills:
        chars = sum(skills[n]["chars"] for n in unused)
        out += ["", f"Installed skills that never ran: {len(unused)} of {len(skills)}" + (f" (about {chars // 1000 + 1}k characters of descriptions loaded into sessions)" if unused else "")]
        out += [f"  {fid('skill', n)}  {n} ({', '.join(AGENTS[x] for x in skills[n]['agents'])}), unused {count(streaks[n], 'run')} in a row" for n in sorted(unused, key=lambda n: (-streaks[n], n))[:25]]
        if len(unused) > 25:
            out.append(f"  and {len(unused) - 25} more")
    quiet = Counter(d["status"] for d in hidden)
    if quiet:
        out += ["", "Hidden because already decided: " + ", ".join(f"{n} {k}" for k, n in quiet.items())]
    out += ["", "Details: scan.py show ID. When the run is finished: scan.py done"]
    print("\n".join(out))

    for n in unused:
        findings.append({"id": fid("skill", n), "kind": "skill", "key": n, "sessions": 0, "runs": 0, "agents": skills[n]["agents"]})
    write_private(STATE / "last-report.json", {"through": until, "since": since, "sessions": total, "agents": by_agent, "unused": unused if total >= 5 else None, "findings": findings})


def last_report():
    r = load("last-report.json", None)
    if not r:
        sys.exit("No report yet. Run: scan.py report")
    return r


def finding(report, wanted):
    f = next((f for f in report["findings"] if f["id"].lower() == wanted.lower()), None)
    return f or sys.exit(f"No finding {wanted} in the last report.")


def cmd_show(a):
    f = finding(last_report(), a.id)
    print(f"{f['id']}  {f['kind']}\n{f['key']}")
    if f["kind"] == "skill":
        return
    print(f"{count(f['sessions'], 'session')}, {count(f['runs'], 'run')}. Projects: " + ", ".join(f"{p} {n}" for p, n in sorted(f["projects"].items(), key=lambda x: -x[1])[:8]))
    for agent, proj, at, runs in f["where"]:
        print(f"  {day(at)}  {AGENTS[agent]}  {proj}  {count(runs, 'run')}")
    for ex in f["examples"]:
        print("Example:\n  " + "\n  ".join(ex if isinstance(ex, list) else [ex]))


def cmd_done(_):
    r = last_report()
    state = load("state.json", {"runs": []})
    if state["runs"] and state["runs"][-1]["through"] >= r["through"]:
        sys.exit("The last report is already closed.")
    keep = [{k: f[k] for k in ("id", "kind", "sessions", "runs")} for f in r["findings"] if f["kind"] != "skill"]
    state["runs"] = [*state["runs"], {"through": r["through"], "since": r["since"], "sessions": r["sessions"], "unused": r["unused"], "findings": keep}][-26:]
    write_private(STATE / "state.json", state)
    print(f"Closed. The next report starts after {day(r['through'])}.")


def cmd_decide(a):
    decisions = load("decisions.json", [])
    old = next((d for d in decisions if d["id"].lower() == a.id.lower()), None)
    if old:
        base = old
    else:
        r = last_report()
        f = finding(r, a.id)
        base = {"id": f["id"], "kind": f["kind"], "key": f["key"], "sessions": f["sessions"], "of": r["sessions"]}
    row = {**base, "status": a.status, "note": flat(redact(a.note or base.get("note", "")), 300), "uses": a.uses or base.get("uses", ""), "at": day(time.time())}
    write_private(STATE / "decisions.json", [d for d in decisions if d is not old] + [row])
    print(f"{row['id']} is {a.status}: {flat(row['key'], 90)}")


def cmd_decisions(_):
    for d in load("decisions.json", []) or [None]:
        print(f"{d['id']}  {d['status']:<9} {d['at'][:10]}  {flat(d['key'], 80)}" + (f"\n           {d['note']}" if d["note"] else "") if d else "Nothing decided yet.")


def build_parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(required=True)
    r = sub.add_parser("report", help="count what repeated")
    r.add_argument("--days", type=float, help="look back this many days instead of since the last finished run")
    r.add_argument("--projects", default="", help="comma-separated: only sessions whose folder path contains one of these")
    r.add_argument("--exclude", action="append", default=[], help="a session id to leave out")
    r.add_argument("--export", help="save this machine's redacted counts to a file instead of reporting")
    r.add_argument("--merge", action="append", default=[], help="add a file that --export saved on another machine")
    r.set_defaults(func=cmd_report)
    s = sub.add_parser("show", help="one finding in detail")
    s.add_argument("id")
    s.set_defaults(func=cmd_show)
    sub.add_parser("done", help="close the last report").set_defaults(func=cmd_done)
    d = sub.add_parser("decide", help="record an answer, so it isn't proposed again")
    d.add_argument("id")
    d.add_argument("status", choices=["rejected", "covered", "built", "reopen"])
    d.add_argument("--note", help="why, in a few words")
    d.add_argument("--uses", help="built: the new command, script or skill name, to count whether it is used")
    d.set_defaults(func=cmd_decide)
    sub.add_parser("decisions", help="list past answers").set_defaults(func=cmd_decisions)
    return p


if __name__ == "__main__":
    args = build_parser().parse_args()
    tighten()
    args.func(args)
