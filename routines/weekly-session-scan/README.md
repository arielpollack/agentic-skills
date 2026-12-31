# Weekly session scan

Once a week, your agent looks at what repeated in your sessions and proposes what to turn into a script, a hook or a skill. You answer with numbers, and it builds only those. The next week it checks whether the repetition really dropped.

## Why

Agents don't remember last week. They run the same steps in the same order, hit the same error, and wait for the same build by checking it over and over. You repeat yourself too: the same rule, in session after session.

All of it is written down. Claude Code, Codex and Gemini CLI keep a log of every session on your computer. But the logs are far too big for an agent to read, and an agent that skims them will guess.

So the work is split:

- **[scan.py](scan.py) counts.** It streams the logs, usually takes seconds, and prints a page of numbers. No AI, no network, nothing to install beyond Python 3.9.
- **[PROMPT.md](PROMPT.md) decides.** Your agent reads that page, finds the cause, checks what already exists, and proposes at most 5 fixes.

For example, imagine an agent that keeps fetching a page, reading it, and then following its links, always in that order. That is three calls every time. The scan would show the run, and the fix could be one script that takes the address and returns the text.

## Set it up

**What you need:** a coding agent on the computer where your sessions run, and Python 3.9 or later. A cloud routine won't work, because it can't see the logs on your computer.

Paste this into your agent on that computer:

```text
Set up the weekly session scan from https://github.com/arielpollack/agentic-skills/tree/main/routines/weekly-session-scan on this machine.

1. Read README.md, PROMPT.md and scan.py from that folder. Check that scan.py only reads local files and makes no network calls, and tell me in one line what it does.
2. Copy scan.py and PROMPT.md to ~/.session-scan/.
3. Ask me these, one at a time:
   - Which day and time should it run?
   - Which projects should it scan, or all of them?
   If I name projects, add --projects "a,b" to the report command in ~/.session-scan/PROMPT.md. Take everything else from this machine.
4. Create a weekly routine on this machine, in a new thread or session each run, with this prompt: "Read ~/.session-scan/PROMPT.md and follow it exactly." If a routine like this already exists, tell me instead of adding another.
5. Run it once now while I watch. Build nothing until I answer with numbers.
```

### Or by hand

```bash
git clone https://github.com/arielpollack/agentic-skills
mkdir -p -m 700 ~/.session-scan
cp agentic-skills/routines/weekly-session-scan/{scan.py,PROMPT.md} ~/.session-scan/
python3 ~/.session-scan/scan.py report
```

Then schedule this prompt once a week, with one of the options below:

```text
Read ~/.session-scan/PROMPT.md and follow it exactly.
```

**T3 Code.** Open a thread on the machine where your sessions run and ask:

```text
Create a routine that runs every Sunday at 09:00, in a new thread each time, with this prompt: Read ~/.session-scan/PROMPT.md and follow it exactly.
```

Check it under **Settings > Scheduled tasks**. The time zone is the machine's. [Docs](https://t3.codes/docs/project-settings#scheduled-tasks-and-webhooks).

**Claude Code desktop app.** In the **Code** tab, click **Scheduled**, then create a new **local** task: turn on **Only on this computer**, or choose **Local** if you are asked. Paste the prompt, pick a folder, and set the schedule to **Weekly**. It runs only while the app is open and the computer is awake. If you miss a run, one catch-up run starts when the app opens again. [Docs](https://code.claude.com/docs/en/desktop-scheduled-tasks).

**Codex (ChatGPT desktop app).** Ask in a Codex chat for a weekly scheduled task with the same prompt, on this computer. The computer must be on with the app running, and the sandbox must allow reading the log folders and writing to `~/.session-scan`. [Docs](https://learn.chatgpt.com/docs/automations).

**Cron.** This writes the proposals to a file. To answer, open your agent, paste them and say which numbers you want.

```bash
0 9 * * 0 cd "$HOME" && /full/path/to/claude -p "Read ~/.session-scan/PROMPT.md and follow it exactly." --permission-mode auto >> "$HOME/.session-scan/proposals.log" 2>&1
```

Run the routine once while you watch, so you can approve the permissions it needs. Otherwise the first scheduled run may stop and wait for you.

## What it finds

| Finding | Counted when | Usually becomes |
|---|---|---|
| Repeated runs of steps | The same 3 to 12 tool calls in a row, in 3+ sessions | A script |
| Chained commands | The same 3+ commands joined in one call, in 3+ sessions | A script |
| Long commands typed again | A command of 60+ characters, in 3+ sessions or 12+ times | A short command or a config entry |
| Polling | The same command 4+ times with no edit in between | A wait-until script |
| Processes killed by hand | The same process or port, in 3+ sessions | A restart or cleanup command |
| Repeated instructions | You wrote nearly the same sentence in 3+ sessions | A hook, or a line in `CLAUDE.md` or `AGENTS.md` |
| Repeated long prompts | The same long message in 3+ sessions | A skill |
| Repeated subagent briefs | 5+ nearly the same, across 3+ sessions | A saved brief or a skill |
| Repeated failures | The same error from the same tool, in 3+ sessions | A fix, or a line that prevents it |
| Unused skills | Installed, but never ran | Removal, after a few weeks |

Some details that keep the numbers honest:

- A run made only of ordinary reading and editing is not a finding. That is just coding.
- A short run inside a longer one is dropped when both are about as common.
- Subagents count with the session that started them. A resumed or forked session doesn't count its old messages twice.
- Messages that agents send each other don't count as your instructions. Neither do scheduled prompts or text a tool adds.
- Every finding says when it was last seen. Findings that come mostly from one routine or one long session are marked, and so is a routine that stopped.
- A command is reduced to its name and subcommand (`git push`, `npm run test`) before it is compared.

## Commands

```bash
python3 ~/.session-scan/scan.py report              # since the last finished run, or 7 days the first time
python3 ~/.session-scan/scan.py report --days 30    # a wider look, good for the first run (a minute or two on a busy machine)
python3 ~/.session-scan/scan.py show ID             # where one finding happens, with example commands
python3 ~/.session-scan/scan.py done                # close the run, so the next one starts after it
python3 ~/.session-scan/scan.py decide ID rejected --note "why"
python3 ~/.session-scan/scan.py decide ID built --uses NAME
python3 ~/.session-scan/scan.py decide ID reopen    # suggest it again
python3 ~/.session-scan/scan.py decisions
```

`report --projects "a,b"` scans only sessions whose folder path contains one of the names.

### Did it help?

When something is built, `decide ID built` saves how common the repetition was. Every later report compares it with now, as a share of all sessions, and counts how many sessions used the new tool. A build that nobody uses usually needs one line in your agents' instructions, not more code.

### More than one computer

Your laptop and your always-on machine repeat different things. Save the counts on one and add them on the other:

```bash
python3 ~/.session-scan/scan.py report --days 7 --export counts.json    # on the other machine
python3 ~/.session-scan/scan.py report --merge counts.json              # where the routine runs
```

Copy the file yourself, for example with `scp`. It holds redacted counts and short texts, not logs, but treat it as private.

## Privacy

- The script reads local files, writes only to `~/.session-scan` (it makes the folder and its files readable only by you), and makes no network calls. `grep import scan.py` shows everything it uses.
- Keys, tokens, passwords, emails, IP addresses, web address parameters and your home folder name are replaced before anything is printed or saved. No filter catches everything, so look at the first report before you share it.
- The report does go to the model your agent uses, like everything else in a session. It contains short commands, project folder names, error lines, and sentences you wrote more than once.

## Good to know

- **The first week is noisy.** Reject what you don't care about once, and it stays hidden.
- **Log formats change.** If a report suddenly shows 0 sessions for an agent you use, the format probably changed. Take the latest `scan.py`.
- **Claude Code deletes old sessions**, after 30 days by default. A weekly run is well inside that.
- **To remove it,** delete the routine and the `~/.session-scan` folder. What you built stays.

To run the tests: `python3 -B test_scan.py`. They use made-up logs in a temp folder.
