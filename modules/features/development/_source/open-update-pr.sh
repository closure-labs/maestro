#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

: "${GH_TOKEN:?GH_TOKEN must be set}"
: "${GITHUB_REPOSITORY:?GITHUB_REPOSITORY must be set}"
: "${UPDATE_BRANCH:?UPDATE_BRANCH must be set}"
: "${UPDATE_TITLE:?UPDATE_TITLE must be set}"
: "${UPDATE_BODY:?UPDATE_BODY must be set}"
: "${MAESTRO_UPDATE_PR_POLICY:?Packaged pull request author policy required}"

(($# > 0)) || { echo 'usage: open-update-pr PATH...' >&2; exit 2; }
git check-ref-format --branch "$UPDATE_BRANCH" >/dev/null
[[ $UPDATE_BRANCH != main ]] || { echo 'Refusing to update main directly' >&2; exit 2; }
for path in "$@"; do
  [[ -n $path && $path != /* && $path != *..* ]] || {
    printf 'Unsafe update path: %s\n' "$path" >&2
    exit 2
  }
done

export GIT_LITERAL_PATHSPECS=1
if git diff --quiet HEAD -- "$@"; then
  echo 'No update changes to publish'
  exit 0
fi

bot=$(jq -ce --arg repository "$GITHUB_REPOSITORY" '
  select(.repository == $repository) | .bot |
  select((.login | type) == "string" and (.id | type) == "number")
' "$MAESTRO_UPDATE_PR_POLICY")
pulls="repos/$GITHUB_REPOSITORY/pulls"

verify_pr() {
  jq -e --argjson bot "$bot" --arg repository "$GITHUB_REPOSITORY" \
    --arg branch "$UPDATE_BRANCH" --argjson number "$2" '
    .number == $number and .state == "open" and
    .user.login == $bot.login and .user.id == $bot.id and .user.type == "Bot" and
    .base.ref == "main" and .base.repo.full_name == $repository and
    .head.ref == $branch and .head.repo.full_name == $repository
  ' <<<"$1" >/dev/null
}

# Inspect the existing PR before pushing to its branch. Updating a legacy PR
# preserves its author, so it cannot become a Decider PR by changing its head.
open_prs=$(gh api --method GET --paginate --slurp "$pulls" \
  -f state=open -f base=main -f "head=${GITHUB_REPOSITORY%/*}:$UPDATE_BRANCH" -F per_page=100)
open_pr=$(jq -c --arg repository "$GITHUB_REPOSITORY" '
  [ .[][] | select(.head.repo.full_name == $repository) ] |
  if length <= 1 then first // null else error("Multiple open update pull requests") end
' <<<"$open_prs")
number=$(jq -er 'if . == null then 0 else .number | select(type == "number" and . > 0 and floor == .) end' <<<"$open_pr")
if [[ $number != 0 ]] && ! verify_pr "$open_pr" "$number"; then
  printf 'Open update PR #%s is not bound to the configured Decider App and branch. Close the legacy PR before retrying.\n' "$number" >&2
  exit 1
fi

# Supply the token through a per-invocation credential helper. The cloned
# remote stays unchanged and the token never enters Git configuration files.
git_with_token() {
  GIT_TERMINAL_PROMPT=0 git -c credential.helper= \
    -c 'credential.helper=!gh auth git-credential' \
    "$@"
}

remote="https://github.com/$GITHUB_REPOSITORY.git"
ref="refs/heads/$UPDATE_BRANCH"
remote_sha=$(git_with_token ls-remote --refs "$remote" "$ref" | cut -f1)
git switch -C "$UPDATE_BRANCH"
git add -- "$@"
git -c 'user.name=github-actions[bot]' \
  -c 'user.email=41898282+github-actions[bot]@users.noreply.github.com' \
  commit --only -m "$UPDATE_TITLE" -- "$@"
head_sha=$(git rev-parse HEAD)
git_with_token push --force-with-lease="$ref:$remote_sha" "$remote" "HEAD:$ref"

if [[ $number != 0 ]]; then
  written=$(gh api --method PATCH "$pulls/$number" -f "title=$UPDATE_TITLE" -f "body=$UPDATE_BODY")
else
  written=$(gh api --method POST "$pulls" -f base=main -f "head=$UPDATE_BRANCH" \
    -f "title=$UPDATE_TITLE" -f "body=$UPDATE_BODY")
  number=$(jq -er '.number | select(type == "number" and . > 0 and floor == .)' <<<"$written")
fi
verify_pr "$written" "$number" || { echo 'Update PR write returned an unexpected author or binding.' >&2; exit 1; }

readback=$(gh api --method GET "$pulls/$number")
if ! verify_pr "$readback" "$number" ||
   ! jq -e --arg head "$head_sha" '.head.sha == $head' <<<"$readback" >/dev/null; then
  echo 'Update PR readback did not match the Decider author or submitted update.' >&2
  exit 1
fi
printf 'Verified Decider update pull request #%s at %s.\n' "$number" "$head_sha"
