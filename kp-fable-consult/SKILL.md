---
name: kp-fable-consult
description: Get an independent, advisory opinion from the Fable model on a question — one read-only subagent is handed the caller's context, verifies it, gathers what is missing, may question the framing, and suggests an answer with its confidence, reasons, alternatives and open questions; it never decides. Usable standalone on any question or on a human-gated GitHub issue, or followed by path from another skill. Manual-only.
disable-model-invocation: true
argument-hint: <question> [--issue <owner/repo>#<n>] [--spec-repo <owner/name>|none] [--raw]
allowed-tools: Read, Grep, Glob, Agent
---

# Fable consult

One independent, **advisory** opinion from the Fable model. The opinion goes to whoever
decides; this skill and its subagent never decide, and the skill posts nothing and
writes no file.

Runs inline — no `context:` and no `model:` key — so the caller's own context feeds the
brief. The inline steps only read and launch one subagent. The subagent is of type
`general-purpose` and uses its own tools; the `Agent` tool cannot narrow a subagent's
tools per launch, so its read-only rule is enforced by its prompt alone.

## 1. Parse the arguments

This run's arguments: `$ARGUMENTS`.

- Everything that is not a flag or a flag's value is the **question**.
- `--issue <owner/repo>#<n>` selects **issue mode**: the issue's own questions are the
  subject, so the question is optional; a given question is added to the brief.
- `--spec-repo <owner/name>|none` is valid only with `--issue` and defaults to `none`.
  Given without `--issue` → stop with `--spec-repo needs --issue`.
- `--raw` marks a call from another skill (step 6).
- No question and no `--issue` → stop and ask the operator for a question.

## 2. Assemble the brief

Write a brief from what the caller already knows, about 300 words plus pointers:

- the question, verbatim;
- the goal or decision it serves;
- known constraints;
- options already on the table;
- pointers — file paths, issue/PR numbers, URLs — never pasted file contents.

In issue mode the brief is still written, but it may be just the caller's relevant
knowledge beyond the issue, or `none`: the subagent reads the issue itself.

## 3. Launch the consult

Launch exactly one foreground `Agent` subagent: `subagent_type: general-purpose`,
`model: fable`, `run_in_background: false`. Its prompt is the template below, verbatim,
with the brief in place of `<brief>`. In issue mode, add the step 4 lines where the
template marks them; otherwise drop that marker line.

```
Give an independent, advisory opinion on the question below. Your opinion goes to whoever decides; you never decide.

<issue-mode lines, step 4 — omitted outside issue mode>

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
   nobody listed. You suggest; you never decide.
4. Reply with exactly one first line: "suggest: <one-line answer>". Then, per
   question:
   - your suggestion;
   - your confidence: high | medium | low;
   - 2-4 plain sentences on why, with citations;
   - alternatives, or a reframing beyond the question as asked;
   - one sentence on what fact would change your mind;
   - open questions for whoever decides.
   Plain words: a person reads this.
```

## 4. Issue mode

With `--issue <repo>#<n>`, the template's issue-mode marker is replaced by these lines,
with `<repo>`, `<n>` and `<spec-repo>` filled in:

```
Issue: <repo>#<n>. Spec repo: <spec-repo>.

Read the issue: gh issue view <n> -R <repo> --json body,comments.
The questions are under "## The question" or "## Questions", their options under
"## Options" (or the answer shape under "## What I need from you"), the evidence
inside <details>. Read the spec text its spec-ref: lines point to and the code,
PRs and issues the details cite.

For this issue, your first line is "pick: <answer>" instead of "suggest:" — one
listed option per question ("B", or "1B 2A"), "none" for a question no listed
option answers well, or, for a "What I need from you" question, a suggested answer
in the shape asked. The per-question block that follows is unchanged; where you
answered "none", say what you would choose instead.
```

## 5. Unusable reply

The reply is **unusable** when it is empty, or its first line does not start with
`suggest:` or `pick:` followed by non-empty text. Either prefix is accepted in either
mode, and `pick: none` is usable. An unusable reply → report
`fable-consult skipped: <what>` and return no opinion. No retry.

## 6. Return the opinion

- Without `--raw`: print the line `**Advisory opinion (Fable) — not a decision.**`, a
  blank line, then the reply verbatim.
- With `--raw`: the result is the reply verbatim, with no heading. The caller decides
  what to do with it — the resolvers wrap it in the comment shape of
  `~/.claude/skills/kp-gh-lib/NOTES.md` § *Human-gated item body* → *Fable opinion*,
  which supplies the heading.

No step posts a comment or writes a file.

## Using it from another skill

A skill says "run the consult per `~/.claude/skills/kp-fable-consult/SKILL.md` with
`<args> --raw`" and follows steps 1–6 inline, in its own session. That skill needs
`Agent` in its `allowed-tools`.
