#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Keep concurrent fixtures inside a single derivation's CPU budget.
set -euo pipefail

if [[ ${1:-} == --group ]]; then
  group=${2:?Missing fixture script}
  work=$(mktemp -d)
  export HOME="$work/home" TMPDIR="$work" TMP="$work" TEMP="$work"
  mkdir "$HOME"
  cp -R "$MAESTRO_SYSTEM_ROOT" "$work/source"
  cd "$work/source"
  export MAESTRO_SYSTEM_ROOT="$PWD"

  # Flush each suite's output together, including failures.
  status=0
  bash -eo pipefail "$group" >"$work/log" 2>&1 || status=$?
  printf '%s fixture group %s took %ss (exit %s)\n' "${MAESTRO_FIXTURE_LABEL:-Security}" "${group##*/}" "$SECONDS" "$status"
  cat "$work/log"
  exit "$status"
fi

(( $# > 0 )) || exit 1
workers=${NIX_BUILD_CORES:-1}
[[ $workers =~ ^[1-9][0-9]*$ ]] || workers=1
((workers <= 3)) || workers=3
# GNU xargs waits for each group and fails if any invocation fails.
printf '%s\0' "$@" | xargs -0 -n 1 -P "$workers" bash "$0" --group
