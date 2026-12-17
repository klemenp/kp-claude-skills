---
name: kp-fable-decide
description: Have the Fable model decide a question and answer it — one read-only subagent is handed the caller's context, verifies it, gathers what is missing and decides with its confidence and reasons; on low confidence it refuses and the call stays with the operator. Usable standalone on any question, or on a human-gated GitHub issue, where a high- or medium-confidence decision is posted as an agent-decided comment (decision-source kp-fable-decide) that the resolver acts on, and a refusal as an advisory Fable opinion. Manual-only.
disable-model-invocation: true
argument-hint: <question> [--issue <owner/repo>#<n>] [--spec-repo <owner/name>|none]
allowed-tools: Read, Grep, Glob, Write, Agent, Bash(gh issue view:*), Bash(gh issue comment:*), Bash(gh pr view:*), Bash(~/.claude/skills/kp-gh-lib/scripts/decision-state.sh:*)
---

# Fable decide

The Fable model **decides**: the operator delegates a question or a human-gated item to
it. When its confidence is high or medium it gives a decision and an answer; when any
question's confidence is low it refuses, and the call stays with the operator. The
advisory sibling is `kp-fable-consult`, which only suggests.

Runs inline — no `context:` and no `model:` key — so the caller's own context feeds the
brief. The inline steps read, launch one subagent and, in issue mode, post one comment.
The subagent is of type `general-purpose` and uses its own tools; the `Agent` tool cannot
narrow a subagent's tools per launch, so its read-only rule is enforced by its prompt
alone. This skill never runs a resolver, edits a spec or closes an issue.

## 1. Parse the arguments

This run's arguments: `$ARGUMENTS`.

- Everything that is not a flag or a flag's value is the **question**.
- `--issue <owner/repo>#<n>` selects **issue mode**: the issue's own questions are the
  subject, so the question is optional; a given question is added to the brief.
- `--spec-repo <owner/name>|none` is valid only with `--issue` and defaults to `none`.
  Given without `--issue` → stop with `--spec-repo needs --issue`.
- No question and no `--issue` → stop and ask the operator for a question.

## 2. Issue gates

Issue mode only, before any subagent runs. Read
`gh issue view <n> -R <repo> --json number,title,body,state,labels` and
`~/.claude/skills/kp-gh-lib/scripts/decision-state.sh <repo> <n>`
(`kp-gh-lib/SKILL.md` § *`decision-state.sh`*); its exit `1` or `2` → stop with its
message. Markers are read outside the human-only fence. The first match stops the run,
posts nothing and reports `not decided <repo>#<n>: <reason>`:

- The issue is not `OPEN` → `closed`.
- It carries none of `type:decision`, `type:question`, `type:conflict` →
  `not a decision, question or conflict item`. A `type:question`, a `type:conflict` and
  a goal question (body carries `goal-ref:`) are decided like a `type:decision`: the
  operator who runs this skill delegates the call, so the rule that such items are never
  `confidence: high` (`~/.claude/skills/kp-gh-lib/NOTES.md` § *Human-gated item body* →
  *Confidence and creator-decided items*, which governs a creator deciding at filing)
  does not stop it. The subagent rates its own confidence, and the resolver applies the
  answer as it does any agent decision.
- The body carries `audit-close: M<k>` → `audit-close is the operator's call`.
- A `blocked-by:` marker names a blocker that is not done — an issue is done once
  `CLOSED`, a pull request only once `MERGED`, read with `gh issue view` / `gh pr view`
  in the blocker's repo → `waiting on <blocker>`.
- A pending Fable request (NOTES § *Human-gated item body* → *Fable opinion*: the
  latest request has no `fableOpinion` posted after it) →
  `Fable request pending — run the resolution prompt under "To resolve" first`.
- A decision already exists: the script's `latest` is non-null (an agent or session
  decision), or a `humanCandidates` entry picks an outcome (`B`, `Option A — …`,
  `1B 2A`, "won't do", a sentence answer; one that only discusses or asks does not) →
  `already decided — run the resolution prompt under "To resolve"`.

## 3. Assemble the brief

Write a brief from what the caller already knows, about 300 words plus pointers:

- the question, verbatim;
- the goal or decision it serves;
- known constraints;
- options already on the table;
- pointers — file paths, issue/PR numbers, URLs — never pasted file contents.

In issue mode the brief is still written, but it may be just the caller's relevant
knowledge beyond the issue, or `none`: the subagent reads the issue itself.

## 4. Launch the decider

Launch exactly one foreground `Agent` subagent: `subagent_type: general-purpose`,
`model: fable`, `run_in_background: false`. Its prompt is the template below, verbatim,
with the brief in place of `<brief>`. In issue mode, add the step 5 lines where the
template marks them; otherwise drop that marker line.

```
Decide the question below and answer it. You are the decider: give a decision, not a suggestion — unless your confidence is low, in which case refuse.

<issue-mode lines, step 5 — omitted outside issue mode>

Brief from the caller:
<brief>

You are read-only. Never comment on, edit, label or close an issue or PR, never
edit a file, commit or push. Use gh issue view, gh pr view, GET-only gh api, Read,
Grep, Glob, WebSearch and WebFetch.

1. Verify the brief's claims and gather what is missing. Cite every source you use:
   path:line, issue or PR number, or URL.
2. Judge independently. A Recommendation in the brief or the issue is someone's
   opinion: weigh it, do not adopt it.
3. You may question the framing, and name options, risks and second-order effects
   nobody listed. If the best answer lies outside the question as asked, say so.
4. Rate your confidence per question. high: the evidence shows your answer is
   clearly best and every alternative breaks a stated requirement or loses at no
   benefit. medium: a real decision, with a reservation you name. low: only a lean,
   or evidence you need to choose is missing or could not be read.
5. Reply with exactly one first line, kept to one line:
   - "decide: <answer>" when every question is high or medium;
   - "no-decision: <reason>" when any question is low.
   Then, per question:
   - your decision (on a refusal, your lean);
   - a line of its own: "confidence: high", "confidence: medium" or "confidence: low";
   - 2-4 plain sentences on why, with citations;
   - the alternatives, and why each lost;
   - one sentence on what fact would change the decision;
   - open questions for the operator.
   Plain words: a person reads this.
```

## 5. Issue mode

With `--issue <repo>#<n>`, the template's issue-mode marker is replaced by these lines,
with `<repo>`, `<n>` and `<spec-repo>` filled in:

```
Issue: <repo>#<n>. Spec repo: <spec-repo>.

Read the issue: gh issue view <n> -R <repo> --json body,comments.
The questions are under "## The question" or "## Questions", their options under
"## Options" (or the answer shape under "## What I need from you"), the evidence
inside <details>. Read the spec text its spec-ref: lines point to and the code,
PRs and issues the details cite.

For this issue, a decision's first line is "pick: <answer>" instead of "decide:" —
one listed option per question ("B", or "1B 2A"), "none" for a question no listed
option answers well, or, for a "What I need from you" question, an answer in the
shape asked. A refusal's first line is still "no-decision: <reason>". The
per-question block that follows is unchanged; where you answered "none", say what
you would choose instead.
```

## 6. Classify the reply

- **Unusable** — the reply is empty; or its first line does not start with `decide:`,
  `pick:` or `no-decision:` followed by non-empty text (`decide:` and `pick:` are
  accepted in either mode); or a `decide:`/`pick:` reply has no
  `confidence: high|medium|low` line → report `fable-decide skipped: <what>`, post
  nothing, no retry.
- **Refusal** — a `no-decision:` reply; a `decide:`/`pick:` reply with any
  `confidence: low` line; or a `pick:` whose answer for any question is `none` (no
  listed option fits, so the resolver has nothing to apply).
- **Decision** — everything else. Its `<answer>` is the first line's text after the
  prefix, verbatim; its confidence is the lowest per-question confidence (`high` or
  `medium`).

## 7. Standalone output

Without `--issue`, nothing is posted or written:

- Decision: print `**Decision (Fable, confidence <high|medium>).**`, a blank line, then
  the reply verbatim.
- Refusal: print `**No decision (Fable) — confidence too low; the call is yours.**`, a
  blank line, then the reply verbatim.

## 8. Issue mode — decision

Write this comment with `Write` to `<scratchpad>/fable-decide-<n>.md` (`<scratchpad>` is
the session's scratchpad directory, else `/tmp`) and post it with
`gh issue comment <n> -R <repo> --body-file <file>`. It carries no dedup marker: step 2's
"already decided" gate makes a re-run post nothing.

```
**Decision (agent, via /kp-fable-decide):** <answer>

Expanding <answer> per the issue body: <option name, per question>.

<the reply after its first line, verbatim>

The Fable model decided this with <high|medium> confidence in a run the operator started; the operator did not pick it personally. To override it, comment your own decision and run the resolution prompt under "To resolve" above.

<!-- decision-source: kp-fable-decide -->
```

The expansion line is mechanical, resolving listed option letters against the issue
body; it is left out when the answer names no listed option.

Report `decided <repo>#<n>: <answer> (<confidence>) — <comment url>`, and tell the
operator the next step is the resolution prompt under the issue's "To resolve"
(`kp-do-gh-ready-items` also resolves an answered item on its next pass).

## 9. Issue mode — refusal

Post the reply as an ordinary advisory opinion: the Comment shape of
`~/.claude/skills/kp-gh-lib/NOTES.md` § *Human-gated item body* → *Fable opinion* —
its `<!-- kp-fable-opinion -->` marker, its heading, the reply verbatim and its closing
line — written to the step 8 file path and posted the same way. It never carries a
`decision-source:` line.

Step 2 has no gate on an earlier opinion: a re-run after a refusal is the operator
asking again, so it runs and posts one more opinion.

Report `not decided <repo>#<n>: low confidence — advisory opinion posted <comment url>`.
