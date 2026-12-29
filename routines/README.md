# Run a skill every night

A routine runs a prompt on a schedule. Set it up once, and the work is waiting for you in the morning.

The examples use [bugs-buster-compact](../skills/bugs-buster-compact/SKILL.md). For any other skill, swap in its name.

## 1. Pick where it runs

- **Your own computer.** Free and already set up, but it must stay on and awake at night.
- **An always-on machine** (a cloud VM or a home mini PC). Keeps your tools and logins and runs with your laptop closed, but you maintain it.
- **A hosted cloud runner** (Claude Code cloud routines, GitHub Actions). No machine to maintain, but each run starts fresh, so the skill must be committed to your repo and access set up there.

Then follow the one section below that matches your tool.

## 2. T3 Code

This is how I run my routines. T3 Code calls them scheduled tasks.

1. Choose the machine: your computer or an always-on one. To add an always-on machine, see [Run agents from your phone](../guides/t3-phone-setup.md).
2. On that machine, [install the skill](../README.md#use-a-skill) and make sure your agent can push branches, open PRs and read your tracker.
3. Open a T3 Code thread in your project on that machine and tell the agent:

   ```text
   Create a routine that runs the bugs-buster-compact skill every night at 00:00, in a new thread each time.
   ```

4. Open **Settings > Scheduled tasks** to check it. There you can also edit, pause, resume, run now or delete it. You can create the task there by hand too.

Keep the "in a new thread each time" part. Without it, a routine created from a thread in the same project keeps posting into that thread. In Settings, the matching option is **New thread each run**.

Recurring schedules use the time zone of the machine they run on, and cloud machines are often on UTC. Ask the agent to check it and adjust the hour.

Docs: [T3 Code scheduled tasks](https://t3.codes/docs/project-settings#scheduled-tasks-and-webhooks).

## 3. Claude Code in the cloud

Claude Code calls these scheduled tasks (formerly routines). They run on Anthropic's cloud, so your computer can be off.

You need:

- A Pro, Max, Ultra, Team or Enterprise plan. On Team and Enterprise, an owner can turn the feature off. It is in research preview.
- Your GitHub repo connected to Claude Code ([how to connect](https://code.claude.com/docs/en/claude-code-on-the-web#github-authentication-options)).
- The skill committed to your default branch at `.claude/skills/bugs-buster-compact/SKILL.md`. A copy in `~/.claude/skills/` on your computer is not available in the cloud.

**From the terminal.** In your project, run this in Claude Code, signed in with your claude.ai account:

```text
/schedule every night at 00:00 in this repository, run the bugs-buster-compact skill from .claude/skills/bugs-buster-compact/SKILL.md. Open one PR per bug and never merge.
```

Claude asks about the schedule, repository and prompt, then saves the task.

**From the web.**

1. Go to [claude.ai/code/routines](https://claude.ai/code/routines) and click **New task**.
2. Name the task and paste this prompt:

   ```text
   Run the bugs-buster-compact skill from .claude/skills/bugs-buster-compact/SKILL.md in this repository. Follow it exactly, open one PR per bug, and never merge.
   ```

3. Under **Trigger**, choose **Schedule** and set it to daily at 00:00. Preset schedules use your local time.
4. Under **Repository**, select your repo. If you don't see it, look in **Advanced settings > General**.
5. Keep only the connectors the task needs. If your bugs live outside GitHub, include your tracker's connector.
6. Click **Create**, then **Run now** to test it.

Docs: [Claude Code scheduled tasks](https://code.claude.com/docs/en/routines).

## 4. GitHub Actions

This runs the skill on a GitHub-hosted runner with the [Claude Code Action](https://github.com/anthropics/claude-code-action). You need admin access to the repo.

1. Install the [Claude GitHub App](https://github.com/apps/claude) on the repo.
2. Add a repository secret named `ANTHROPIC_API_KEY` with your Claude API key ([how to add a secret](https://docs.github.com/en/actions/security-guides/using-secrets-in-github-actions)).
3. Commit the skill to `.claude/skills/bugs-buster-compact/SKILL.md`.
4. Add this file as `.github/workflows/bugs-buster.yml`:

```yaml
name: Bugs Buster

on:
  schedule:
    - cron: '0 22 * * *' # 22:00 UTC every day. Change it to your midnight.
  workflow_dispatch:

jobs:
  bugs-buster:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    permissions:
      contents: write
      pull-requests: write
      issues: read
      id-token: write # Required by the Claude GitHub App
    steps:
      - uses: actions/checkout@v6
        with:
          fetch-depth: 0

      # Install your project's dependencies here, so tests can run.

      - uses: anthropics/claude-code-action@v1
        with:
          anthropic_api_key: ${{ secrets.ANTHROPIC_API_KEY }}
          prompt: "/bugs-buster-compact Use the gh CLI to read issues and open PRs."
          claude_args: >-
            --allowedTools "Bash(git fetch:*),Bash(git checkout:*),Bash(git switch:*),Bash(git add:*),Bash(git commit:*),Bash(git push:*),Bash(gh issue list:*),Bash(gh issue view:*),Bash(gh pr list:*),Bash(gh pr view:*),Bash(gh pr create:*)"
```

5. Commit both files to the default branch. Scheduled workflows only run from there.
6. In the **Actions** tab, open **Bugs Buster** and click **Run workflow** to test it.

Notes:

- **Time zone.** GitHub cron is in UTC by default. `0 22 * * *` is midnight at UTC+2. For midnight at UTC-5, use `0 5 * * *`. Runs can start late.
- **Tools.** The action runs in auto mode, where a safety check decides on commands you did not list, such as your test command. If a command is denied, add it to `--allowedTools`, for example `Bash(npm test)`.
- **Subscription instead of an API key.** Run `claude setup-token`, save the result as the secret `CLAUDE_CODE_OAUTH_TOKEN`, and replace the key line with `claude_code_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}`.
- **Another tracker.** This example assumes GitHub Issues. For any other tracker, give the job access to it and adjust the prompt.
- **Public repos.** Anyone can open an issue, and the agent reads it in a job that can push to your repo. Limit the skill to issues you labeled. GitHub also turns off schedules in public repos after 60 days without activity.

Docs: [Claude Code GitHub Actions](https://code.claude.com/docs/en/github-actions), [action inputs](https://github.com/anthropics/claude-code-action/blob/main/docs/usage.md#inputs), [GitHub schedule syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

## 5. Other options

**Grok Build (formerly Cursor).** Create an automation with `/automate` in a local agent session or under Automations. Pick a daily schedule, select your repo (scheduled automations default to none) and put the skill's instructions in the prompt. It can open PRs. [Docs](https://docs.grok.com/build/agents-window/cloud-agent/automations).

**Codex (ChatGPT desktop app).** In a Codex chat, ask for a standalone scheduled task that runs `$bugs-buster-compact` every night in a new worktree. The computer must stay on with the app running, and the sandbox must allow the commands that push and open PRs. [Docs](https://learn.chatgpt.com/docs/automations).

**Plain cron on an always-on machine.** Sign in to Claude Code and `gh` as the user that owns the crontab, install the skill, then add this with `crontab -e`. It runs at 00:00 in the machine's time zone. [Docs](https://code.claude.com/docs/en/headless).

```bash
0 0 * * * cd /path/to/your/project && /full/path/to/claude -p "/bugs-buster-compact" --permission-mode auto >> "$HOME/bugs-buster.log" 2>&1
```

Find the path with `which claude`. Cron has a short `PATH`, so add a `PATH=...` line above it if your tools are not found.

## 6. Before the first night

- **Run it once by hand and watch.** Check that it reads your bugs, runs your tests and opens a PR. Then trigger the routine itself once, to catch missing logins or permissions.
- **Protect your main branch.** Require a reviewed PR before anything lands, with a rule the agent's access cannot bypass ([GitHub rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)).
- **Know the limits.** bugs-buster-compact never merges. It stops when its open PRs reach your limit (1 by default), so they don't pile up. Reviewing, merging and closing them is up to you. With the default of 1, handle the PR from your test run or the first night will wait.
