#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

: "${XO_RELEASE_TAG:?Set the exact xo-nixpkg project tag}"
: "${XO_HANDOFF_REFERENCE:?Set the immutable upstream handoff reference}"
: "${XO_HANDOFF_SHA256:?Set the upstream handoff descriptor SHA-256}"
: "${XO_PUBLICATION_RUN:?Set the upstream publication run ID}"
: "${XO_PUBLICATION_ATTEMPT:?Set the successful upstream publication attempt}"
: "${XO_AUTHORITY_TOKEN:?Set the repository-scoped upstream reader token}"
[[ $XO_RELEASE_TAG =~ ^v0\.[0-9]+\.[0-9]+$ ]] || { echo 'Expected an xo-nixpkg project tag v0.X.Y.' >&2; exit 2; }
[[ $XO_HANDOFF_REFERENCE =~ ^ghcr\.io/closure-labs/xo-nixpkg-products@sha256:[0-9a-f]{64}$ &&
   $XO_HANDOFF_SHA256 =~ ^[0-9a-f]{64}$ ]] || { echo 'Expected an immutable upstream handoff and its descriptor SHA-256.' >&2; exit 2; }
[[ $XO_PUBLICATION_RUN =~ ^[1-9][0-9]*$ && $XO_PUBLICATION_ATTEMPT =~ ^[1-9][0-9]*$ ]] || {
  echo 'Expected the exact successful upstream publication run and attempt.' >&2; exit 2;
}

cd "${MAESTRO_SYSTEM_ROOT:-$(git rev-parse --show-toplevel)}"
lock=.tack/pins.lock.json
handoff=modules/ci/security/_source/xo-handoff.json
git diff --quiet HEAD -- "$lock" "$handoff" || { echo 'Commit or revert existing XO intake edits first.' >&2; exit 1; }

temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
mkdir "$temporary/candidate"
git archive HEAD | tar -x -C "$temporary/candidate"
cp -p "$lock" "$temporary/original-lock"
cp -p "$handoff" "$temporary/original-handoff"

# Resolve the candidate without forwarding repository or registry credentials.
public_nix=(env -u GH_TOKEN -u GITHUB_TOKEN -u REGISTRY_TOKEN -u XO_AUTHORITY_TOKEN nix)
(
  cd "$temporary/candidate"
  "${public_nix[@]}" run --accept-flake-config --no-write-lock-file path:.#tack -- update xo-nixpkg
)
candidate_lock="$temporary/candidate/$lock"
jq -e --arg tag "$XO_RELEASE_TAG" --slurpfile old "$temporary/original-lock" '
  (del(."xo-nixpkg") == ($old[0] | del(."xo-nixpkg"))) and
  (."xo-nixpkg" | .tag == $tag and .version == ($tag | ltrimstr("v")))
' "$candidate_lock" >/dev/null || { echo 'Tack did not select the requested release or changed other pins.' >&2; exit 1; }
GH_TOKEN="$XO_AUTHORITY_TOKEN" gh api "repos/closure-labs/xo-nixpkg/releases/tags/$XO_RELEASE_TAG" |
  jq -e --arg tag "$XO_RELEASE_TAG" '.tag_name == $tag and .draft == false and .prerelease == false' >/dev/null
revision=$(jq -er '."xo-nixpkg".rev' "$candidate_lock")
GH_TOKEN="$XO_AUTHORITY_TOKEN" gh api "repos/closure-labs/xo-nixpkg/commits/refs%2Ftags%2F$XO_RELEASE_TAG" |
  jq -e --arg revision "$revision" '.sha == $revision' >/dev/null || {
    echo 'The published XO release tag no longer resolves to the Tack revision.' >&2
    exit 1
  }

store_path=$("${public_nix[@]}" eval --accept-flake-config --no-write-lock-file --raw \
  "path:$temporary/candidate#packages.x86_64-linux.xen-orchestra-ce.outPath")
maestro-ci-decision-handoff-fetch --verify-intake "$candidate_lock" "$store_path" \
  "$XO_HANDOFF_REFERENCE" "$XO_HANDOFF_SHA256" "$XO_PUBLICATION_RUN" \
  "$XO_PUBLICATION_ATTEMPT" >"$temporary/candidate/$handoff"
jq -e --arg rev "$revision" --arg store "$store_path" \
  --arg reference "$XO_HANDOFF_REFERENCE" --arg sha "$XO_HANDOFF_SHA256" \
  --argjson run "$XO_PUBLICATION_RUN" --argjson attempt "$XO_PUBLICATION_ATTEMPT" '
  .schema == 1 and .mode == "official" and .repository == "closure-labs/xo-nixpkg" and
  .revision == $rev and .channel == "xo-latest" and .storePath == $store and
  (.narHash | test("^sha256-[A-Za-z0-9+/]{43}=$")) and
  .packet == {reference: $reference, sha256: $sha} and .publication == {runId: $run, runAttempt: $attempt}
' "$temporary/candidate/$handoff" >/dev/null

# Apply both verified files in one patch. Git rejects the complete patch if
# either file changed while the candidate was being verified.
patch_file="$temporary/intake.patch"
if ! cmp -s "$lock" "$temporary/original-lock" || ! cmp -s "$handoff" "$temporary/original-handoff"; then
  echo 'XO intake files changed during verification.' >&2
  exit 1
fi
diff -u --label "a/$lock" --label "b/$lock" "$temporary/original-lock" "$candidate_lock" >"$patch_file" || [[ $? == 1 ]]
diff -u --label "a/$handoff" --label "b/$handoff" "$temporary/original-handoff" \
  "$temporary/candidate/$handoff" >>"$patch_file" || [[ $? == 1 ]]
if [[ -s $patch_file ]]; then
  git apply "$patch_file"
fi
printf 'Verified XO intake for %s. Required appliance qualification applies to the resulting PR.\n' "$XO_RELEASE_TAG"
