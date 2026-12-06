#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

set -euo pipefail
umask 077

: "${MAESTRO_XO_TLS_CERT:?MAESTRO_XO_TLS_CERT must be set}"
: "${MAESTRO_XO_TLS_KEY:?MAESTRO_XO_TLS_KEY must be set}"
: "${MAESTRO_XO_TLS_DIR:?MAESTRO_XO_TLS_DIR must be set}"
: "${MAESTRO_XO_TLS_STATE:?MAESTRO_XO_TLS_STATE must be set}"
: "${MAESTRO_XO_HOSTNAME:?MAESTRO_XO_HOSTNAME must be set}"
: "${MAESTRO_XO_HTTP_HOST:?MAESTRO_XO_HTTP_HOST must be set}"
: "${MAESTRO_XO_USER:?MAESTRO_XO_USER must be set}"
: "${MAESTRO_XO_GROUP:?MAESTRO_XO_GROUP must be set}"

certificate_hashes() {
  sha256sum <"$1"
  sha256sum <"$2"
}

if [[ "${1:-}" == --seal ]]; then
  # A certificate supplied or replaced by the operator has no matching marker.
  [[ -f "$MAESTRO_XO_TLS_STATE" && -f "$MAESTRO_XO_TLS_KEY" && -f "$MAESTRO_XO_TLS_CERT" ]] || exit 0
  recorded_hashes=$(<"$MAESTRO_XO_TLS_STATE")
  current_hashes=$(certificate_hashes "$MAESTRO_XO_TLS_KEY" "$MAESTRO_XO_TLS_CERT")
  [[ "$current_hashes" != "$recorded_hashes" ]] ||
    rm -f -- "$MAESTRO_XO_TLS_KEY" "$MAESTRO_XO_TLS_CERT" "$MAESTRO_XO_TLS_STATE"
  exit 0
fi

mkdir -p "$MAESTRO_XO_TLS_DIR"
chmod 0755 "$MAESTRO_XO_TLS_DIR"

if [ -s "$MAESTRO_XO_TLS_KEY" ] \
  && [ -s "$MAESTRO_XO_TLS_CERT" ] \
  && openssl x509 -checkend 0 -noout -in "$MAESTRO_XO_TLS_CERT" >/dev/null 2>&1
then
  exit 0
fi

staging=$(mktemp -d "${MAESTRO_XO_TLS_STATE}.XXXXXX")
trap 'rm -rf -- "$staging"' EXIT
openssl req \
  -x509 \
  -newkey rsa:4096 \
  -nodes \
  -days 3650 \
  -keyout "$staging/key.pem" \
  -out "$staging/certificate.pem" \
  -subj "/CN=$MAESTRO_XO_HOSTNAME" \
  -addext "subjectAltName=DNS:$MAESTRO_XO_HOSTNAME,DNS:localhost,IP:$MAESTRO_XO_HTTP_HOST"

chown "$MAESTRO_XO_USER:$MAESTRO_XO_GROUP" "$staging/key.pem" "$staging/certificate.pem"
chmod 0640 "$staging/key.pem" "$staging/certificate.pem"

certificate_hashes "$staging/key.pem" "$staging/certificate.pem" >"$staging/fingerprints"
mv -fT -- "$staging/fingerprints" "$MAESTRO_XO_TLS_STATE"
mv -fT -- "$staging/key.pem" "$MAESTRO_XO_TLS_KEY"
mv -fT -- "$staging/certificate.pem" "$MAESTRO_XO_TLS_CERT"
