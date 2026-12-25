#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail
: "${MAESTRO_SPDX_SCHEMA:?MAESTRO_SPDX_SCHEMA must point to the pinned SPDX schema}"
: "${QUALIFICATION_MODE:?QUALIFICATION_MODE must be a supported qualification mode}"

repo_root=${MAESTRO_SYSTEM_ROOT:-}
if [[ -z "$repo_root" ]]; then
  repo_root=$(git rev-parse --show-toplevel)
fi
cd "$repo_root"
[[ $(git rev-parse HEAD) == "${GITHUB_SHA:?}" ]]
flake_ref="git+file:$repo_root?shallow=1&rev=$GITHUB_SHA"
runner_temp=${RUNNER_TEMP:-${TMPDIR:-/tmp}}
diagnostics="$runner_temp/maestro-qualification-diagnostics"
mkdir -p "$diagnostics"
stage_started=$(date +%s)
stage=preflight
stage_record() {
  jq -cn --arg stage "$stage" --arg mode "$QUALIFICATION_MODE" --arg status "$1" \
    --argjson elapsedSeconds "$(( $(date +%s) - stage_started ))" \
    '{stage:$stage,mode:$mode,status:$status,elapsedSeconds:$elapsedSeconds}' \
    >>"$diagnostics/stages.jsonl"
}
stage_begin() {
  stage_record success
  stage=$1
  stage_started=$(date +%s)
}
# Measure only actual generation. The diagnostic must never replace a tool's
# exit status or cause another attempt. Keep command arguments out of it.
time_inventory() {
  local phase=$1 started elapsed status=0
  shift
  started=$(date +%s%3N)
  "$@" || status=$?
  elapsed=$(( $(date +%s%3N) - started ))
  jq -cn --arg phase "$phase" --argjson elapsedMilliseconds "$elapsed" --argjson exitCode "$status" \
    '{phase:$phase,elapsedMilliseconds:$elapsedMilliseconds,exitCode:$exitCode}' \
    >>"$diagnostics/generation.jsonl" || echo 'Inventory timing unavailable' >&2
  return "$status"
}
media_pid=
sbom_work=
cleanup() {
  local status=$?
  # A failed generator must also reap the bounded verifier and its children.
  if [[ -n "$media_pid" ]]; then wait "$media_pid" || :; fi
  if ((status == 0)); then stage_record success; else stage_record failure; fi
  [[ -z "$sbom_work" ]] || rm -rf -- "$sbom_work"
}
trap cleanup EXIT


manifest=appliance-transfer/manifest.json
[[ $(sha256sum "$manifest" | cut -d' ' -f1) == "${APPLIANCE_MANIFEST_SHA256:?}" ]]
xo_out=$(nix eval --accept-flake-config --raw "$flake_ref#packages.x86_64-linux.xen-orchestra-ce.outPath")
manifest_output() {
  jq -er --arg attribute "$1" '
    [.targets[] | select(.attribute == $attribute) | .outputs.out] |
    unique | select(length == 1) | .[0]
  ' "$manifest"
}
sbomnix_out=$(manifest_output packages.x86_64-linux.sbomnix)
manifest_xo_out=$(manifest_output packages.x86_64-linux.xen-orchestra-ce)
[[ "$manifest_xo_out" == "$xo_out" ]]
xo_supply_out=$(manifest_output packages.x86_64-linux.xen-orchestra-supply-protector)
# These are identities already restored by the transport verifier, never build requests.
nix path-info "$sbomnix_out" "$xo_out" "$xo_supply_out"
if [[ $QUALIFICATION_MODE != refresh-evidence ]]; then
  [[ $(sha256sum installer-transfer/manifest.json | cut -d' ' -f1) == "${INSTALLER_MANIFEST_SHA256:?}" ]]
  iso_out=$(jq -er '.targets | map(select(.attribute == "packages.x86_64-linux.installer-iso")) | map(.outputs.out) | unique | select(length == 1) | .[0]' installer-transfer/manifest.json)
  # The preceding build creates this link when both phases share a runner.
  # Accept only the exact planned output; never follow a destination directory.
  if [[ -L result-installer ]]; then
    [[ $(readlink -- result-installer) == "$iso_out" ]]
  else
    ln -sT -- "$iso_out" result-installer
  fi
fi
printf '{}\n' >"$diagnostics/reuse.json"
stage_begin inventory
# Both routes use the same immutable XO supply output. Validate it before
# use. The independently staged evidence bytes are checked below.
(cd "$xo_supply_out" && sha256sum --check --strict SHA256SUMS)
if [[ "$QUALIFICATION_MODE" == qualify-media-reuse-evidence ]]; then
  : "${EXPECTED_EVIDENCE_INPUT:?EXPECTED_EVIDENCE_INPUT must identify reused evidence}"
  : "${EXPECTED_EVIDENCE_RUN_ID:?EXPECTED_EVIDENCE_RUN_ID must identify reused evidence}"
  maestro-ci-verify-state reused-evidence/maestro-qualification-state.json "$EXPECTED_EVIDENCE_RUN_ID"
  maestro-ci-verify-inventory reused-evidence "$(jq -er .artifact_source_commit reused-evidence/maestro-qualification-state.json)" evidence
  jq -e --arg evidence_input "$EXPECTED_EVIDENCE_INPUT" --argjson evidence_run_id "$EXPECTED_EVIDENCE_RUN_ID" '
      .schema_version == 5 and
      .evidence_input == $evidence_input and
      .evidence_run_id == $evidence_run_id
    ' reused-evidence/maestro-qualification-state.json >/dev/null
  for evidence_file in maestro-system.spdx.json maestro-system.spdx.json.sha256 maestro-system.cdx.json maestro-system.cdx.json.sha256 xen-orchestra-supply.assertion.json xen-orchestra-supply.assertion.json.sha256 xen-orchestra-supply.spdx.json xen-orchestra-supply.spdx.json.sha256 xen-orchestra-supply.cdx.json xen-orchestra-supply.cdx.json.sha256; do
    install -m 0644 "reused-evidence/$evidence_file" "$evidence_file"
  done
  jq '.inventoryReuseVerified = true' "$diagnostics/reuse.json" >"$diagnostics/reuse.tmp"
  mv "$diagnostics/reuse.tmp" "$diagnostics/reuse.json"
else
  install -m 0644 "$xo_supply_out/assertion.json" xen-orchestra-supply.assertion.json
  install -m 0644 "$xo_supply_out/xen-orchestra.spdx.json" xen-orchestra-supply.spdx.json
  install -m 0644 "$xo_supply_out/xen-orchestra.cdx.json" xen-orchestra-supply.cdx.json

  sbom_work=$(mktemp -d "${runner_temp}/maestro-sbom.XXXXXX")
  if [[ $QUALIFICATION_MODE == refresh-evidence ]]; then
    # sbomnix reads only the current pinned appliance in a private directory.
    # Authenticate the downloaded media concurrently, without exposing it to
    # assembly or staging generated documents until both operations succeed.
    media_state=reused-media/maestro-qualification-state.json
    [[ -f $media_state && ! -L $media_state ]]
    media_digest=$(sha256sum -- "$media_state")
    media_source=$(jq -er .artifact_source_commit "$media_state")
    (
      started=$(date +%s%3N)
      status=0
      maestro-ci-verify-inventory reused-media "$media_source" || status=$?
      printf 'Retained media verification took %s ms (exit %s).\n' "$(( $(date +%s%3N) - started ))" "$status" >&2
      exit "$status"
    ) &
    media_pid=$!
    unset GH_TOKEN GITHUB_TOKEN
  fi
  (
    cd "$sbom_work"
    profile=()
    if [[ ${GITHUB_EVENT_NAME:-} == workflow_dispatch && ${GITHUB_REF:-} == refs/heads/codex/staging/otel-pilot ]]; then
      profile=("${MAESTRO_PROFILE_PYTHON:?}" -I -B "${MAESTRO_PROFILE_CLIENT:?}" "$diagnostics/nix-client.json")
    fi
    time_inventory sbomnix "${profile[@]}" "$sbomnix_out/bin/sbomnix" "$flake_ref#packages.x86_64-linux.distribution-inventory"
  )
  if [[ -n "$media_pid" ]]; then
    join_started=$(date +%s%3N)
    media_status=0
    wait "$media_pid" || media_status=$?
    media_pid=
    ((media_status == 0)) || exit "$media_status"
    printf 'Retained media verification wait after sbomnix took %s ms.\n' "$(( $(date +%s%3N) - join_started ))" >&2
    [[ $(sha256sum -- "$media_state") == "$media_digest" ]]
    [[ $(jq -er .media_input "$media_state") == "${EXPECTED_MEDIA_INPUT:?}" ]]
    [[ ! -e result-installer && ! -L result-installer ]]
    # Preserve the original paths for independent retained-boot verification.
    cp -alT -- reused-media/result-installer result-installer
  fi
  mv "$sbom_work/sbom.spdx.json" maestro-system.spdx.json
  mv "$sbom_work/sbom.cdx.json" maestro-system.cdx.json
  time_inventory enrichment maestro-ci-security-inventory maestro-system.cdx.json xen-orchestra-supply.cdx.json

  xo_version=$(jq -er .subject.version xen-orchestra-supply.assertion.json)
  xo_document_namespace=$(jq -er .documentNamespace xen-orchestra-supply.spdx.json)
  xo_document_root=$(jq -er '
    [.relationships[] |
      select(.spdxElementId == "SPDXRef-DOCUMENT" and .relationshipType == "DESCRIBES") |
      .relatedSpdxElement] |
    select(length == 1) | .[0]
  ' xen-orchestra-supply.spdx.json)
  appliance_xo_element=$(jq -er --arg version "$xo_version" '
    [.packages[] |
      select(.name == "xen-orchestra-ce" and .versionInfo == $version) |
      .SPDXID] |
    select(length == 1) | .[0]
  ' maestro-system.spdx.json)

  jq -S --arg appliance_xo_element "$appliance_xo_element" --arg namespace "$xo_document_namespace" --arg root "$xo_document_root" --arg sha256 "$(jq -er .documents.spdx.sha256 xen-orchestra-supply.assertion.json)" '
    .externalDocumentRefs = ((.externalDocumentRefs // []) + [{
      externalDocumentId: "DocumentRef-XOSupply",
      spdxDocument: $namespace,
      checksum: {algorithm: "SHA256", checksumValue: $sha256}
    }]) |
    .relationships += [{
      spdxElementId: $appliance_xo_element,
      relationshipType: "DESCRIBED_BY",
      relatedSpdxElement: ("DocumentRef-XOSupply:" + $root)
    }]
  ' maestro-system.spdx.json >"$sbom_work/maestro-system.spdx.json"
  mv "$sbom_work/maestro-system.spdx.json" maestro-system.spdx.json

  sha256sum maestro-system.spdx.json >maestro-system.spdx.json.sha256
  sha256sum maestro-system.cdx.json >maestro-system.cdx.json.sha256
  sha256sum xen-orchestra-supply.assertion.json >xen-orchestra-supply.assertion.json.sha256
  sha256sum xen-orchestra-supply.spdx.json >xen-orchestra-supply.spdx.json.sha256
  sha256sum xen-orchestra-supply.cdx.json >xen-orchestra-supply.cdx.json.sha256
fi

stage_begin inventory-verification
nix-store --query --references "$xo_supply_out" | grep -Fx -- "$xo_out" >/dev/null
cache_url=https://xen-orchestra-ce.cachix.org
cache_key='xen-orchestra-ce.cachix.org-1:WAOajkFLXWTaFiwMbLidlGa5kWB7Icu29eJnYbeMG7E='
jq -e --arg cache_key "$cache_key" --arg cache_url "$cache_url" --arg xo_out "$xo_out" '
  .schemaVersion == 1 and
  .subject.name == "xen-orchestra-ce" and
  .subject.channel == "latest" and
  .subject.storePath == $xo_out and
  .distribution.substituter == $cache_url and
  .distribution.trustedPublicKey == $cache_key
' xen-orchestra-supply.assertion.json >/dev/null

asserted_spdx_sha=$(jq -er .documents.spdx.sha256 xen-orchestra-supply.assertion.json)
asserted_cdx_sha=$(jq -er .documents.cyclonedx.sha256 xen-orchestra-supply.assertion.json)
[[ "$(sha256sum xen-orchestra-supply.spdx.json | cut -d' ' -f1)" == "$asserted_spdx_sha" ]]
[[ "$(sha256sum xen-orchestra-supply.cdx.json | cut -d' ' -f1)" == "$asserted_cdx_sha" ]]

xo_version=$(jq -er .subject.version xen-orchestra-supply.assertion.json)
xo_document_root=$(jq -er '
  [.relationships[] |
    select(.spdxElementId == "SPDXRef-DOCUMENT" and .relationshipType == "DESCRIBES") |
    .relatedSpdxElement] |
  select(length == 1) | .[0]
' xen-orchestra-supply.spdx.json)
appliance_xo_element=$(jq -er --arg version "$xo_version" '
  [.packages[] |
    select(.name == "xen-orchestra-ce" and .versionInfo == $version) |
    .SPDXID] |
  select(length == 1) | .[0]
' maestro-system.spdx.json)
jq -e --arg appliance_xo_element "$appliance_xo_element" --arg root "$xo_document_root" --arg sha256 "$asserted_spdx_sha" '
  any(.externalDocumentRefs[];
    .externalDocumentId == "DocumentRef-XOSupply" and
    .checksum.algorithm == "SHA256" and
    .checksum.checksumValue == $sha256) and
  any(.relationships[];
    .spdxElementId == $appliance_xo_element and
    .relationshipType == "DESCRIBED_BY" and
    .relatedSpdxElement == ("DocumentRef-XOSupply:" + $root))
' maestro-system.spdx.json >/dev/null

(
  sha256sum --check --strict maestro-system.spdx.json.sha256
  sha256sum --check --strict maestro-system.cdx.json.sha256
  sha256sum --check --strict xen-orchestra-supply.assertion.json.sha256
  sha256sum --check --strict xen-orchestra-supply.spdx.json.sha256
  sha256sum --check --strict xen-orchestra-supply.cdx.json.sha256
)
check-jsonschema --schemafile "$MAESTRO_SPDX_SCHEMA" maestro-system.spdx.json
jq -e '.bomFormat == "CycloneDX"' maestro-system.cdx.json >/dev/null

installer_iso=result-installer/iso/maestro-installer.iso
installer_budget_bytes=${MAESTRO_INSTALLER_ARTIFACT_BUDGET_BYTES:-3000000000}
installer_size_bytes=$(stat -c %s "$installer_iso")
if (( installer_size_bytes > installer_budget_bytes )); then
  printf 'Installer ISO is %s bytes, exceeding the %s-byte artifact budget\n' \
    "$installer_size_bytes" "$installer_budget_bytes" >&2
  exit 1
fi
printf 'Installer ISO size: %s bytes (budget: %s bytes)\n' \
  "$installer_size_bytes" "$installer_budget_bytes"
sha256sum result-installer/iso/maestro-installer.iso >maestro-installer.iso.sha256
