#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Run inside the storage test VM after the management policy switch.
set -euo pipefail

require_denial() {
  local status=0
  nc "$@" || status=$?
  if ((status != 1)); then
    printf 'Expected a blocked connection, got exit %s for nc %s\n' "$status" "$*" >&2
    return 1
  fi
}

probes=()
for port in 22 80 443; do
  require_denial -4 -z -w 2 -s 172.18.0.2 172.18.0.1 "$port" &
  probes+=("$!")
  require_denial -6 -z -w 2 -s fd42:99::3 fd42:99::1 "$port" &
  probes+=("$!")
done

failed=0
for pid in "${probes[@]}"; do
  wait "$pid" || failed=1
done
exit "$failed"
