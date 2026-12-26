#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

# Read only fixed-output identities. Never evaluate the flake, use a lock
# URL as a substituter or accept any extra keys during setup.
nix_cli=${1:?Missing verified Nix executable}
hashes=$(jq -er '
  .nodes as $nodes | $nodes[.root].inputs as $inputs |
  $nodes[$inputs.devenv].inputs.nixpkgs as $dev |
  [$nodes[$inputs.nixpkgs], $nodes[$nodes[$dev].inputs["nixpkgs-src"]]]
  | map(.locked.narHash)
  | select(all(.[]; type == "string" and test("^sha256-[A-Za-z0-9+/]{43}=$")))
  | .[]' "${2:?Missing flake lock}")
paths=()
while IFS= read -r hash; do
  path=$("${nix_cli%/*}/nix-store" --print-fixed-path --recursive sha256 "$hash" source)
  [[ $path =~ ^/nix/store/[a-z0-9]{32}-source$ ]]
  paths+=("$path")
done <<<"$hashes"
[[ ${#paths[@]} == 2 ]]
printf 'Fetching locked verification sources %s and %s\n' "${paths[@]}"
# The two nixpkgs snapshots have independent content addresses. Start both
# transfers inside the existing setup deadline and reap both even on a miss.
if [[ ${paths[0]} == "${paths[1]}" ]]; then paths=("${paths[0]}"); fi
workers=()
for path in "${paths[@]}"; do
  "$nix_cli" copy --from https://cache.nixos.org/ "$path" &
  workers+=("$!")
done
status=0
for worker in "${workers[@]}"; do
  wait "$worker" || status=1
done
(( status == 0 )) || exit 1
echo 'Verification sources ready'
