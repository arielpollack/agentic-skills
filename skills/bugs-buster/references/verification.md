# Gate, review rounds and retry ladder

`scripts/manifest.py` enforces the rules on this page.

## The gate

`gate` exits 0 only when all of this is true for the **exact commit** that was submitted:

1. `fails_before_fix`: the new test fails on the code without the fix.
2. `regression_test`: the new test passes with the fix.
3. `scoped_checks`: typecheck, lint and the affected tests pass.
4. The latest review of that commit is `PASS`, by an agent that did not write any part of the fix.

A new commit means new checks and a new review. A check that truly cannot exist can be waived with a reason, and the reason goes in the PR.

A PR also needs a passing `combined` check that includes that commit.

## Review rounds

**Who.** A fresh agent that did not write the fix. For tier 3 and P0 bugs, use a different model or provider if you have one, because it is less likely to share the author's blind spots.

**What the reviewer gets.** The exact commit and diff, the report text, the claimed root cause with its evidence, the repro contract, the checks that ran, and the files the fix was allowed to touch.

**Round 1 is the one complete audit.** Every real problem should come up here.

**Round 2 and later** go back to the same reviewer. It looks only at the changes since its last review, marks each must-fix item FIXED or NOT FIXED, and checks that the changes broke nothing. If that agent is gone, start a new one and give it the full previous review.

**Only real problems count.** A finding needs a failure that can actually happen to a user, or a clear break of the task's rules. Do not ask for a number of findings. A `PASS` with no findings is the right answer for correct work.

**The first line of every review** is exactly one of:

```
VERDICT: PASS
VERDICT: CHANGES must-fix=<n> nit=<n> pre-existing=<n>
VERDICT: BLOCK
```

Findings are tagged:

| Tag | Meaning | Sends work back? |
|---|---|---|
| `[MUST-FIX]` | A real problem in this fix | Yes |
| `[NIT]` | Small improvement | No |
| `[PRE-EXISTING]` | Was broken before this fix | No, report it as a new bug |
| `[MISSED]` | Round 2 or later: was there in round 1 and got missed | Not by itself, the orchestrator decides |

**What happens next:**

- `PASS`: run `gate`.
- `CHANGES`: the same fixer handles the must-fix list, submits a new commit, and the same reviewer looks again. There is no round limit while real problems remain.
- `BLOCK`: the approach is wrong or unsafe. The bug is parked for the owner.

If the same must-fix item comes back NOT FIXED twice in a row, the fixer is stuck. Record it with `fail --type logic` and use the ladder instead of another round.

## Retry ladder

Classify a failure before you retry. `fail` prints the next step and the dead ends so far.

| Failure | Examples | Next step |
|---|---|---|
| `infra` | Network, rate limit, tool crash | `retry_same`: same setup, up to 2 times, then park |
| `logic`, 1st | Test still fails, wrong fix | `retry_with_output`: same fixer, with the exact failing output, and more reasoning effort if you can |
| `logic`, 2nd | Same or new failure | `fresh_agent`: a new agent, on a different model if you can, briefed with the failed diff and every dead end |
| `logic`, 3rd | Still failing | Park, with the findings |
| `scope` | Too big or too risky for one PR | Park, with a proposed split |

**Parked is a valid result.** It means a person is needed. Say what was tried, what failed, and what would unblock it.
