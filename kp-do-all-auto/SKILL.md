---
name: kp-do-all-auto
description: Drive every item on the shared cross-repo board whose Status is not Backlog to Done, unattended. Works as kp-do-gh-ready-items does — rounds that re-sweep every ~15 min while work is pending, milestone and dependency order, one stream per repo, one task-loop.sh run per coding item, outcomes task-loop.sh reads from GitHub — but sweeps every Status except Backlog, and has each unanswered type:decision / type:question / type:conflict item researched, decided and resolved by a headless kp-resolve-decision-fable child (the Fable model) instead of waiting for the operator, and each needs-contract item's contract backfilled by a headless kp-backfill-contract child, then built, instead of skipping it. It waits only on what Fable does not decide (low confidence, audit-close, research). Owns no build, review or decision logic. Manual-only.
disable-model-invocation: true
argument-hint: [--project <number|owner/number|id>] [--repo <owner/name>] [--only <#,#,…>] [--order <#,#,…>] [--label <name>] [--limit <k>] [--max-fix-cycles <k>] [--spec-repo <owner/repo>] [--idle-max <hours>] [--dry-run]
allowed-tools: Read, Grep, Glob, Bash
model: sonnet
---

# Drive every non-Backlog item to Done

Read `~/.claude/skills/kp-do-gh-ready-items/SKILL.md` in full and run it as written, with
`$ARGUMENTS` as its arguments and the differences below. Where that skill says a Ready
item, read: an item whose Status is not Backlog. A bare `§` cite below names a section of
that skill.

This skill is those differences and nothing else. Per-item driving is unchanged:
`kp-gh-lib/scripts/task-loop.sh` already takes an item in any Status and decides from GitHub state
whether to build it, run its PR loop or close it out.

## Differences

1. **§0.4a and messages.** The board lock key stays `ready-items-<owner>-<number>`, so
   this pass and a `kp-do-gh-ready-items` pass never run on one board together. Every
   ping and wrap-up line says `all-auto pass` where that skill says `ready-items pass`,
   and `all-auto waiting on` for the wait-mode ping. The exit-`3` refusal line reads
   `refused to start: a board pass (ready-items or all-auto) for <owner>/<number> is already running — pid <pid>, started <started>, log <log>`,
   since the `held` line does not say which skill holds the lock.

2. **§0.5.** Confirm the board has a `Backlog` option instead of a `Ready` one. When it
   is named differently, ask which option means "backlog" and use that name below.

3. **§1 sweep.** The one call is

   ```bash
   ~/.claude/skills/kp-gh-lib/scripts/ready-sweep.sh --project <owner>/<number> \
     [--repo <owner/name>] [--only <#,#,…>] [--label <name>] --exclude-status <Backlog option name>
   ```

   It is never given `--status`. A Backlog item is never read, built or decided, also
   when something waits on it. An item with no Status is not swept.

4. **§1.6 Fable candidates.** A `gated` line is a **Fable candidate**, not "human-gated,
   skipped", when its type is `type:decision` or `type:question` and its state (after
   the `check:` step) is `unanswered`, or its type is `type:conflict`. A `type:research`
   line stays `human-gated-skipped`.
   - **Earlier opinion.** A candidate is dropped before launch, with outcome
     `fable-not-decided (earlier opinion <url>)`, when
     `~/.claude/skills/kp-gh-lib/scripts/decision-state.sh <R> <n>` prints a non-null
     `fableOpinion` and no `humanCandidates` entry posted after it (a larger comment
     `id`, the only order the script's output carries): Fable already answered this
     state of the issue, in this pass or an earlier one, and nothing a person wrote
     since changes it.
   - **The child's gates.** Every other gate — audit-close, a research gate item, an
     unmet `blocked-by:`, a pending Fable request — is the child's: such an item costs
     one child launch and reads back as `fable-not-decided`. A candidate that already
     carries a decision (a conflict's state is not read by the sweep) is launched too:
     the child resolves it without asking Fable.
   - **Blocking decisions the sweep did not return.** Each `#d` this pass recorded —
     as a `blocked-on-decision #d` outcome (§3.2), or by this round's §1.7a for a
     backfilled item — that is still OPEN, is not in the Fable-attempted set and was
     not returned by this round's sweep is also a candidate, of whatever
     type its labels name among the three, unless it sits in Backlog. Run
     `~/.claude/skills/kp-gh-lib/scripts/preamble.sh --issue <d> --no-fetch --project <owner>/<number>`
     from the decision's repo checkout and read `.itemStatus`: the Backlog option name
     means not a candidate; any other value, or `null`, means a candidate. A decision
     raised mid-pass may carry no Status (`create-item.sh` sets one only when its caller
     passes `--status`), which is why the sweep alone is not relied on.

5. **New step §1.7a, after §1.7 and before §1.8.** A coding item labelled
   `needs-contract` is not skipped: a headless `kp-backfill-contract` child converts its
   body to the coding-item contract, and once the label is gone the item is built in
   this same round.
   - **§1.6 and §1.7.** A `needs-contract` sweep line is not "skipped" here: it goes to
     §1.7a, never to the §4 report as `skipped: needs-contract`. §1.7 resolves a
     checkout for the repo of every `needs-contract` line too, not only for the repos
     of `item` lines.
   - **Backfilled set.** The pass keeps, per `needs-contract` item it has backfilled
     (`owner/name#n`): how many backfills it has had, the decision `#d` last recorded as
     blocking it (or none), and the decisions already used to trigger a re-backfill.
     Such an item is not in the driven set: its sweep line is kept in later rounds.
   - **Due.** Checked at §1.7a of every round. An item not in the backfilled set is due.
     An item in it is due again only when its recorded `#d` is CLOSED
     (`gh issue view <d> -R <R> --json state`), `#d` has not triggered a re-backfill of
     this item before, and the item has had fewer than **3 re-backfills** in this pass
     (four backfills in all; the first does not count toward the cap). An item that is
     not due keeps its last outcome.
   - **Launch.** For each repo `<R>` with at least one due item, ordered by repo, one
     child at a time and never while a `task-loop.sh` run is in flight:

     ```bash
     ~/.claude/skills/kp-gh-lib/scripts/run-child.sh --log "<scratchpad>/backfill-<repo-name>-<round>.log" \
       --cwd <backfill-cwd> --timeout-min 120 \
       -- "/kp-backfill-contract --repo <R> --only <n,n,…> --project <project>"
     ~/.claude/skills/kp-gh-lib/scripts/run-child.sh --wait "<scratchpad>/backfill-<repo-name>-<round>.log"
     ```

     `<n,n,…>` are the due items of `<R>`, ascending; `<round>` is the round number.
     `<backfill-cwd>` is `<workspace>/<spec-repo-name>` when the pass has a spec repo
     (resolved here by the §1.8 *Spec repo* rule when §1.8 has not resolved it yet),
     else `<R>`'s checkout from §1.7; a checkout failure gives each due item
     `no-usable-checkout`, **→ notify**. Waits are foreground `--wait` calls, `Bash`
     `timeout: 540000`, never `run_in_background` or `Monitor`.
   - **Outcome from GitHub**, per due item, after the child ends —
     `gh issue view <n> -R <R> --json state,labels`, first match wins:
     - CLOSED → dropped, as §1.2's filter drops a closed item;
     - no `needs-contract` label → **`contract-backfilled`**: the item is read again
       with one `gh issue view <n> -R <R> --json body,labels,state` and joins this round
       as an ordinary `item` line from §1.5 on (model tier, `blocked-by:` markers), so
       §2 orders it and §3 builds it; it leaves the backfilled set;
     - label still there and
       `~/.claude/skills/kp-gh-lib/scripts/find-blocking-decision.sh <R> --issue <n>`
       prints a non-null `decision` `#d` → **`needs-contract (raised #d)`**, and `#d` is
       recorded for the item;
     - label still there, no decision → **`needs-contract`**, with the log path, no
       notify, and no decision recorded.
   - **Fable candidates.** Every `#d` recorded by this round's §1.7a that is OPEN, is
     not in the Fable-attempted set and does not sit in Backlog (the status check of the
     §1.6 *Blocking decisions the sweep did not return* bullet) is added to this round's
     Fable candidates before §1.8a runs, whether or not the sweep returned it — once,
     never twice.
   - **Next round.** At §3.3 step 2, an item in the backfilled set that is now due (its
     recorded `#d` closed during this round, e.g. in §1.8a) starts the next round at
     once, the way (d) does for a re-launchable item. An item whose outcome is
     `needs-contract (raised #d)` with `#d` still open is pending exactly as an
     unanswered decision is: `#d` is in the §3.3 step 2 (a) list. An item whose outcome
     is plain `needs-contract`, or one that has reached the cap, is not pending and
     never keeps the pass waiting.
   - **Bookkeeping.** The launch counts as a child launch for §3.3 step 2 and for §3.4's
     last-launch time, and not toward `--limit`. The **Capacity check** (§3.0) applies
     to the child's result line as it does in §1.8a: a hit ends the pass. On
     `--dry-run` nothing launches and the outcome is `would-backfill`.

6. **New step §1.8a, after §1.8 and before §2.** For each remaining candidate, ordered
   by repo then number, one child at a time and never while a `task-loop.sh` run
   is in flight:

   ```bash
   ~/.claude/skills/kp-gh-lib/scripts/run-child.sh --log "<scratchpad>/fable-<repo-name>-<n>.log" \
     --cwd <workspace>/<repo-name> --timeout-min 540 --chrome \
     -- "/kp-resolve-decision-fable <R>#<n> --project <project>"
   ~/.claude/skills/kp-gh-lib/scripts/run-child.sh --wait "<scratchpad>/fable-<repo-name>-<n>.log"
   ```

   - `<workspace>/<repo-name>` is `<R>`'s checkout, resolved as §1.7 resolves it; a
     failure is `no-usable-checkout`, **→ notify**.
   - Append `--spec-repo <spec-repo>` inside the prompt when the pass has a spec repo;
     when §1.8 has not resolved it yet in this pass, resolve it here by the same §1.8
     *Spec repo* rule.
   - `--chrome` gives the child's Fable subagent the Claude-in-Chrome tools
     (`kp-resolve-spec-research` § *Chrome in a headless child*); without Chrome the
     child still runs, on WebSearch and WebFetch.
   - `--timeout-min 540` covers the child's own 480-minute resolver.
   - Waits are foreground `--wait` calls, `Bash` `timeout: 540000`, never
     `run_in_background` or `Monitor`.
   - The launch counts as a child launch for §3.3 step 2 and for §3.4's last-launch
     time, and not toward `--limit`.
   - On `--dry-run` nothing launches and the outcome is `would-fable-decide`.
   - **Attempted set.** A launched candidate joins the pass's **Fable-attempted set**,
     not the driven set: it is never a Fable candidate again in this pass, but its sweep
     line is kept in later rounds, so an answer that arrives later is resolved by §1.8
     as usual.
   - **Capacity check** (§3.0) on the result line: a hit ends the pass exactly as §1.8's
     does.
   - **Outcome from GitHub**, `gh issue view <n> -R <R> --json state,comments` plus
     `decision-state.sh <R> <n>`, first match wins:
     - CLOSED → **`fable-resolved`**, with the spec PR and its state as §1.8 reads them;
     - OPEN with a `Goal recorded → PR <pr-url>` comment from this run →
       **`goal-recorded`**;
     - OPEN with `latest` null and no `humanCandidates` entry that picks an outcome →
       **`fable-not-decided`**, with the `fableOpinion` URL when there is one;
     - OPEN with a `<!-- kp-resolve-spec-decision:no-decision -->` comment and no
       decision newer than it → **`no-decision`**;
     - OPEN otherwise → **`resolve-failed`**, with the log path, **→ notify**.

7. **§3.3 re-launch.** An item whose last outcome was `blocked-on-decision #d` is
   re-launchable once per distinct `#d` that has since CLOSED, up to the **re-launch
   cap** of `3` re-launches per item per pass (four launches in all), instead of one
   re-launch per pass. §3.3 step 2 (d) follows the same count: an item triggers (d) once
   per re-launch it is allowed, not once per pass. The pass still ends: each re-launch
   needs a newly closed decision and the cap bounds them.

8. **§3.3 step 2 (a) and the wait-mode ping.** The list is built as written. Because
   every candidate was attempted before a round can launch nothing, it holds only what
   Fable did not decide, what failed to resolve, research items, blocking decisions in
   Backlog, and decisions raised by a contract backfill that Fable did not decide.

9. **§4 report.** The outcome set adds `fable-resolved`, `fable-not-decided`,
   `would-fable-decide`, `contract-backfilled`, `needs-contract (raised #d)`,
   `needs-contract` (after a backfill, with its log path) and `would-backfill`; the
   counts are **merged / resolved / fable-resolved / parked**; a Fable row and a backfill
   row show `-` for model, and a Fable row its log path unless it is `fable-resolved`.

## Invariants

`kp-do-gh-ready-items`' invariants hold, with these differences:

- **Backlog is never touched** — not swept, built, decided or resolved.
- **Never decides anything itself.** Every decision is the Fable model's, made in a
  `kp-resolve-decision-fable` child, or a person's; a low-confidence item stays with the
  operator.
- **Never asks Fable about one state of an issue twice** — once per pass (the
  Fable-attempted set), and not again in a later pass while the earlier opinion is the
  newest word on the issue.
- **Never rewrites an item body itself** — every contract backfill is a
  `kp-backfill-contract` child's.
- **At most four backfills per item per pass** — the first and up to three re-backfills,
  each triggered by a distinct blocking decision that has since closed.
- **One live pass per board**, shared with `kp-do-gh-ready-items` through the
  `ready-items-<owner>-<number>` lock.
