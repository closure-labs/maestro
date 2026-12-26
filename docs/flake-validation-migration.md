<!-- SPDX-License-Identifier: Apache-2.0 -->
# Single complete validation after the ordinary-flake trial

The temporary parallel trial is retired. The twenty obligations remain mandatory
in the required `Repository checks` job, whose native `ci:repository-audit` task
runs full `nix flake check`, including checks outside the legacy twenty-target
plan. The existing plan runner then records cached output identities for those
twenty obligations in the same Nix store; it does not execute them again. Its
per-target timings describe realization requests, not fresh test runtimes. Essential
appliance/installer qualification, boot verification, scanners,
CodeQL, incoming Gitleaks, signing and the stable `Required CI verdict` remain.
No ruleset, review policy, publication flag, cache trust or findings acceptance
changes here. The local `ci:flake:validate` task remains a developer convenience;
there is no second automatic ordinary-flake workflow.

## Timing the fixtures

Within the single `security-fixtures` derivation, read-only preflight,
contracts, native preparation, other preparation and operations run in
separate writable source trees, homes and temporary directories. The runner
starts the longest suites first, uses at most three workers and respects
`NIX_BUILD_CORES`. With one core the same groups run in sequence.
Each group reports its duration and exit status. A failure in any group
fails the derivation. Run the isolated failure and workspace checks with
`bash modules/ci/security/_tests/group-contract.sh`.

The runtime security test establishes connectivity before hardening and
checks permitted clients after the policy switch. It then runs the six
independent IPv4 and IPv6 denial checks concurrently inside the storage
VM. Each has its own two-second timeout and must return the expected
denial status. All six processes must finish before the test proceeds.

`automation-fixtures` uses the same runner for qualification resolution,
event routing and the remaining automation checks. Each group constructs
its own fixtures. The shared deadline tests still run sequentially within
the resolver group. `ci-graph-fixtures` uses the same worker limit for
Python tests. It groups tests by module except for the independent
`NativePlan` cases, each of which creates its own Git repository. Discovery
errors, an empty suite, missing results or any failed worker block the audit.

Use the audit artifact's `timings.summary.json` for the flake-check phase.
For individual builds, match `nix.build.result` records in the flake-check
Nix events by derivation path and compare their start and stop times.
Group durations overlap when workers run concurrently.

## Recorded parity, not a permanent extra layer

Run 41579547621 attempt 1 on PR merge candidate
`28e66d6e93f4a5b564437c9e3c80a59bedc5d741` produced comparison artifact
13206073571 (archive SHA-256
`96f4d78a04428645286eac2ff525f2b2adbb58a52284c5ea9f94af379aab9959`).
It matched all twenty exact attributes/outputs between complete validation and
independent graph realization, with no missing obligations or failures. The
comparison took 511.762 seconds. The ordinary flake workflow passed too. Required
boot evidence was verified-retained against exact media/verifier identity; this
does not claim that the PR executed a new VM boot. #212/#213 protected queue CI
subsequently passed. Final-main qualification and normal CI for this change still
must pass before treating the new producer contract as admitted evidence.

## Explicit evidence transition

The producer now emits a version 2 `ci-result.json` with
`validationMode: complete-audit`, exact full-audit/reference hashes, and successful
audit/qualification/scan results. Before emitting it, the existing bound-reference
validator checks all twenty results, exact output identities, zero failures,
producer/run/attempt and graph/plan hashes. The signed result does not claim a
comparison job ran. The duplicate realization job and its artifacts are removed;
the original complete audit manifest/timings remain for diagnostics.

Current signing and verdict require that explicit version 2 contract. Native
consumers recognize it strictly; historical version 1 proofs, including original
executed boot, retain their original requirement that comparison actually passed.
No skipped comparison is relabeled success. The full-flake pass is required
before the twenty-target receipt; evaluation-only `--no-build` is not used. Missing/mismatched full-audit proofs,
interrupted tests, stale attempts, scanner failures, boot substitutions and
integrity/freshness failures remain rejection cases.

The intentional guarantee delta is retirement of the independent routing
experiment after recorded parity. A second runner no longer reexecutes the same
checks as additional defense against a compromised first runner; the pipeline
relies on one trusted GitHub build/audit and its verified signed provenance.
This is ordinary CI trust, not a claim that builder compromise is impossible.
It is not removal of product/security tests.
The twenty obligations include metadata, CLI, evaluation, workflow/devenv/shell
contracts, automation/qualification/release fixtures, secretspec, operator and
repository policy, configuration, plan contracts, security fixtures, the runtime
security VM, Packer policy and source security. Additional flake checks such as generated-flake consistency, graph fixtures and
bootstrap/template wrappers are retained by the full-flake pass. Dependency
checks such as XO
file-restore/storage fixtures and the evidence-phase SBOM runtime test remain
covered by their existing derivation/job dependencies. Do not replace the real
installer boot contract with an ISO build.

Graph routing and historical publication consumers are separate staged work;
this change does not activate native publication or delete historical records.
The obsolete comparison command can be removed with the remaining graph/controller
consumers after their reference checks, rather than inventing another controller.

## Current scheduling

The `audit` job runs the complete repository audit and binds its reference on
one runner after `route`. Failed validation retains diagnostics but cannot
create a successful reference. The separate raw-audit runner and its artifact
handoff are retired. Qualification runs concurrently with the audit and builds,
inventories, scans and verifies boot in one Nix store. The migration-equivalence
job and decision-only scheduling shortcut are retired as well.

All twenty obligations and the version 2 signed evidence contract remain.
See [the current CI guide](ci/README.md) for the seven-job graph, maintainer
commands, retained-media behavior and validation limits. Historical comparison
and timing measurements above describe the earlier pipeline.
