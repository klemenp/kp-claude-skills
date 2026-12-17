#!/usr/bin/env bash
# Drive one work item to a terminal outcome: the `kp-do-gh-task-loop` run as a
# script, so the calling session spends a handful of turns per item instead of one per
# GitHub read, child launch and wait.
#
# Usage:
#   task-loop.sh start <owner/repo> <n> [--project <number|owner/number|id>]
#                [--model <tier>] [--max-cycles <k>] [--spec-repo <owner/repo>]
#                [--log-dir <dir>] [--dry-run]
#   task-loop.sh --wait <state-file> [--wait-max-sec <s>]
#
# The `pr-loop.sh` shape. `start` runs from the item's primary checkout: it runs the
# preamble, takes the item lock (`run-lock.sh`, owner $CLAUDE_PID), reads where the item
# stands from GitHub state alone — the entry decision tree in kp-gh-lib/SKILL.md
# § `scripts/task-loop.sh` — and either stops there, launches the `kp-do-gh-task` build
# child, or starts `pr-loop.sh` on the item's PR. A run that goes on writes
# <log-dir>/task-loop-<repo-name>-<n>.state.json (default log dir ${TMPDIR:-/tmp}) and
# prints `status: running state=<file>`; each `--wait` blocks up to <s> seconds (default
# 480) on the build child or `pr-loop.sh --wait`, moves the run on, and prints the same
# line until it ends. Re-running `start` overwrites the state file: GitHub state, not the
# file, decides where the item stands.
#
# The script never launches `kp-audit-alignment` and never files an item: an earlier
# milestone that needs an audit or an audit-close decision ends the run with
# `audit-needed M<k>` or `audit-close-needed M<k>`, which the calling skill acts on.
#
# Every terminal exit releases the lock it took, prints the report and then one line:
#   outcome=<o> [reason='<r>'] [reset='<t>'] state=<file>
#
# Siblings (`ensure-checkout.sh`, `preamble.sh`, `run-lock.sh`, `find-task-pr.sh`,
# `blocker-state.sh`, `find-blocking-decision.sh`, `milestone-gate.sh`, `find-marker.sh`,
# `run-child.sh`, `item-id.sh`, `pr-loop.sh`, `item-outcome.sh`) are found through
# KP_GH_LIB_BIN, default this script's directory, and `send.sh` through KP_MSG_ME_SEND,
# so offline tests can shadow them; `gh` comes from PATH.
#
# Exit: 0 merged or a --dry-run plan · 3 still running · 4 any other named outcome ·
# 5 capacity-limit · 1 no named outcome reachable (state file unreadable or unwritable,
# an unexpected read failure) · 2 bad arguments, wrong checkout, or a preamble
# guard/project failure.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export KP_GH_LIB_BIN="${KP_GH_LIB_BIN:-$here}"

# Issue bodies, comments and titles never reach a shell: Python runs every call as an
# argument vector and handles them only as strings.
exec python3 "$(dirname "${BASH_SOURCE[0]}")"/py/task_loop.py "$@" </dev/null
