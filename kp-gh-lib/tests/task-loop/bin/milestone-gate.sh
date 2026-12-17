#!/usr/bin/env bash
# shellcheck source=/dev/null
. "$(dirname "$0")/fake-lib.sh"
fail_if_asked milestone-gate
fixture milestone-gate.json
