#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

repo_root=${MAESTRO_SYSTEM_ROOT:-}
if [[ -z "$repo_root" ]]; then
  repo_root=$(git rev-parse --show-toplevel)
fi
cd "$repo_root"

release=$(python3 "$MAESTRO_DETERMINATE_RELEASE" latest flake.lock)
version=${release%% *}
pending=$(mktemp -d)
trap 'rm -rf -- "$pending"' EXIT

nix run --accept-flake-config .#devenv -- update
# A bare FlakeHub version is a range. Override only this resolution with
# "=X.Y.Z", preserving the declared wildcard for subsequent lock validation.
nix flake update --accept-flake-config \
  --override-input determinate "https://flakehub.com/f/DeterminateSystems/determinate/%3D$version" \
  --output-lock-file "$pending/flake.lock"
python3 "$MAESTRO_DETERMINATE_RELEASE" verify flake.lock "$pending/flake.lock" "$release"
mv -- "$pending/flake.lock" flake.lock
