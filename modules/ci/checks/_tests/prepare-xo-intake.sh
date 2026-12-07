#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

source_root=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
command_file="$source_root/modules/features/development/_source/prepare-xo-intake.sh"
lock=.tack/pins.lock.json
handoff=modules/ci/security/_source/xo-handoff.json
temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
mkdir -p "$temporary/repo/${lock%/*}" "$temporary/repo/${handoff%/*}" "$temporary/bin"
cp "$source_root/$lock" "$temporary/repo/$lock"
cp "$source_root/$handoff" "$temporary/repo/$handoff"
cd "$temporary/repo"
git init -q
git add .
git -c user.name=Fixture -c user.email=fixture@example.test commit -qm 'Current XO pin'

cat >"$temporary/bin/nix" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ ! -v GH_TOKEN && ! -v GITHUB_TOKEN && ! -v REGISTRY_TOKEN && ! -v XO_AUTHORITY_TOKEN ]]
case $1 in
  run)
    jq --arg rev "$candidate_rev" '."xo-nixpkg" |= (.rev = $rev | .tag = "v0.10.3" | .version = "0.10.3")' \
      .tack/pins.lock.json > .tack/updated.json
    mv .tack/updated.json .tack/pins.lock.json
    ;;
  eval) printf '%s\n' /nix/store/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-xen-orchestra-ce-6.11.0 ;;
  *) exit 2 ;;
esac
EOF
cat >"$temporary/bin/gh" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $GH_TOKEN == fixture-reader && $1 == api ]]
case $2 in
  "repos/closure-labs/xo-nixpkg/releases/tags/$XO_RELEASE_TAG")
    jq -n --arg tag "$XO_RELEASE_TAG" '{tag_name: $tag, draft: false, prerelease: false}' ;;
  "repos/closure-labs/xo-nixpkg/commits/refs%2Ftags%2F$XO_RELEASE_TAG")
    jq -n --arg rev "${wrong_revision:-$candidate_rev}" '{sha: $rev}' ;;
  *) exit 2 ;;
esac
EOF
cat >"$temporary/bin/maestro-ci-decision-handoff-fetch" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $# == 7 && $1 == --verify-intake && $3 == *-6.11.0 && $4 == "$XO_HANDOFF_REFERENCE" &&
   $5 == "$XO_HANDOFF_SHA256" && $6 == "$XO_PUBLICATION_RUN" && $7 == "$XO_PUBLICATION_ATTEMPT" ]]
[[ ${reject_handoff:-0} == 0 && $XO_AUTHORITY_TOKEN == fixture-reader ]]
if [[ ${malformed_handoff:-0} == 1 ]]; then
  echo 'Login Succeeded'
fi
jq -n --arg rev "$(jq -r '."xo-nixpkg".rev' "$2")" --arg store "$3" --arg reference "$4" --arg sha "$5" \
  --argjson run "${wrong_publication_run:-$6}" --argjson attempt "$7" '
  {schema: 1, mode: "official", repository: "closure-labs/xo-nixpkg", revision: $rev,
   channel: "xo-latest", storePath: $store, narHash: "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
   packet: {reference: $reference, sha256: $sha}, publication: {runId: $run, runAttempt: $attempt}}'
EOF
for executable in "$temporary/bin/"*; do
  sed -i "1c#!${BASH}" "$executable"
  chmod +x "$executable"
done
export PATH="$temporary/bin:$PATH"
export MAESTRO_SYSTEM_ROOT="$PWD"
export GH_TOKEN=fixture-writer REGISTRY_TOKEN=fixture-registry XO_AUTHORITY_TOKEN=fixture-reader
export candidate_rev=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
export XO_RELEASE_TAG=v0.10.3
export XO_HANDOFF_SHA256=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
export XO_HANDOFF_REFERENCE="ghcr.io/closure-labs/xo-nixpkg-products@sha256:$XO_HANDOFF_SHA256"
export XO_PUBLICATION_RUN=12345678901 XO_PUBLICATION_ATTEMPT=2

if XO_PUBLICATION_RUN=0 bash "$command_file"; then
  echo 'An invalid publication run was accepted.' >&2
  exit 1
fi
git diff --exit-code HEAD

if XO_PUBLICATION_ATTEMPT=-1 bash "$command_file"; then
  echo 'An invalid publication attempt was accepted.' >&2
  exit 1
fi
git diff --exit-code HEAD

if wrong_publication_run=12345678902 bash "$command_file"; then
  echo 'A mismatched publication run was accepted.' >&2
  exit 1
fi
git diff --exit-code HEAD

if reject_handoff=1 bash "$command_file"; then
  echo 'An unverified handoff was accepted.' >&2
  exit 1
fi
git diff --exit-code HEAD

if wrong_revision=cccccccccccccccccccccccccccccccccccccccc bash "$command_file"; then
  echo 'A moved release tag was accepted.' >&2
  exit 1
fi
git diff --exit-code HEAD

if malformed_handoff=1 bash "$command_file"; then
  echo 'Malformed handoff output was accepted.' >&2
  exit 1
fi
git diff --exit-code HEAD

if XO_RELEASE_TAG=v0.10.4 bash "$command_file"; then
  echo 'A different release was accepted.' >&2
  exit 1
fi
git diff --exit-code HEAD

bash "$command_file"
[[ $(git diff --name-only) == "$(printf '%s\n%s' "$lock" "$handoff")" ]]
[[ $(jq -r '."xo-nixpkg".rev' "$lock") == "$candidate_rev" ]]
[[ $(jq -r '.revision' "$handoff") == "$candidate_rev" ]]
jq -e --argjson run "$XO_PUBLICATION_RUN" --argjson attempt "$XO_PUBLICATION_ATTEMPT" \
  '.publication == {runId: $run, runAttempt: $attempt}' "$handoff" >/dev/null
