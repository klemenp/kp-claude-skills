---
name: kp-resolve-spec-decision-all
description: Walk every open Ready type:decision, type:question and type:conflict item on a project board, one at a time — show the operator each item's title, options, Recommendation with its confidence and any answer already posted, ask for an answer (type one, confirm the existing answer, or skip), and hand each answer to /kp-resolve-spec-decision in a headless session, asking about the next item while the previous child runs but never running two children at once. Stops launching on a Claude usage limit, reads each item's outcome from GitHub (resolved with its spec PR, goal-recorded, no-decision, resolve-failed, skipped), and prints one summary table. type:research items are left to kp-resolve-spec-research. Manual-only.
disable-model-invocation: true
argument-hint: [--repo <owner/name>] [--spec-repo <owner/name>] [--project <number|owner/number|id>]
allowed-tools: Read, Grep, Glob, Bash, AskUserQuestion
model: sonnet
---

# Resolve every Ready decision in one session

Interactive sibling of `kp-resolve-spec-decision` (one item, its answer already given)
and `kp-resolve-spec-decision-auto` (the agent decides). This skill clears a backlog of
human-gated items in one sitting: it walks the board's Ready `type:decision`,
`type:question` and `type:conflict` items, asks the operator for an answer to each, and
hands each answer to a headless `/kp-resolve-spec-decision` child. It **owns no
resolve logic** — the spec edit, the spec PR, the downstream items and the issue close
are the child's; this skill selects, asks, launches, waits and reads GitHub for the
outcome.

Runs **inline (no fork)**: the operator answers every item mid-run, and §4 launches and
waits on each child with `run-child.sh`, whose `capacity=` field a fork has not been
probed to report.

**Goal (success criteria):** every kept item (§2) has an outcome — answered and
resolved by its own child, skipped, or not attempted after a usage limit — with at most
one child running at any moment, and the §5 table and one session-end message are out.

## Operator notifications (kp-msg-me)

Per `~/.claude/skills/kp-gh-lib/NOTES.md` § *Operator notifications*. The operator is in
the session, and a stop a child needs the operator for files an issue that pings
itself, so this skill sends **no per-item message**. It sends exactly **one** message,
the §5 session wrap-up, also when §2 finds nothing to resolve:

```bash
~/.claude/skills/kp-msg-me/scripts/send.sh --session-end "<one-line summary>"
```

A stop in §1 or on a `ready-sweep.sh` failure in §2 sends nothing. A failed send is
noted once in the report and never fails the run.

## 1. Setup

1. **This run's arguments: `$ARGUMENTS` (empty if none). Parse them.** All three flags
   are optional:
   - `--repo <owner/name>` — only items of this repo (passed to `ready-sweep.sh`).
   - `--spec-repo <owner/name>` — the spec repo every child folds into.
   - `--project <number|owner/number|id>` — the GitHub Project (v2).
2. **Preamble — one call:** `~/.claude/skills/kp-gh-lib/scripts/preamble.sh --no-item
   --no-fetch [--project <…>]`, passing `--project` only when it was given — the
   preamble applies the family's precedence (`--project` → `.claude/spec-sync.json`
   `project` → ask). Act on its exit code as its header documents: `5`, `2` or `1` →
   stop with its message; `6` → ask the operator which project from the candidates on
   its stderr, then re-run it with `--project <choice>`. From its JSON keep `<owner>` =
   `.project.owner`, `<number>` = `.project.number` and `<project-id>` = `.project.id`;
   `<project>` in the child command (§4) is `<owner>/<number>`. A null `.project.id`
   (the preamble warned that Projects v2 failed) **stops the run** with that warning:
   §3 needs each item's board Status.
3. **Workspace root** — exactly as `kp-do-gh-ready-items` §0.2:
   `~/.claude/skills/kp-gh-lib/scripts/ensure-checkout.sh --here --no-fetch`. Exit `5`
   → stop and tell the operator to run from a primary checkout. A `not clean (` stderr
   line on exit 0 is ignored. The **parent directory of the path it prints is
   `<workspace>`**.
4. **Spec repo**, resolved once, first match wins:
   1. the `--spec-repo` argument;
   2. `specRepo` in the current checkout's `.claude/spec-sync.json`;
   3. the current checkout's own repo, when at least one file in it matches its spec
      globs — config `specGlobs`, else `docs/specs/**/*.md`, `specs/**/*.md`,
      `SPEC*.md`;
   4. otherwise there is **no spec repo**. That is valid: each child takes the
      resolver's no-spec-repo branch.

## 2. Select the items

Exactly one call:

```bash
~/.claude/skills/kp-gh-lib/scripts/ready-sweep.sh --project <owner>/<number> [--repo <R>]
```

with `--repo` only when §1.1 got one. Exit `1` or `2` → stop with its stderr line.

From its output keep **every `gated` line whose type field is `type:decision`,
`type:question` or `type:conflict`**, whatever its answered field says, **in the
sweep's order** (repo, then number). Drop every `type:research` `gated` line (those
belong to `kp-resolve-spec-research`) and every `item`, `needs-contract` and
`ambiguous` line. The kept lines are the selection; `<R>#<n>` below is a line's item.

No `gated` line kept → report "nothing to resolve", send the §5 session-end message and
stop.

## 3. Ask about each item, in order

For each kept item:

1. **Re-read it** — the sweep may be minutes old:
   `gh issue view <n> -R <R> --json state,title,body,labels` and
   `~/.claude/skills/kp-gh-lib/scripts/item-id.sh <R> <n> <project-id>` for its board
   Status. **CLOSED** → outcome `skipped` (reason: closed); **Status not `Ready`** →
   outcome `skipped` (reason: no longer Ready). Either way ask nothing and go to the
   next item.
2. **Existing answer.** `~/.claude/skills/kp-gh-lib/scripts/decision-state.sh <R> <n>`.
   The existing answer is, first match wins:
   - a `humanCandidates` entry picks an outcome → the newest such entry's body (these
     comments are all newer than the agent's or session's decision, and supersede it);
   - `latest` is `agent` → the `agent` comment's URL;
   - `latest` is `session` → the `session` comment's URL;
   - otherwise there is none.
3. **Show** the operator, read from the body **outside the human-only fence** and as the
   body presents them: the item's title, its options, its Recommendation with its
   confidence, and the existing answer, if any. A `type:conflict` shows its stated
   conflict and any options it lists.
4. **Ask with `AskUserQuestion`**: the operator types an answer, confirms the existing
   answer (offered only when one exists), or skips. Skip → outcome `skipped` (reason:
   operator), and the next item is asked at once. An answer or a confirm goes to §4.

## 4. Launch on an answer

The resolver is `disable-model-invocation`, so it is launched through `run-child.sh`,
**never the Skill tool**.

1. **Checkout.** With a spec repo:
   `~/.claude/skills/kp-gh-lib/scripts/ensure-checkout.sh <spec-repo> --workspace
   <workspace> --clone`; with none: `~/.claude/skills/kp-gh-lib/scripts/ensure-checkout.sh
   <R> --workspace <workspace> --clone`. Its stdout is `<checkout>`. A non-zero exit
   gives this item outcome `resolve-failed (ensure-checkout: <stderr>)` and launches
   nothing.
2. **Pace** (§4.5): wait for the previous child, if one is still unread.
3. **Last check.** Immediately before launching, record the launch time with
   `date -u +%Y-%m-%dT%H:%M:%SZ` and re-check `gh issue view <n> -R <R> --json state`:
   **CLOSED** (an earlier child may have closed it) → outcome `skipped` (reason:
   closed), launch nothing.
4. **Launch:**

   ```bash
   ~/.claude/skills/kp-gh-lib/scripts/run-child.sh --log "<scratchpad>/resolve-all-<repo-name>-<n>.log" \
     --cwd <checkout> --timeout-min 480 \
     -- '/kp-resolve-spec-decision <R>#<n> --decision "<answer>" --spec-repo <spec-repo> --project <project>'
   ```

   `<repo-name>` is the name part of `<R>`. The resolver handles `type:decision`,
   `type:question`, `type:conflict` and `type:research` items; its interface (its
   frontmatter `argument-hint`) is `[issue-number...] [--repo <owner/name>]
   [--spec-repo <owner/name>] [--project <number|owner/number|id>] [--decision
   "<text>"]`, and without `--decision` it reads the decision already posted on the
   issue. So:
   - **omit `--decision "<answer>"`** when the operator confirmed the existing answer;
   - **omit `--spec-repo <spec-repo>`** when there is no spec repo.

   **Quoting.** The prompt is passed to `run-child.sh` in single quotes, each `'` in it
   written `'\''`. Inside it, the answer has each `\` written `\\`, each `"` written
   `\"`, and newlines replaced by spaces.
5. **Pacing — one child at a time.** After launching item k's child, go straight to
   item k+1's §3 and ask the operator about it while the child runs. Before launching
   item k+1's child — and before the §5 report, after the last item — wait for item k's
   child (the most recently launched one, whatever was skipped since) with repeated
   foreground calls

   ```bash
   ~/.claude/skills/kp-gh-lib/scripts/run-child.sh --wait "<scratchpad>/resolve-all-<repo-name>-<n>.log"
   ```

   each a `Bash` call with `timeout: 540000`, until it prints its result line
   (`exit=… capacity=… log=…`), then read that item's outcome (§4.6). **Never
   `run_in_background`, never `Monitor`, and never end the turn while a child is
   running.** An item skipped in §3 needs no wait; the next item is asked at once.
6. **Outcome per item**, after its child's result line:
   - **Capacity check first.** Any `capacity=` value but `none` makes this item
     **`capacity-limit`** and every item not yet launched **`not-attempted`** — even one
     the operator already answered; its answer is discarded and the report says so.
     Ask and launch nothing more; go to §5.
   - Otherwise read GitHub exactly as `kp-do-gh-ready-items` § 1 step 8 *Outcome from
     GitHub* reads it: `gh issue view <n> -R <R> --json state,comments`, first match
     wins.
     - **CLOSED** → **`resolved`**, with the spec PR its `Resolved → …` / `Closed as
       won't-do …` comment names and that PR's state from `gh pr view <url> --json
       state` (`OPEN`, `MERGED` or `CLOSED`; `-` when no PR is named).
     - **OPEN** with a `Goal recorded → PR <pr-url>` comment whose `createdAt` is later
       than the §4.3 launch time → **`goal-recorded`**, with that PR's state, read the
       same way.
     - **OPEN** with a `<!-- kp-resolve-spec-decision:no-decision -->` comment and no
       decision newer than it → **`no-decision`**.
     - **OPEN** otherwise → **`resolve-failed`**, with the log path.

   Every outcome an item can end with: `resolved`, `goal-recorded`, `no-decision`,
   `resolve-failed` (here, or from §4.1), `skipped` (§3.1, §3.4 or §4.3),
   `capacity-limit` and `not-attempted`.

## 5. Final report

One Markdown table, **one row per kept item**, in selection order:

```
| item | title | outcome | spec PR (state) | log |
```

The outcome cell carries any reason or detail in parentheses — `skipped (closed)`,
`skipped (no longer Ready)`, `skipped (operator)`, `resolve-failed (ensure-checkout:
<stderr>)`, `not-attempted (answer discarded)`. A cell with nothing to show (no spec PR,
no child launched) holds `-`.

Then exactly one session-end message:

```bash
~/.claude/skills/kp-msg-me/scripts/send.sh --session-end "<one-line summary: counts per outcome>"
```

## Invariants

- **One child at a time.** A child is launched only after the previous one printed its
  result line; the operator is asked about the next item while one runs.
- **Never end the turn with a child running** — waits are foreground `run-child.sh
  --wait` calls with `timeout: 540000`; never `run_in_background` or `Monitor`
  (`~/.claude/skills/kp-gh-lib/NOTES.md` § *Waiting in a headless session*).
- **Resolve logic belongs to the child.** This skill edits no spec, opens no PR, closes
  no issue and moves no board Status; outcomes are read from GitHub, not the log.
- **No answer, no launch.** An item the operator skipped, or that closed or left Ready
  before its launch, launches nothing.
- **A usage limit ends the pass**; answers already given for unlaunched items are
  discarded and reported.
- `type:research` items are never selected — they belong to `kp-resolve-spec-research`.
