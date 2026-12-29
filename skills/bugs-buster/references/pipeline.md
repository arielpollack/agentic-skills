# Pipeline: what to do in each phase

Every phase reads and writes the run manifest through `scripts/manifest.py`. Only the orchestrator calls it. After a context reset or a restart, run `status` first: it lists every bug with its next step and every resource still to clean.

## Tiers and priorities

| Tier | Means |
|---|---|
| 1 | Local: one or two files, clear fix |
| 2 | Several files, or an interactive part of the product |
| 3 | Crosses layers, or touches concurrency, memory, performance, architecture, auth, billing or data migrations |

Priority is `P0` (urgent, users blocked) to `P3` (minor). Tier 3 and P0 bugs need the owner's approval before a fix starts.

## Phase 0: Preflight and intake

1. **Find the tracker.** Follow [adapters.md](adapters.md#find-the-tracker). If the user gave you a board, query, file or list, use that.
2. **Check the repo.**
   - `git status --short --branch`, then `git fetch origin`.
   - Read the project's instructions (`AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`) and find its test, typecheck, lint and build commands.
   - Run the test suite once on the base branch. Write down what already fails, so nobody blames a fix for it or hides behind it.
3. **List open `Bug buster:` PRs.** Skip the bugs they already cover, and mention them at the checkpoint.
4. **Start the manifest** with `init`. Keep the run folder outside the repo so it is never committed.
5. **Fetch the full evidence up front.** For every active item, get the description, comments, screenshots and videos. Skip resolved items and report how many you skipped. For a crash, timeout or server error, pull the relevant logs before anyone investigates, so nobody guesses.
   - Save attachments in the run folder under `attachments/<bug-id>/`.
   - Remove secrets and customer data before you paste a log into a brief.

## Phase 1: Triage

1. Add every item with `add-bug`. Keep the reporter's text word for word, with a translation next to it if needed.
2. Classify each one with `triage`:
   - `bug`: behavior that is broken and can be reproduced.
   - `needs_decision`: more than one reasonable behavior. Write the options and your recommendation.
   - `needs_repro`: not enough information to reproduce or prove it. Write what is missing.
   - `to_implement`: a feature request, not a bug.
   - `duplicate`: point to the main bug, and copy over any repro details it lacks.
   - `already_fixed`: confirmed fixed on the base branch. Note the commit.
3. Set priority, tier and area.

## Phase 2: Investigate, read-only

Never go straight from a bug title to a code change.

1. Group the bugs by area. Start one investigator per area, in parallel, with the [investigator brief](brief-templates.md#investigator).
2. Each investigator traces the real execution path and returns, for every bug:
   - the root cause, as a concrete mechanism,
   - evidence as `file:line` plus a short reason,
   - the exact files the fix and its test will touch,
   - existing tests that cover the behavior,
   - a repro contract: steps, what happens now, what should happen after the fix.
3. Check the evidence yourself: open the cited lines. Then record it with `investigate`, which refuses entries without `file:line` evidence.
4. If the code and logs do not prove a cause, use `needs_repro`, and say which log line or repro step would settle it.
5. Run `plan-lanes`. Bugs that share a file, directly or through another bug, land in the same lane. Lanes run in parallel. Bugs inside a lane run one at a time.

### Checkpoint

- Start every bug listed under `ready` right away.
- Show the owner **one** [checkpoint table](brief-templates.md#checkpoint-table): decisions, tier 3 and P0 bugs, and how many PRs to expect.
- On a big board, work in waves of about 5 PRs, highest priority first, so the reviewer is not buried.
- If the investigation shows that a bug needs a product call, `triage` it as `needs_decision`. Its root cause stays on record.
- Record answers with `approve` and `decide`, then run `plan-lanes` again.
- **Unattended run:** do not wait. For each item, either take your recommended default (`--by default`), or leave it for a person when a wrong guess would waste the work. Nothing merges without a review, and `audit` lists every default you took.

## Phase 3: Fix

1. **Look for past decisions first.** Check the git history and docs for the files involved. Put binding constraints in the brief, so a fix does not quietly undo a choice someone made on purpose.
2. `start` the bug. It refuses if another fix in progress shares its files, and prints the branch to start from:
   - normally the base branch,
   - for a later bug in the same lane, the branch of the previous bug (a stacked PR).
3. Give the fixer its own worktree and the [fixer brief](brief-templates.md#fixer). If the harness does not create one: `git worktree add <path> -b <branch> <start-from>`. Record it with `add-resource`.
4. The fixer works in this order:
   1. Write a test that reproduces the bug. Run it and see it fail for the right reason.
   2. Fix the root cause with the smallest clean change.
   3. Run the test and see it pass.
   4. Run the scoped checks: typecheck, lint and every affected test suite.
   5. Commit locally. No push, no PR, no tracker update.
5. **Collect the result.** `submit` the commit, then record the three checks. Run the new test yourself, both ways:
   - with the fix: `regression_test` must exit 0,
   - with the test kept and the other changes reverted, in a throwaway worktree: `fails_before_fix` must exit non-zero, because of the bug and not a typo or missing import.
6. **No place for a test?** This happens, for example with a pure styling fix. Use `waive --name regression_test --reason "..."`, attach before and after proof instead, and say so in the PR.
7. **It failed?** Use `fail` and follow the [retry ladder](verification.md#retry-ladder).

## Phase 4: Review

Every fix gets a review by an agent that did not write it. Follow [verification.md](verification.md#review-rounds) and the [reviewer brief](brief-templates.md#reviewer).

Record the verdict with `review`, then run `gate`. A new commit cancels earlier checks and reviews, so record them again.

## Phase 5: PR gate

This is where separate fixes prove they also work together. Do it once per wave.

1. `git fetch origin`. Create a throwaway worktree on the latest base branch and merge every passed branch into it, one at a time. For a stacked lane, merge its last branch. This merge is local and is never pushed.
2. Run this checklist there:
   - [ ] Full typecheck without cached results, lint and build
   - [ ] The test suites affected by any of the fixes, together
   - [ ] Migration numbers are unique and in order, if the project numbers them
   - [ ] Translations are complete, if any text or key changed
   - [ ] No debug logs, throwaway files or edits outside the listed files
   - [ ] No test deleted, skipped or loosened
   - [ ] No secrets or customer data in the diff
3. Record the result with `combined`. If it fails, find the fix that caused it, take that one out, and send it back through the ladder. The others continue.
4. Remove the throwaway worktree.
5. For each passed bug, push its branch and open its own PR with the [PR template](brief-templates.md#pull-request). A stacked PR targets the previous bug's branch and says which PR to merge first. Then record it with `pr`.
6. Never merge, never turn on auto-merge, never push to the base branch.

## Phase 6: Verify and close

A fix is ready when you saw it work, not when the tests are green.

1. **Run the repro steps on the PR branch**, on a deployed build of it or a local build. First confirm the build is the PR's exact commit. For an interface bug, take a screenshot.
   - Give each verifier its own temp folder (`mktemp -d`) and its own test accounts, and record them with `add-resource`.
   - If it does not work, use `fail --type logic`. The PR stays open, says it is not ready, and the bug goes through fix, review and gate again.
2. **Record the four-part evidence** with `evidence`: PR link, root cause, fix, how to verify. Post the same text in the tracker and move the item to its "to check" or "in review" state. Never to done. Read one or two updates back to make sure they arrived.
3. **Clean up.** Make sure no worktree holds unpushed work you need. Remove worktrees, temp folders, dev servers and test accounts, and mark each one with `clean-resource`. Keep the PR branches.
4. **Run `audit`.** Do not report until it exits 0.
5. **Send the [final summary](brief-templates.md#final-summary).** Say plainly what is not done.
