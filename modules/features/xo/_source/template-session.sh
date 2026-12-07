#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail
set +x
umask 077

fail() {
  printf '%s\n' "$1" >&2
  exit 1
}

case "${1:-}:$#" in
  --seal:1|--fingerprint:1) ;;
  *) fail 'Usage: maestro-xo-template-session --seal|--fingerprint' ;;
esac

auto_config="${MAESTRO_XO_AUTO_CONFIG:?MAESTRO_XO_AUTO_CONFIG must be set}"

# XO stores its generated 32-byte base64url session token in this reserved
# auto-config file. Operator-supplied configuration uses separate files.
validate_auto_config='
  if length != 1 or (.[0] | type) != "object" then error("invalid document") else .[0] end
  | if has("http") and (.http | type) != "object" then error("invalid http config") else . end
  | if (.http // {} | has("sessionSecret"))
       and (.http.sessionSecret | type != "string" or length != 43 or (test("^[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]$") | not))
    then error("unexpected session secret") else . end
'

read_auto_config() {
  local filter="$1"
  shift
  # Parser diagnostics can contain input text.
  jq --slurp "$@" "$validate_auto_config | $filter" -- "$auto_config" 2>/dev/null
}

has_session=false
if [[ -e "$auto_config" || -L "$auto_config" ]]; then
  [[ -f "$auto_config" && ! -L "$auto_config" && -O "$auto_config" ]] ||
    fail 'XO auto-config must be a regular file owned by the XO service user.'
  has_session=$(read_auto_config '.http // {} | has("sessionSecret")') ||
    fail 'XO auto-config is invalid or contains an unrecognized session secret.'
fi

if [[ "$1" == --fingerprint ]]; then
  [[ "$has_session" == true ]] || fail 'No generated XO session secret is available.'
  fingerprint=$(read_auto_config '.http.sessionSecret // error("missing session secret")' --join-output | sha256sum) ||
    fail 'Could not fingerprint the generated XO session secret.'
  printf '%s\n' "${fingerprint%% *}"
  exit 0
fi

[[ "$has_session" == true ]] || exit 0
pending_config=$(mktemp -- "${auto_config%/*}/.maestro-xo-session.XXXXXX")
trap 'rm -f -- "$pending_config"' EXIT
read_auto_config 'del(.http.sessionSecret)' >"$pending_config" ||
  fail 'Could not remove the generated XO session secret.'
mv -fT -- "$pending_config" "$auto_config"
