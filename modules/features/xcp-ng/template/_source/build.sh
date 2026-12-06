#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT=${MAESTRO_SYSTEM_ROOT:-}
if [[ -z "$REPO_ROOT" ]]; then
  if git_root=$(git rev-parse --show-toplevel 2>/dev/null); then
    REPO_ROOT=$git_root
  elif [[ -f "$SCRIPT_DIR/../../../../../flake.nix" ]]; then
    REPO_ROOT=$(cd "$SCRIPT_DIR/../../../../.." && pwd)
  else
    printf 'Run this command from a Maestro checkout or set MAESTRO_SYSTEM_ROOT.\n' >&2
    exit 1
  fi
fi
PACKER_ROOT=${MAESTRO_PACKER_ROOT:-$REPO_ROOT/modules/features/xcp-ng/template/_source}
[[ -f "$PACKER_ROOT/builds.pkr.hcl" ]] || {
  printf 'Maestro Packer sources were not found at %s.\n' "$PACKER_ROOT" >&2
  exit 1
}

PACKER_BIN=${PACKER_BIN:-packer-xenserver}
NIX_BIN=${NIX_BIN:-nix}
GH_BIN=${GH_BIN:-gh}
JQ_BIN=${JQ_BIN:-jq}
OPERATOR_PUBLIC_KEY_FILE=${OPERATOR_PUBLIC_KEY_FILE:-${HOME:-}/.ssh/id_ed25519.pub}
INSTALLER_ISO=${INSTALLER_ISO:-}
INSTALLER_SOURCE=${INSTALLER_SOURCE:-github}
GITHUB_REPOSITORY=${GITHUB_REPOSITORY:-closure-labs/maestro}
export GITHUB_REPOSITORY
REPO_URL=${REPO_URL:-https://github.com/closure-labs/maestro.git}
REPO_BRANCH=${REPO_BRANCH:-main}
REPO_REVISION=${REPO_REVISION:-}

if [[ ${BUILD_INSTALLER+x} ]]; then
  case "$BUILD_INSTALLER" in
    0) INSTALLER_SOURCE=local ;;
    1) INSTALLER_SOURCE=build ;;
    *)
      printf 'BUILD_INSTALLER must be 1 or 0.\n' >&2
      exit 1
      ;;
  esac
fi
if [[ -n "$INSTALLER_ISO" ]]; then
  INSTALLER_SOURCE=local
fi

case "$INSTALLER_SOURCE" in
  github|build|local) ;;
  *)
    printf 'INSTALLER_SOURCE must be github, build, or local.\n' >&2
    exit 1
    ;;
esac

command -v "$PACKER_BIN" >/dev/null 2>&1 || {
  printf 'Packer executable not found: %s\n' "$PACKER_BIN" >&2
  exit 1
}
[[ -r "$OPERATOR_PUBLIC_KEY_FILE" ]] || {
  printf 'Operator SSH public key not found: %s\n' \
    "$OPERATOR_PUBLIC_KEY_FILE" >&2
  exit 1
}

artifact_dir=
revision_check_dir=
packer_source_args=()
cleanup() {
  [[ -z "$artifact_dir" ]] || rm -rf -- "$artifact_dir"
  [[ -z "$revision_check_dir" ]] || rm -rf -- "$revision_check_dir"
  [[ -z ${bootstrap_dir:-} ]] || rm -rf -- "$bootstrap_dir"
}
trap cleanup EXIT
trap 'exit 130' HUP INT TERM

# The outer deploy command may carry a runtime password. Keep it out of every
# Nix evaluation/build subprocess while preparing the installer.
xcp_password=${PKR_VAR_remote_password:-${XCP_HOSTPASSWORD:-}}
export -n xcp_password
unset PKR_VAR_remote_password XCP_HOSTPASSWORD

case "$INSTALLER_SOURCE" in
  github)
    command -v "$GH_BIN" >/dev/null 2>&1 || {
      printf 'GitHub CLI executable not found: %s\n' "$GH_BIN" >&2
      exit 1
    }
    artifact_dir=$(mktemp -d "${TMPDIR:-/tmp}/maestro-installer.XXXXXX")
    rmdir "$artifact_dir"
    GH_BIN="$GH_BIN" maestro-ci-download-installer "$artifact_dir"
    installer_iso="$artifact_dir/result-installer/iso/maestro-installer.iso"
    qualified_revision=$("$JQ_BIN" -er .source_commit "$artifact_dir/selected-state.json")
    [[ -z "$REPO_REVISION" || $REPO_REVISION == "$qualified_revision" ]] || {
      echo 'Requested revision differs from qualified installer state.' >&2; exit 1;
    }
    [[ $REPO_URL == "https://github.com/$GITHUB_REPOSITORY.git" ]] || {
      echo 'Qualified installer repository differs from installation repository.' >&2; exit 1;
    }
    REPO_REVISION=$qualified_revision
    ;;
  build)
    command -v "$NIX_BIN" >/dev/null 2>&1 || {
      printf 'Nix executable not found: %s\n' "$NIX_BIN" >&2
      exit 1
    }
    checkout_root=$(git -C "$REPO_ROOT" rev-parse --show-toplevel)
    checkout_revision=$(git -C "$checkout_root" rev-parse --verify HEAD)
    checkout_status=$(git -C "$checkout_root" status --porcelain=v1 --untracked-files=all --ignore-submodules=none)
    [[ -z "$checkout_status" ]] || {
      printf 'INSTALLER_SOURCE=build requires a clean Maestro Git checkout.\n' >&2
      exit 1
    }
    [[ -z "$REPO_REVISION" || "$REPO_REVISION" == "$checkout_revision" ]] || {
      printf 'Requested revision differs from the local installer checkout HEAD %s.\n' "$checkout_revision" >&2
      exit 1
    }

    remote_branch=$(git ls-remote --exit-code --refs -- "$REPO_URL" "refs/heads/$REPO_BRANCH")
    remote_revision=${remote_branch%%$'\t'*}
    if [[ "$remote_revision" != "$checkout_revision" ]]; then
      [[ -n "$REPO_REVISION" ]] || {
        printf 'Local installer checkout HEAD %s differs from remote branch %s (%s). Publish the checkout or select its published revision explicitly.\n' \
          "$checkout_revision" "$REPO_BRANCH" "$remote_revision" >&2
        exit 1
      }
      revision_check_dir=$(mktemp -d "${TMPDIR:-/tmp}/maestro-installer-revision.XXXXXX")
      git -C "$revision_check_dir" init --quiet
      if ! git -C "$revision_check_dir" fetch --quiet --no-tags --depth=1 -- "$REPO_URL" "$checkout_revision"; then
        printf 'The installation repository cannot fetch the local installer checkout revision %s.\n' "$checkout_revision" >&2
        exit 1
      fi
    fi
    REPO_REVISION=$checkout_revision
    packer_source_args=(-var "repo_branch=$REPO_BRANCH")
    checkout_url=$(printf '%s' "$checkout_root" | "$JQ_BIN" -sRr '@uri | gsub("%2F"; "/")')
    installer_result=$(
      "$NIX_BIN" build \
        "git+file://$checkout_url?rev=$REPO_REVISION#installer-iso" \
        --accept-flake-config \
        --no-write-lock-file \
        --no-link \
        --print-out-paths
    )
    [[ -n "$installer_result" && "$installer_result" != *$'\n'* ]] || {
      printf 'Nix returned an invalid installer output path.\n' >&2
      exit 1
    }
    installer_iso="$installer_result/iso/maestro-installer.iso"
    ;;
  local)
    installer_iso=${INSTALLER_ISO:-$REPO_ROOT/output/maestro-installer.iso}
    ;;
esac

# An explicitly selected ISO can still use the remote branch tip.
if [[ -z "$REPO_REVISION" ]]; then
  REPO_REVISION=$(git ls-remote --exit-code "$REPO_URL" "refs/heads/$REPO_BRANCH" | awk '{print $1}')
fi
[[ $REPO_REVISION =~ ^[0-9a-f]{40}$ ]] || {
  echo 'Installation requires one immutable 40-character source revision.' >&2; exit 1;
}

bootstrap_dir=$(mktemp -d "${TMPDIR:-/tmp}/maestro-bootstrap.XXXXXX")
chmod 0700 "$bootstrap_dir"
ssh-keygen -q -t ed25519 -N '' -C maestro-packer-bootstrap -f "$bootstrap_dir/key"
bootstrap_public_key_b64=$(base64 -w0 "$bootstrap_dir/key.pub")

[[ -s "$installer_iso" ]] || {
  printf 'Installer ISO does not exist or is empty: %s\n' "$installer_iso" >&2
  exit 1
}
installer_iso=$(realpath "$installer_iso")
installer_sha256=$(sha256sum "$installer_iso" | awk '{print $1}')
operator_key=$(realpath "$OPERATOR_PUBLIC_KEY_FILE")
printf 'Installer ISO: %s\n' "$installer_iso"
printf 'Installer ISO SHA-256: %s\n' "$installer_sha256"
printf 'Installation source revision: %s\n' "$REPO_REVISION"

cd "$PACKER_ROOT"
"$PACKER_BIN" init .
PKR_VAR_remote_password="$xcp_password" "$PACKER_BIN" build \
  -parallel-builds=1 \
  "$@" \
  "${packer_source_args[@]}" \
  -var "iso_url=$installer_iso" \
  -var "iso_checksum=sha256:$installer_sha256" \
  -var "operator_public_key_file=$operator_key" \
  -var "bootstrap_private_key_file=$bootstrap_dir/key" \
  -var "bootstrap_public_key_b64=$bootstrap_public_key_b64" \
  -var "repo_revision=$REPO_REVISION" \
  -var "repo_url=$REPO_URL" \
  .
