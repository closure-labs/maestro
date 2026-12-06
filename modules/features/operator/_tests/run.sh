#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

TEST_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
readonly TEST_ROOT

# Exact-head approval reads private evidence using the package token while the
# separate App token supplies organization membership and check authority.
yq -e '.permissions.packages == "read"' "$TEST_ROOT/.github/workflows/decision-authority.yml" >/dev/null
# shellcheck disable=SC2016
grep -Fq 'REGISTRY_TOKEN: ${{ github.token }}' "$TEST_ROOT/.github/workflows/decision-authority.yml"
grep -Fq 'oras login ghcr.io' "$TEST_ROOT/modules/ci/authority/_source/decision-check.sh"

fail() {
  printf 'FAIL: %s\n' "$1" >&2
  exit 1
}

assert_eq() {
  [ "$1" = "$2" ] || fail "expected '$2', got '$1'"
}

temporary="$(mktemp -d)"
trap 'rm -rf "$temporary"' EXIT

# Repository-wide identity, shell parsing, hash-update and CI runtime contracts
# run once under repository-policy, shell-lint and automation-fixtures.

# Fixed target resolution.
actual="$(
  MAESTRO_SYSTEM_ROOT="$TEST_ROOT" bash -c '
    source "$MAESTRO_SYSTEM_ROOT/modules/features/operator/cli/_source/lib/common.sh"
    maestro_default_target
    maestro_host_output_name
    maestro_nixos_rebuild_flake_ref
  '
)"
expected="$(
  printf 'maestro\nmaestro\npath:%s#maestro' "$TEST_ROOT"
)"
assert_eq "$actual" "$expected"

# Staging must work in the current feature layout without removed root directories.
mkdir -p "$temporary/managed/host" "$temporary/managed/modules/features/operator" "$temporary/managed/docs" "$temporary/managed/.tack"
for file in AGENTS.md CHANGELOG.md README.md flake.lock flake.nix; do
  touch "$temporary/managed/$file"
done
printf '{}\n' >"$temporary/managed/host/menu.nix"
printf '{}\n' >"$temporary/managed/modules/features/operator/example.nix"
printf 'fixture\n' >"$temporary/managed/docs/guide.md"
printf '{}\n' >"$temporary/managed/.tack/pins.lock.json"
git -C "$temporary/managed" init -q
actual="$(MAESTRO_SYSTEM_ROOT="$temporary/managed" bash -c '
  source "$1"
  maestro_stage_changes && git -C "$MAESTRO_SYSTEM_ROOT" diff --cached --name-only
' bash "$TEST_ROOT/modules/features/operator/cli/_source/lib/common.sh")"
grep -Fxq 'host/menu.nix' <<<"$actual" || fail "current host configuration was not staged"
grep -Fxq 'modules/features/operator/example.nix' <<<"$actual" || fail "feature implementation was not staged"
grep -Fxq '.tack/pins.lock.json' <<<"$actual" || fail "Tack lock was not staged"

# Boot staging builds while the operator selects it and follows the system
# profile, including when the operator boots an older generation manually.
mkdir -p "$temporary/managed/modules/features/operator/cli/_source/lib" \
  "$temporary/managed/modules/features/operator/menu/_source/backend" \
  "$temporary/boot-bin" "$temporary/running" "$temporary/staged" "$temporary/switched" \
  "$temporary/state" "$temporary/xo-runtime"
cp "$TEST_ROOT/modules/features/operator/cli/_source/lib/common.sh" \
  "$temporary/managed/modules/features/operator/cli/_source/lib/"
cp "$TEST_ROOT/modules/features/operator/menu/_source/backend/"{lib,state}.sh \
  "$temporary/managed/modules/features/operator/menu/_source/backend/"
ln -s "$temporary/running" "$temporary/booted-system"
ln -s "$temporary/running" "$temporary/current-system"
ln -s "$temporary/running" "$temporary/system-profile"
cat >"$temporary/boot-bin/nh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $1 == os ]]
case "$2" in
  boot) ln -sfn "$FIXTURE_STAGED_GENERATION" "$MAESTRO_SYSTEM_PROFILE" ;;
  switch)
    ln -sfn "$FIXTURE_SWITCHED_GENERATION" "$MAESTRO_SYSTEM_PROFILE"
    ln -sfn "$FIXTURE_SWITCHED_GENERATION" "$MAESTRO_CURRENT_SYSTEM"
    ;;
  *) exit 1 ;;
esac
EOF
cat >"$temporary/boot-bin/nixos-rebuild" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $1 == switch && $2 == --rollback ]]
ln -sfn "$FIXTURE_SWITCHED_GENERATION" "$MAESTRO_SYSTEM_PROFILE"
ln -sfn "$FIXTURE_SWITCHED_GENERATION" "$MAESTRO_CURRENT_SYSTEM"
EOF
cat >"$temporary/boot-bin/sudo" <<'EOF'
#!/usr/bin/env bash
exec "$@"
EOF
cat >"$temporary/boot-bin/id" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $1 == -u ]]
printf '1000\n'
EOF
cat >"$temporary/boot-bin/systemctl" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $1 = show && $3 = -p && $5 = --value ]]
case "$2:$4" in
  xo-server.service:LoadState|valkey-xo.service:LoadState) printf 'loaded\n' ;;
  xo-server.service:ActiveState) printf '%s\n' "${FIXTURE_XO_STATE:-active}" ;;
  xo-server.service:InvocationID) printf '%s\n' "$FIXTURE_XO_INVOCATION" ;;
  valkey-xo.service:ActiveState) printf 'active\n' ;;
  *) printf 'not-found\n' ;;
esac
EOF
for executable in "$temporary/boot-bin/"*; do
  sed -i "1c#!${BASH}" "$executable"
  chmod +x "$executable"
done
(
  export MAESTRO_SYSTEM_ROOT="$temporary/managed"
  export MAESTRO_SHARED_STATE_DIR="$temporary/state"
  export MAESTRO_BOOTED_SYSTEM="$temporary/booted-system"
  export MAESTRO_CURRENT_SYSTEM="$temporary/current-system"
  export MAESTRO_SYSTEM_PROFILE="$temporary/system-profile"
  export MAESTRO_XO_RUNTIME_DIR="$temporary/xo-runtime"
  export FIXTURE_STAGED_GENERATION="$temporary/staged"
  export FIXTURE_SWITCHED_GENERATION="$temporary/switched"
  export FIXTURE_XO_INVOCATION=0123456789abcdef0123456789abcdef
  xo_package=/nix/store/0123456789abcdfghijklmnpqrsvwxyz-xen-orchestra-ce-6.11.0
  ln -s "$xo_package" "$MAESTRO_XO_RUNTIME_DIR/package-$FIXTURE_XO_INVOCATION"
  cli="$TEST_ROOT/modules/features/operator/cli/_source/maestroctl.sh"
  run_boot_fixture() {
    PATH="$temporary/boot-bin:$PATH" bash "$@"
  }
  run_boot_fixture "$cli" status --json | jq -e --arg running "$temporary/running" --arg package "$xo_package" '
    .rebuildQueued == false and .system.bootedClosure == $running and .system.runningClosure == $running
    and .system.selectedClosure == $running and .system.runningXoPackage == $package
    and .system.serviceStates == {"xo-server.service":"active", "valkey-xo.service":"active", "xen-guest-agent.service":"unavailable"}
  ' >/dev/null
  grep -Fxq "Running XO package: $xo_package" <<<"$(run_boot_fixture "$cli" status)"
  run_boot_fixture "$cli" apply
  run_boot_fixture "$cli" status --json | jq -e --arg booted "$temporary/running" --arg switched "$temporary/switched" '
    .rebuildQueued == false and .lastApply.action == "switch" and .system.bootedClosure == $booted
    and .system.runningClosure == $switched and .system.selectedClosure == $switched
  ' >/dev/null
  run_boot_fixture "$cli" boot
  printf '\n# edit after staging\n' >> "$temporary/managed/host/menu.nix"
  run_boot_fixture "$cli" status --json | jq -e --arg booted "$temporary/running" --arg switched "$temporary/switched" --arg staged "$temporary/staged" '
    .rebuildQueued and .lastApply.action == "boot" and .system.bootedClosure == $booted
    and .system.runningClosure == $switched and .system.selectedClosure == $staged
  ' >/dev/null
  test ! -e "$MAESTRO_SHARED_STATE_DIR/rebuild-on-boot.env"
  ln -sfn "$FIXTURE_STAGED_GENERATION" "$MAESTRO_BOOTED_SYSTEM"
  ln -sfn "$FIXTURE_STAGED_GENERATION" "$MAESTRO_CURRENT_SYSTEM"
  run_boot_fixture "$cli" status --json | jq -e --arg staged "$temporary/staged" '
    .rebuildQueued == false and .system.bootedClosure == $staged and .system.runningClosure == $staged
  ' >/dev/null

  # A live rollback changes the profile and running closure without rebooting.
  run_boot_fixture "$cli" rollback
  run_boot_fixture "$cli" status --json | jq -e --arg switched "$temporary/switched" --arg staged "$temporary/staged" '
    .rebuildQueued == false and .lastApply.action == "rollback" and .system.bootedClosure == $staged
    and .system.runningClosure == $switched and .system.selectedClosure == $switched
  ' >/dev/null
  FIXTURE_XO_INVOCATION=ffffffffffffffffffffffffffffffff run_boot_fixture "$cli" status --json \
    | jq -e '.system.runningXoPackage == null' >/dev/null
  FIXTURE_XO_STATE=failed run_boot_fixture "$cli" status --json \
    | jq -e '.system.serviceStates["xo-server.service"] == "failed" and .system.runningXoPackage == null' >/dev/null
  MAESTRO_SYSTEM_PROFILE="$temporary/missing-profile" run_boot_fixture "$cli" status --json \
    | jq -e '.system.selectedClosure == null and .rebuildQueued == false' >/dev/null
)

# First-install builds use Determinate Systems' unauthenticated bootstrap cache
# rather than the authenticated FlakeHub Cache endpoint.
actual="$(
  MAESTRO_SYSTEM_ROOT="$TEST_ROOT" bash -c '
    source "$MAESTRO_SYSTEM_ROOT/modules/features/operator/cli/_source/lib/common.sh"
    command=()
    maestro_append_first_install_nix_options command
    printf "%s\n" "${command[@]}"
  '
)"
grep -Fxq 'https://install.determinate.systems https://maestro.cachix.org https://xen-orchestra-ce.cachix.org https://devenv.cachix.org https://nix-community.cachix.org' \
  <<<"$actual" \
  || fail "first-install command omits a required binary cache"
grep -Fxq 'cache.flakehub.com-3:hJuILl5sVK4iKm86JzgdXW12Y2Hwd5G07qKtHTOcDCM= maestro.cachix.org-1:fGFZFVwe2ZHEBENWZLHVzERZrz2c50ru+g0UewH68I0= xen-orchestra-ce.cachix.org-1:WAOajkFLXWTaFiwMbLidlGa5kWB7Icu29eJnYbeMG7E= devenv.cachix.org-1:w1cLUi8dv3hnoSPGAuibQv+f9TZLr6cv/Hm9XgU50cw= nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs=' \
  <<<"$actual" \
  || fail "first-install command omits a required cache signing key"
if grep -Fxq 'https://cache.flakehub.com' <<<"$actual"; then
  fail "first-install command uses the authenticated FlakeHub Cache endpoint"
fi
grep -Fq '"https://install.determinate.systems"' \
  "$TEST_ROOT/modules/features/installer/_source/default.nix" \
  || fail "installer ISO omits the Determinate bootstrap cache"
grep -Fq 'squashfsCompression = "zstd -Xcompression-level 1";' \
  "$TEST_ROOT/modules/features/installer/_source/default.nix" \
  || fail "installer ISO does not pin fast SquashFS compression"
grep -Fq '"https://maestro.cachix.org"' \
  "$TEST_ROOT/modules/features/installer/_source/default.nix" \
  || fail "installer ISO omits the Maestro Cachix cache"
grep -Fq '"cache.flakehub.com-3:hJuILl5sVK4iKm86JzgdXW12Y2Hwd5G07qKtHTOcDCM="' \
  "$TEST_ROOT/modules/features/installer/_source/default.nix" \
  || fail "installer ISO omits the Determinate bootstrap cache key"
grep -Fq '"maestro.cachix.org-1:fGFZFVwe2ZHEBENWZLHVzERZrz2c50ru+g0UewH68I0="' \
  "$TEST_ROOT/modules/features/installer/_source/default.nix" \
  || fail "installer ISO omits the Maestro Cachix key"
if grep -Fq '"https://cache.flakehub.com"' "$TEST_ROOT/modules/features/installer/_source/default.nix"; then
  fail "installer ISO uses the authenticated FlakeHub Cache endpoint"
fi
grep -Fq 'applianceToplevel' "$TEST_ROOT/modules/features/installer/_source/default.nix" \
  || fail "installer ISO omits the Maestro appliance closure"
grep -Fq 'maestroMenu' "$TEST_ROOT/modules/features/installer/_source/default.nix" \
  || fail "installer ISO omits maestro-menu"
grep -Fq 'xenOrchestraCe' "$TEST_ROOT/modules/features/installer/_source/default.nix" \
  || fail "installer ISO omits Xen Orchestra"
grep -Fq 'default = "latest";' "$TEST_ROOT/modules/features/xo/options.nix" \
  || fail "Xen Orchestra does not select the latest package channel by default"
# The interpolation must remain literal in the Nix module source.
# shellcheck disable=SC2016
grep -Fq 'xoPackages.${config.maestro.xo.channel}' "$TEST_ROOT/modules/features/xo/options.nix" \
  || fail "Xen Orchestra package does not follow the configured channel"
if grep -Fq 'git ls-remote --tags' "$TEST_ROOT/modules/features/operator/menu/_source/backend/action.sh"; then
  fail "XOA update still depends on removed moving channel tags"
fi
# The variable reference must remain literal in the packaged command source.
# shellcheck disable=SC2016
grep -Fq '"$flake_ref#packages.x86_64-linux.xen-orchestra-ce.outPath"' \
  "$TEST_ROOT/modules/features/installer/_source/qualification-assets.sh" \
  || fail "installer workflow does not evaluate the exact Xen Orchestra output"
# The variable reference must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq 'maestro-ci-qualification-cache "$xo_out"' \
  "$TEST_ROOT/modules/features/installer/_source/qualification-assets.sh" \
  || fail "installer workflow does not verify that its Xen Orchestra output is cached"
grep -Fq 'xen-orchestra-supply-protector' \
  "$TEST_ROOT/modules/ci/graph/_lib/plans.json" \
  || fail "installer plan omits the upstream XO supply assertion"
grep -Fq 'relationshipType: "DESCRIBED_BY"' \
  "$TEST_ROOT/modules/features/installer/_source/qualification-assets.sh" \
  || fail "appliance SPDX does not link its XO component to upstream evidence"
# The variable reference must remain literal in the packaged command source.
# shellcheck disable=SC2016
grep -Fq 'check-jsonschema --schemafile "$MAESTRO_SPDX_SCHEMA"' \
  "$TEST_ROOT/modules/features/installer/_source/qualification-assets.sh" \
  || fail "enriched appliance SPDX is not schema validated"
grep -Fq 'DeterminateSystems/determinate-nix-action@61cbfe2efc2d4e7a8a6d56967c3c1058e846c858' \
  "$TEST_ROOT/.github/actions/setup-nix/action.yml" \
  || fail "installer workflow does not pin Determinate Nix to an immutable revision"
if grep -Fq 'magic-nix-cache-action' \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  "$TEST_ROOT/.github/actions/setup-nix/action.yml"; then
  fail "installer workflow still uses the superseded Magic Cache"
fi
if grep -Fq 'cachix/cachix-action@' \
  "$TEST_ROOT/.github/actions/setup-nix/action.yml"; then
  fail "shared setup implicitly publishes runner outputs"
fi
# PR and merge-group execution stays read-only; only protected-main signing has OIDC.
yq -e '
  .jobs.qualification.permissions.contents == "read" and
  .jobs.qualification.permissions."id-token" == null and
  .jobs.qualification.permissions.attestations == "read" and
  .jobs."fix-hashes" == null and
  .jobs.signing.permissions."id-token" == "write" and
  (.jobs.signing.if | contains("refs/heads/main")) and
  (.jobs.signing.if | contains("push"))
' "$TEST_ROOT/.github/workflows/ci.yml" >/dev/null \
  || fail "qualification mixes untrusted builds with privileged signing"
# Security settings access uses only a short-lived token for this repository.
# Keep the GitHub repository expression literal.
# shellcheck disable=SC2016
yq -o=json '.jobs.policy.steps[] | select(.id == "policy-token") | .with' \
  "$TEST_ROOT/.github/workflows/security.yml" | jq -e '
  ."permission-administration" == "read" and
  ."permission-contents" == null and
  .repositories == "${{ github.event.repository.name }}" and
  ."skip-token-revoke" == null and
  ([to_entries[] | select(.key | startswith("permission-")) | .value] | all(. == "read"))
' >/dev/null \
  || fail "security policy token is not repository-scoped and read-only"
grep -Fq 'determinate-nixd fix hashes --auto-apply' \
  "$TEST_ROOT/modules/features/development/_source/fix-hashes.sh" \
  || fail "packaged hash fixer does not invoke Determinate Nix"
grep -Fq 'unset GH_TOKEN GITHUB_TOKEN' \
  "$TEST_ROOT/modules/features/development/_source/fix-hashes.sh" \
  || fail "packaged hash fixer exposes the write token during Nix evaluation"
grep -Fq 'substituters = https://cache.nixos.org/' \
  "$TEST_ROOT/.github/actions/setup-nix/action.yml" \
  || fail "shared CI setup does not reset the public substituter baseline"
grep -Fq 'determinate-nixd auth logout' \
  "$TEST_ROOT/.github/actions/setup-nix/action.yml" \
  || fail "shared CI setup does not disable Determinate's authenticated cache injection"
grep -Fq 'sudo tee -a /etc/nix/nix.custom.conf' \
  "$TEST_ROOT/.github/actions/setup-nix/action.yml" \
  || fail "shared CI setup does not override Determinate cache injection"
grep -Fq 'sudo systemctl restart nix-daemon.service' \
  "$TEST_ROOT/.github/actions/setup-nix/action.yml" \
  || fail "shared CI setup does not reload the daemon after overriding its cache configuration"
# The variable reference must remain literal in the composite action source.
# shellcheck disable=SC2016
grep -Fq '[[ $substituters != *cache.flakehub.com* ]]' \
  "$TEST_ROOT/.github/actions/setup-nix/action.yml" \
  || fail "shared CI setup does not reject the authenticated FlakeHub cache"
hosted_nix_policy="$TEST_ROOT/modules/features/operator/_tests/hosted-nix.jq"
for workflow in "$TEST_ROOT"/.github/workflows/*.yml; do
  yq -o=json '.jobs' "$workflow" |
    jq -e --arg workflow "${workflow##*/}" -f "$hosted_nix_policy" >/dev/null ||
    fail "Nix job bypasses shared hosted configuration: $workflow"
done
# A path-only allowlist must not admit candidate-controlled scanner setup.
yq -o=json '.jobs' "$TEST_ROOT/.github/workflows/codeql.yml" >"$temporary/codeql-jobs.json"
for mutation in \
  '.analyze.steps |= map(if .with.path? == "controller" then .with.ref = "candidate" else . end)' \
  '.analyze.steps |= map(if .with.path? == "controller" then .with["persist-credentials"] = true else . end)' \
  '.analyze.steps |= map(if .uses? == "./controller/.github/actions/setup-nix" then .if = "always()" else . end)' \
  '.analyze.steps |= map(if .["working-directory"]? == "controller" then .["working-directory"] = "candidate" else . end)' \
  '.analyze.steps += [{"uses":"$/.github/actions/setup-nix"}]' \
  '.analyze.steps += [{"uses":"actions/checkout@0000000000000000000000000000000000000000","with":{"path":"controller","ref":"candidate"}}]'; do
  if jq "$mutation" "$temporary/codeql-jobs.json" |
    jq -e --arg workflow codeql.yml -f "$hosted_nix_policy" >/dev/null; then
    fail "hosted Nix policy accepted an unprotected CodeQL setup"
  fi
done
yq -e '.secretspec.enable == false and .secretspec.cachix_auth_token == false' \
  "$TEST_ROOT/devenv.yaml" >/dev/null || fail "public Devenv startup must be credential-free"
yq -e '.secretspec.enable == true and .secretspec.provider == "keyring" and
  .secretspec.profile == "development" and .secretspec.cachix_auth_token == "CACHIX_MAESTRO_DEVENV_TOKEN"' \
  "$TEST_ROOT/devenv.local.yaml.example" >/dev/null || fail "local keyring prompt configuration is missing"
grep -Fq 'DEVENV_MAX_JOBS=%s' "$TEST_ROOT/.github/actions/setup-nix/export-runtime.sh" \
  || fail "native devenv does not share the hosted job budget"
grep -Fq 'DEVENV_CORES=%s' "$TEST_ROOT/.github/actions/setup-nix/export-runtime.sh" \
  || fail "native devenv does not share the hosted core budget"
grep -Fq "'' ci:verdict" \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "required CI verdict does not use its declared task"
yq -e '.jobs.verdict.steps[] | select(.uses == "$/.github/actions/setup-nix")' \
  "$TEST_ROOT/.github/workflows/ci.yml" >/dev/null \
  || fail "required verdict must bootstrap its declared Nix task"
# Keep the final gate bounded while allowing the observed cold Nix bootstrap.
yq -e '.jobs.verdict.timeout-minutes > 0 and .jobs.verdict.timeout-minutes <= 30' \
  "$TEST_ROOT/.github/workflows/ci.yml" >/dev/null \
  || fail "required verdict timeout is not bounded"

grep -Fq "fetch-depth: \${{ contains(fromJSON('[\"pull_request\",\"push\",\"merge_group\"]'), github.event_name) && '0' || '2' }}" \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "route checkout lacks full event history or an immutable dispatch parent"
route_outputs=$(yq -r '.jobs.route.outputs | keys | sort | join(",")' \
  "$TEST_ROOT/.github/workflows/ci.yml")
assert_eq "$route_outputs" graph_mode,graph_sha256,plan
# Use the reviewed queue definition rather than duplicating its expression.
expected_publication_group=$(jq -er '
  [.[] | select(.kind == "contains" and .path == ".github/workflows/publication.yml"
    and (.needle | startswith("group: ")))] |
  if length == 1 then .[0].needle | sub("^group: "; "")
  else error("Exactly one publication queue contract is required") end
' "$TEST_ROOT/modules/ci/checks/_lib/repository-rules.json")
EXPECTED_PUBLICATION_GROUP="$expected_publication_group" yq -e \
  '.concurrency.group == strenv(EXPECTED_PUBLICATION_GROUP) and
   .concurrency.queue == "max" and
   .concurrency.cancel-in-progress == false' \
  "$TEST_ROOT/.github/workflows/publication.yml" >/dev/null \
  || fail "the durable rolling publication queue is not configured"
EXPECTED_RELEASE_GROUP="\${{ inputs.native_release_qualification_only == true && format('maestro-release-qualification-{0}', github.run_id) || 'maestro-release' }}" yq -e \
  '.concurrency.group == strenv(EXPECTED_RELEASE_GROUP) and .concurrency.cancel-in-progress == false' \
  "$TEST_ROOT/.github/workflows/release.yml" >/dev/null \
  || fail "release orchestration and durable publication do not use distinct queues"
yq -e '.jobs.native_finalize.concurrency.group == "maestro-publication" and .jobs.native_finalize.concurrency.queue == "max" and .jobs.native_finalize.concurrency.cancel-in-progress == false' \
  "$TEST_ROOT/.github/workflows/release.yml" >/dev/null \
  || fail "native release and cache publication do not share the durable queue"
[[ ! -e "$TEST_ROOT/.github/workflows/release-publication.yml" && ! -e "$TEST_ROOT/.github/workflows/release-continuation.yml" ]] \
  || fail "retired publication controllers are still active"
yq -e \
  '.on.workflow_dispatch.inputs.release_candidate.type == "boolean" and
   .on.workflow_dispatch.inputs.release_candidate.default == false and
   (.concurrency.group | contains("inputs.release_candidate")) and
   (.concurrency.group | contains("github.run_id"))' \
  "$TEST_ROOT/.github/workflows/ci.yml" >/dev/null \
  || fail "release qualification can be replaced by an ordinary pending main run"
grep -Fq -- '-f release_candidate=true' \
  "$TEST_ROOT/modules/release/publication/_source/release-manager.sh" \
  || fail "release dispatch does not request an isolated qualification run"
if grep -Fq 'run: nix flake update' \
  "$TEST_ROOT/.github/workflows/update-flake-lock.yml"; then
  fail "flake input refresh bypasses its packaged updater"
fi
grep -Fq 'nix flake update --accept-flake-config' \
  "$TEST_ROOT/modules/features/development/_source/update-locks.sh" \
  || fail "packaged updater does not refresh flake inputs"
grep -Fq '"name": "maestro-validation"' \
  "$TEST_ROOT/modules/ci/graph/_lib/plans.json" \
  || fail "flake does not expose pure CI attribute plans"
grep -Fq 'flake-plan-runner' \
  "$TEST_ROOT/modules/features/installer/_source/qualification-assets.sh" \
  || fail "installer builds bypass the shared schema-v2 plan runner"
# Full flake realization and failure propagation are exercised behaviorally in
# modules/ci/checks/_tests/audit-diagnostics.py, not by matching an old command.
# GitHub and shell expressions must remain literal in the source contract.
# shellcheck disable=SC2016
grep -Fq 'CACHIX_MAESTRO_AUTH_TOKEN: ${{ secrets.CACHIX_MAESTRO_AUTH_TOKEN }}' \
  "$TEST_ROOT/.github/workflows/publication.yml" \
  || fail "protected publication does not receive the Cachix token"
bash "$TEST_ROOT/modules/features/operator/_tests/cache-publication-contract.sh" "$TEST_ROOT" \
  || fail "Cachix publication lost its signed scope or complete retained distribution checks"
# Dependabot owns action revisions. Assert the action and immutable pin at its
# call site without duplicating a revision that every update would invalidate.
yq -o=json '.jobs.qualification.steps' "$TEST_ROOT/.github/workflows/ci.yml" | jq -e '
  any(.[]; (.uses // "") | test("^actions/upload-artifact@[0-9a-f]{40}$"))
' >/dev/null \
  || fail "installer qualification does not use an immutable artifact uploader"
# The command substitution must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq 'inputs=$(maestro-ci-qualification-inputs)' \
  "$TEST_ROOT/modules/features/installer/_source/qualification-resolve.sh" \
  || fail "installer workflow does not calculate Nix-owned qualification state"
grep -Fq 'contains(fromJSON' \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "focused qualification does not consume the authoritative route plan"
grep -Fq 'if: fromJSON(steps.graph.outputs.route_plan).qualification.required' \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer state upload does not consume the authoritative route plan"
yq -e '.jobs.native_publish.needs == "native_review" and .jobs.native_publish.environment.name == "findings-risk-review"' \
  "$TEST_ROOT/.github/workflows/publication.yml" >/dev/null \
  || fail "native cache publication does not require the human findings gate"
grep -Fq "'' ci:native:publication" \
  "$TEST_ROOT/.github/workflows/publication.yml" \
  || fail "native cache publication bypasses its declared gated publisher"
grep -Fq 'name: maestro-qualification-state' \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer workflow does not publish its immutable state pointer"
grep -Fq 'name: maestro-evidence' \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer workflow does not publish reusable evidence"
grep -Fq 'qualify-media-reuse-evidence' \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer workflow does not route media builds through reusable evidence"
grep -Fq 'MAESTRO_INSTALLER_ARTIFACT_BUDGET_BYTES:-3000000000' \
  "$TEST_ROOT/modules/features/installer/_source/qualification-assets.sh" \
  || fail "installer qualification does not enforce the 3.0 GB artifact budget"
if grep -Fq 'maestro-reusable-cache' "$TEST_ROOT/.github/workflows/ci.yml"; then
  fail "installer workflow still transports a redundant closure cache artifact"
fi
# The variable reference must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq '"$sbomnix_out/bin/sbomnix"' \
  "$TEST_ROOT/modules/features/installer/_source/qualification-assets.sh" \
  || fail "installer workflow does not use the flake-provided sbomnix"
grep -Fq 'maestro-system.spdx.json' \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer workflow does not publish an SPDX SBOM"
grep -Fq 'maestro-system.cdx.json' \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer workflow does not publish a CycloneDX SBOM"
grep -Fq 'xen-orchestra-supply.assertion.json' \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer artifact omits the verified upstream XO evidence"
if grep -RiE 'flakehub-push|PUBLICATION_DESTINATION: flakehub|PUBLICATION_STEP: flakehub' "$TEST_ROOT/.github/workflows"; then
  fail "FlakeHub publication remains configured"
fi
grep -Fq -- '--status success' \
  "$TEST_ROOT/modules/features/installer/_source/qualification-resolve.sh" \
  || fail "installer state must accept only successful producers"
grep -Fq 'name: Required CI verdict' "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "consolidated CI does not expose a stable verdict"
grep -Fq 'sbom-path: maestro-system.spdx.json' "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer SBOM is not bound by an attestation"
grep -Fq ".#devenv -- tasks run --mode single --option 'packages:pkgs!' '' ci:qualification:boot-media" "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer workflow does not boot the ISO through its declared task"
grep -Fq 'artifact-metadata: write' "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "attestation job lacks current artifact metadata permission"
grep -Fq 'cron: "23 8 1 */2 *"' "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "installer reproducibility is not validated before artifact expiry"
[[ ! -e "$TEST_ROOT/.github/workflows/cache-maestro-menu.yml" ]] \
  || fail "superseded installer workflow still exists"
[[ ! -e "$TEST_ROOT/.github/workflows/validate.yml" ]] \
  || fail "superseded validation workflow still exists"
[[ ! -e "$TEST_ROOT/.github/workflows/flakehub-publish-tagged.yml" ]] \
  || fail "obsolete standalone FlakeHub runner still exists"
grep -Fq 'cron: "17 9 * * 3"' \
  "$TEST_ROOT/.github/workflows/update-flake-lock.yml" \
  || fail "flake input refresh is not scheduled weekly on Wednesday"
grep -Fq ".#devenv -- tasks run --mode single --option 'packages:pkgs!' '' automation:open-lock-update-pr" \
  "$TEST_ROOT/.github/workflows/update-flake-lock.yml" \
  || fail "flake input refresh bypasses the declared PR publisher task"
grep -Fq ".#devenv -- tasks run --option 'packages:pkgs!' '' ci:repository-audit" \
  "$TEST_ROOT/.github/workflows/ci.yml" \
  || fail "validation bypasses the declared repository-audit task"
if grep -Fq 'inputs:' \
  "$TEST_ROOT/.github/workflows/update-flake-lock.yml"; then
  fail "flake input refresh unexpectedly limits the inputs it updates"
fi
grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+(-dev\.[0-9]+)?$' "$TEST_ROOT/VERSION" \
  || fail "repository version is not a stable or development semantic version"
grep -Fq ".#devenv -- tasks run --mode single --option 'packages:pkgs!' '' release:native:stage-reviewed" "$TEST_ROOT/.github/workflows/release.yml" \
  || fail "release workflow does not split oversized installer assets through its declared task"
grep -Fq '2147483648' "$TEST_ROOT/modules/release/publication/_source/release-split.sh" \
  || fail "release staging does not enforce GitHub's per-asset size limit"
# Historical operator libraries remain audit-compatible; active native workflow
# gates and immutable staging are asserted separately above and below.
grep -Fq 'Release tag %s already exists without a GitHub release.' \
  "$TEST_ROOT/modules/release/publication/_source/release-manager.sh" \
  || fail "release preparation does not reject pre-existing unpublished tags"
# The variable references must remain literal in the trusted-update source.
# shellcheck disable=SC2016
grep -Fq 'if [[ $dispatched == false && $attempt -ge 2 ]]' \
  "$TEST_ROOT/modules/features/development/_source/trusted-update.sh" \
  || fail "trusted updates do not wait for pull-request CI before fallback dispatch"
# The variable references must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq 'Existing release tag points at another source' \
  "$TEST_ROOT/modules/release/publication/_source/publication-assets.py" \
  || fail "release workflow does not reject an incompatible reserved tag"
grep -Fq "'draft': True" "$TEST_ROOT/modules/release/publication/_source/publication-assets.py" \
  || fail "release workflow does not stage assets in a draft"
# The variable reference must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq 'maestro-ci-release-notes "$RELEASE_VERSION" CHANGELOG.md' \
  "$TEST_ROOT/modules/release/publication/_source/release-manager.sh" \
  || fail "release workflow does not use the curated changelog entry"
# The variable reference must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq "'body': notes" \
  "$TEST_ROOT/modules/release/publication/_source/publication-assets.py" \
  || fail "release workflow does not publish curated release notes"
if grep -Fq -- '--generate-notes' "$TEST_ROOT/modules/release/publication/_source/release-manager.sh"; then
  fail "release workflow still substitutes generated notes for the changelog"
fi
grep -Fq 'candidate-state/maestro-qualification-state.json' \
  "$TEST_ROOT/modules/release/publication/_source/release-manager.sh" \
  || fail "release workflow does not resolve the immutable build state"
# The variable reference must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq 'maestro-ci-verify-inventory candidate "$ARTIFACT_SOURCE_COMMIT"' \
  "$TEST_ROOT/modules/release/publication/_source/release-manager.sh" \
  || fail "release workflow does not verify builder attestations"
# The variable reference must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq -- '--signer-workflow "$signer_workflow"' \
  "$TEST_ROOT/modules/features/installer/_source/verify-inventory.sh" \
  || fail "release verification does not constrain the signer workflow"
# shellcheck disable=SC2016
grep -Fq 'sbom-path: ${{ runner.temp }}/native-candidate/maestro-system.spdx.json' \
  "$TEST_ROOT/.github/workflows/release.yml" \
  || fail "versioned release filename is not bound to the SPDX SBOM"
yq -e '.jobs.native_finalize.needs == "native_review" and .jobs.native_finalize.environment.name == "findings-risk-review" and .jobs.prepare == null' \
  "$TEST_ROOT/.github/workflows/release.yml" >/dev/null \
  || fail "native release bypasses exact review or restores legacy version mutation"
grep -Fq "'' release:native:publish" \
  "$TEST_ROOT/.github/workflows/release.yml" \
  || fail "native release bypasses its declared gated publisher"
yq -o=json '.jobs.native_finalize.steps' "$TEST_ROOT/.github/workflows/release.yml" | jq -e '
  any(.[]; (.uses // "") | test("^actions/download-artifact@[0-9a-f]{40}$"))
' >/dev/null \
  || fail "release publication does not use an immutable artifact downloader"
# The variable reference must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq "'PATCH', {'draft': False}" \
  "$TEST_ROOT/modules/release/publication/_source/publication-assets.py" \
  || fail "release workflow does not publish the verified immutable draft"
# The variable reference must remain literal in the workflow source.
# shellcheck disable=SC2016
grep -Fq 'Start Maestro ${next_version}' \
  "$TEST_ROOT/modules/release/publication/_source/release-manager.sh" \
  || fail "release workflow does not advance the development version"
grep -Fq 'package-ecosystem: github-actions' \
  "$TEST_ROOT/.github/dependabot.yml" \
  || fail "GitHub Actions updates are not managed by Dependabot"
grep -Fq 'package-ecosystem: cargo' \
  "$TEST_ROOT/.github/dependabot.yml" \
  || fail "Dependabot does not monitor the Rust application"
grep -Fq 'directory: /modules/features/operator/menu/_source/frontend' \
  "$TEST_ROOT/.github/dependabot.yml" \
  || fail "Dependabot does not target the Rust manifest directory"
grep -Fq 'applies-to: security-updates' \
  "$TEST_ROOT/.github/dependabot.yml" \
  || fail "Dependabot does not group Rust security updates"
grep -Fq 'devShells.default = pkgs.mkShellNoCC' \
  "$TEST_ROOT/modules/features/development/shell.nix" \
  || fail "flake does not expose its development toolchain"
grep -Fq 'pkgs.cargo' \
  "$TEST_ROOT/modules/features/development/_lib/packages.nix" \
  || fail "development shell does not provide Cargo"
grep -Fq 'devenv shell -- cargo test' \
  "$TEST_ROOT/AGENTS.md" \
  || fail "repository guidance bypasses the flake-provided Rust toolchain"
grep -Fq 'automation/weekly-flake-input-refresh' \
  "$TEST_ROOT/modules/ci/authority/_source/queue.sh" \
  || fail "trusted flake updates are not eligible for the automation queue"
# shellcheck disable=SC2016
yq -o=json '.' "$TEST_ROOT/.github/workflows/queue-automation.yml" | jq -e '
  .jobs.enqueue as $job |
  ($job.permissions == {"contents": "read", "pull-requests": "read"}) and
  ($job.steps[] | select(.id == "queue-token") |
    .with."permission-actions" == "write" and
    .with."permission-contents" == "write" and
    .with."permission-pull-requests" == "write" and
    .with."permission-merge-queues" == "write") and
  ($job.steps[] | select(.name == "Verify, validate, and enqueue updates") |
    .env.QUEUE_INVENTORY_TOKEN == "${{ github.token }}" and
    .env.GH_TOKEN == "${{ steps.queue-token.outputs.token }}" and
    .env.MERGE_QUEUE_TOKEN == "${{ steps.queue-token.outputs.token }}")
' >/dev/null \
  || fail "trusted queue must use read-only inventory and scoped Decider writes"
grep -Fq '"growpart"' "$TEST_ROOT/modules/features/xcp-ng/guest/service.nix" \
  || fail "installed appliance does not enable cloud-init growpart"
grep -Fq '"resizefs"' "$TEST_ROOT/modules/features/xcp-ng/guest/service.nix" \
  || fail "installed appliance does not resize the grown root filesystem"

# Installed systems keep all public caches and select the patched runtime only.
grep -Fq '"https://install.determinate.systems"' \
  "$TEST_ROOT/modules/features/platform/nix.nix" \
  || fail "installed system omits the Determinate bootstrap cache"
grep -Fq '"https://maestro.cachix.org"' \
  "$TEST_ROOT/modules/features/platform/nix.nix" \
  || fail "installed system omits the Maestro Cachix cache"
grep -Fq 'paths = [patchedDeterminateNix.out]' \
  "$TEST_ROOT/modules/features/platform/nix.nix" \
  || fail "installed system does not isolate the patched Determinate runtime output"

if MAESTRO_SYSTEM_ROOT="$TEST_ROOT" bash -c '
  source "$MAESTRO_SYSTEM_ROOT/modules/features/operator/cli/_source/lib/common.sh"
  maestro_resolve_target_output vm
' >/dev/null 2>&1
then
  fail "legacy vm target still resolves"
fi

# Removed multi-host CLI commands fail explicitly.
for command in add list select-vm; do
  if MAESTRO_SYSTEM_ROOT="$TEST_ROOT" bash "$TEST_ROOT/modules/features/operator/cli/_source/maestroctl.sh" host "$command" \
    >"$temporary/$command.out" 2>"$temporary/$command.err"
  then
    fail "maestroctl host $command unexpectedly succeeded"
  fi
  grep -q 'was removed' "$temporary/$command.err" \
    || fail "maestroctl host $command did not explain its removal"
done

if MAESTRO_SYSTEM_ROOT="$TEST_ROOT" bash "$TEST_ROOT/modules/features/operator/cli/_source/maestroctl.sh" apply --target vm \
  >"$temporary/target.out" 2>"$temporary/target.err"
then
  fail "apply accepted a target selector"
fi
grep -q 'Target selection was removed' "$temporary/target.err" \
  || fail "apply did not reject target selection clearly"

if bash "$TEST_ROOT/modules/features/installer/_source/bootstrap.sh" --hostname legacy \
  >"$temporary/bootstrap.out" 2>"$temporary/bootstrap.err"
then
  fail "bootstrap accepted legacy hostname selection"
fi
grep -q 'was removed' "$temporary/bootstrap.err" \
  || fail "bootstrap did not reject legacy identity options"

# Packer configuration generation is fixed to one native Maestro template and
# never persists the XCP-ng password.
printf '%s\n' 'ssh-ed25519 AAAATEST operator@example' \
  >"$temporary/operator.pub"
bash "$TEST_ROOT/modules/features/xcp-ng/template/_source/deploy-template.sh" \
  --host 192.0.2.10 \
  --username root \
  --iso-sr "ISO library" \
  --sr "Local storage" \
  --network "Build network" \
  --export-network "Template network" \
  --template-name Maestro \
  --memory-mb 4096 \
  --disk-size-mb 20480 \
  --operator-key "$temporary/operator.pub" \
  --config "$temporary/packer.pkrvars.json" \
  --configure-only
jq -e '
  .remote_host == "192.0.2.10"
  and .remote_username == "root"
  and .sr_iso_name == "ISO library"
  and .sr_name == "Local storage"
  and .network_names == ["Build network"]
  and .export_network_names == ["Template network"]
  and .vm_name == "Maestro"
  and .memory_mb == 4096
  and .disk_size_mb == 20480
  and (.remote_password? == null)
' "$temporary/packer.pkrvars.json" >/dev/null \
  || fail "Packer configuration generation is incorrect"

# The deployer delegates the imperative build to the Nix-packaged builder when
# that executable is supplied, while preserving the checkout and Packer roots.
mkdir -p "$temporary/bin"
# The variable references belong in the generated fake, not this test shell.
# shellcheck disable=SC2016
printf '%s\n' \
  "#!$(command -v bash)" \
  '[[ ${PKR_VAR_remote_password:-} == fixture-password ]] || exit 2' \
  'printf "%s\n" "$@" >"$FAKE_BUILD_ARGS"' \
  'printf "%s\n%s\n" "$MAESTRO_SYSTEM_ROOT" "$MAESTRO_PACKER_ROOT" >"$FAKE_BUILD_ROOTS"' \
  >"$temporary/bin/build-template"
chmod +x "$temporary/bin/build-template"
FAKE_BUILD_ARGS="$temporary/build-template.args" \
FAKE_BUILD_ROOTS="$temporary/build-template.roots" \
MAESTRO_BUILD_TEMPLATE_BIN="$temporary/bin/build-template" \
PKR_VAR_remote_password=fixture-password \
  bash "$TEST_ROOT/modules/features/xcp-ng/template/_source/deploy-template.sh" \
    --operator-key "$temporary/operator.pub" \
    --config "$temporary/packer.pkrvars.json"
grep -Fxq -- "-var-file=$temporary/packer.pkrvars.json" \
  "$temporary/build-template.args" \
  || fail "Packer deployer bypassed the packaged template builder"
expected_roots="$(printf '%s\n%s' "$TEST_ROOT" "$TEST_ROOT/modules/features/xcp-ng/template/_source")"
assert_eq "$(cat "$temporary/build-template.roots")" "$expected_roots"

cat >"$temporary/bin/pass" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $1 == show && $2 == fixture/host ]]
printf 'fixture-password\nusername: root\n'
EOF
sed -i "1c#!${BASH}" "$temporary/bin/pass"
chmod +x "$temporary/bin/pass"
env -u PKR_VAR_remote_password -u XCP_HOSTPASSWORD \
  PATH="$temporary/bin:$PATH" \
  FAKE_BUILD_ARGS="$temporary/build-template.args" \
  FAKE_BUILD_ROOTS="$temporary/build-template.roots" \
  MAESTRO_BUILD_TEMPLATE_BIN="$temporary/bin/build-template" \
  XCP_PASSWORD_PASS_ENTRY=fixture/host \
  bash "$TEST_ROOT/modules/features/xcp-ng/template/_source/deploy-template.sh" \
    --operator-key "$temporary/operator.pub" \
    --config "$temporary/packer.pkrvars.json"

# Exercise the downloaded-media handoff independently of the shared verifier
# (the verifier's rejection cases live in security-contracts.sh).
mkdir -p "$temporary/fake-result/iso"
printf 'fake installer image\n' >"$temporary/fake-result/iso/maestro-installer.iso"
cat >"$temporary/bin/maestro-ci-download-installer" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
mkdir -p "$1/result-installer/iso"
printf 'fake installer image\n' >"$1/result-installer/iso/maestro-installer.iso"
printf '%s\n' '{"source_commit":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}' >"$1/selected-state.json"
EOF
cat >"$temporary/bin/nix" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ ! ${PKR_VAR_remote_password+x} && ! ${XCP_HOSTPASSWORD+x} && ! ${xcp_password+x} ]]
printf '%s\n' "$@" >"$FAKE_NIX_ARGS"
printf '%s\n' "$FAKE_INSTALLER_RESULT"
EOF
cat >"$temporary/bin/packer" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$@" >"$FAKE_PACKER_ARGS"
if [[ $1 == build ]]; then
  [[ ${PKR_VAR_remote_password:-} == fixture-password ]]
  [[ ! ${XCP_HOSTPASSWORD+x} && ! ${xcp_password+x} ]]
  for argument in "$@"; do
    if [[ $argument == bootstrap_private_key_file=* ]]; then
      key=${argument#*=}
      [[ -f $key && $(stat -c %a "$key") == 600 ]]
      printf '%s\n' "$key" >"$FAKE_BOOTSTRAP_PATH"
    fi
  done
else
  [[ ! ${PKR_VAR_remote_password+x} && ! ${XCP_HOSTPASSWORD+x} && ! ${xcp_password+x} ]]
fi
EOF
sed -i "1c#!${BASH}" "$temporary/bin/maestro-ci-download-installer" "$temporary/bin/nix" "$temporary/bin/packer"
chmod +x "$temporary/bin/maestro-ci-download-installer" "$temporary/bin/nix" "$temporary/bin/packer"
PATH="$temporary/bin:$PATH" \
  PKR_VAR_remote_password=fixture-password \
  FAKE_BOOTSTRAP_PATH="$temporary/bootstrap.path" \
  FAKE_PACKER_ARGS="$temporary/packer.args" \
  PACKER_BIN="$temporary/bin/packer" \
  OPERATOR_PUBLIC_KEY_FILE="$temporary/operator.pub" \
  TMPDIR="$temporary" \
  bash "$TEST_ROOT/modules/features/xcp-ng/template/_source/build.sh"
grep -Eq '^iso_url=.*/maestro-installer\.iso$' "$temporary/packer.args" \
  || fail "Packer build did not use the downloaded GitHub artifact"
grep -Fxq 'repo_revision=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' "$temporary/packer.args" \
  || fail "Packer did not pin the qualified source revision"
[[ ! -e $(cat "$temporary/bootstrap.path") ]] || fail "Packer retained its private bootstrap key"

local_checkout="$temporary/local checkout"
remote_repo="$temporary/remote.git"
git init --quiet -b qualification "$local_checkout"
printf 'fixture\n' >"$local_checkout/flake.nix"
git -C "$local_checkout" add flake.nix
git -C "$local_checkout" -c user.name=Fixture -c user.email=fixture@example.invalid \
  commit --quiet -m 'Fixture installer source'
checkout_revision=$(git -C "$local_checkout" rev-parse HEAD)
git clone --bare --quiet "$local_checkout" "$remote_repo"

build_local_installer_fixture() {
  FAKE_INSTALLER_RESULT="$temporary/fake-result" \
    XCP_HOSTPASSWORD=fixture-password \
    FAKE_NIX_ARGS="$temporary/nix.args" \
    FAKE_BOOTSTRAP_PATH="$temporary/bootstrap.path" \
    FAKE_PACKER_ARGS="$temporary/packer.args" \
    MAESTRO_SYSTEM_ROOT="$local_checkout" \
    MAESTRO_PACKER_ROOT="$TEST_ROOT/modules/features/xcp-ng/template/_source" \
    NIX_BIN="$temporary/bin/nix" \
    PACKER_BIN="$temporary/bin/packer" \
    OPERATOR_PUBLIC_KEY_FILE="$temporary/operator.pub" \
    INSTALLER_SOURCE=build \
    REPO_URL="$remote_repo" \
    REPO_BRANCH=qualification \
    REPO_REVISION="$1" \
    bash "$TEST_ROOT/modules/features/xcp-ng/template/_source/build.sh"
}

build_local_installer_fixture "" >"$temporary/local-installer.log"
fixture_iso_sha256=$(sha256sum "$temporary/fake-result/iso/maestro-installer.iso")
grep -Fxq "Installer ISO SHA-256: ${fixture_iso_sha256%% *}" "$temporary/local-installer.log" \
  || fail "Packer did not report the installed ISO checksum"
grep -Fxq "Installation source revision: $checkout_revision" "$temporary/local-installer.log" \
  || fail "Packer did not report the installed checkout revision"
grep -Fxq "iso_url=$temporary/fake-result/iso/maestro-installer.iso" "$temporary/packer.args" \
  || fail "Packer build did not use the installer directly from the Nix store"
grep -Fxq "repo_revision=$checkout_revision" "$temporary/packer.args" \
  || fail "Packer did not install the local ISO's source revision"
grep -Fxq 'repo_branch=qualification' "$temporary/packer.args" \
  || fail "Packer did not install from the verified repository branch"
grep -Eq "^git\\+file://.*/local%20checkout\\?rev=$checkout_revision#installer-iso$" "$temporary/nix.args" \
  || fail "Nix did not build the ISO from the verified checkout revision"
grep -Fxq -- '--accept-flake-config' "$temporary/nix.args" \
  || fail "installer substitution does not accept the flake cache configuration"

rm -f -- "$temporary/packer.args" "$temporary/nix.args"
if build_local_installer_fixture bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb; then
  fail "Local installer build accepted a different requested revision"
fi
printf 'untracked\n' >"$local_checkout/untracked"
if build_local_installer_fixture ""; then
  fail "Local installer build accepted a dirty checkout"
fi
rm -- "$local_checkout/untracked"
git -C "$local_checkout" -c user.name=Fixture -c user.email=fixture@example.invalid \
  commit --quiet --allow-empty -m 'Unpublished fixture installer source'
unpublished_revision=$(git -C "$local_checkout" rev-parse HEAD)
if build_local_installer_fixture "$unpublished_revision"; then
  fail "Local installer build accepted a requested revision absent from the remote"
fi
git -C "$local_checkout" push --quiet "$remote_repo" qualification
git -C "$local_checkout" checkout --quiet --detach "$checkout_revision"
if build_local_installer_fixture ""; then
  fail "Local installer build accepted a remote branch tip different from HEAD"
fi
[[ ! -e "$temporary/packer.args" && ! -e "$temporary/nix.args" ]] \
  || fail "A rejected checkout reached Nix or Packer"
build_local_installer_fixture "$checkout_revision"
grep -Fxq "repo_revision=$checkout_revision" "$temporary/packer.args" \
  || fail "Packer did not honor an explicit published revision matching the checkout"

rm -f -- "$temporary/packer.args" "$temporary/nix.args"
PKR_VAR_remote_password=fixture-password \
  FAKE_BOOTSTRAP_PATH="$temporary/bootstrap.path" \
  FAKE_PACKER_ARGS="$temporary/packer.args" \
  NIX_BIN="$temporary/bin/nix" \
  PACKER_BIN="$temporary/bin/packer" \
  OPERATOR_PUBLIC_KEY_FILE="$temporary/operator.pub" \
  INSTALLER_ISO="$temporary/fake-result/iso/maestro-installer.iso" \
  REPO_REVISION=dddddddddddddddddddddddddddddddddddddddd \
  bash "$TEST_ROOT/modules/features/xcp-ng/template/_source/build.sh"
grep -Fxq "iso_url=$temporary/fake-result/iso/maestro-installer.iso" "$temporary/packer.args" \
  || fail "Packer rejected the explicitly selected installer image"
grep -Fxq 'repo_revision=dddddddddddddddddddddddddddddddddddddddd' "$temporary/packer.args" \
  || fail "Packer changed the selected revision for an explicit installer image"

grep -Fxq 'output/' "$TEST_ROOT/.gitignore" \
  || fail "installer artifact directory is not ignored"
grep -Fxq '/http_cache.sqlite' "$TEST_ROOT/.gitignore" \
  || fail "sbomnix HTTP cache is not ignored"
grep -Fxq '/sbom.spdx.json' "$TEST_ROOT/.gitignore" \
  || fail "local sbomnix SPDX output is not ignored"

grep -q './packer.nix' "$TEST_ROOT/host/default.nix" \
  || fail "host does not import the dedicated Packer override"
if grep -qE 'PasswordAuthentication|hashedPassword' "$TEST_ROOT/host/packer.nix"; then
  fail "tracked Packer override contains temporary access policy"
fi
grep -q 'refusing to erase a disk without --yes' \
  "$TEST_ROOT/modules/features/installer/_source/install-maestro.sh" \
  || fail "installer does not require explicit destructive confirmation"
grep -q 'mount -t ext4.*root_partition' \
  "$TEST_ROOT/modules/features/installer/_source/install-maestro.sh" \
  || fail "installer does not explicitly mount its ext4 root"
grep -q 'mount -o fmask=0077,dmask=0077.*efi_partition' \
  "$TEST_ROOT/modules/features/installer/_source/install-maestro.sh" \
  || fail "installer does not protect files on the EFI system partition"
grep -q 'cloud-init clean --logs --machine-id --seed' \
  "$TEST_ROOT/modules/features/xcp-ng/template/_source/scripts/seal-template.sh" \
  || fail "Packer sealing does not clear clone identity"
grep -q 'nixos-rebuild --accept-flake-config switch' \
  "$TEST_ROOT/modules/features/xcp-ng/template/_source/scripts/seal-template.sh" \
  || fail "Packer sealing does not accept the flake cache configuration"
grep -q 'maestro_write_apply_state success switch' \
  "$TEST_ROOT/modules/features/xcp-ng/template/_source/scripts/seal-template.sh" \
  || fail "Packer sealing does not record its successful system switch"
grep -qx 'nh clean all' \
  "$TEST_ROOT/modules/features/xcp-ng/template/_source/scripts/seal-template.sh" \
  || fail "Packer sealing does not remove obsolete Nix generations"
grep -q 'last_apply_head=.*git -C /home/maestro/maestro rev-parse HEAD' \
  "$TEST_ROOT/modules/features/xcp-ng/template/_source/scripts/verify-clone.sh" \
  || fail "clone verification does not validate the sealed apply state"
grep -Fq 'd /var/lib/maestro 0755 root root' \
  "$TEST_ROOT/modules/features/operator/account.nix" \
  || fail "the shared Maestro status directory is not operator-readable"
grep -Fq 'd /var/lib/nfs/sm.bak 0755 root root' \
  "$TEST_ROOT/modules/features/xo/storage.nix" \
  || fail "NFS notification state is not created before first boot"
grep -Fq 'd /run/maestro-xo-cifs-credentials 0700 root root' \
  "$TEST_ROOT/modules/features/xo/storage.nix" \
  || fail "CIFS credential directory must have a root-owned parent"
grep -q 'org\.freedesktop\.hostname1\.set-hostname' \
  "$TEST_ROOT/modules/features/platform/security.nix" \
  || fail "platform does not authorize DHCP hostname adoption"
grep -q 'passwd --lock maestro' \
  "$TEST_ROOT/modules/features/xcp-ng/template/_source/scripts/seal-template.sh" \
  || fail "Packer sealing does not lock the temporary operator password"
grep -q 'Timed out waiting for the Xen Orchestra HTTPS endpoint' \
  "$TEST_ROOT/modules/features/xcp-ng/template/_source/scripts/verify-template.sh" \
  || fail "Packer verification does not wait for XO HTTPS readiness"
test "$(grep -c 'XO_READINESS_GRACE_SECONDS=240' \
  "$TEST_ROOT/modules/features/xcp-ng/template/_source/builds.pkr.hcl")" -eq 1 \
  || fail "Packer must apply the four-minute XO grace period exactly once"
grep -q 'XO_READINESS_GRACE_SECONDS:-0' \
  "$TEST_ROOT/modules/features/xcp-ng/template/_source/scripts/verify-template.sh" \
  || fail "template verification does not default to immediate XO retries"

# Bootstrap settings generation populates the fixed identity and supplied keys.
mkdir -p "$temporary/generated/host"
MAESTRO_SYSTEM_ROOT="$temporary/generated" bash -c '
  source "'"$TEST_ROOT"'/modules/features/operator/cli/_source/lib/common.sh"
  keys=("ssh-ed25519 AAAATEST operator@example")
  maestro_write_host_settings \
    "$MAESTRO_SETTINGS_FILE" \
    "/home/maestro/maestro" \
    "America/Chicago" \
    "25.11" \
    "Test Operator" \
    "operator@example.com" \
    keys
'
grep -q 'networking.hostName = "maestro";' "$temporary/generated/host/settings.nix" \
  || fail "generated settings do not fix the maestro hostname"
grep -q 'ssh-ed25519 AAAATEST operator@example' "$temporary/generated/host/settings.nix" \
  || fail "generated settings omitted the SSH key"
grep -q 'maestro.xo = {' "$temporary/generated/host/settings.nix" \
  || fail "generated settings omitted XO"
MAESTRO_FIXTURE_SETTINGS="$temporary/generated/host/settings.nix" \
  nix --extra-experimental-features nix-command eval --impure --json \
  --file "$TEST_ROOT/modules/features/operator/_tests/generated-host-policy.nix" \
  >/dev/null || fail "generated settings do not compose with the appliance policy"
if grep -q 'config.file' "$temporary/generated/host/settings.nix"; then
  fail "generated settings retain the removed handwritten XO configuration option"
fi
test ! -e "$TEST_ROOT/host/config.maestro.toml" \
  || fail "the obsolete handwritten XO configuration still exists"

# TUI writes only the dedicated native-option override module.
cp "$TEST_ROOT/host/settings.nix" "$temporary/generated/host/settings.nix"
cp "$TEST_ROOT/host/menu.nix" "$temporary/generated/host/menu.nix"
MAESTRO_SYSTEM_ROOT="$temporary/generated" bash -c '
  source "'"$TEST_ROOT"'/modules/features/operator/menu/_source/backend/lib.sh"
  keys=("ssh-ed25519 AAAATEST operator@example")
  system_packages=("ripgrep")
  user_packages=("jq")
  services=("tailscale")
  maestro_tui_write_menu \
    true \
    true \
    keys \
    system_packages \
    user_packages \
    services
'
grep -q 'maestro.operator = {' "$temporary/generated/host/menu.nix" \
  || fail "TUI override does not use typed operator options"
grep -q 'extraSystemPackages = \[' "$temporary/generated/host/menu.nix" \
  || fail "TUI override omitted system packages"
grep -q 'enabledServices = \[' "$temporary/generated/host/menu.nix" \
  || fail "TUI override omitted service enables"
if grep -qE 'networking\.hostName|time\.timeZone' "$temporary/generated/host/menu.nix"; then
  fail "TUI override owns durable host identity settings"
fi

cat >"$temporary/xo-tls.toml" <<'EOF'
[[http.listen]]
port = 80

[[http.listen]]
cert = "/etc/ssl/xo/certificate.pem"
key = "/etc/ssl/xo/key.pem"
port = 443
EOF
MAESTRO_SYSTEM_ROOT="$temporary/generated" bash -c '
  source "'"$TEST_ROOT"'/modules/features/operator/menu/_source/backend/lib.sh"
  maestro_tui_xo_tls_enabled "'"$temporary"'/xo-tls.toml"
' || fail "TUI does not detect TLS from the rendered XO configuration"

cat >"$temporary/xo-http.toml" <<'EOF'
[[http.listen]]
port = 80
EOF
if MAESTRO_SYSTEM_ROOT="$temporary/generated" bash -c '
  source "'"$TEST_ROOT"'/modules/features/operator/menu/_source/backend/lib.sh"
  maestro_tui_xo_tls_enabled "'"$temporary"'/xo-http.toml"
'; then
  fail "TUI reports TLS without a certificate and key listener"
fi

cat >"$temporary/default-options.nix" <<'EOF'
{lib, ...}: {
  maestro.operator = {
    sshKeys = lib.mkDefault [
      "ssh-ed25519 AAAATEST operator@example"
    ];
    enableExtras = lib.mkDefault true;
    extraSystemPackages = [];
  };
}
EOF
actual="$(
  MAESTRO_SYSTEM_ROOT="$temporary/generated" bash -c '
    source "'"$TEST_ROOT"'/modules/features/operator/menu/_source/backend/lib.sh"
    maestro_tui_read_bool_file enableExtras "'"$temporary"'/default-options.nix"
    maestro_tui_read_list_file sshKeys "'"$temporary"'/default-options.nix"
    maestro_tui_read_list_file extraSystemPackages "'"$temporary"'/default-options.nix"
  '
)"
assert_eq "$actual" $'true\nssh-ed25519 AAAATEST operator@example'
if grep -q '_ctx\\|deploymentProfile\\|enableXenHardware' "$temporary/generated/host/menu.nix"; then
  fail "TUI override contains legacy host context"
fi

# Verify the exact generated override composes in a complete flake evaluation.
if [ "${MAESTRO_SKIP_EVAL:-0}" != 1 ]; then
  cp -a "$TEST_ROOT" "$temporary/repo"
  cp "$temporary/generated/host/menu.nix" "$temporary/repo/host/menu.nix"
  env XDG_CACHE_HOME="$temporary/cache" nix eval --raw \
    "path:$temporary/repo#nixosConfigurations.maestro.config.system.build.toplevel.drvPath" \
    >/dev/null
fi

printf 'All Maestro shell tests passed.\n'
