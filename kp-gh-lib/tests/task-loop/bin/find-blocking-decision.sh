#!/usr/bin/env bash
# shellcheck source=/dev/null
. "$(dirname "$0")/fake-lib.sh"
record "find-blocking-decision $*"
fixture_for_call find-blocking-decision json
