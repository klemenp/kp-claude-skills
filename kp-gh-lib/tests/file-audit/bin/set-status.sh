#!/usr/bin/env bash
# Fake set-status.sh: logs the item and option it moves, and prints the move.
set -euo pipefail
echo "set-status $2 $4" >> "$FAKE_LOG"
echo "{\"itemId\": \"$2\", \"fieldId\": \"$3\", \"optionId\": \"$4\"}"
