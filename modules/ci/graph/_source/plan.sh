#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
repo_root=${MAESTRO_SYSTEM_ROOT:-$PWD}
cd "$repo_root"
output=${MAESTRO_GRAPH_OUTPUT:-ci-graph}
mkdir -p "$output"
started=$(date +%s)
candidate=${GITHUB_SHA:-$(git rev-parse HEAD)}
[[ $candidate =~ ^[0-9a-f]{40}$ && $(git rev-parse HEAD) == "$candidate" ]]
base=${MERGE_BASE_SHA:-${PR_BASE_SHA:-${PUSH_BASE_SHA:-}}}
# Dispatch/schedule comparisons use the candidate's immutable first parent.
# Never resolve a moving branch name to manufacture a comparison base.
if [[ -z "$base" && ${GITHUB_EVENT_NAME:-} =~ ^(workflow_dispatch|schedule)$ ]]; then
  base=$(git rev-parse --verify "$candidate^" 2>/dev/null) || base=
fi
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/maestro-graph.XXXXXX")
trap 'rm -rf -- "$work"' EXIT
reused_graph=false
have_base=false
if [[ $base =~ ^[0-9a-f]{40}$ ]] && git cat-file -e "$base^{commit}"; then
  have_base=true
fi
if [[ ${GITHUB_EVENT_NAME:-} == push && ${GITHUB_REF:-} == refs/heads/main &&
      ${FORCE_BUILD:-false} != true && ${FORCE_ARTIFACT:-false} != true &&
      $have_base == true ]]; then
  mkdir -p "$work/queue"
  if maestro-ci-audit-reuse --graph "$work/queue" "$base"; then
    mv "$work/queue/"{candidate,base,derivations}.json "$output/"
    reused_graph=true
  fi
fi
# Independent evaluators use disjoint immutable archives. The optional base
# can only enable comparison after the candidate passes all normal checks.
evaluate_graph() {
  local role=$1 begin=$SECONDS result=0
  nix eval --accept-flake-config --no-write-lock-file --json \
    "path:$work/$role#lib.ciGraph.x86_64-linux" >"$output/$role.json" 2>"$output/$role-evaluation.log" || result=$?
  printf 'Graph evaluation %s took %ss (exit %s)\n' "$role" "$((SECONDS - begin))" "$result" >&2
  return "$result"
}

base_pid=
base_ok=true
if [[ $reused_graph != true ]]; then
  mkdir -p "$work/candidate"
  git archive "$candidate" | tar -x -C "$work/candidate"
  if [[ $have_base == true ]]; then
    mkdir -p "$work/base"
    git archive "$base" | tar -x -C "$work/base"
    # Keep local and single-core planning serial. Both hosted evaluations
    # share the existing daemon and its unchanged build-job budget.
    if [[ ${RUNNER_ENVIRONMENT:-} == github-hosted && ${DEVENV_CORES:-1} =~ ^[1-9][0-9]*$ &&
          ${DEVENV_CORES:-1} -gt 1 ]]; then
      evaluate_graph base &
      base_pid=$!
    fi
  fi
  candidate_status=0
  evaluate_graph candidate || candidate_status=$?
  # Always join the base before inspecting outputs or deleting the archives.
  if [[ -n $base_pid ]]; then
    wait "$base_pid" || base_ok=false
  fi
  if ((candidate_status)); then
    cat "$output/candidate-evaluation.log" >&2
    printf 'Candidate graph evaluation failed; no product jobs may consume it.\n' >&2
    exit 1
  fi
fi
# A missing/unsupported base selects complete qualification. An invalid candidate
# cannot describe exact transports and must fail planning before any product work.
maestro-ci-graph "$output/candidate.json" >"$output/validation.json"
args=()
if [[ -n ${CI_PLAN:-} ]]; then
  printf '%s\n' "$CI_PLAN" >"$output/route.json"
  args+=(--route-plan "$output/route.json")
else
  printf 'null\n' >"$output/route.json"
fi
if [[ $have_base == true ]]; then
  if [[ $reused_graph != true && -z $base_pid ]]; then
    evaluate_graph base || base_ok=false
  fi
  if [[ $base_ok == true ]]; then
    args+=(--base "$output/base.json")
  else
    printf 'null\n' >"$output/base.json"
  fi
  git diff --no-ext-diff --no-renames --name-only "$base" "$candidate" -- >"$output/changed-inputs.txt"
  args+=(--base-revision "$base" --changed-inputs "$output/changed-inputs.txt")
fi
[[ ${FORCE_BUILD:-false} != true ]] || args+=(--force)
[[ ${GRAPH_FORK:-false} != true ]] || args+=(--fork)
if [[ ${GITHUB_EVENT_NAME:-} == workflow_dispatch && ${VALIDATE_ONLY:-false} == true &&
      ${FORCE_BUILD:-false} != true && ${FORCE_ARTIFACT:-false} != true ]]; then
  args+=(--validate-only)
fi
if [[ ${GITHUB_EVENT_NAME:-} =~ ^(pull_request|merge_group)$ &&
      ${FORCE_BUILD:-false} != true && ${FORCE_ARTIFACT:-false} != true && ${GRAPH_FORK:-false} != true ]]; then
  args+=(--allow-repository-only)
fi
if [[ $reused_graph == true ]]; then
  args+=(--derivations "$output/derivations.json")
elif [[ $(jq -r '.schemaVersion // 0' "$output/candidate.json") == 1 ]]; then
  mapfile -t derivations < <(jq -r '.targets[].derivation' "$output/candidate.json" | sort -u)
  nix derivation show "${derivations[@]}" | jq '
    (if has("derivations") then
      if .version == 4 then .derivations else error("Unknown derivation JSON envelope") end
    else . end) | with_entries(.value |= {outputs,inputDrvs:(if .version == 4 then .inputs.drvs else .inputDrvs end)})' >"$output/derivations.json"
  args+=(--derivations "$output/derivations.json")
fi
graph_ready=$(date +%s)
if jq -e 'type == "object" and has("resolveAfterGraph")' "$output/route.json" >/dev/null; then
  [[ ${GITHUB_ACTIONS:-} == true && ${GITHUB_EVENT_NAME:-} =~ ^(pull_request|merge_group|push)$ &&
     ${GRAPH_FORK:-false} != true && ${FORCE_BUILD:-false} != true && ${FORCE_ARTIFACT:-false} != true ]]
  jq -e --arg revision "$candidate" --arg baseRevision "$base" \
    '. == {resolveAfterGraph:true,$revision,$baseRevision}' "$output/route.json" >/dev/null
  # The second step has the same event file and immutable base. Restore the
  # path hint and independently check the PR source before permitting lookup.
  if [[ $GITHUB_EVENT_NAME == pull_request ]]; then
    PR_HEAD_SHA=$(jq -er --arg repo "$GITHUB_REPOSITORY" --arg base "$base" '
      select(.repository.full_name == $repo and .pull_request.base.sha == $base and
             .pull_request.head.repo.full_name == $repo) | .pull_request.head.sha
      | select(test("^[0-9a-f]{40}$"))' "$GITHUB_EVENT_PATH")
    export PR_HEAD_SHA PR_HEAD_REPOSITORY="$GITHUB_REPOSITORY"
  fi
  export EVENT_NAME="$GITHUB_EVENT_NAME" MERGE_HEAD_SHA="$candidate" PUSH_HEAD_SHA="$candidate"
  discovery=$(maestro-ci-graph "$output/candidate.json" --revision "$candidate" "${args[@]}" --probe-discovery)
  printf 'Graph-first qualification: %s\n' "$discovery" >&2
  (
    case "$discovery" in
      fresh) export FORCE_BUILD=true FORCE_ARTIFACT=true ALLOW_REUSE=false ;;
      discover) ;;
      *) exit 1 ;;
    esac
    GITHUB_OUTPUT="$work/native-outputs" MAESTRO_CI_ROUTE_OUTPUT="$output/route.json" maestro-ci-route
  )
fi
write_graph_plan() {
  maestro-ci-graph "$output/candidate.json" --revision "$candidate" "${args[@]}" >"$work/next-plan.json"
  mv "$work/next-plan.json" "$output/plan.json"
}
write_graph_plan
if jq -e '.repositoryOnly != null' "$output/plan.json" >/dev/null; then
  rm -f -- maestro-qualification-state.json
fi
if { [[ $(jq -r '.completeQualificationRequired' "$output/plan.json") == true ]] ||
    jq -e 'has("deferQualification")' "$output/route.json" >/dev/null; } &&
   ! jq -e '.schema_version == 4 and .qualification.required == true and
     .qualification.mode == "qualify-media" and .retained_evidence == null' "$output/route.json" >/dev/null; then
  # Re-run native routing so its plan AND qualification pointer agree.
  # Editing a mode string would retain another producer's bindings.
  FORCE_BUILD=true FORCE_ARTIFACT=true ALLOW_REUSE=false \
    GITHUB_OUTPUT="$work/fallback-outputs" MAESTRO_CI_ROUTE_OUTPUT="$output/route.json" \
    maestro-ci-route >"$output/fallback-routing.log"
  jq -e '.schema_version == 4 and .qualification.required == true and
    .qualification.mode == "qualify-media" and .retained_evidence == null' "$output/route.json" >/dev/null
  while IFS= read -r reason; do
    args+=(--routing-fallback-reason "$reason")
  done < <(jq -r '.fallbackReasons[]' "$output/plan.json")
  args+=(--route-regenerated)
  write_graph_plan
fi
maestro-ci-graph "$output/candidate.json" --ownership >"$output/ownership.md" || printf 'Graph unavailable; complete validation required.\n' >"$output/ownership.md"
# This output authenticates the graph artifact within this workflow attempt.
if [[ $(jq -r '.schemaVersion // 0' "$output/candidate.json") == 1 ]]; then
  diff -u docs/feature-outputs.md "$output/ownership.md"
fi
manifest_sha=$(sha256sum "$output/plan.json" | cut -d' ' -f1)
if [[ -n ${GITHUB_OUTPUT:-} ]]; then
  {
    printf 'manifest_sha256=%s\n' "$manifest_sha"
    printf 'route_plan=%s\n' "$(jq -c . "$output/route.json")"
    printf 'job_plan=%s\n' "$(jq -c .decisions.jobs "$output/plan.json")"
    printf 'gating_enabled=%s\n' "$(jq -r .gatingEnabled "$output/plan.json")"
    printf 'scheduling_mode=%s\n' "$(jq -r .mode "$output/plan.json")"
  } >>"$GITHUB_OUTPUT"
fi
jq -n --argjson elapsedSeconds "$(( $(date +%s) - started ))" \
  --argjson queueGraphReused "$reused_graph" --argjson graphReadySeconds "$((graph_ready - started))" \
  --argjson concurrentEvaluations "$([[ -n $base_pid ]] && echo true || echo false)" \
  '{schemaVersion:1,stage:"graph-planning",elapsedSeconds:$elapsedSeconds,$queueGraphReused,$graphReadySeconds,$concurrentEvaluations}' >"$output/timings.json"
if [[ -n ${GITHUB_STEP_SUMMARY:-} ]]; then
  {
    printf '### CI derivation comparison (%s)\n\n' "$(jq -r .mode "$output/plan.json")"
    if jq -e '.repositoryOnly != null' "$output/plan.json" >/dev/null; then
      printf 'Repository-only validation selected. Appliance, installer, and qualification policy identities match the captured base.\n\n'
    fi
    jq -r '"Candidate: `\(.candidateRevision)`\n\nBase: `\(.baseRevision)`\n\nChanged derivations: \(.changedDerivations|length); equal derivations: \(.equalDerivations|length). All twenty audit obligations remain required. Equality alone grants no evidence reuse.\n\nFallback reasons: \(.fallbackReasons|join(", "))\n"' "$output/plan.json"
    printf '\nChanged inputs:\n\n'
    jq -r '.changedInputs[]? | "- `\(.)`"' "$output/plan.json"
    printf '\nChanged derivations:\n\n'
    jq -r '.changedDerivations[] | "- `\(.)`"' "$output/plan.json"
    cat "$output/ownership.md"
  } >>"$GITHUB_STEP_SUMMARY"
fi
