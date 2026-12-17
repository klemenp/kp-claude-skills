---
name: kp-resolve-decision-fable
description: Have the Fable model research, decide and resolve one human-gated GitHub issue (type:decision, type:question or type:conflict) — one read-only Fable subagent gathers everything related it can reach (the issue, linked issues and PRs, spec, code, outside sources, and Chrome when it is connected), decides unless its confidence is low, and the decision is posted as a kp-fable-decide agent decision; the skill then runs /kp-resolve-spec-decision on the issue in a headless session and reads the outcome from GitHub. An item that already carries a decision is resolved without asking Fable; on low confidence an advisory opinion is posted and the item stays with the operator. Manual-only.
disable-model-invocation: true
argument-hint: <issue-number|owner/repo#n> [--repo <owner/name>] [--spec-repo <owner/name>] [--project <number|owner/number|id>]
allowed-tools: Read, Grep, Glob, Write, Agent, Bash(gh issue view:*), Bash(gh issue comment:*), Bash(gh pr view:*), Bash(printenv KP_HEADLESS_CHILD), Bash(~/.claude/skills/kp-gh-lib/scripts/decision-state.sh:*), Bash(~/.claude/skills/kp-gh-lib/scripts/ensure-checkout.sh:*), Bash(~/.claude/skills/kp-gh-lib/scripts/fresh-checkout.sh:*), Bash(~/.claude/skills/kp-gh-lib/scripts/run-child.sh:*), Bash(~/.claude/skills/kp-gh-lib/scripts/item-outcome.sh:*), ToolSearch, mcp__claude-in-chrome__tabs_context_mcp, mcp__claude-in-chrome__switch_browser
---

# Decide one human-gated item with Fable, then resolve it

Takes one open human-gated item from unanswered to resolved without the operator. It
**composes** two skills and restates neither's rules: the decide step is
`~/.claude/skills/kp-fable-decide/SKILL.md`, followed by path, with wider research; the
resolve step is a headless `/kp-resolve-spec-decision` child. High or medium confidence
decides; low confidence refuses, and the item stays with the operator.

Runs inline — no `context:` and no `model:` key — like `kp-fable-decide`. The subagent's
read-only rule is enforced by its prompt alone.

## 1. Parse the arguments and set up

This run's arguments: `$ARGUMENTS`. Every stop in this section happens before any
subagent runs or comment is posted. Apply the steps in this order.

1. **Issue.** Exactly one issue: bare `<n>` or qualified `<owner/repo>#<n>`. None, or
   more than one → stop and ask for one number.
2. **Target repo `<R>`.** The qualified number's repo → `--repo` → config `targetRepo`
   (its `value` key) in the working checkout's `.claude/spec-sync.json` → stop and ask.
3. **Workspace.** `~/.claude/skills/kp-gh-lib/scripts/ensure-checkout.sh --here --no-fetch`;
   exit `5` → stop and tell the operator to run from a primary checkout. The parent of
   the printed path is `<workspace>`.
4. **`<R>`'s checkout.**
   `~/.claude/skills/kp-gh-lib/scripts/ensure-checkout.sh <R> --workspace <workspace> --clone`.
   A non-zero exit → stop with `not-decided <R>#<n>: no usable checkout — <stderr>`. A
   `not clean (` stderr line on exit 0 is ignored.
5. **Spec repo.** `--spec-repo` → `specRepo` in the working checkout's
   `.claude/spec-sync.json` → `specRepo` in `<R>`'s checkout's `.claude/spec-sync.json`
   → `none`. With `none` the resolver child runs in `<R>`'s checkout, where
   `kp-resolve-spec-decision` §1 skips its question only when that checkout has a
   `.claude/spec-sync.json`; so `none` with no `.claude/spec-sync.json` in `<R>`'s
   checkout → stop with
   `not-decided <R>#<n>: no spec repo known — pass --spec-repo <owner/name>`.
6. **Project `<project>`.** `--project` → `project` (`owner` and `number`) in the working
   checkout's config → the same key in `<R>`'s checkout's config → stop with
   `not-decided <R>#<n>: no project known — pass --project <owner>/<number>`. It is
   always passed to the resolver child: the `--project` value unchanged when the flag
   was given, else `<owner>/<number>` from the config.
7. **Spec repo's checkout**, when there is a spec repo: resolved as step 4 resolves
   `<R>`'s, with the same stop. The **resolver checkout** is the spec repo's when there
   is a spec repo, else `<R>`'s.
8. **Read roots.** `~/.claude/skills/kp-gh-lib/scripts/fresh-checkout.sh <checkout>` for
   each resolved checkout. The printed directory is that repo's **read root**; on a
   non-zero exit that repo has no read root and the run continues.

## 2. Gates

Apply `~/.claude/skills/kp-fable-decide/SKILL.md` §2 for `<R>#<n>`. A `decision-state.sh`
exit `1` or `2` stops with `not-decided <R>#<n>: decision-state failed — <its message>`.
Every gate that matches stops the run with `not-decided <R>#<n>: <that gate's reason>`,
posts nothing and launches nothing, with two differences:

- **Added gate — research gate item**, checked right after the type gate: a body
  carrying a `kp-resolve-spec-research:gate` marker is a research gate item, whose answer
  feeds its research and never goes through `/kp-resolve-spec-decision` →
  `not-decided <R>#<n>: research gate item — answer it through /kp-resolve-spec-research`.
- **Changed gate — a decision already exists.** It does not stop the run. An item whose
  `decision-state.sh` `latest` is non-null, or that has a `humanCandidates` entry picking
  an outcome, skips §3–§5 and goes straight to §6: the resolver reads that decision
  itself.

## 3. Chrome probe

When the `mcp__claude-in-chrome__*` tools are deferred, load the two this section calls
with one `ToolSearch` `select:` query first; tools it cannot find mean Chrome is not
connected.

When `printenv KP_HEADLESS_CHILD` prints nothing (the operator is present), first call
`mcp__claude-in-chrome__switch_browser` so the operator picks the browser; a headless
child skips it. Then call `mcp__claude-in-chrome__tabs_context_mcp` with
`createIfEmpty: true`. A tool that is not available, or a call that errors, means
**Chrome is not connected**. That never stops the run.

## 4. Decide

Follow `kp-fable-decide` §3–§6 in issue mode
(`--issue <R>#<n> --spec-repo <spec-repo|none>`): its brief, its one foreground
`general-purpose` `Agent` with `model: fable` and `run_in_background: false`, its §4
prompt template verbatim with its §5 issue-mode lines, and its §6 classification.
Exactly one subagent per run. Two additions:

- The brief's pointers include each read root from §1 as `<owner/name>: <directory>`.
- These lines are appended after the last line of the `kp-fable-decide` §4 template:

```
Gather before you decide. Read everything related that you can reach, and only then judge:
- the issue's body and every comment on it;
- every issue and PR it names or that names it (blocks:, blocked-by:, spec-ref:, its parent epic, linked PRs with their diffs and review comments), and the ones those name when they bear on the question;
- the spec sections and goals the question touches, and earlier closed decisions on the same topic (gh issue list -R <repo> --state closed --search "<key words>" is allowed);
- the code the options would change, in the read roots the brief lists;
- outside sources: library and vendor documentation, standards, changelogs and known issues.
<chrome line>
After the per-question blocks, add a "Sources read" list and a "Could not reach" list. A source that could change the answer and could not be read makes that question's confidence low.
```

`<repo>` in the block is filled with `<R>`; `"<key words>"` is left as written for the
subagent to fill. `<chrome line>` is, when §3 found Chrome connected:

```
Chrome is connected: besides WebSearch and WebFetch you may browse with the mcp__claude-in-chrome__* tools, starting with mcp__claude-in-chrome__tabs_context_mcp (createIfEmpty: true) and working in a new tab. Browse to read only: never submit a form, sign in, buy, post or change a setting.
```

and otherwise:

```
Chrome is not connected: use WebSearch and WebFetch for the web.
```

## 5. Post

- **Decision** — posted exactly as `kp-fable-decide` §8 posts it: the same comment text,
  ending `<!-- decision-source: kp-fable-decide -->`. Then §6 runs. The "next step"
  sentences of `kp-fable-decide` §8 are not printed: §6 is the next step.
- **Refusal** — posted exactly as `kp-fable-decide` §9 posts it. The run ends with
  `not-decided <R>#<n>: low confidence — advisory opinion posted <comment url>`.
- **Unusable reply** — nothing is posted. The run ends with
  `not-decided <R>#<n>: fable-decide skipped: <what>`.

No resolver runs after a refusal or an unusable reply.

## 6. Resolve

The command, launch, foreground waits and capacity check of
`~/.claude/skills/kp-resolve-spec-decision-auto/SKILL.md` §4.2, with this run's log,
checkout and prompt:

```bash
~/.claude/skills/kp-gh-lib/scripts/run-child.sh --log "<scratchpad>/resolve-fable-<repo-name>-<n>.log" \
  --cwd <resolver checkout> --timeout-min 480 \
  -- "/kp-resolve-spec-decision <R>#<n> [--spec-repo <spec-repo>] --project <project>"
~/.claude/skills/kp-gh-lib/scripts/run-child.sh --wait "<scratchpad>/resolve-fable-<repo-name>-<n>.log"
```

`--spec-repo <spec-repo>` is in the prompt only when there is a spec repo;
`--project <project>` (§1) always is. No `--model`, no `--chrome`. Each wait is a
foreground `run-child.sh --wait` call with `Bash` `timeout: 540000`, re-issued until the
result line replaces `status: running` — never `run_in_background` or `Monitor`.

## 7. Outcome from GitHub, not the log

Read as `kp-resolve-spec-decision-auto` §4.3 and §4.4 and `kp-do-gh-ready-items` §1.8
*Outcome from GitHub* read it:

- **`resolved`** — with the spec PR's `item-outcome.sh` outcome when the resolver's
  comment names one;
- **`goal-recorded`**;
- **`no-decision`**;
- **`resolve-failed`** — with the log path;
- **`capacity-limit`** — the §6 capacity check hit and the issue is still OPEN.

## 8. Report

One line: `<outcome> <R>#<n>: <detail>`. The detail carries, as they apply: the answer
with its confidence and comment URL when Fable decided in this run;
`chrome: connected` or `chrome: unavailable` when a subagent ran; the resolver's
`Resolved → …` / `Closed as won't-do …` comment; the spec PR and its state; and the log
path for every outcome but `resolved`. It sends no `kp-msg-me` message.

## Invariants

- **Owns no decision or resolve logic.** The gates, prompt, classification and comments
  are `kp-fable-decide`'s; the resolve is `kp-resolve-spec-decision`'s.
- **Exactly one Fable subagent per run**, read-only by prompt.
- **Never authors a decision itself and never decides on low confidence.**
- **The decision comment is posted before the resolver is launched**, so the record
  survives a failed resolve and a re-run resumes at §6 without asking Fable again.
- **Outcome from GitHub state**, never from the child's log or exit code.
- **Never ends the turn while its child runs.**
