#!/usr/bin/env bash
# shellcheck source=/dev/null
. "$(dirname "$0")/fake-lib.sh"
fail_if_asked blocker-state
fixture blocker-state.json
