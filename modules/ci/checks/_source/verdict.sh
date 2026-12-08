#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

if [[ ${GRAPH_RESULT_REQUIRED:-false} == true || -n ${CI_RESULT_SHA256:-} ]]; then
  [[ ${CI_RESULT_SHA256:?} =~ ^[0-9a-f]{64}$ && ${CI_GRAPH_PLAN_SHA256:?} =~ ^[0-9a-f]{64}$ ]]
  [[ $(sha256sum ci-result.json | cut -d' ' -f1) == "$CI_RESULT_SHA256" ]]
  graph_mode=${GRAPH_SCHEDULING_MODE:-shadow}
  [[ $graph_mode == shadow || $graph_mode == active ]]
  jq -e --arg repository "${GITHUB_REPOSITORY:?}" --arg revision "${GITHUB_SHA:?}" --arg run "${GITHUB_RUN_ID:?}" --arg attempt "${GITHUB_RUN_ATTEMPT:?}" \
    --arg graph_mode "$graph_mode" --arg graph_plan "$CI_GRAPH_PLAN_SHA256" '
      (.schemaVersion == 2 and .validationMode == "complete-audit" and
         (.auditReferenceSha256 | type == "string" and test("^[0-9a-f]{64}$")) and
         (.completeAuditSha256 | type == "string" and test("^[0-9a-f]{64}$")) and
         (has("comparisonSha256") | not) and
         .jobs == {AUDIT_RESULT:"success",SCAN_RESULT:"success",QUALIFICATION_RESULT:"success"}) and
      .planSha256 == $graph_plan and
      .producer.GITHUB_REPOSITORY == $repository and .producer.GITHUB_SHA == $revision and .producer.GITHUB_RUN_ID == $run and
      .producer.GITHUB_RUN_ATTEMPT == $attempt and
      .completeValidationRequired == true and .schedulingMode == $graph_mode
    ' ci-result.json >/dev/null
fi

# Incoming secret scans are independent of graph routing and evidence reuse.
case "${GITHUB_EVENT_NAME:-}" in
  pull_request|merge_group) test "${INCOMING_SECRET_RESULT:?}" = success ;;
esac

test "${PREFLIGHT_RESULT:?}" = success
test "${ROUTE_RESULT:?}" = success
test "${AUDIT_RESULT:?}" = success
: "${CI_PLAN:?CI_PLAN must contain the route decision JSON output}"

# Legacy v3 plans always use full validation. A v4 descriptor is scheduling data.
jq -e '
  type == "object" and
  ((.schema_version == 3 and (keys | sort) == ["publish_required", "qualification", "schema_version"]) or
   (.schema_version == 4 and (keys | sort) == ["publish_required", "qualification", "retained_evidence", "schema_version"] and
    (.retained_evidence == null or (.retained_evidence | type == "object" and .schema == 1)))) and
  (.publish_required | type == "boolean") and
  (.qualification | type == "object") and
  (.qualification | keys | sort) == [
    "artifact_run_id", "evidence_input", "evidence_run_id", "media_input",
    "media_run_id", "mode", "required"
  ] and
  (.qualification.required | type == "boolean") and
  (.qualification.mode | IN(
    "skip", "reuse", "refresh-evidence",
    "qualify-media-reuse-evidence", "qualify-media"
  )) and
  (if .qualification.required then
    .qualification.mode != "skip" and
    all([
      .qualification.artifact_run_id,
      .qualification.media_run_id,
      .qualification.evidence_run_id
    ][]; type == "number" and floor == . and . >= 1) and
    all([.qualification.media_input, .qualification.evidence_input][];
      type == "string" and test("^[0-9a-f]{64}$"))
  else
    .qualification.mode == "skip" and
    all([
      .qualification.artifact_run_id,
      .qualification.media_run_id,
      .qualification.evidence_run_id,
      .qualification.media_input,
      .qualification.evidence_input
    ][]; . == null)
  end) and
  ((.publish_required | not) or .qualification.required)
' <<<"$CI_PLAN" >/dev/null

mode=$(jq -er '.qualification.mode' <<<"$CI_PLAN")
# All product steps and the boot verifier run in the qualification job. A
# failed or skipped required step fails that job; security binds the actual
# inventory, scanner and boot receipts before this verdict accepts it.
if [[ $mode == skip ]]; then
  [[ ${FORCE_BUILD:-false} != true && ${FORCE_ARTIFACT:-false} != true ]]
  case "${GITHUB_EVENT_NAME:-}" in
    workflow_dispatch)
      [[ ${VALIDATE_ONLY:-false} == true ]]
      ;;
    pull_request|merge_group)
      [[ ${VALIDATE_ONLY:-false} != true && ${CI_GRAPH_PLAN_SHA256:-} =~ ^[0-9a-f]{64}$ ]]
      jq -e '.schema_version == 4 and .retained_evidence == null' <<<"$CI_PLAN" >/dev/null
      graph_dir=ci-graph
      [[ -d $graph_dir && ! -L $graph_dir &&
         -f $graph_dir/plan.json && ! -L $graph_dir/plan.json &&
         -f $graph_dir/route.json && ! -L $graph_dir/route.json ]]
      [[ $(sha256sum -- "$graph_dir/plan.json" | cut -d' ' -f1) == "$CI_GRAPH_PLAN_SHA256" ]]
      jq -es --argjson route "$CI_PLAN" 'length == 1 and .[0] == $route' "$graph_dir/route.json" >/dev/null
      maestro-ci-graph --verify-repository-only "$graph_dir"
      ;;
    *) exit 1 ;;
  esac
fi
case "$mode" in
  reuse|refresh-evidence|qualify-media-reuse-evidence|qualify-media)
    [[ ${QUALIFICATION_RESULT:?} == success && ${SCAN_RESULT:?} == success ]]
    ;;
  skip)
    [[ ${QUALIFICATION_RESULT:?} == skipped && ${SCAN_RESULT:?} == skipped ]]
    ;;
  *)
    printf 'Unknown qualification mode: %s\n' "$mode" >&2
    exit 1
    ;;
esac

# Only protected-main runs require signing. Other events must never sign.
if [[ ${GITHUB_REF:-} == refs/heads/main && ${GITHUB_EVENT_NAME:-} =~ ^(push|schedule|workflow_dispatch)$ && $mode != skip ]]; then
  [[ ${SIGNING_RESULT:?} == success ]]
else
  [[ ${SIGNING_RESULT:-skipped} == skipped ]]
fi

if [[ $mode == skip ]]; then
  [[ ${SECURITY_RESULT:?} == skipped ]]
else
  [[ ${SECURITY_RESULT:?} == success ]]
fi
