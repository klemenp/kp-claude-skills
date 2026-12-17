#!/usr/bin/env bash
# Fake pr-loop.sh: start and each --wait replay pr-loop-start.out / pr-loop-wait.out (or
# pr-loop-wait.call<j>.out), whose first line is the exit code and the rest stdout.
set -euo pipefail
# shellcheck source=/dev/null
. "$(dirname "$0")/fake-lib.sh"
if [ "$1" = start ]; then
  record "pr-loop $*"
  reply="$(fixture pr-loop-start.out)"
else
  record "pr-loop --wait"
  reply="$(fixture_for_call pr-loop-wait out)"
fi
tail -n +2 <<<"$reply"
exit "$(head -n 1 <<<"$reply")"
