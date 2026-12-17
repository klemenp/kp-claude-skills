#!/usr/bin/env bash
# Fake resolve-board.sh: logs the call and prints a board with a Status field, or fails on
# FAKE_BOARD_FAIL; FAKE_NO_DONE drops the `Done` option.
set -euo pipefail
echo "resolve-board $1 $2" >> "$FAKE_LOG"
[ "${FAKE_BOARD_FAIL:-}" = 1 ] && { echo "board not found" >&2; exit 1; }
done_option=', {"id": "opt_done", "name": "Done"}'
[ "${FAKE_NO_DONE:-}" = 1 ] && done_option=''
echo "{\"projectId\": \"PVT_fake\", \"ownerType\": \"user\",
  \"status\": {\"fieldId\": \"PVTSSF_status\", \"options\": [{\"id\": \"opt_ready\", \"name\": \"Ready\"}$done_option]},
  \"priority\": null}"
