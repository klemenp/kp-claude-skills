# shellcheck shell=bash
# Shared by the fakes: a case's fixture before the suite's default, the call log, and a
# fixture chosen by how many times the fake has been called.
fixture() {
  if [ -f "$FAKE_DIR/$1" ]; then cat "$FAKE_DIR/$1"; else cat "$FAKE_DIR/../../$1"; fi
}

record() { printf '%s\n' "$*" >> "$FAKE_STATE/calls"; }

# The 1-based number of this call to <name>, counted in $FAKE_STATE/<name>-calls.
call_number() {
  local counter="$FAKE_STATE/$1-calls" n
  n=$(($(cat "$counter" 2>/dev/null || echo 0) + 1))
  echo "$n" > "$counter"
  echo "$n"
}

# The case's <name>.call<j>.<ext> with the highest j not above this call's number, else
# fixture <name>.<ext>.
fixture_for_call() {
  local name=$1 ext=$2 n j
  n="$(call_number "$name")"
  for ((j = n; j >= 1; j--)); do
    if [ -f "$FAKE_DIR/$name.call$j.$ext" ]; then
      cat "$FAKE_DIR/$name.call$j.$ext"
      return
    fi
  done
  fixture "$name.$ext"
}

# A helper fake that fails like the real one when the case has <name>.fail.
fail_if_asked() {
  if [ -f "$FAKE_DIR/$1.fail" ]; then
    echo "boom" >&2
    exit 1
  fi
}
