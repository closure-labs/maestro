#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
: "${MAESTRO_CI_QUALIFICATION_CACHE:?must point to the packaged cache preflight}"

temporary=$(mktemp -d "${TMPDIR:-/tmp}/maestro-qualification-cache.XXXXXX")
trap 'rm -rf -- "$temporary"' EXIT
mkdir -p "$temporary/bin"
cat >"$temporary/bin/nix" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
command=${0##*/}
if [[ $command == nix && -n ${FIXTURE_ADMISSION:-} ]]; then
  case $1 in
    config) exit 0 ;;
    eval)
      [[ $# == 5 && "$2 $3 $4" == '--accept-flake-config --no-write-lock-file --json' &&
         $5 == "git+file:$PWD?shallow=1&rev=$GITHUB_SHA#lib.ciApplianceAdmission.x86_64-linux" ]]
      echo eval >>"$FIXTURE_CALLS"
      [[ $FIXTURE_ADMISSION != eval-error ]] || exit 26
      printf '%s\n' "$FIXTURE_ADMISSION"
      exit 0 ;;
    path-info)
      if [[ $2 == --store ]]; then
        [[ $# == 4 && $3 == https://install.determinate.systems && $4 == "$FIXTURE_DETERMINATE" ]]
        echo determinate >>"$FIXTURE_CALLS"
        [[ $FIXTURE_HIT != determinate-error ]] || exit 27
        exit 0
      fi ;;
  esac
fi
[[ ${!#} == "$FIXTURE_OUTPUT" ]]
case "$command $1" in
  'nix path-info') operation=advertise; shift ;;
  'nix-store --realise') operation=realise; shift ;;
  'nix store') [[ $2 == verify ]]; operation=verify; shift 2 ;;
  *) exit 2 ;;
esac
# Reject missing/altered safeguards, unexpected caches, derivations or builders.
[[ $1 == --option && $2 == narinfo-cache-negative-ttl && $3 == 0 ]]; shift 3
[[ $1 == --option && $2 == narinfo-cache-positive-ttl && $3 == 0 ]]; shift 3
[[ $1 == --option && $2 == substituters && $3 == 'https://cache.nixos.org https://xen-orchestra-ce.cachix.org https://maestro.cachix.org' ]]; shift 3
[[ $1 == --option && $2 == trusted-public-keys && $3 == 'cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY= xen-orchestra-ce.cachix.org-1:WAOajkFLXWTaFiwMbLidlGa5kWB7Icu29eJnYbeMG7E= maestro.cachix.org-1:fGFZFVwe2ZHEBENWZLHVzERZrz2c50ru+g0UewH68I0=' ]]; shift 3
for pair in 'require-sigs true' 'substitute true' 'max-jobs 0' 'builders ' 'fallback false'; do
  [[ $1 == --option && "$2 $3" == "$pair" ]]; shift 3
done
case "$operation" in
  advertise)
    [[ $# == 3 && $1 == --store ]]
    printf 'advertise %s\n' "$2" >>"$FIXTURE_CALLS"
    case "$2:$FIXTURE_HIT" in
      https://xen-orchestra-ce.cachix.org:upstream) exit 0 ;;
      https://maestro.cachix.org:neither) exit 1 ;;
      https://maestro.cachix.org:*) exit 0 ;;
      *) exit 1 ;;
    esac ;;
  realise)
    [[ $# == 1 ]]
    echo realise >>"$FIXTURE_CALLS"
    # Model a closure split across official Bash, XO Node and mirrored XO root.
    # No individual source supports this fixture; only the checked union does.
    [[ $FIXTURE_HIT != missing-dependency && $FIXTURE_HIT != corrupt-download ]] ;;
  verify)
    [[ $# == 10 && "$1 $2 $3" == '--recursive --sigs-needed 1' &&
       "$4 $5" == '--substituter https://cache.nixos.org' &&
       "$6 $7" == '--substituter https://xen-orchestra-ce.cachix.org' &&
       "$8 $9" == '--substituter https://maestro.cachix.org' ]]
    echo verify >>"$FIXTURE_CALLS"
    [[ $FIXTURE_HIT != unsigned-warm && $FIXTURE_HIT != corrupt-warm ]] ;;
esac
EOF
sed -i "1c#!${BASH}" "$temporary/bin/nix"
chmod +x "$temporary/bin/nix"
ln -s nix "$temporary/bin/nix-store"
export MAESTRO_CI_PATH_PREFIX="$temporary/bin"
export FIXTURE_OUTPUT=/nix/store/pmy7arxjj9zdwzxgbh31i4b53cax82cs-xen-orchestra-ce-6.9.1
export FIXTURE_CALLS="$temporary/calls"
for FIXTURE_HIT in upstream mirror neither missing-dependency corrupt-download unsigned-warm corrupt-warm; do
  export FIXTURE_HIT
  : >"$FIXTURE_CALLS"
  status=0
  "$MAESTRO_CI_QUALIFICATION_CACHE" "$FIXTURE_OUTPUT" >"$temporary/log" 2>&1 || status=$?
  case "$FIXTURE_HIT" in
    upstream) [[ $status == 0 && $(wc -l <"$FIXTURE_CALLS") == 3 ]] ;;
    mirror) [[ $status == 0 && $(wc -l <"$FIXTURE_CALLS") == 4 ]] ;;
    neither) [[ $status == 1 && $(wc -l <"$FIXTURE_CALLS") == 2 ]] ;;
    missing-dependency|corrupt-download) [[ $status == 1 && $(wc -l <"$FIXTURE_CALLS") == 3 ]] ;;
    unsigned-warm|corrupt-warm) [[ $status == 1 && $(wc -l <"$FIXTURE_CALLS") == 4 ]] ;;
  esac
  [[ $(head -n 1 "$FIXTURE_CALLS") == 'advertise https://xen-orchestra-ce.cachix.org' ]]
done
for invalid in /tmp/xen-orchestra-ce-6.9.1 "$FIXTURE_OUTPUT/child" "${FIXTURE_OUTPUT/ce-/other-}" ''; do
  : >"$FIXTURE_CALLS"
  status=0
  "$MAESTRO_CI_QUALIFICATION_CACHE" "$invalid" >"$temporary/log" 2>&1 || status=$?
  [[ $status == 2 && ! -s "$FIXTURE_CALLS" ]]
done
# Exercise the real admission order with only local stubs for Nix and Git.
build_source="$PWD/modules/features/appliance/_source/build.sh"
export GITHUB_SHA=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export MAESTRO_SYSTEM_ROOT="$temporary" RUNNER_TEMP="$temporary" PATH="$temporary/bin:$PATH"
export FIXTURE_DETERMINATE=/nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-determinate-nix-3.25.0
cat >"$temporary/bin/git" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
case ${0##*/} in
  git) echo "$GITHUB_SHA" ;;
  maestro-ci-security-inventory-preflight) echo preflight >>"$FIXTURE_CALLS" ;;
  flake-plan-runner) echo plan >>"$FIXTURE_CALLS"; exit 28 ;;
  *) exit 2 ;;
esac
EOF
sed -i "1c#!${BASH}" "$temporary/bin/git"
chmod +x "$temporary/bin/git"
ln -s git "$temporary/bin/maestro-ci-security-inventory-preflight"
ln -s git "$temporary/bin/flake-plan-runner"
ln -s "$MAESTRO_CI_QUALIFICATION_CACHE" "$temporary/bin/maestro-ci-qualification-cache"
admission=$(jq -cn --arg determinate "$FIXTURE_DETERMINATE" --arg xo "$FIXTURE_OUTPUT" '{determinate:$determinate,xo:$xo}')
timings=$RUNNER_TEMP/maestro-qualification-diagnostics/admission.jsonl
run_admission() {
  local status=0
  : >"$FIXTURE_CALLS"
  FIXTURE_HIT=$1 FIXTURE_ADMISSION=$2 bash "$build_source" >"$temporary/log" 2>&1 || status=$?
  [[ $status == "$3" || ( $3 == reject && $status != 0 ) ]]
}
run_admission upstream eval-error 26
[[ $(cat "$FIXTURE_CALLS") == $'preflight\neval' ]]
for invalid in '{}' "$admission$admission" "${admission/3.25.0/3.25.0.drv}"; do
  run_admission upstream "$invalid" reject
  [[ $(cat "$FIXTURE_CALLS") == $'preflight\neval' ]]
done
run_admission determinate-error "$admission" 27
[[ $(cat "$FIXTURE_CALLS") == $'preflight\neval\ndeterminate' ]]
run_admission unsigned-warm "$admission" 1
[[ $(tail -n 1 "$FIXTURE_CALLS") == verify ]]
: >"$timings"
run_admission mirror "$admission" 28
[[ $(head -n 3 "$FIXTURE_CALLS") == $'preflight\neval\ndeterminate' && $(tail -n 2 "$FIXTURE_CALLS") == $'verify\nplan' ]]
jq -es '
  map(.phase) == ["inventory-preflight","evaluate-paths","determinate-advertise","xo-upstream","xo-mirror","xo-realise","xo-verify"] and
  map(.exitCode) == [0,0,0,1,0,0,0] and
  all(.[]; keys == ["elapsedMilliseconds","exitCode","phase"] and (.elapsedMilliseconds | type) == "number")
' "$timings" >/dev/null
rm "$timings"
mkdir "$timings"
run_admission upstream "$admission" 28
run_admission determinate-error "$admission" 27
printf 'Qualification cache fixtures passed.\n'
