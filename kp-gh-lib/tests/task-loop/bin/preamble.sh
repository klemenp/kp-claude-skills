#!/usr/bin/env bash
# shellcheck source=/dev/null
. "$(dirname "$0")/fake-lib.sh"
record "preamble $*"
fixture preamble.json
