---
name: kp-do-gh-task-loop
description: Drive one given GitHub work item to merged, unattended, whatever its board status, through kp-gh-lib's task-loop.sh — which decides from GitHub state where the item stands (closed → verify the close-out; not type:coding, labelled needs-contract, a blocked-by blocker that is not done, an open decision issue blocking it, or an earlier milestone with open work → stop and report; an open or merged PR → straight to the PR loop; otherwise build), runs kp-do-gh-task in a fresh headless session at the item's model:* tier, then runs the PR's review ⇄ fix loop with pr-loop.sh, which owns the loop's children, its stop policy, the merge, the close-out, and the PR's escalation. The skill itself handles only an earlier milestone that is done but unaudited: a headless kp-audit-alignment round, or after six the audit-close decision. Pings the operator via kp-msg-me when the build side needs them (not for a filed decision), plus a wrap-up only when top-level. Owns no build or review logic. Manual-only.
disable-model-invocation: true
argument-hint: [item-number] [--project <number|owner/number|id>] [--spec-repo <owner/repo>] [--model <tier>] [--max-cycles <k>] [--dry-run]
allowed-tools: Read, Grep, Glob, Bash
model: sonnet
---

# Drive one item to merged

Orchestrator for a **single work item**, in any board Status. The run is
`~/.claude/skills/kp-gh-lib/scripts/task-loop.sh`: it runs the preamble, takes the item
lock, decides from GitHub state which phase the item is in, launches the
`kp-do-gh-task` build child, runs the PR's review ⇄ fix loop with `pr-loop.sh` (the
`kp-review-gh-pr` ⇄ `kp-fix-pr` loop → squash-merge → **Done**, or a blocking decision
issue when the loop stops converging), sends the build side's notifications and prints
the report. Its decision tree, outcomes and exits are `kp-gh-lib/SKILL.md`
§ *`task-loop.sh`* — the single source; this skill never restates or overrides
them. `kp-do-gh-ready-items` runs the same script directly, once per selected item;
`kp-resolve-spec-research` §6.2 launches this skill as a headless child, and the operator
can launch it for any single item by hand.

This skill **owns no implementation, review, or loop logic.** It parses its
arguments, runs the script in the foreground, does the one thing the script never does
— an earlier milestone's audit round or audit-close decision (§2) — and sends the
session wrap-up (§3).

Runs **inline (no fork)** like its siblings. It can itself be a headless child of
`kp-resolve-spec-research`, which is why it blocks on the script and its own children with
foreground waits rather than a background notification. That parent reads the
`capacity=` field `run-child.sh` reports for this skill's log, which quotes the CLI's
usage-limit line (`kp-resolve-spec-research` §6.2) — a line a fork has not been probed to
print, and the reason §3 quotes the limit line verbatim.

**Goal (success criteria):** the item reaches a terminal outcome — **merged** (PR
merged, item closed, board Done), **stopped with a reported reason** (closed without a
merged PR, not a coding item, labelled `needs-contract`, blocked on an open dependency
or decision issue, waiting on an earlier milestone or its audit, build failed, the PR
loop parked or failed, PR closed or draft), or **stopped on a Claude usage limit**
(`capacity-limit`) — each phase a fresh headless session at the right model.

**Never end the turn while the script or a child is still running** — while
`task-loop.sh` last exited `3`, or `run-child.sh --wait` last printed `status: running` —
and never reach for `run_in_background` or `Monitor`
(`~/.claude/skills/kp-gh-lib/NOTES.md` § *Waiting in a headless session*).

## Operator notifications (kp-msg-me)

Per `~/.claude/skills/kp-gh-lib/NOTES.md` § *Operator notifications*. `task-loop.sh`
sends the build side's messages itself — exactly for `blocked-on-dependency`,
`stalled-cross-milestone`, `build-failed` and `pr-loop-failed` — and prints a
`notify failed:` report line when a send fails. This skill sends only these, through
`~/.claude/skills/kp-msg-me/scripts/send.sh "<one-line message>"`:

- **`audit-failed M<k>`** (§2.1) and **`task-loop-failed`** (§1) — **→ notify**. One
  line: repo, item, what happened, what you need. E.g.
  `shop-app #42 "Add wishlist page": audit of M1 failed — see <log>`.
- **Session wrap-up:** §3 ends with one line through
  `send.sh --session-end "<one-line message>"`, which reaches the operator only when
  they launched this run; as a headless child the script drops it.

A decision that blocks the item never notifies: filing it pinged the operator already
(`create-item.sh`), including the audit-close decision §2.2 files — or, for a
creator-decided item that never pinged, `kp-do-gh-ready-items` §1.8 pings when its
resolve fails. Nor does a merge, a wait on an earlier milestone, or any other outcome. **A
failed send is not fatal:** a non-zero exit (e.g. `3` = credentials unset) is noted
**once** in the §3 report — never retried, never aborting the run.

## 0. Setup

1. **This run's arguments: `$ARGUMENTS` (empty if none). Parse them.** The first bare token is the **item number** (required; if
   missing, stop and ask for one). Then, each passed to `task-loop.sh start` unchanged:
   - `--project <number|owner/number|id>` — the GitHub Project (v2).
   - `--spec-repo <owner/repo>` — the spec repo an earlier milestone's audit runs
     against; else `specRepo` in this checkout's `.claude/spec-sync.json`, else this
     checkout when it holds spec docs (`~/.claude/skills/kp-gh-lib/NOTES.md`
     § *Milestone sequencing* → *Audit gate*).
   - `--model <tier>` — model tier for every child: a model alias that may carry an
     effort (`opus`, `opus-xhigh`); default is the item's **`model:*`** label value,
     else **`opus`** (family rubric).
   - `--max-cycles <k>` — the PR loop's cycle cap, passed on to `pr-loop.sh`.
   - `--dry-run` — print the plan (item, model, project, entry decision, what it would
     launch) and execute nothing: no lock, no child, no state file, no audit round.
2. **The repo.** Run from the item's primary checkout, where the children create their
   `../<repo-name>-task-<n>` / `../<repo-name>-*-pr-<n>` siblings.
   `<R>` is `gh repo view --json nameWithOwner -q .nameWithOwner`, run here; a failure
   is outcome **`setup-failed`** with its stderr (§3). The script guards the rest: a
   linked worktree, another repo's checkout, a missing `gh` login or an unresolvable
   project is its exit `2`.

## 1. Run the script

1. **Start — one call** (foreground, `timeout: 540000`):
   ```bash
   ~/.claude/skills/kp-gh-lib/scripts/task-loop.sh start <R> <n> [--project <…>] \
     [--model <tier>] [--max-cycles <k>] [--spec-repo <owner/repo>] [--dry-run]
   ```
   with only the flags §0.1 received.
2. **Wait.** While the last call exited `3` (`status: running state=<file>`), re-issue,
   as a foreground `Bash` call with `timeout: 540000` and `<file>` written out literally
   (a shell variable set in one `Bash` call is gone in the next):
   ```bash
   ~/.claude/skills/kp-gh-lib/scripts/task-loop.sh --wait "<file>"
   ```
3. **Route by the exit** of the last `start` or `--wait`. Every terminal exit has
   printed the report and one line `outcome=<o> [reason='<r>'] [reset='<t>']
   state=<file>`; `<o>` is the outcome, argument included (`blocked-on-decision #30`).
   - **`0`** — `merged`, or `dry-run` → §3.
   - **`5`** — `capacity-limit` → §3. The script left the item and its PR exactly as the
     child left them, moved no Status and filed nothing; never retry or wait for the
     reset — a re-run after it resumes from GitHub state.
   - **`4`** — `audit-needed M<k>` or `audit-close-needed M<k>` → §2. Any other outcome
     (`already-running` and `lock-failed` included) → §3.
   - **`1`** — no named outcome was reached; the script's stderr says why. After a
     `--wait`, the state file is unchanged and the lock still held: re-issue `--wait`
     once. A second exit `1`, or a `start` exit `1` (which released any lock it took) →
     outcome **`task-loop-failed`** with the stderr, **→ notify**; release the lock
     after a `--wait` (§3).
   - **`2`** — bad arguments, the wrong checkout, or a preamble guard or project
     failure; nothing was locked → outcome **`setup-failed`** with the stderr (§3).

## 2. Earlier milestone's audit

`audit-needed` and `audit-close-needed` are the script's hand-offs, never a final outcome
of this skill: the script never launches `kp-audit-alignment` and never files an item.
It has released the item lock; on every such hand-off, take it back first, from the
state file the outcome line names:

```bash
jq -c '{audit, workspace, checkout, repoName, title}' "<file>"
~/.claude/skills/kp-gh-lib/scripts/run-lock.sh acquire --workspace <workspace> <repoName>-<n>
```

`audit` is `{milestone, specRepo, round, lastAuditFiled}`. The owner is this session
(`$CLAUDE_PID`), so the script's next `start` re-enters the lock (`kp-gh-lib/SKILL.md`
§ *`run-lock.sh`*). Acquire exit `3` → outcome **`already-running`**, exit `1` or `2` →
**`lock-failed`**, each with its line, straight to §3. Every outcome §2 ends on itself
releases the lock in §3.

1. **`audit-needed M<k>` — one audit round**, at most once per milestone per run, per
   `~/.claude/skills/kp-gh-lib/NOTES.md` § *Milestone sequencing* → *Audit gate* →
   *Audit round*:
   1. **Spec checkout.** `<checkout>` when `specRepo` is `<R>`; otherwise the path
      `~/.claude/skills/kp-gh-lib/scripts/ensure-checkout.sh <specRepo> --workspace
      <workspace> --clone` prints (a non-zero exit → `audit-failed M<k>` with its
      stderr).
   2. **Launch and wait.** Record the launch time (`date -u +%Y-%m-%dT%H:%M:%SZ`), then
      launch with `~/.claude/skills/kp-gh-lib/scripts/run-child.sh` as the
      `run-child.sh` section of `kp-gh-lib/SKILL.md` says:
      ```bash
      ~/.claude/skills/kp-gh-lib/scripts/run-child.sh \
        --log "<scratchpad>/audit-<spec-repo-name>-M<k>.log" --cwd "<spec checkout>" \
        -- "/kp-audit-alignment --spec-repo <specRepo> --milestone M<k> [--repo <R> --code-root <checkout>]"
      ~/.claude/skills/kp-gh-lib/scripts/run-child.sh --wait "<scratchpad>/audit-<spec-repo-name>-M<k>.log"
      ```
      `--repo` / `--code-root` only when `specRepo` is not `<R>`; the `--wait` is
      re-issued in the foreground (`timeout: 540000`) until its result line replaces
      `status: running`. A `capacity=` other than `none` → outcome
      **`capacity-limit`**, with the `reset=` time and the child's limit line, quoted
      from its log → §3.
   3. **Read the gate again** — §1 again, from step 1: the script's gate read decides.
      The build or PR phase, `waiting-on-milestone M<k>` (the audit filed work into
      M<k>) or any other outcome ends as §1.3 routes it. A second `audit-needed M<k>`
      for the same milestone → step 4.
   4. **Confirm before failing.** The gate sees the new audit only through the search
      index, which can lag a new issue by up to a minute:
      `gh issue list -R <specRepo> --label type:audit --state closed --limit 5 --json
      number,createdAt,body`. When one carries an `audit-unit: milestone:M<k>` line
      outside the human-only fence and was created after step 2's launch, wait in the
      foreground (`for _ in 1 2 3 4 5 6; do sleep 10; done` — the loop form, since a
      bare `sleep` is refused) and run §1 once more, taking its outcome as step 3's.
      With no such audit, or `audit-needed M<k>` again after that run → outcome
      **`audit-failed M<k>`** with the log path, **→ notify**, and no second launch.
2. **`audit-close-needed M<k>` — the audit-close decision**, filed once, per
   `~/.claude/skills/kp-gh-lib/NOTES.md` § *Milestone sequencing* → *Audit gate* (its
   round-cap bullet), § *Human-gated item body* and § *Creating an item*: a
   `type:decision` in `specRepo`, title `Close M<k> with these findings still open?`,
   the `lastAuditFiled` items listed, options **A** — keep M<k> open until they are
   fixed — and **B** — move them to the next milestone and treat M<k> as audited, the
   `audit-close: M<k>` line outside the fence, and the resolution prompt
   `/kp-resolve-spec-decision __ISSUE__ --repo <specRepo> --spec-repo <specRepo>`. No
   `model:*` label, and never creator-decided. Write the body to
   `<scratchpad>/audit-close-M<k>.md`, then one call:
   ```bash
   ~/.claude/skills/kp-gh-lib/scripts/create-item.sh --repo <specRepo> \
     --title "Close M<k> with these findings still open?" \
     --body-file <scratchpad>/audit-close-M<k>.md --label type:decision \
     --project <project> --priority top --status Ready --assign-owner
   ```
   with `<project>` the state file's `project`. The outcome is
   **`waiting-on-audit-close #<d>`**, `<d>` the created number (`create-item.sh` pings
   the operator; send nothing else). Exit `1` means nothing was created → outcome
   **`audit-failed M<k>`** with its stderr, **→ notify**.

## 3. Report

**First release the item lock** when §2 took it or after a §1.3 `task-loop-failed` from
`--wait` (never on `already-running`, `lock-failed` or `setup-failed`; a script outcome
released its own, and a `release` after it prints `not-held` and exits `0`):
`~/.claude/skills/kp-gh-lib/scripts/run-lock.sh release --workspace <workspace> <repoName>-<n>`.
A non-zero exit (`1` or `3`) is noted once in the report and never changes the run's
outcome.

Print the script's report as it printed it — the item and title, project, model, entry
decision, the build child's exit code and log, `pr-loop.sh`'s cycle table, `close-out:`
and `logs:` lines, every `cross-edge:`, `takeover=` and `notify failed:` line — then any
§2 audit round (its log, the gate read after it) and the terminal outcome ∈ `{merged,
blocked-on-decision #d, blocked-on-dependency <repo>#m, stalled-cross-milestone <repo>#m,
waiting-on-milestone M<k>, waiting-on-audit-close #d, audit-failed M<k>, audit: no spec
repo, milestone-gate-failed, build-failed, parked, pr-closed, pr-draft, pr-loop-failed,
closed-unmerged, not-coding, outcome-read-failed, skipped: needs-contract,
capacity-limit, already-running, lock-failed, task-loop-failed, setup-failed, dry-run}`.
On `capacity-limit`, **quote the child's limit line verbatim** (the script's `limit:`
line, or §2.1's from the audit log) — a parent `kp-resolve-spec-research` reads it through
the `capacity=` field `run-child.sh` reports. Note a failed notify send, if any.

**Then send the session wrap-up** — except on `already-running`, `lock-failed` and
`dry-run` — with `send.sh --session-end` (see "Operator notifications"): one line with
the item and its terminal outcome, plus the reset time on `capacity-limit`. E.g.
`shop-app #42 "Add wishlist page": merged via PR #88.` or
`shop-app #42: Claude usage limit hit in the build, resets 2:30am (Europe/Berlin) — re-run /kp-do-gh-task-loop 42 after.`
A failed send is noted once and never fails the run.

## Invariants

- **Owns no build, review, or loop logic.** Every code change, verdict, merge, board
  transition, PR comment, decision issue and token report is made by a child session —
  the `kp-do-gh-task` build `task-loop.sh` launches, or the `kp-review-gh-pr` /
  `kp-fix-pr` / escalate children `pr-loop.sh` launches. The one exception is the
  milestone audit gate (§2): this skill launches a `kp-audit-alignment` child and, after
  six rounds, files the single audit-close decision itself.
- **The script decides; the skill routes.** Where the item stands, which phase runs and
  every outcome come from `task-loop.sh`, read from GitHub state — never the board
  column, never a child's stdout — so a re-run from wherever the item stopped resumes the
  right phase.
- **The turn always blocks on running work.** The script and every child are waited on
  with foreground calls — never `run_in_background`, never `Monitor`.
- **Dependencies, decisions and milestone order are law.** An earlier milestone is done
  only once audited — no seventh audit round ever runs for it, and at most one per
  milestone per run.
- **One live run per item**, held by the item lock from `start` to the terminal exit —
  the script's, or §2's until §3 releases it.
- **A capacity hit is not a failure.** `capacity-limit` means no board move, no decision
  issue, no further child, and no message beyond the wrap-up — never a retry or wait
  loop.
- **Pings only when the operator is needed or the session ends.** The script's four
  build-side outcomes, `audit-failed` and `task-loop-failed` notify; a blocking
  decision, a merge and every other outcome never do; the §3 wrap-up is sent only when
  this run is top-level; a failed send never aborts the run.
