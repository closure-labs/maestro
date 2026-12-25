#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

runner_temp=${RUNNER_TEMP:-${TMPDIR:-/tmp}}
state_outputs=$(mktemp "${runner_temp}/maestro-state-outputs.XXXXXX")
plan_file=${MAESTRO_CI_ROUTE_OUTPUT:-}
remove_plan=false
if [[ -z "$plan_file" ]]; then
  plan_file=$(mktemp "${runner_temp}/maestro-route-plan.XXXXXX")
  remove_plan=true
fi
cleanup() {
  rm -f -- "$state_outputs"
  if [[ "$remove_plan" == true ]]; then
    rm -f -- "$plan_file"
  fi
}
trap cleanup EXIT

# Only the next graph step may turn this hint into a route. It evaluates
# both full product graphs and independently rechecks the event and paths.
# Local invocations and fallback routing always return a complete native plan.
if [[ -n ${GITHUB_OUTPUT:-} && -z ${MAESTRO_CI_ROUTE_OUTPUT:-} &&
      ${GITHUB_EVENT_NAME:-} =~ ^(pull_request|merge_group)$ &&
      ${FORCE_BUILD:-false} != true && ${FORCE_ARTIFACT:-false} != true ]] &&
  pending=$(maestro-ci-graph --probe-repository-only --revision "${GITHUB_SHA:-}" \
    --base-revision "${MERGE_BASE_SHA:-${PR_BASE_SHA:-}}"); then
  printf 'Deferring product resolution until the repository-only graph comparison.\n' >&2
  printf 'plan=%s\n' "$pending" >>"$GITHUB_OUTPUT"
  exit 0
fi

# Hosted routing can wait for the already-required graph comparison. The
# marker carries no authority or producer identity. A recursive invocation
# from graph planning always has its own MAESTRO_CI_ROUTE_OUTPUT.
base=${MERGE_BASE_SHA:-${PR_BASE_SHA:-${PUSH_BASE_SHA:-}}}
if [[ ${GITHUB_ACTIONS:-} == true && -n ${GITHUB_OUTPUT:-} && -z ${MAESTRO_CI_ROUTE_OUTPUT:-} &&
      ${GITHUB_EVENT_NAME:-} =~ ^(pull_request|merge_group|push)$ &&
      ${GITHUB_SHA:-} =~ ^[0-9a-f]{40}$ && $base =~ ^[0-9a-f]{40}$ &&
      ${FORCE_BUILD:-false} != true && ${FORCE_ARTIFACT:-false} != true &&
      ${ALLOW_REUSE:-true} == true && -n ${GITHUB_REPOSITORY:-} &&
      ( $GITHUB_EVENT_NAME != pull_request || ${PR_HEAD_REPOSITORY:-} == "$GITHUB_REPOSITORY" ) ]]; then
  pending=$(jq -cn --arg revision "$GITHUB_SHA" --arg baseRevision "$base" \
    '{resolveAfterGraph:true,$revision,$baseRevision}')
  printf 'plan=%s\n' "$pending" >>"$GITHUB_OUTPUT"
  exit 0
fi

# Paths alone never authorize dropping qualification.
path_hint=$(GITHUB_OUTPUT='' maestro-ci-classify) || path_hint=unknown
printf 'Changed-path hint: %s; qualification uses evaluated identities.\n' "$path_hint" >&2
qualification_required=true
if [[ ${EVENT_NAME:-${GITHUB_EVENT_NAME:-}} == workflow_dispatch && ${VALIDATE_ONLY:-false} == true &&
      ${FORCE_BUILD:-false} != true && ${FORCE_ARTIFACT:-false} != true ]]; then
  qualification_required=false
fi

mode=skip
artifact_run_id=null
media_run_id=null
evidence_run_id=null
media_input=null
evidence_input=null
if [[ "$qualification_required" == true ]]; then
  # The current event may consume only independently verified protected-main
  # qualifications. A merge-group candidate is a consumer, never a producer of
  # reusable authority. Unknown events and fork PRs retain isolated builds.
  allow_reuse=false
  case "${EVENT_NAME:-${GITHUB_EVENT_NAME:-}}" in
    push | merge_group | workflow_dispatch) allow_reuse=true ;;
    pull_request)
      if [[ -n ${GITHUB_REPOSITORY:-} && ${PR_HEAD_REPOSITORY:-} == "$GITHUB_REPOSITORY" ]]; then
        allow_reuse=true
      fi
      ;;
  esac
  # Preserve an explicit caller opt-out; force builds are also enforced by the
  # resolver, independently of eligibility for reuse.
  [[ ${ALLOW_REUSE:-true} == true ]] || allow_reuse=false
  ALLOW_REUSE="$allow_reuse" GITHUB_OUTPUT="$state_outputs" maestro-ci-resolve-qualification
  mode=$(sed -n 's/^mode=//p' "$state_outputs" | tail -n 1)
  artifact_run_id=$(sed -n 's/^artifact_run_id=//p' "$state_outputs" | tail -n 1)
  media_run_id=$(sed -n 's/^media_run_id=//p' "$state_outputs" | tail -n 1)
  evidence_run_id=$(sed -n 's/^evidence_run_id=//p' "$state_outputs" | tail -n 1)
  media_input=$(sed -n 's/^media_input=//p' "$state_outputs" | tail -n 1)
  evidence_input=$(sed -n 's/^evidence_input=//p' "$state_outputs" | tail -n 1)
  [[ "$mode" == reuse || "$mode" == refresh-evidence || "$mode" == qualify-media-reuse-evidence || "$mode" == qualify-media ]]
  [[ "$artifact_run_id" =~ ^[0-9]+$ && "$media_run_id" =~ ^[0-9]+$ && "$evidence_run_id" =~ ^[0-9]+$ ]]
  [[ "$media_input" =~ ^[0-9a-f]{64}$ && "$evidence_input" =~ ^[0-9a-f]{64}$ ]]
fi

publish_required=false
if [[ ${GITHUB_EVENT_NAME:-} == push && ${GITHUB_REF:-} == refs/heads/main && "$qualification_required" == true ]]; then
  publish_required=true
fi

if [[ "$qualification_required" == true ]]; then
  plan=$(jq -cn \
    --arg mode "$mode" \
    --arg media_input "$media_input" \
    --arg evidence_input "$evidence_input" \
    --argjson artifact_run_id "$artifact_run_id" \
    --argjson media_run_id "$media_run_id" \
    --argjson evidence_run_id "$evidence_run_id" \
    --argjson publish_required "$publish_required" \
    '{schema_version:3,qualification:{required:true,mode:$mode,artifact_run_id:$artifact_run_id,media_run_id:$media_run_id,evidence_run_id:$evidence_run_id,media_input:$media_input,evidence_input:$evidence_input},publish_required:$publish_required}')
else
  plan=$(jq -cn \
    --arg mode "$mode" \
    --argjson publish_required "$publish_required" \
    '{schema_version:3,qualification:{required:false,mode:$mode,artifact_run_id:null,media_run_id:null,evidence_run_id:null,media_input:null,evidence_input:null},publish_required:$publish_required}')
fi

if [[ "$qualification_required" == true && ${FORCE_BUILD:-false} != true && ${FORCE_ARTIFACT:-false} != true ]]; then
  maestro-ci-decision-only >/dev/null
else
  printf '%s\n' '{"schema":1,"descriptor":null}' >"${DECISION_ONLY_OUTPUT:-retained-candidate.json}"
fi
plan=$(jq -c --slurpfile retained "${DECISION_ONLY_OUTPUT:-retained-candidate.json}" \
  '.schema_version = 4 | .retained_evidence = $retained[0].descriptor' <<<"$plan")
printf '%s\n' "$plan" >"$plan_file"
maestro-ci-validate-plan "$plan_file"
if [[ -n ${GITHUB_OUTPUT:-} ]]; then
  printf 'plan=%s\n' "$plan" >>"$GITHUB_OUTPUT"
else
  printf '%s\n' "$plan"
fi
