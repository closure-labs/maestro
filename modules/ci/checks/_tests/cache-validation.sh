#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
: "${MAESTRO_CI_CACHE_VALIDATION:?}"
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)
temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
mkdir -p "$temporary/bin"
export MAESTRO_CI_PATH_PREFIX="$temporary/bin"
export CACHIX_MAESTRO_AUTH_TOKEN=fixture-maestro-token FAKE_CACHE_FIXTURE="$temporary"
export CACHIX_MAESTRO_PUBKEY='maestro.cachix.org-1:fGFZFVwe2ZHEBENWZLHVzERZrz2c50ru+g0UewH68I0='
# A stale ambient generic token/destination must not select another cache.
export CACHIX_AUTH_TOKEN=fixture-stale-token CACHIX_CACHE_NAME=retired-cache
export GITHUB_ACTIONS=false
# Two roots occur throughout all validation targets to prove deduplication
# without relying on fixture-only subsets of the actual repository plan.
first=/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-validation-one
second=/nix/store/bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb-validation-two
export DECISION_PRODUCT="$temporary/product.json" DECISION_SCANS="$temporary/scans.json"
system=/nix/store/cccccccccccccccccccccccccccccccc-appliance
jq -n --arg first "$first" --arg second "$second" --arg system "$system" \
  --slurpfile policy "$root/modules/ci/authority/_source/decision-policy.json" '
  def row($path): {storePath:$path, narHash:("sha256-" + ("A" * 43) + "=")};
  $policy[0].cachePublication as $scope |
  {products:{maestro:row($system)},
   roots:({installer:row($system)} + ($scope.roots | map({key:.,value:row(if . == "maestroctl" then $first else $second end)}) | from_entries)),
   cachePublication:($scope + {closure:([$first,$second] |
     map({key:.,value:{narHash:row(.).narHash,references:[]}}) | from_entries)})}
' >"$DECISION_PRODUCT"
jq '.cachePublication.closure' "$DECISION_PRODUCT" >"$temporary/local.json"
printf '{}\n' >"$DECISION_SCANS"
cat >"$temporary/bin/maestro-ci-decision-publication" <<'ADMISSION'
#!/usr/bin/env bash
set -euo pipefail
[[ ${PUBLICATION_PURPOSE:?} == rolling ]]
[[ ${FAIL_ADMISSION:-false} != true ]]
printf 'admitted\n' >>"${FAKE_CACHE_FIXTURE:?}/admission"
ADMISSION
sed -i "1c#!${BASH}" "$temporary/bin/maestro-ci-decision-publication"
chmod +x "$temporary/bin/maestro-ci-decision-publication"
cat >"$temporary/bin/maestro-ci-decision-handoff" <<'HANDOFF'
#!/usr/bin/env bash
set -euo pipefail
[[ ${FAIL_HANDOFF:-false} != true ]]
printf 'verified\n' >>"${FAKE_CACHE_FIXTURE:?}/handoff"
HANDOFF
sed -i "1c#!${BASH}" "$temporary/bin/maestro-ci-decision-handoff"
chmod +x "$temporary/bin/maestro-ci-decision-handoff"
jq -n --slurpfile contract "$root/modules/ci/graph/_lib/plans.json" --arg first "$first" --arg second "$second" '
  {schemaVersion:2,plan:"maestro-validation",flake:"path:/fixture",failureCount:0,
   targetCount:($contract[0].validation.targets | length),
   results:[$contract[0].validation.targets[] |
     {name,attribute,status:"success",outputs:[$second,$first,$first]}]}
' >"$temporary/valid.json"
cat >"$temporary/bin/nix" <<'NIX'
#!/usr/bin/env bash
set -euo pipefail
[[ "$1 $2 $3" == "path-info --json --recursive" ]]
shift 3
printf '%s\n' "$@" >"${FAKE_CACHE_FIXTURE:?}/queried"
[[ ${FAKE_CACHE_MISSING:-false} != true ]]
cat "$FAKE_CACHE_FIXTURE/local.json"
NIX
cat >"$temporary/bin/cachix" <<'CACHIX'
#!/usr/bin/env bash
set -euo pipefail
[[ "$1 $2" == 'push maestro' ]]
[[ ${CACHIX_AUTH_TOKEN:?} == fixture-maestro-token ]]
cat >"${FAKE_CACHE_FIXTURE:?}/published"
CACHIX
sed -i "1c#!${BASH}" "$temporary/bin/nix" "$temporary/bin/cachix"
chmod +x "$temporary/bin/nix" "$temporary/bin/cachix"
"$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
printf '%s\n' "$first" "$second" >"$temporary/expected"
cmp "$temporary/expected" "$temporary/published"
cmp "$temporary/expected" "$temporary/queried"
reject() {
  rm -f "$temporary/published" "$temporary/queried"
  if "$@" >"$temporary/rejected.log" 2>&1; then
    printf 'Accepted invalid validation publication: %s\n' "$*" >&2
    exit 1
  fi
  [[ ! -e $temporary/published ]]
}
# Neither historical scopes nor mismatched local closure metadata can publish.
jq 'del(.cachePublication)' "$DECISION_PRODUCT" >"$temporary/historical.json"
DECISION_PRODUCT="$temporary/historical.json" reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
[[ ! -e $temporary/queried ]]
jq '.cachePublication.roots += ["installer"]' "$DECISION_PRODUCT" >"$temporary/broad.json"
DECISION_PRODUCT="$temporary/broad.json" reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
[[ ! -e $temporary/queried ]]
jq --arg system "$system" '.cachePublication.closure | .[].references=[$system]' "$DECISION_PRODUCT" >"$temporary/local.json"
reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
[[ -e $temporary/queried ]]
jq '.cachePublication.closure' "$DECISION_PRODUCT" >"$temporary/local.json"
FAIL_ADMISSION=true reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
[[ ! -e $temporary/queried ]]
FAIL_HANDOFF=true reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
for alteration in \
  '.schemaVersion=1' \
  '.plan="maestro-publish"' \
  '.failureCount=1' \
  '.results[0].status="failure"' \
  '.results[0].outputs=[]' \
  '.results[0].outputs=["/etc/passwd"]' \
  '.results[0].outputs=["/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-root/child"]' \
  '.results[0].outputs=["/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-root\nextra"]' \
  '.results[0].outputs=["/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-root\n"]' \
  '.results[0].attribute="packages.x86_64-linux.unrelated"' \
  '.results[0].name="unexpected"' \
  '.results=.results[1:] | .targetCount=(.results | length)' \
  '.results[0]=.results[1]' \
  '.extra=true'; do
  jq "$alteration" "$temporary/valid.json" >"$temporary/invalid.json"
  reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/invalid.json"
  [[ ! -e $temporary/queried ]]
done
printf '{malformed\n' >"$temporary/invalid.json"
reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/invalid.json"
[[ ! -e $temporary/queried ]]
# A later valid document cannot hide an invalid document, and even multiple
# valid documents must be refused before querying or publishing any roots.
jq '.failureCount=1' "$temporary/valid.json" >"$temporary/invalid.json"
cat "$temporary/valid.json" >>"$temporary/invalid.json"
reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/invalid.json"
[[ ! -e $temporary/queried ]]
cat "$temporary/valid.json" "$temporary/valid.json" >"$temporary/invalid.json"
reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/invalid.json"
[[ ! -e $temporary/queried ]]
FAKE_CACHE_MISSING=true reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
[[ -e $temporary/queried ]]
# Hosted execution is refused before even querying paths or inspecting a file.
GITHUB_ACTIONS=true reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/nonexistent.json"
[[ ! -e $temporary/queried ]]
CACHIX_MAESTRO_AUTH_TOKEN='' reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
[[ ! -e $temporary/queried ]]
CACHIX_MAESTRO_PUBKEY='' reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
[[ ! -e $temporary/queried ]]
CACHIX_MAESTRO_PUBKEY='wrong-cache-1:wrong-key' reject "$MAESTRO_CI_CACHE_VALIDATION" "$temporary/valid.json"
[[ ! -e $temporary/queried ]]
# The audit preserves its existing invocation and forwards an optional output
# manifest, including paths containing spaces, to the actual plan runner.
cat >"$temporary/bin/git" <<'GIT'
#!/usr/bin/env bash
exit 1
GIT
cat >"$temporary/bin/nix" <<'NIX'
#!/usr/bin/env bash
set -euo pipefail
[[ "$1 $2" == 'flake check' && $* == *'--no-write-lock-file'* ]]
NIX
cat >"$temporary/bin/maestro-ci-security-inventory-preflight" <<'PREFLIGHT'
#!/usr/bin/env bash
exit 0
PREFLIGHT
cat >"$temporary/bin/flake-plan-runner" <<'RUNNER'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$@" >"${FAKE_CACHE_FIXTURE:?}/runner-args"
RUNNER
sed -i "1c#!${BASH}" "$temporary/bin/git" "$temporary/bin/nix" \
  "$temporary/bin/maestro-ci-security-inventory-preflight" "$temporary/bin/flake-plan-runner"
chmod +x "$temporary/bin/"*
(
  unset MAESTRO_CI_AUDIT_MANIFEST
  PATH="$temporary/bin:$PATH" MAESTRO_SYSTEM_ROOT="$temporary" \
    bash "$root/modules/ci/checks/_source/repository-audit.sh" --no-write-lock-file
)
printf '%s\n' --flake "path:$temporary" --plan lib.ciPlans.x86_64-linux.validation >"$temporary/expected-args"
cmp "$temporary/expected-args" "$temporary/runner-args"
PATH="$temporary/bin:$PATH" MAESTRO_SYSTEM_ROOT="$temporary" \
  MAESTRO_CI_AUDIT_MANIFEST="$temporary/manifest with spaces.json" \
  bash "$root/modules/ci/checks/_source/repository-audit.sh" --no-write-lock-file
printf '%s\n' --manifest "$temporary/manifest with spaces.json" >>"$temporary/expected-args"
cmp "$temporary/expected-args" "$temporary/runner-args"
printf 'Validation cache fixtures passed.\n'
