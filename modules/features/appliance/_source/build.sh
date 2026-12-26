#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "${MAESTRO_SYSTEM_ROOT:-$PWD}"
[[ $(git rev-parse HEAD) == "${GITHUB_SHA:?}" ]]
flake_ref="git+file:$PWD?shallow=1&rev=$GITHUB_SHA"
export MAESTRO_NIX_EVENTS_DIR="$PWD/appliance-transfer/nix-events"
mkdir -p appliance-transfer
# Record only fixed labels and timing. A diagnostic failure cannot replace
# the external command's exit status or cause another attempt.
time_admission() {
  local phase=$1 started=$EPOCHREALTIME status=0 finished
  shift
  "$@" || status=$?
  finished=$EPOCHREALTIME
  if [[ -n ${RUNNER_TEMP:-} && -d $RUNNER_TEMP/maestro-qualification-diagnostics ]]; then
    printf '{"phase":"%s","elapsedMilliseconds":%d,"exitCode":%d}\n' \
      "$phase" "$(( (${finished//[.,]/} - ${started//[.,]/}) / 1000 ))" "$status" \
      >>"$RUNNER_TEMP/maestro-qualification-diagnostics/admission.jsonl" || echo 'Admission timing unavailable' >&2
  fi
  return "$status"
}
if [[ -n ${RUNNER_TEMP:-} ]]; then
  mkdir -p "$RUNNER_TEMP/maestro-qualification-diagnostics" || echo 'Admission timing unavailable' >&2
fi
# Preserve native inventory decoding and approved XO/Determinate cache admission
# before realizing any appliance or standalone closure.
time_admission inventory-preflight maestro-ci-security-inventory-preflight
nix config show substituters
nix config show trusted-public-keys
admission=$(time_admission evaluate-paths nix eval --accept-flake-config --no-write-lock-file --json \
  "$flake_ref#lib.ciApplianceAdmission.x86_64-linux")
# Reject malformed, ambiguous or non-output paths before either store query.
paths=$(jq -ers '
  select(length == 1) | .[0] | select(keys == ["determinate", "xo"]) |
  [.determinate, .xo] |
  select(all(.[]; type == "string" and test("^/nix/store/[0-9abcdfghijklmnpqrsvwxyz]{32}-[A-Za-z0-9+._?=-]+\\z")
    and (endswith(".drv") | not))) | .[]
' <<<"$admission")
mapfile -t outputs <<<"$paths"
determinate_out=${outputs[0]}
xo_out=${outputs[1]}
time_admission determinate-advertise nix path-info --store https://install.determinate.systems "$determinate_out"
maestro-ci-qualification-cache "$xo_out"
flake-plan-runner --flake "$flake_ref" --plan lib.ciPlans.x86_64-linux.evidence \
  --manifest appliance-transfer/evidence.json --timings appliance-transfer/evidence.timings.json
flake-plan-runner --flake "$flake_ref" --plan lib.ciPlans.x86_64-linux.publish \
  --manifest appliance-transfer/publish.json --timings appliance-transfer/publish.timings.json
maestro-ci-job-transfer bind appliance appliance-transfer
