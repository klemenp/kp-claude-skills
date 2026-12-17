#!/usr/bin/env bash
# Fake ensure-checkout.sh: the case's own checkout under its workspace, or exit 5 (not a
# primary checkout) when FAKE_CHECKOUT_FAIL is set.
set -euo pipefail
if [ -n "${FAKE_CHECKOUT_FAIL:-}" ]; then
  echo "ensure-checkout.sh: not the primary checkout" >&2
  exit 5
fi
mkdir -p "$FAKE_STATE/ws/demo"
echo "$FAKE_STATE/ws/demo"
