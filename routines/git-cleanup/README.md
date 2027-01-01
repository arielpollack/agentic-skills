# Git cleanup

Finds worktrees and branches whose code is already merged, and shows you a numbered list. You answer with numbers, and your agent backs up and deletes only those.

## Why

Agents work best when each task has its own worktree and branch. Every worktree is another copy of the project, and they add up. Git can't tell you which ones are done either: after a squash or rebase merge, the branch still looks unmerged.

So the work is split:

- **[scan.py](scan.py) checks.** It looks for proof that the code is in the default branch. No AI, and it never deletes anything.
- **[PROMPT.md](PROMPT.md) acts.** Your agent shows you the list and waits. After you approve, it checks again, backs up, deletes, and scans once more to prove what changed.

## Set it up

**What you need:** a coding agent on the computer where your worktrees are, Python 3.9 or later, and git 2.38 or later. With the [GitHub CLI](https://cli.github.com) signed in, it checks pull requests too.

Paste this into your agent on that computer:

```text
Set up the git cleanup from https://github.com/arielpollack/agentic-skills/tree/main/routines/git-cleanup on this machine.

1. Read README.md, PROMPT.md and scan.py from that folder. Check that scan.py never deletes my worktrees, branches or files, and tell me in one line what it does.
2. Copy scan.py and PROMPT.md to ~/.git-cleanup/.
3. Ask me these, one at a time:
   - Which folders or repos should it cover?
   - How often should it run?
   Save the folders in ~/.git-cleanup/config.json, like {"roots": ["~/code"]}. Take everything else from this machine.
4. Create a routine on this machine, in a new thread or session each run, with this prompt: "Read ~/.git-cleanup/PROMPT.md and follow it exactly." If a routine like this already exists, tell me instead of adding another.
5. Run it once now while I watch, report only. Delete nothing until I answer with numbers.
```

### Or by hand

```bash
git clone https://github.com/arielpollack/agentic-skills
mkdir -p -m 700 ~/.git-cleanup
cp agentic-skills/routines/git-cleanup/{scan.py,PROMPT.md} ~/.git-cleanup/
echo '{"roots": ["~/code"]}' > ~/.git-cleanup/config.json    # your folders
python3 ~/.git-cleanup/scan.py
```

Then schedule this prompt, with one of the options below:

```text
Read ~/.git-cleanup/PROMPT.md and follow it exactly.
```

**T3 Code.** Open a thread on the machine where your worktrees are and ask for the schedule you want:

```text
Create a routine that runs every Sunday at 09:00, in a new thread each time, with this prompt: Read ~/.git-cleanup/PROMPT.md and follow it exactly.
```

Check it under **Settings > Scheduled tasks**. [Docs](https://t3.codes/docs/project-settings#scheduled-tasks-and-webhooks).

**Claude Code desktop app.** In the **Code** tab, click **Scheduled**, then create a new **local** task: turn on **Only on this computer**, or choose **Local** if you are asked. Paste the prompt, pick a folder, and set the schedule. It runs only while the app is open and the computer is awake. [Docs](https://code.claude.com/docs/en/desktop-scheduled-tasks).

A cloud routine won't work, because it can't see the worktrees on your computer.

## What counts as merged

One of these has to be true, compared with the remote's default branch right after a fetch:

| Proof | How it is checked |
|---|---|
| Normal merge | The commit is in the default branch |
| Rebase merge | Every commit has the same patch there (`git cherry`) |
| Squash merge | Merging the branch again would add nothing, now or at an earlier commit there (`git merge-tree`) |
| Pull request | It was merged into the default branch at exactly this commit |

## What it always keeps

- The main checkout, and default, release and other protected branches
- Uncommitted changes, locked worktrees, and a merge or rebase in progress
- Worktrees with a process running inside, and anything used in the last 2 days
- Branches with an open pull request
- A detached commit that no branch has
- Everything in a repo that could not be fetched
- Anything it could not prove or could not check

Only remote branches whose last commit you wrote are checked. Ignored files that an install won't bring back, like `.env` or a local database, are listed next to the worktree before you decide.

## Settings

`~/.git-cleanup/config.json`. Only `roots` is needed.

```json
{
  "roots": ["~/code", "~/work/one-repo"],
  "idle_days": 2,
  "emails": ["another-address-i-commit-with@example.com"],
  "protected": ["demo", "customer/*"]
}
```

## Good to know

- **The scan does run `git fetch --prune`**, so remote-tracking branches that are gone from the remote disappear locally too. It never touches your tags, even if git is set to prune them.
- **The size is an estimate.** Some file systems share space between copies, so you may get back less.
- **Backups stay** in `~/.git-cleanup/backups` until you delete them.
- **To remove it,** delete the routine. Check the backups before you delete the `~/.git-cleanup` folder.

To run the tests: `python3 -B test_scan.py`. They use throwaway repos in a temp folder.
