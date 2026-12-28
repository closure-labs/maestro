#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
: "${MAESTRO_CI_SECURITY_SCAN:?}"
temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
mkdir -p "$temporary/bin" "$temporary/inventory" "$temporary/repo/modules/features/operator/menu/_source/frontend" "$temporary/repo/modules/ci/security/_source"
export MAESTRO_CI_PATH_PREFIX="$temporary/bin"
export MAESTRO_SYSTEM_ROOT="$temporary/repo"
export SECURITY_INVENTORY="$temporary/inventory"
export SECURITY_OUTPUT="$temporary/report"
printf '{"schema_version":2,"mode":"report","dispositions":[],"exceptions":[]}\n' >"$temporary/repo/modules/ci/security/_source/security-policy.json"
printf 'lockfile fixture\n' >"$temporary/repo/modules/features/operator/menu/_source/frontend/Cargo.lock"
python3 - "$temporary/inventory" "$(readlink -f "$BASH")" <<'PYTHON'
import hashlib,json,sys,pathlib
context = {"schemaVersion":2,"runtime":{
    "allowedTCPPorts":[],"allowedUDPPorts":[],"managementCIDRs":["0.0.0.0/0","::/0"],
    "ssh":{"PasswordAuthentication":False,"PermitRootLogin":"no"},
    "xoUser":"xo","User":"xo","Group":"xo","CapabilityBoundingSet":["CAP_NET_BIND_SERVICE"],
    "AmbientCapabilities":["CAP_NET_BIND_SERVICE"],"fileRestore":{"enable":False},
    "storage":{"enableNFS":False,"enableCIFS":False,"enableVHD":False,"mountsDir":"/run/xo"},"sudo":[]}}
context_digest = hashlib.sha256(json.dumps(context,sort_keys=True,separators=(",",":")).encode()).hexdigest()
sbom={"bomFormat":"CycloneDX","metadata":{"component":{"bom-ref":"fixture-root","name":"fixture-system"}},"properties":[{"name":"maestro:inventoryVersion","value":"2"},{"name":"maestro:runtimeContext","value":json.dumps(context)},{"name":"maestro:runtimeContextDigest","value":context_digest}],"components":[{"type":"library","name":"fixture","version":"1","bom-ref":"fixture","purl":"pkg:nix/fixture@1"}],"dependencies":[]}
root = str(pathlib.Path(sys.argv[2]).parents[1])
assert root.startswith('/nix/store/')
props = [{"name":"nix:storePath","value":root},{"name":"maestro:outputName","value":"out"}]
sbom['components'][0]['properties'] = props
sbom['components'].append({"type":"application","name":"maestro-menu","version":"1","bom-ref":"menu","purl":"pkg:nix/maestro-menu@1","properties":props})
sbom['properties'].append({"name":"maestro:inventoryRoots","value":json.dumps([{"storePath":root,"narHash":"sha256-" + "A" * 43 + "="}])})
for name in ["maestro-system", "xen-orchestra-supply"]:pathlib.Path(sys.argv[1],name+".cdx.json").write_text(json.dumps(sbom))
PYTHON
cat >"$temporary/bin/grype" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $1 == --config && $(<"$2") == '{}' ]]
shift 2
[[ $GRYPE_DB_MAX_ALLOWED_BUILT_AGE == 48h && $GRYPE_DB_VALIDATE_AGE == true &&
   $GRYPE_DB_VALIDATE_BY_HASH_ON_START == true &&
   $GRYPE_DB_AUTO_UPDATE == true && $GRYPE_DB_REQUIRE_UPDATE_CHECK == true ]]
[[ -z ${GRYPE_DB_UPDATE_URL:-}${GRYPE_IGNORE:-}${GRYPE_CONFIG:-} ]]
if [[ "$1 ${2:-}" == 'db update' ]]; then
  [[ -z ${GH_TOKEN:-}${GITHUB_TOKEN:-}${GITHUB_ENV:-}${MAESTRO_FIXTURE_SECRET:-} ]]
  [[ ! -e $GRYPE_DB_CACHE_DIR ]]
  @mkdir@ -p "$GRYPE_DB_CACHE_DIR/6"
  printf '%s' installed >"$GRYPE_DB_CACHE_DIR/6/vulnerability.db"
  printf '%s' metadata >"$GRYPE_DB_CACHE_DIR/6/import.json"
  printf '%s' recent >"$GRYPE_DB_CACHE_DIR/6/last_update_check"
  exit 0
fi
if [[ $1 == version ]]; then printf '{"version":"fixture"}\n'; exit 0; fi
if [[ "$1 ${2:-}" == 'db status' ]]; then
  if [[ ${FAKE_GRYPE_DB_STALE:-false} == true || ${FAKE_GRYPE_UPDATE_FAILURE:-false} == true ]]; then
    printf '{"valid":false,"error":"database unavailable or expired"}\n'; exit 2
  fi
  printf '{"valid":%s,"built":"%s","schemaVersion":"6.1.10"}\n' "${FAKE_GRYPE_DB_VALID:-true}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  exit 0
fi
[[ ${FAKE_GRYPE_FAILURE:-false} == false ]] || exit 2
[[ ${FAKE_GRYPE_DB_STALE:-false} == false && ${FAKE_GRYPE_UPDATE_FAILURE:-false} == false ]] || exit 2
if [[ $1 == *scanner-check.cdx.json ]]; then
  if [[ ${EXPECT_PREFETCH:-false} == true ]]; then
    [[ $GRYPE_DB_MAX_UPDATE_CHECK_FREQUENCY == 0s && ! -e $GRYPE_DB_CACHE_DIR/6/last_update_check ]]
    [[ $(<"$GRYPE_DB_CACHE_DIR/6/vulnerability.db") == installed &&
       $(<"$GRYPE_DB_CACHE_DIR/6/import.json") == metadata ]]
  else
    [[ ! -e $GRYPE_DB_CACHE_DIR/6 ]]
  fi
  if [[ -n ${OVERLAP_CHECK:-} ]]; then
    : >"$OVERLAP_CHECK/grype"
    for _ in {1..100}; do [[ -e $OVERLAP_CHECK/cargo ]] && break; sleep .05; done
    [[ -e $OVERLAP_CHECK/cargo ]]
  fi
  if [[ ${FAKE_GRYPE_MISSING_NPM:-false} == true ]]; then
    printf '{"matches":[{"artifact":{"name":"openssl"}}]}\n'; exit 0
  fi
  printf '{"matches":[{"artifact":{"name":"openssl"}},{"artifact":{"name":"lodash"}}]}\n'; exit 0
fi
printf '{"matches":[{"vulnerability":{"id":"CVE-fixture","severity":"High","namespace":"nvd:cpe"},"artifact":{"id":"fixture","name":"fixture","version":"1","purl":"pkg:nix/fixture@1"},"matchDetails":[{"type":"cpe-match"}]}]}\n'
EOF
cat >"$temporary/bin/cargo-audit" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $1 == audit ]]
if [[ ${2:-} == --version ]]; then printf '%s\n' "${FAKE_AUDIT_VERSION:-cargo-audit fixture}"; exit 0; fi
if [[ -n ${OVERLAP_CHECK:-} ]]; then
  : >"$OVERLAP_CHECK/cargo"
  for _ in {1..100}; do [[ -e $OVERLAP_CHECK/grype ]] && break; sleep .05; done
  [[ -e $OVERLAP_CHECK/grype ]]
fi
if [[ ${FAKE_AUDIT_FAILURE:-false} == true ]]; then printf '{"error":"database unavailable"}\n'; exit 1; fi
printf '{"vulnerabilities":{"list":[{"advisory":{"id":"RUSTSEC-fixture","cvss":"CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"},"package":{"name":"crate","version":"1"}}]}}\n'
exit 1
EOF
# The audit leaf must work without borrowing Cargo from a development shell.
cat >"$temporary/bin/cargo" <<'EOF'
#!/usr/bin/env bash
echo 'Unexpected Cargo dispatcher dependency in the scanner leaf.' >&2
exit 127
EOF
cat >"$temporary/bin/git" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
[[ $1 == -C && $2 == */rustsec && $3 == rev-parse && $4 == HEAD ]]
printf '%040d\n' 1
EOF
sed -i "s|@mkdir@|$(command -v mkdir)|" "$temporary/bin/grype"
sed -i "1c#!${BASH}" "$temporary/bin/grype" "$temporary/bin/cargo-audit" "$temporary/bin/cargo" "$temporary/bin/git"
chmod +x "$temporary/bin/grype" "$temporary/bin/cargo-audit" "$temporary/bin/cargo" "$temporary/bin/git"
# Ambient flags and config discovery must not suppress scanning or updates.
env GRYPE_DB_MAX_ALLOWED_BUILT_AGE=999h GRYPE_DB_VALIDATE_AGE=false \
  GRYPE_DB_AUTO_UPDATE=false GRYPE_DB_REQUIRE_UPDATE_CHECK=false \
  GRYPE_DB_UPDATE_URL=https://example.invalid/old-db GRYPE_IGNORE=all \
  GRYPE_CONFIG=/nonexistent/ignore-everything.yaml "$MAESTRO_CI_SECURITY_SCAN"
jq -e '.valid == true and (.built | endswith("Z"))' "$temporary/report/grype-database.json" >/dev/null
jq -e '.status == "complete" and .scannerHealth == "healthy" and .securityContext.execution.User == "xo" and (.observations | length == 2) and all(.observations[]; .locationCoverage == "complete" and (.exposureBindings | length > 0))' "$temporary/report/security-result.json" >/dev/null
jq -e 'length == 2 and any(.[]; .advisory == "RUSTSEC-fixture" and .severity == "critical")' "$temporary/report/findings.json" >/dev/null
jq -e '.mode == "report" and (.results | length == 2) and (.unresolved_critical | length == 1) and (.dispositions | length == 0)' "$temporary/report/critical-applicability.json" >/dev/null
# Only a same-job, one-shot, untampered install may accelerate the live check.
(
  export GITHUB_JOB=qualification GITHUB_REPOSITORY=closure-labs/maestro GITHUB_ACTIONS=true
  export GITHUB_RUN_ID=42 GITHUB_RUN_ATTEMPT=1 GITHUB_SHA=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
  export GITHUB_ENV="$temporary/handoff" RUNNER_TEMP="$temporary"
  export MAESTRO_CI_MEASURE_PHASE=scan MAESTRO_CI_MEASURED=true
  prefetch() {
    : >"$GITHUB_ENV"
    MAESTRO_FIXTURE_SECRET=private GRYPE_DB_UPDATE_URL=https://example.invalid/old-db \
      "${MAESTRO_TEST_SECURITY_PREFETCH:?}"
    local line
    read -r line <"$GITHUB_ENV"
    [[ $line =~ ^MAESTRO_GRYPE_HANDOFF=[a-f0-9]{32}:[a-f0-9]{64}$ ]]
    export MAESTRO_GRYPE_HANDOFF=${line#*=}
    staged="$RUNNER_TEMP/maestro-grype-${MAESTRO_GRYPE_HANDOFF%:*}"
  }
  prefetch
  OVERLAP_CHECK="$temporary" EXPECT_PREFETCH=true "$MAESTRO_CI_SECURITY_SCAN"
  [[ ! -e $staged && -e $temporary/grype && -e $temporary/cargo ]]
  "$MAESTRO_CI_SECURITY_SCAN" # replay falls back to an empty cache
  prefetch
  GITHUB_RUN_ATTEMPT=2 "$MAESTRO_CI_SECURITY_SCAN"
  prefetch
  printf 'changed' >"$staged/vulnerability.db"
  "$MAESTRO_CI_SECURITY_SCAN"
  prefetch
  ln -sf "$temporary/handoff" "$staged/import.json"
  "$MAESTRO_CI_SECURITY_SCAN"
  prefetch
  if EXPECT_PREFETCH=true FAKE_GRYPE_UPDATE_FAILURE=true "$MAESTRO_CI_SECURITY_SCAN"; then
    echo 'Prefetch bypassed a failed live update check.' >&2; exit 1
  fi
  [[ ! -e $temporary/report/security-result.json ]]
)
"$MAESTRO_CI_SECURITY_SCAN"
# Reusing that successful output directory must yield current failure metadata,
# with no previous finding verdict available to masquerade as this attempt.
if FAKE_GRYPE_UPDATE_FAILURE=true "$MAESTRO_CI_SECURITY_SCAN" >/dev/null 2>&1; then
  echo 'Scanner reused a successful report after a failed database refresh.' >&2; exit 1
fi
jq -e '.valid == false and .error != null' "$temporary/report/grype-database.json" >/dev/null
[[ ! -e "$temporary/report/findings.json" && ! -e "$temporary/report/critical-applicability.json" && ! -e "$temporary/report/security-result.json" ]]
for failure in FAKE_GRYPE_FAILURE FAKE_AUDIT_FAILURE FAKE_GRYPE_DB_STALE \
  FAKE_GRYPE_UPDATE_FAILURE FAKE_GRYPE_MISSING_NPM; do
  rm -rf -- "$temporary/report"
  if env "$failure=true" "$MAESTRO_CI_SECURITY_SCAN" >/dev/null 2>&1; then
    echo "Scanner returned success after $failure" >&2; exit 1
  fi
  [[ ! -e "$temporary/report/findings.json" ]]
  [[ -s "$temporary/report/grype-database.json" ]]
done
rm -rf -- "$temporary/report"
if FAKE_GRYPE_DB_VALID=false "$MAESTRO_CI_SECURITY_SCAN" >/dev/null 2>&1; then
  echo 'Scanner accepted invalid database status.' >&2; exit 1
fi
[[ ! -e "$temporary/report/findings.json" ]]
jq '.mode="enforce"' "$temporary/repo/modules/ci/security/_source/security-policy.json" >"$temporary/enforce.json"
mv "$temporary/enforce.json" "$temporary/repo/modules/ci/security/_source/security-policy.json"
if "$MAESTRO_CI_SECURITY_SCAN" >/dev/null 2>&1; then
  echo 'Enforced scan accepted new high/critical findings.' >&2; exit 1
fi
# Editing decision records must not alter scanner identities. Tool changes
# must reopen even an otherwise identical, reviewed RustSec finding.
cp "$temporary/report/findings.json" "$temporary/original-findings.json"
jq --arg created "$(date -u +%F)" --arg expires "$(date -u -d tomorrow +%F)" '
  {schema_version:2,mode:"enforce",exceptions:[],dispositions:map({advisory,component,version,severity,identity,kind:"fixed",owner:"fixture",reason:"reviewed fixture",evidence:["https://example.invalid/patch"],created:$created,expires:$expires})}
' "$temporary/original-findings.json" >"$temporary/repo/modules/ci/security/_source/security-policy.json"
"$MAESTRO_CI_SECURITY_SCAN"
cmp "$temporary/original-findings.json" "$temporary/report/findings.json"
if FAKE_AUDIT_VERSION='cargo-audit changed' "$MAESTRO_CI_SECURITY_SCAN" >/dev/null 2>&1; then
  echo 'Scanner drift retained an old RustSec disposition.' >&2; exit 1
fi
printf 'Security scanner fixtures passed.\n'
