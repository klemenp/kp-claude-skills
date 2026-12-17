#!/usr/bin/env bash
# The real run-lock.sh, recorded: the lock file itself is what the suite checks.
# shellcheck source=/dev/null
. "$(dirname "$0")/fake-lib.sh"
record "run-lock $1"
exec "$(dirname "$0")/../../../scripts/run-lock.sh" "$@"
