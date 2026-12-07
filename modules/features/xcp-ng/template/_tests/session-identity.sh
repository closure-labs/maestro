#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail
umask 077

helper=modules/features/xo/_source/template-session.sh
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export MAESTRO_XO_AUTO_CONFIG="$work/config.z-auto.json"

generate_token() {
  openssl rand -base64 32 | tr -- '/+' '_-' | tr -d '=\n'
}

write_auto_config() {
  printf '%s' "$1" |
    jq --raw-input --slurp '{http: {sessionSecret: ., cookies: {secure: true}}, unrelated: {enabled: true}}' \
      >"$MAESTRO_XO_AUTO_CONFIG"
}

seal_session() {
  bash "$helper" --seal >"$work/stdout" 2>"$work/stderr"
  [[ ! -s "$work/stdout" && ! -s "$work/stderr" ]]
}

fingerprint_session() {
  bash "$helper" --fingerprint
}

# Missing auto config is allowed for a separately configured operator secret.
operator_config="$work/config.operator.json"
operator_fixture=$(generate_token)
printf '%s' "$operator_fixture" | jq --raw-input --slurp '{http: {sessionSecret: .}}' >"$operator_config"
cp -- "$operator_config" "$work/operator-original"
seal_session
[[ ! -e "$MAESTRO_XO_AUTO_CONFIG" ]]
if fingerprint_session >"$work/stdout" 2>"$work/stderr"; then
  printf 'Fingerprinting succeeded without an auto-generated secret.\n' >&2
  exit 1
fi
[[ ! -s "$work/stdout" ]]
[[ "$(<"$work/stderr")" == 'No generated XO session secret is available.' ]]
cmp -- "$operator_config" "$work/operator-original"

template_token=$(generate_token)
write_auto_config "$template_token"
template_fingerprint=$(fingerprint_session)
expected=$(printf '%s' "$template_token" | sha256sum)
[[ "$template_fingerprint" == "${expected%% *}" ]]
seal_session
jq --exit-status '. == {http: {cookies: {secure: true}}, unrelated: {enabled: true}}' \
  "$MAESTRO_XO_AUTO_CONFIG" >/dev/null
[[ $(stat -c '%a' "$MAESTRO_XO_AUTO_CONFIG") == 600 ]]
cmp -- "$operator_config" "$work/operator-original"
cp -- "$MAESTRO_XO_AUTO_CONFIG" "$work/sealed"
seal_session
cmp -- "$MAESTRO_XO_AUTO_CONFIG" "$work/sealed"

# Each fresh clone initializes its own session token and reports a stable digest.
for clone in clone-a clone-b; do
  mkdir -- "$work/$clone"
  MAESTRO_XO_AUTO_CONFIG="$work/$clone/config.z-auto.json"
  cp -- "$work/sealed" "$MAESTRO_XO_AUTO_CONFIG"
  write_auto_config "$(generate_token)"
  fingerprint=$(fingerprint_session)
  [[ "$fingerprint" =~ ^[a-f0-9]{64}$ && "$fingerprint" != "$template_fingerprint" ]]
  [[ $(fingerprint_session) == "$fingerprint" ]]
  printf '%s\n' "$fingerprint" >"$work/$clone.sha256"
done
[[ "$(<"$work/clone-a.sha256")" != "$(<"$work/clone-b.sha256")" ]]

# Unexpected session data and symlinks fail closed without exposing file content.
MAESTRO_XO_AUTO_CONFIG="$work/config.z-auto.json"
unexpected=unrecognized-fixture-value
write_auto_config "$unexpected"
cp -- "$MAESTRO_XO_AUTO_CONFIG" "$work/unexpected"
for mode in --seal --fingerprint; do
  if bash "$helper" "$mode" >"$work/stdout" 2>"$work/stderr"; then
    printf 'Accepted an unrecognized auto-config session secret.\n' >&2
    exit 1
  fi
  [[ ! -s "$work/stdout" ]]
  [[ "$(<"$work/stderr")" == 'XO auto-config is invalid or contains an unrecognized session secret.' ]]
  cmp -- "$MAESTRO_XO_AUTO_CONFIG" "$work/unexpected"
done
printf '{"http":{"sessionSecret":"%s"\n' "$unexpected" >"$MAESTRO_XO_AUTO_CONFIG"
cp -- "$MAESTRO_XO_AUTO_CONFIG" "$work/malformed"
if bash "$helper" --seal >"$work/stdout" 2>"$work/stderr"; then
  printf 'Accepted malformed auto config.\n' >&2
  exit 1
fi
[[ ! -s "$work/stdout" ]]
[[ "$(<"$work/stderr")" == 'XO auto-config is invalid or contains an unrecognized session secret.' ]]
cmp -- "$MAESTRO_XO_AUTO_CONFIG" "$work/malformed"
rm -- "$MAESTRO_XO_AUTO_CONFIG"
ln -s -- "$operator_config" "$MAESTRO_XO_AUTO_CONFIG"
if bash "$helper" --seal >"$work/stdout" 2>"$work/stderr"; then
  printf 'Accepted a symlink for auto config.\n' >&2
  exit 1
fi
[[ ! -s "$work/stdout" ]]
[[ "$(<"$work/stderr")" == 'XO auto-config must be a regular file owned by the XO service user.' ]]
cmp -- "$operator_config" "$work/operator-original"
