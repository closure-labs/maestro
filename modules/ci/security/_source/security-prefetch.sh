#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
exec python3 -I "$MAESTRO_GRYPE_HANDOFF_SOURCE" prefetch
