#!/usr/bin/env bash
# Drives units.py against a throwaway git repository and a matrix JSON: one part for a
# unit within --max-files and for a unit with no files, the exact parts of a fixed tree
# split at --max-files 3 (run twice), every file in exactly one part at several caps,
# unit-level fields unchanged by splitting, and --max-files below 1. Offline, so CI runs it.
set -uo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo_root="$(cd "$here/../../.." && pwd)"
script="$repo_root/kp-audit-alignment/scripts/units.py"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
clone="$work/be"
failures=0

check() {
  local label=$1 result=$2
  echo "-> $label: $result"
  [ "$result" = ok ] || failures=$((failures + 1))
}

# expect <label> <actual> <expected>
expect() {
  if [ "$2" = "$3" ]; then
    check "$1" ok
  else
    printf 'expected: %s\nactual:   %s\n' "$3" "$2"
    check "$1" MISMATCH
  fi
}

# The tree: the root, a/ (2 files), b/ (5 files), nested b/c/ (1), d/ (2) and e/ (1).
mkdir -p "$clone"
git -C "$clone" init -q
for file in root.txt a/x1 a/x2 b/y1 b/y2 b/y3 b/y4 b/y5 b/c/z1 d/w1 d/w2 e/q1; do
  mkdir -p "$clone/$(dirname "$file")"
  echo "$file" > "$clone/$file"
done
git -C "$clone" add -A
git -C "$clone" -c user.name=fixture -c user.email=fixture@example.invalid commit -q -m fixture
sha="$(git -C "$clone" rev-parse HEAD)"

# EXPORT: 9 traced files (code: b/ expands to b/ and b/c/) plus untraced d/w2 and a/x1,
# which is also traced — 11 distinct files. OTHER: one file. NONE: uncovered, no files.
jq -n --arg sha "$sha" '{
  scope: {kind: "all", value: null},
  areas: {EXPORT: "example-org/be", OTHER: "example-org/be", NONE: "example-org/be"},
  shas: {"example-org/be": $sha},
  covered: {
    "REQ-EXPORT-001": {repo: "example-org/be", items: [{item: "example-org/be#1",
      files: ["root.txt", "a/x1", "a/x2", "b/y1", "b/y2"], code: ["b/", "d/w1"]}]},
    "REQ-OTHER-001": {repo: "example-org/be", items: [{item: "example-org/be#2",
      files: ["e/q1"], code: []}]}},
  uncovered: ["REQ-NONE-001"],
  untraced: {"example-org/be": ["d/w2", "a/x1"]},
  noSpecRef: []}' > "$work/matrix.json"

# units <max-files or ""> — units.py's output; "" runs with the default cap.
units() {
  if [ -n "$1" ]; then
    "$script" "$work/matrix.json" --clone "example-org/be=$clone" --max-files "$1"
  else
    "$script" "$work/matrix.json" --clone "example-org/be=$clone"
  fi
}

unit() { jq -c --arg area "$2" ".units[] | select(.area == \$area) | $3" "$1"; }

echo "== within the cap: one part"
units "" > "$work/default.json"
expect "exits 0 at the default cap" "$?" "0"
expect "the part's key and pathsHash are the unit's" \
  "$(unit "$work/default.json" EXPORT '[(.parts | length), .parts[0].key == .cacheKey, .parts[0].pathsHash == .pathsHash]')" \
  '[1,true,true]'
expect "the part's lists are sorted copies, a path in both kept in both" \
  "$(unit "$work/default.json" EXPORT '[.parts[0].paths == (.paths | sort), .parts[0].untraced]')" \
  '[true,["a/x1","d/w2"]]'
expect "a unit with no files has one part with empty lists" \
  "$(unit "$work/default.json" NONE '.parts')" \
  "[$(unit "$work/default.json" NONE '{key: .cacheKey, paths: [], untraced: [], pathsHash: .pathsHash}')]"

echo "== over the cap: the exact parts at --max-files 3"
units 3 > "$work/split3.json"
expect "exits 0" "$?" "0"
expect "root and a/ share a part, b/ is cut 3 + 2 and b/c/ joins the remainder, d/ starts a new part" \
  "$(unit "$work/split3.json" EXPORT '[.parts[] | [.key, .paths, .untraced]]')" \
  '[["EXPORT.p1",["a/x1","a/x2","root.txt"],[]],["EXPORT.p2",["b/y1","b/y2","b/y3"],[]],["EXPORT.p3",["b/c/z1","b/y4","b/y5"],[]],["EXPORT.p4",["d/w1"],["d/w2"]]]'
expected_hash="$(python3 -c 'import hashlib; print(hashlib.sha256(b"d/w1\n--untraced--\nd/w2").hexdigest())')"
expect "a part's pathsHash is the unit formula on its own lists" \
  "$(unit "$work/split3.json" EXPORT '.parts[3].pathsHash')" "\"$expected_hash\""
expect "a unit within the cap keeps one part" "$(unit "$work/split3.json" OTHER '[.parts[].key]')" '["OTHER"]'
units 3 > "$work/split3-again.json"
expect "a second run gives equal output" \
  "$(cmp -s "$work/split3.json" "$work/split3-again.json" && echo equal || echo differs)" "equal"

echo "== every file in exactly one part"
for cap in 1 2 3 4 5 10; do
  units "$cap" > "$work/cap.json"
  expect "--max-files $cap: parts of at most $cap, covering the 11 files once each, keys p1…" \
    "$(jq -c --argjson cap "$cap" '.units[] | select(.area == "EXPORT") | [
      ([.parts[] | (.paths + .untraced) | length] | max <= $cap),
      ([.parts[] | .paths[], .untraced[]] | sort) == ((.paths + .untraced) | unique),
      ([.parts[].key] == [range(1; (.parts | length) + 1) | "EXPORT.p\(.)"])]' "$work/cap.json")" \
    '[true,true,true]'
done

echo "== unit-level fields unchanged by splitting"
units 2 > "$work/split2.json"
units 1000 > "$work/whole.json"
expect "paths, untraced and pathsHash match at --max-files 2 and 1000" \
  "$(jq -c '[.units[] | [.cacheKey, .paths, .untraced, .pathsHash]]' "$work/split2.json")" \
  "$(jq -c '[.units[] | [.cacheKey, .paths, .untraced, .pathsHash]]' "$work/whole.json")"
expect "the unit-level untraced list keeps its build order" \
  "$(unit "$work/split2.json" EXPORT '.untraced')" '["d/w2","a/x1"]'

echo "== bad arguments"
units 0 > /dev/null 2>&1
expect "--max-files 0 exits 2" "$?" "2"
units -1 > /dev/null 2>&1
expect "--max-files -1 exits 2" "$?" "2"

if [ "$failures" -ne 0 ]; then
  echo "FAILED: $failures check(s)"
  exit 1
fi
echo "all units checks passed"
