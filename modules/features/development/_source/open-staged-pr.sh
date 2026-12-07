#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
exec python3 "$MAESTRO_OPEN_STAGED_PR_SOURCE" "$@"
