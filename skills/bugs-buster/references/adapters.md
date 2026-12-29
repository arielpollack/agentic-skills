# Adapters: trackers, harnesses and branches

## Find the tracker

Check in this order, and stop at the first match:

1. What the user gave you: a board or query link, issue keys, a file or a pasted list.
2. An issue tracker already connected to your agent.
3. The repo's own docs: `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `README.md`.
4. A Markdown tracker in the repo, such as `docs/bugs.md`.
5. Nothing found: ask once whether to connect a tracker, create `docs/bugs.md`, or run without one. In an unattended run, do not ask. Report that no tracker was found and stop.

## Use the tracker

The steps are the same in GitHub Issues, Linear, Jira or any other tracker:

- Use the connection your agent already has: an MCP server, the official CLI (for example `gh issue list`) or the API.
- Look up the real states and fields. Do not guess names or IDs.
- Read only active items, with their comments and attachments. If the user named a group, view or filter, stay inside it.
- Read access is enough to fix bugs. Write access is needed only to post evidence.
- Post the four-part evidence as a comment, and move the item to the state that means "waiting for a person to check". Never to done. If the tracker closes items when a PR merges, let it.
- If a project sends comments to customers, post a private note instead.

**CSV or pasted list:** use a real CSV parser. Give rows without an ID a stable one (`BUG-001`, `BUG-002`). Use `--tracker none`, and hand over the file that `report` writes.

## Markdown tracker

For a project without a tracker, when the owner agrees. Use `--tracker markdown`, and write the file with:

```bash
python3 "$BB" report --file docs/bugs.md
```

It holds one table of all bugs in the run, the evidence for each fix, and what is waiting for a person. The command replaces the whole file, so if it already exists, add its open items to the run first. Put the file in its own small PR, not in a bug's PR.

## Harness

| You run in | Subagents | Isolation |
|---|---|---|
| Claude Code | Its built-in subagents | Ask for a worktree per fixer |
| T3 Code | `delegate_task`, which can also pick another provider or model for the review | It can create an isolated worktree |
| Codex and others | Built-in subagents, if there are any | `git worktree add` |
| No subagents | See [SKILL.md](../SKILL.md#if-your-harness-has-no-subagents) | One bug at a time |

## Branches

- One branch per bug: `bug-buster/<bug-id>`, from the latest base branch.
- Bugs in the same lane are stacked. The second branch starts from the first, and its PR targets the first branch.
- If the first PR was merged or closed during the run, start the next branch from the updated base branch instead.
- If the project works on a long-lived branch, pass it as `--base`.
- Follow the repo's own rules for commit messages and PRs.
