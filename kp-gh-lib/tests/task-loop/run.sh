#!/usr/bin/env bash
# Drives task-loop.sh through each cases/<name>/ fixture against the fakes in bin/: fake
# GitHub reads (gh, find-task-pr.sh, blocker-state.sh, find-blocking-decision.sh,
# milestone-gate.sh, find-marker.sh, item-id.sh, item-outcome.sh), a fake run-child.sh
# and pr-loop.sh that answer at once, a recording send.sh, and the real run-lock.sh. A
# case's own <file> replaces the suite's default beside this script; <name>.call<j>.<ext>
# answers call j onwards. Each case runs `start`, re-waits until a terminal line, and
# checks that line and its exit code (`expected`), the final state file (`state.expected`:
# phase outcome, or `none`; `audit.expected`: its `audit` key, compact JSON), the calls it
# must make (`calls.expected`), those it must not
# (`absent-calls.expected`), the whole call sequence when it has `calls.exact`, whole
# lines of the final output (`output.expected`), its send.sh calls (`notify.expected`,
# none without one) and the item's lock file: held between `start` and the terminal
# exit, gone after it, unless `lock.seed` pre-seeds another live holder (`lock.expected`).
# Every case checks that no board Status is written. `args` holds extra start flags.
# Offline — no `claude`, no GitHub — so this runs in CI.
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo_root="$(cd "$here/../../.." && pwd)"
script="$repo_root/kp-gh-lib/scripts/task-loop.sh"
# Physical path: task-loop.sh resolves --log-dir, and macOS temp dirs sit behind /private.
work="$(cd "$(mktemp -d)" && pwd -P)"
trap 'rm -rf "$work"' EXIT
export PATH="$here/bin:$PATH" KP_GH_LIB_BIN="$here/bin" KP_MSG_ME_SEND="$here/bin/send.sh"
# The lock owner: this shell, alive for every start and --wait of the run.
export CLAUDE_PID=$$
MAX_WAITS=20
failures=0

check() {
  local label=$1 result=$2
  echo "-> $label: $result"
  [ "$result" = ok ] || failures=$((failures + 1))
}

# The lines of <file> the call log (or output) <log> lacks, with paths made portable.
missing_lines() { sed "s#$log_dir#LOG#g" "$2" 2>/dev/null | grep -vxFf - "$1"; }

for case_dir in "$here"/cases/*/; do
  name="$(basename "$case_dir")"
  echo "== $name"
  export FAKE_DIR="${case_dir%/}" FAKE_STATE="$work/$name"
  log_dir="$work/$name/logs"
  lock="$FAKE_STATE/ws/.kp-locks/demo-7.lock"
  mkdir -p "$log_dir"
  : > "$FAKE_STATE/calls"
  if [ -f "$FAKE_DIR/lock.seed" ]; then
    mkdir -p "$(dirname "$lock")"
    cp "$FAKE_DIR/lock.seed" "$lock"
  fi
  extra=()
  [ -f "$FAKE_DIR/args" ] && read -ra extra < "$FAKE_DIR/args"
  state_file="$log_dir/task-loop-demo-7.state.json"

  "$script" start example-org/demo 7 --project example-org/4 --log-dir "$log_dir" "${extra[@]}" \
    > "$work/$name.out" 2>&1
  status=$?
  if [ "$status" -eq 3 ]; then
    if [ -f "$lock" ]; then check "$name lock held while running" ok
    else check "$name lock held while running" MISSING; fi
  fi
  waits=0
  while [ "$status" -eq 3 ] && [ "$waits" -lt "$MAX_WAITS" ]; do
    "$script" --wait "$state_file" --wait-max-sec 5 > "$work/$name.out" 2>&1
    status=$?
    waits=$((waits + 1))
  done

  actual="$(printf '%s\nexit %s' "$(tail -1 "$work/$name.out" | sed "s#$log_dir#LOG#g")" "$status")"
  if [ "$actual" = "$(cat "$FAKE_DIR/expected")" ]; then
    check "$name terminal line" ok
  else
    printf 'expected: %s\nactual:   %s\n' "$(cat "$FAKE_DIR/expected")" "$actual"
    cat "$work/$name.out"
    check "$name terminal line" MISMATCH
  fi

  if [ -f "$state_file" ]; then
    state="$(jq -r '"\(.phase) \(.outcome)"' "$state_file")"
  else
    state=none
  fi
  if [ "$state" = "$(cat "$FAKE_DIR/state.expected")" ]; then
    check "$name state file" ok
  else
    printf 'expected: %s\nactual:   %s\n' "$(cat "$FAKE_DIR/state.expected")" "$state"
    check "$name state file" MISMATCH
  fi

  if [ -f "$FAKE_DIR/audit.expected" ]; then
    audit="$(jq -c .audit "$state_file" 2>/dev/null)"
    if [ "$audit" = "$(cat "$FAKE_DIR/audit.expected")" ]; then check "$name audit read" ok
    else printf 'expected: %s\nactual:   %s\n' "$(cat "$FAKE_DIR/audit.expected")" "$audit"
      check "$name audit read" MISMATCH; fi
  fi

  if [ -f "$FAKE_DIR/calls.expected" ]; then
    missing="$(missing_lines "$FAKE_DIR/calls.expected" "$FAKE_STATE/calls")"
    if [ -z "$missing" ]; then check "$name calls" ok
    else printf 'missing calls:\n%s\n' "$missing"; check "$name calls" MISMATCH; fi
  fi

  if [ -f "$FAKE_DIR/calls.exact" ]; then
    if diff <(sed "s#$log_dir#LOG#g" "$FAKE_STATE/calls") "$FAKE_DIR/calls.exact"; then
      check "$name exact calls" ok
    else
      check "$name exact calls" MISMATCH
    fi
  fi

  if [ -f "$FAKE_DIR/absent-calls.expected" ]; then
    present="$(sed "s#$log_dir#LOG#g" "$FAKE_STATE/calls" | grep -xFf "$FAKE_DIR/absent-calls.expected")"
    if [ -z "$present" ]; then check "$name absent calls" ok
    else printf 'unexpected calls:\n%s\n' "$present"; check "$name absent calls" MISMATCH; fi
  fi

  if [ -f "$FAKE_DIR/output.expected" ]; then
    missing="$(missing_lines "$FAKE_DIR/output.expected" "$work/$name.out")"
    if [ -z "$missing" ]; then check "$name output" ok
    else printf 'missing output lines:\n%s\n' "$missing"; cat "$work/$name.out"; check "$name output" MISMATCH; fi
  fi

  sends="$(grep '^send ' "$FAKE_STATE/calls" | sed "s#$log_dir#LOG#g")"
  expected_sends="$(cat "$FAKE_DIR/notify.expected" 2>/dev/null)"
  if [ "$sends" = "$expected_sends" ]; then
    check "$name notify" ok
  else
    printf 'expected sends: %s\nactual sends:   %s\n' "$expected_sends" "$sends"
    check "$name notify" MISMATCH
  fi

  board_writes="$(grep -E '^(set-status|gh project)' "$FAKE_STATE/calls")"
  if [ -z "$board_writes" ]; then check "$name no Status write" ok
  else printf 'board writes:\n%s\n' "$board_writes"; check "$name no Status write" MISMATCH; fi

  if [ -f "$FAKE_DIR/lock.expected" ]; then
    if cmp -s "$lock" "$FAKE_DIR/lock.expected"; then check "$name lock untouched" ok
    else check "$name lock untouched" MISMATCH; fi
  elif [ -e "$lock" ]; then
    check "$name lock released" "LEFT: $(cat "$lock")"
  else
    check "$name lock released" ok
  fi
done

# Bad arguments and a wrong checkout exit 2 without touching anything.
export FAKE_DIR="$here/cases/build-then-merged" FAKE_STATE="$work/bad-args"
mkdir -p "$FAKE_STATE"
"$script" start example-org/demo > /dev/null 2>&1
if [ $? -eq 2 ]; then check "missing item number" ok; else check "missing item number" MISMATCH; fi
"$script" start example-org/demo 7 --max-cycles x > /dev/null 2>&1
if [ $? -eq 2 ]; then check "bad --max-cycles" ok; else check "bad --max-cycles" MISMATCH; fi
"$script" --wait > /dev/null 2>&1
if [ $? -eq 2 ]; then check "--wait without a state file" ok; else check "--wait without a state file" MISMATCH; fi
FAKE_CHECKOUT_FAIL=1 "$script" start example-org/demo 7 --log-dir "$work/bad-args" > /dev/null 2>&1
if [ $? -eq 2 ]; then check "not the primary checkout" ok; else check "not the primary checkout" MISMATCH; fi

[ "$failures" -eq 0 ] || { echo "$failures check(s) failed"; exit 1; }
echo "all task-loop checks passed"
