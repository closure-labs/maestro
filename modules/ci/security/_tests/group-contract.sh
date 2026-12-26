#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Check isolation and failure propagation with no real publication inputs.
set -euo pipefail
runner=$(dirname "$0")/run-groups.sh
sandbox=$(mktemp -d)
export MAESTRO_SYSTEM_ROOT="$sandbox/source"
mkdir "$MAESTRO_SYSTEM_ROOT"
cat >"$sandbox/pass" <<'SH'
[[ $PWD == "$MAESTRO_SYSTEM_ROOT" ]]
mkdir "$HOME/only-once" "$TMPDIR/only-once" ./only-once
SH
cat >"$sandbox/fail" <<'SH'
false | true
echo "failure was ignored"
SH

for cores in 1 2 3; do
  export NIX_BUILD_CORES=$cores
  suites=("$sandbox/pass" "$sandbox/pass" "$sandbox/pass")
  if ((cores == 2)); then
    suites+=("$sandbox/pass" "$sandbox/pass")
  fi
  bash "$runner" "${suites[@]}"
  for position in "${!suites[@]}"; do
    groups=("${suites[@]}")
    groups[position]="$sandbox/fail"
    if bash "$runner" "${groups[@]}" >"$sandbox/log" 2>&1; then
      echo "Ignored fixture failure in group $position" >&2
      exit 1
    fi
    grep -q 'group fail .*exit 1)' "$sandbox/log"
    [[ $(grep -c 'group pass .*exit 0)' "$sandbox/log") == "$((${#suites[@]} - 1))" ]]
  done
done
