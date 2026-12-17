#!/usr/bin/env bash
# Fake run-child.sh: a launch records the prompt and its --model and --timeout-min (no
# path, so the line is the same on every machine) and writes the case's build.log, if
# any, to the log; a wait answers at once with the case's wait.txt result.
set -euo pipefail
# shellcheck source=/dev/null
. "$(dirname "$0")/fake-lib.sh"
if [ "$1" = --wait ]; then
  printf '%s log=%s\n' "$(fixture wait.txt)" "$2"
  exit 0
fi
log='' model='' timeout=''
while [ "$1" != -- ]; do
  case "$1" in
    --log) log=$2; shift ;;
    --model) model=$2; shift ;;
    --timeout-min) timeout=$2; shift ;;
  esac
  shift
done
shift
if [ -f "$FAKE_DIR/build.log" ]; then cp "$FAKE_DIR/build.log" "$log"; else : > "$log"; fi
record "launch $*"
record "launch-args --model $model --timeout-min $timeout"
echo "status: running"
exit 3
