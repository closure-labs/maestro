#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
: "${MAESTRO_CI_OPEN_UPDATE_PR:?must point to the packaged update publisher}"

temporary=$(mktemp -d "${TMPDIR:-/tmp}/maestro-update-pr.XXXXXX")
trap 'rm -rf -- "$temporary"' EXIT
mkdir -p "$temporary/bin"
export REAL_GIT
REAL_GIT=$(command -v git)

# Exercise real commits and lease-protected pushes against a local bare remote;
# never let the publisher's GitHub URL leave this fixture.
cat >"$temporary/bin/git" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
args=()
for argument in "$@"; do
  if [[ "$argument" == 'https://github.com/closure-labs/maestro.git' ]]; then
    [[ "$GH_TOKEN" == fixture && "$1 $2 $3 $4" == '-c credential.helper= -c credential.helper=!gh auth git-credential' ]]
    argument=$FIXTURE_REMOTE
  fi
  args+=("$argument")
done
exec "$REAL_GIT" "${args[@]}"
EOF
cat >"$temporary/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ "$GH_TOKEN" == fixture && "$1 $2" == 'api --method' ]]
printf '%s\n' "$*" >>"$FIXTURE_CALLS"

record() {
  local number=$1 author=$2 repository=$3 sha=$4
  jq -cn --argjson number "$number" --arg author "$author" --arg repository "$repository" \
    --arg sha "$sha" --arg branch "$UPDATE_BRANCH" --arg title "$UPDATE_TITLE" --arg body "$UPDATE_BODY" '
    {number: $number, state: "open", title: $title, body: $body,
     user: {login: "cl-decider[bot]", id: (if $author == "decider" then 344936881 else 41898282 end), type: "Bot"},
     base: {ref: "main", repo: {full_name: "closure-labs/maestro"}},
     head: {ref: $branch, repo: {full_name: $repository}, sha: $sha}}
  '
}

case "$3 $4" in
  'GET --paginate')
    [[ "$*" == *'--slurp repos/closure-labs/maestro/pulls'* && "$*" == *'-f state=open'* &&
       "$*" == *'-f base=main'* && "$*" == *'-f head=closure-labs:automation/weekly-flake-input-refresh'* ]]
    [[ ${FIXTURE_LOOKUP_FAILURE:-false} != true ]] || exit 7
    {
      case ${FIXTURE_OPEN_PR:-none} in
        local|fork_and_local) record 42 decider "$GITHUB_REPOSITORY" '' ;;
        wrong_author) record 42 other "$GITHUB_REPOSITORY" '' ;;
      esac
      case ${FIXTURE_OPEN_PR:-none} in
        fork|fork_and_local) record 99 decider other/maestro '' ;;
      esac
    } | jq -sc '[.]'
    ;;
  'POST repos/closure-labs/maestro/pulls'|'PATCH repos/closure-labs/maestro/pulls/42')
    [[ "$*" == *"-f title=$UPDATE_TITLE -f body=$UPDATE_BODY" ]]
    if [[ $3 == POST ]]; then
      [[ "$*" == *"-f base=main -f head=$UPDATE_BRANCH"* ]]
      printf 'create\n' >"$FIXTURE_WRITES"
    else
      printf 'edit\n' >"$FIXTURE_WRITES"
    fi
    record 42 "${FIXTURE_RESPONSE_AUTHOR:-decider}" "$GITHUB_REPOSITORY" ''
    ;;
  'GET repos/closure-labs/maestro/pulls/42')
    head=$("$REAL_GIT" --git-dir="$FIXTURE_REMOTE" rev-parse "refs/heads/$UPDATE_BRANCH")
    record 42 "${FIXTURE_READBACK_AUTHOR:-decider}" "$GITHUB_REPOSITORY" "${FIXTURE_READBACK_HEAD:-$head}"
    ;;
  *) exit 1 ;;
esac
EOF
sed -i "1c#!${BASH}" "$temporary/bin/git" "$temporary/bin/gh"
chmod +x "$temporary/bin/git" "$temporary/bin/gh"

run_case() (
  local name=$1
  local expected=$2
  shift 2
  local work="$temporary/$name"
  export FIXTURE_REMOTE="$temporary/$name.git"
  export FIXTURE_CALLS="$temporary/$name.calls"
  export FIXTURE_WRITES="$temporary/$name.writes"
  "$REAL_GIT" init -q --bare "$FIXTURE_REMOTE"
  "$REAL_GIT" init -q -b main "$work"
  cd "$work"
  "$REAL_GIT" config user.email fixture@example.invalid
  "$REAL_GIT" config user.name Fixture
  printf 'old\n' >flake.lock
  printf 'unrelated\n' >unrelated
  "$REAL_GIT" add flake.lock unrelated
  "$REAL_GIT" commit -qm initial
  "$REAL_GIT" remote add origin "$FIXTURE_REMOTE"
  [[ "$name" == unchanged ]] || printf 'updated\n' >flake.lock
  printf 'unrelated staged change\n' >unrelated
  "$REAL_GIT" add unrelated
  local status=0
  env MAESTRO_CI_PATH_PREFIX="$temporary/bin" \
    GH_TOKEN=fixture GITHUB_REPOSITORY=closure-labs/maestro \
    UPDATE_BRANCH=automation/weekly-flake-input-refresh \
    UPDATE_TITLE='locks: refresh Nix and devenv inputs' UPDATE_BODY='Fixture update' \
    "$@" "$MAESTRO_CI_OPEN_UPDATE_PR" flake.lock >"$temporary/$name.log" 2>&1 || status=$?
  local ref=refs/heads/automation/weekly-flake-input-refresh
  [[ $("$REAL_GIT" remote get-url origin) == "$FIXTURE_REMOTE" ]]
  case "$expected" in
    outage)
      [[ "$status" == 7 && ! -e "$FIXTURE_WRITES" ]]
      ! "$REAL_GIT" --git-dir="$FIXTURE_REMOTE" show-ref --verify --quiet "$ref"
      ;;
    bad_existing)
      [[ "$status" == 1 && ! -e "$FIXTURE_WRITES" ]]
      grep -q 'not bound to the configured Decider App' "$temporary/$name.log"
      ! "$REAL_GIT" --git-dir="$FIXTURE_REMOTE" show-ref --verify --quiet "$ref"
      ;;
    bad_write|bad_readback)
      [[ "$status" == 1 && -s "$FIXTURE_WRITES" ]]
      if [[ $expected == bad_write ]]; then
        grep -q 'write returned an unexpected author' "$temporary/$name.log"
        if grep -Fq -- 'GET repos/closure-labs/maestro/pulls/42' "$FIXTURE_CALLS"; then exit 1; fi
      else
        grep -q 'readback did not match' "$temporary/$name.log"
      fi
      ;;
    none)
      [[ "$status" == 0 ]]
      [[ ! -e "$FIXTURE_CALLS" && ! -e "$FIXTURE_WRITES" ]]
      ;;
    create|edit)
      [[ "$status" == 0 && $(cat "$FIXTURE_WRITES") == "$expected" ]]
      grep -Eq 'Verified Decider update pull request #42 at [0-9a-f]{40}' "$temporary/$name.log"
      pushed=$("$REAL_GIT" --git-dir="$FIXTURE_REMOTE" rev-parse "$ref")
      [[ $("$REAL_GIT" show "$pushed:flake.lock") == updated ]]
      [[ $("$REAL_GIT" show "$pushed:unrelated") == unrelated ]]
      [[ $("$REAL_GIT" diff --cached --name-only) == unrelated ]]
      ;;
  esac
)

run_case new create
run_case open edit FIXTURE_OPEN_PR=local
run_case fork create FIXTURE_OPEN_PR=fork
run_case fork_and_open edit FIXTURE_OPEN_PR=fork_and_local
run_case outage outage FIXTURE_LOOKUP_FAILURE=true
run_case wrong_existing_author bad_existing FIXTURE_OPEN_PR=wrong_author
run_case wrong_create_author bad_write FIXTURE_RESPONSE_AUTHOR=other
run_case wrong_edit_author bad_write FIXTURE_OPEN_PR=local FIXTURE_RESPONSE_AUTHOR=other
run_case wrong_readback_author bad_readback FIXTURE_READBACK_AUTHOR=other
run_case stale_head bad_readback FIXTURE_READBACK_HEAD=stale
run_case unchanged none
printf 'Update PR publication fixtures passed.\n'
