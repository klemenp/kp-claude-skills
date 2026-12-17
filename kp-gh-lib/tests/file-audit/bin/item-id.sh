#!/usr/bin/env bash
# Fake item-id.sh: logs the call and reports the issue off the board, or on it with the
# item id in FAKE_ITEM_ID.
set -euo pipefail
echo "item-id $2" >> "$FAKE_LOG"
item_id=null
[ -n "${FAKE_ITEM_ID:-}" ] && item_id="\"$FAKE_ITEM_ID\""
echo "{\"itemId\": $item_id, \"status\": null, \"statusOptionId\": null, \"contentId\": \"I_fake\"}"
