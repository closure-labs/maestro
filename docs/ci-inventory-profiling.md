<!-- SPDX-License-Identifier: Apache-2.0 -->
# Timing Maestro inventory generation

The CI summary includes `jobs[].phases` for selected qualification, transfer,
verification and signing steps. Each duration uses the current attempt's
GitHub timestamps. Skipped, unfinished or invalid intervals have a null
duration. Compare the same qualification mode and keep signing downloads
separate from the Nix work inside inventory generation.

Every fresh inventory records one line per tool in `generation.jsonl` in the
`maestro-qualification-diagnostics` artifact. The `sbomnix` interval includes
dependency discovery, metadata lookup, Python processing and output. The
`enrichment` interval measures `maestro-ci-security-inventory`. Each entry
contains the phase, elapsed milliseconds and exit code. A failed tool stops
assembly with its original exit code. Reusing evidence runs neither tool.
Use the existing `stages.jsonl` and `inventory.resources.json` for the wider
assembly phase and resource usage.

## Derivation lookups

The packaged sbomnix groups at most 32 uncached output paths per
`nix derivation show` query. Nix returns a set of derivations. Each result
must identify an existing local derivation, and the returned output paths
must give every requested path exactly one owner. The scanner ignores
unrequested siblings and processes the inputs in the original order.

If a query fails or ownership cannot be established, the scanner divides
that group in half. Singletons retain the original lookup, including its
handling of unknown and missing derivations. The initial target lookup,
dependency traversal, metadata, enrichment and inventory validation are
unchanged. The packaged scanner participates in the evidence identity, so
adopting the patch requires fresh evidence.

## Optional client trace

For a controlled experiment, point the dedicated staging branch and a
separate non-main control branch at the **same reviewed commit**. Check
both SHAs before dispatch and again on each run. Use the same three explicit
inputs on both branches. The control keeps tracing off. To start the traced
run, use

```bash
gh workflow run ci.yml --repo closure-labs/maestro --ref codex/staging/otel-pilot \
  -f validate_only=false -f force_artifact=true -f release_candidate=false
```

Only this manual CI context in the read-only qualification job can start the
receiver, and only during fresh `qualify-media` inventory generation. The
ordinary checks, scan, evidence verification and installer boot still run.
This branch has no signing or publication step. The pilot adds no credentials.

The [Determinate Nix client](https://docs.determinate.systems/determinate-nix/opentelemetry/)
needs version 3.23.0 or newer. Check the actual hosted version in setup logs.
Only the sbomnix subprocess and its children receive the loopback endpoint.
The pilot removes inherited exporter settings, trace context and GitHub
tokens from that subprocess. It leaves the system daemon unchanged. No
daemon or remote builder durations can be inferred from this sample.

The receiver accepts uncompressed OTLP HTTP JSON on an ephemeral IPv4
loopback port. It limits each batch to 1 MiB, total input to 64 MiB and the
run to 100,000 spans. It discards raw requests, attributes, identifiers,
paths, URLs, messages and unknown names. The only additional diagnostic
is `nix-client.json`, containing receiver state, counters, and a count,
sum and maximum in nanoseconds per allowed span name. A receiver or
diagnostic failure does not retry sbomnix. Treat missing data, rejected
requests, `unavailable` or `no-allowlisted-spans` as incomplete coverage.

Compare only successful, fully executed runs with identical inputs, hosted
tool versions and boot disposition. Compare wall times from `generation.jsonl`
to estimate collection overhead. Span durations can overlap or nest. Adding
them cannot recover total Nix time or isolate Python time by subtraction.
A `Substitute` span may include a cache miss. Use completed substitution
records and exact store paths for cache analysis. These diagnostics have no
role in artifact eligibility, review, signing or publication.

Run the focused receiver tests on a machine with local loopback enabled.

```bash
python3 -I -B modules/ci/inventory/_tests/test_inventory_profile.py
```
