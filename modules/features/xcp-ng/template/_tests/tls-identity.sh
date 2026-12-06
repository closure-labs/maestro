#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail

generator=modules/features/xo/_source/autocert.sh
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

export MAESTRO_XO_HOSTNAME=maestro
export MAESTRO_XO_HTTP_HOST=0.0.0.0
MAESTRO_XO_USER=$(id -un)
MAESTRO_XO_GROUP=$(id -gn)
export MAESTRO_XO_USER MAESTRO_XO_GROUP

use_identity_path() {
  MAESTRO_XO_TLS_DIR="$work/$1/tls"
  MAESTRO_XO_TLS_CERT="$MAESTRO_XO_TLS_DIR/certificate.pem"
  MAESTRO_XO_TLS_KEY="$MAESTRO_XO_TLS_DIR/key.pem"
  MAESTRO_XO_TLS_STATE="$work/$1/state/generated.sha256"
  export MAESTRO_XO_TLS_DIR MAESTRO_XO_TLS_CERT MAESTRO_XO_TLS_KEY MAESTRO_XO_TLS_STATE
  mkdir -p -- "$work/$1/state"
}

generate_certificate() {
  bash "$generator" 2>"$work/openssl.log" || {
    cat "$work/openssl.log" >&2
    return 1
  }
}

public_key_fingerprint() {
  openssl x509 -in "$MAESTRO_XO_TLS_CERT" -pubkey -noout |
    openssl pkey -pubin -outform DER | sha256sum
}

use_identity_path template
generate_certificate
template_key=$(public_key_fingerprint)
[[ -s "$MAESTRO_XO_TLS_STATE" ]]
generate_certificate
[[ "$(public_key_fingerprint)" == "$template_key" ]]
bash "$generator" --seal
[[ ! -e "$MAESTRO_XO_TLS_KEY" && ! -e "$MAESTRO_XO_TLS_CERT" && ! -e "$MAESTRO_XO_TLS_STATE" ]]

for clone in clone-a clone-b; do
  use_identity_path "$clone"
  generate_certificate
  public_key_fingerprint >"$work/$clone.sha256"
  [[ "$(<"$work/$clone.sha256")" != "$template_key" ]]
done
[[ "$(<"$work/clone-a.sha256")" != "$(<"$work/clone-b.sha256")" ]]

# Operator replacement at the same paths makes the old marker inapplicable.
cp -- "$work/clone-a/tls/certificate.pem" "$MAESTRO_XO_TLS_CERT"
cp -- "$work/clone-a/tls/key.pem" "$MAESTRO_XO_TLS_KEY"
generate_certificate
bash "$generator" --seal
cmp -- "$work/clone-a/tls/certificate.pem" "$MAESTRO_XO_TLS_CERT"
cmp -- "$work/clone-a/tls/key.pem" "$MAESTRO_XO_TLS_KEY"

# A pre-provisioned valid pair with autoCert enabled also stays in place.
rm -- "$MAESTRO_XO_TLS_STATE"
generate_certificate
[[ ! -e "$MAESTRO_XO_TLS_STATE" ]]
bash "$generator" --seal
cmp -- "$work/clone-a/tls/certificate.pem" "$MAESTRO_XO_TLS_CERT"
cmp -- "$work/clone-a/tls/key.pem" "$MAESTRO_XO_TLS_KEY"

# Generation must fail before writing a key if ownership cannot be recorded.
use_identity_path missing-state
rmdir -- "$work/missing-state/state"
if bash "$generator" 2>"$work/openssl.log"; then
  printf 'Generated an XO certificate without a writable ownership marker.\n' >&2
  exit 1
fi
[[ ! -e "$MAESTRO_XO_TLS_KEY" && ! -e "$MAESTRO_XO_TLS_CERT" ]]
