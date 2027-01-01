# agentic-skills

Skills, prompts and guides for getting real work out of AI agents. Each one stands on its own: copy it, run it, and check the result.

## What's inside

| Skills | What it does |
|---|---|
| [bugs-buster](skills/bugs-buster/SKILL.md) | Takes a board of bugs and opens one PR per bug, with a proven root cause, a failing test first, and a separate agent reviewing each fix. |
| [bugs-buster-compact](skills/bugs-buster-compact/SKILL.md) | Fixes a few small bugs per run (configurable). Made for a nightly routine. |

| Prompts | What it does |
|---|---|
| [2027 financial plan](prompts/2027-financial-plan.md) | Turns a year of data from your real accounts into a plan with charts, sources and questions for your advisers. |

| Guides | What it does |
|---|---|
| [Run agents from your phone](guides/t3-phone-setup.md) | Sets up T3 Code on your computer, your phone and an always-on machine. |
| [AI and your financial data](guides/ai-financial-privacy.md) | 3 levels of privacy, from the fastest to the safest. |
| [Remove the AI look from your UI](guides/ui-anti-slop.md) | 6 rules, each with a weak request and a better one. |

| Routines | What it does |
|---|---|
| [Run a skill every night](routines/README.md) | Step-by-step setup for a nightly routine in T3 Code, Claude Code cloud routines, GitHub Actions or cron. |
| [Weekly session scan](routines/weekly-session-scan/README.md) | Finds the tool calls your agents keep repeating, and proposes scripts that do them in one command. You pick, it builds. |
| [Git cleanup](routines/git-cleanup/README.md) | Finds worktrees and branches whose code is already merged, squash merges included. You approve, it backs up and deletes. |

More will be added over time.

## Set it up with your agent

The fastest way is to paste this prompt into your agent (Claude Code, Codex, or any coding agent, e.g. in T3 Code). It will install the skill and adapt it to your project.

```text
Install the bugs-buster-compact skill from https://github.com/arielpollack/agentic-skills and adapt it to my project. Take everything you can from the repo yourself (base branch, test, typecheck and lint commands). Ask me only these, one at a time:

1. Where do my bugs live?
2. How big can a bug be for you to take it on?
3. How many bugs per run?
4. How many open Bug buster PRs at most before you stop and wait for me?
5. Where should the nightly routine run: my computer, an always-on machine, or a cloud runner?

Keep the core rules as they are: failing test before the fix, one PR per bug, never merge.
Then save the adapted skill in this project and run it once while I watch.
Finally, make it a routine that runs every night at 00:00, following routines/README.md in that repo for the tool I use.
```

## Make it a routine

A skill only runs when someone starts it. To have it run every night on its own, follow [Run a skill every night](routines/README.md). It has step-by-step setup for T3 Code, Claude Code cloud routines, GitHub Actions and cron.

## Use a prompt

Open the file, copy the block, and paste it into your agent. Each file says what you need first.

## Use a skill

Get the files:

```bash
git clone https://github.com/arielpollack/agentic-skills
cd agentic-skills
```

Then copy the skill's folder to where your agent looks for skills:

| Agent | All your projects | One project |
|---|---|---|
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |
| Codex | `~/.agents/skills/` | `.agents/skills/` |

For example, for Claude Code:

```bash
mkdir -p ~/.claude/skills
cp -R skills/bugs-buster-compact ~/.claude/skills/
```

T3 Code runs the agents you already have, so install the skill for the agent you use in it.

Then ask for it by name: "run the bugs-buster-compact skill".

No skills folder? Paste the text of `SKILL.md` into your agent. This works best with the compact version, which is a single file.

## Bugs Buster: full or compact?

| | Full | Compact |
|---|---|---|
| Best for | Clearing a board, harder bugs | A few small bugs every night |
| Agents | Investigators, fixers and separate reviewers | One agent with a self-review checklist |
| Tokens | A lot | Few |
| Asks you questions | Yes, for risky fixes and product decisions | Never, it skips and tells you why |

Both write a failing test before the fix, open one PR per bug, and never merge. You review everything.

## Before you run it

An agent with a terminal can do whatever its user can. Protect your main branch, give the agent only the access it needs, and try one run while you watch.

## Author

Made by [@arielplk](https://x.com/arielplk). Follow along on X for new skills, prompts and guides.

## License

[MIT](LICENSE)
