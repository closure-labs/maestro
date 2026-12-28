<!-- SPDX-License-Identifier: Apache-2.0 -->
# Cache-first qualification reuse

The #229 queue baseline spent approximately 9m51 downloading/restoring the
original closure before a 2m09 fresh scan. These are observed step timings,
not guaranteed savings. Its retained transport was about 2.85 GB; stored
artifact size is not wire traffic. The independent #234 lock-update build took
about 58 minutes, and an earlier 53-minute build was cancelled after a head
update. This change addresses the reuse transport, not that full build.

The existing inventory/scan job now downloads its exact successful protected
CI producer's small metadata artifact first. `QUALIFICATION_METADATA_ONLY`
is an internal step input restricted to an explicitly required CI run: it
cannot enable publication discovery, release selection or registry fallback.
It does not authenticate or authorize its contents by itself.

Candidate creation and restore load the distribution path selector from a
separate Nix source directory. Only these two callers include it in their Python
search path. The inventory generator and verifier keep their full decisions
directory, so a selector-only edit leaves those inputs stable. Changes to the
actual distribution, policy, generator or verifier still invalidate evidence.

Candidate creation and qualification restore each evaluate three projections
of the checked-out revision. Two select the exact package and NixOS output paths
named by the publication plan, including the appliance. The third reads the
installer qualification manifest. These queries use the source flake independently
of the signed product and cache, and never write the lock file. Restore derives
both current and historical coverage from the same results. Historical coverage
omits the installer origins and cannot qualify a new publication. An evaluation
failure stops the command before any substitution attempt.

The existing restore command authenticates original product and scan signatures,
revision, candidate-evaluated root coverage, inventory bytes and inventory/NAR
bindings before querying caches. It first uses already present store outputs.
Otherwise it asks ordinary Nix to substitute the exact output paths, using only
the runner's baseline plus the exact cache URLs and keys already declared in
`flake-file.nixConfig`. Those declarations are packaged once for this command;
no second URL/key list is introduced. A 15-second dry-run probe
precedes a 120-second fetch. Local builds, remote builders and build fallback are
disabled, signatures are required, and derivation paths are rejected. No flake
evaluation or build is added to the cache attempt.

Some versions of `nix-store --realise --dry-run` return success and report
unknown paths alongside a partial download plan. That diagnostic only declines
the optional fetch. An inconclusive probe still uses the bounded fetch and
the same authenticated fallback.

The plan's `media_run_id` selects the available installer archive. In the
signed state, `media_run_id` and `media_source_commit` identify the original
executed boot, even after successive inventory refreshes. The resolver checks
that producer's signed state and media identity without fetching its old ISO.
On main, the original producer's installer archive must also be available
for release staging. An unavailable or indirect origin requires fresh media
qualification. A discovery timeout selects a fresh build, while a rejected
signature stops the run. The retained installer still undergoes full inventory
and boot verification.

On an inventory refresh, the full installer check runs alongside sbomnix.
The generator works on the pinned appliance in a private directory without
the GitHub token. Both operations must succeed, the state must be unchanged,
and the media identity must match before staging any installer or generated
SBOM. The separate boot check still authenticates the retained bytes. Logs
report the verification duration and the wait after generation separately.

Every successful local/cache path still passes the existing exact root/NAR
verification. A mismatching NAR is an integrity failure, never a cache miss.
Unused artifact parts are not fetched or validated on a local/cache hit; the
actual used outputs are verified instead. There is no claim that an unused
archive was verified. Cache unavailability/timeouts may fall back only to the original producer's
existing artifact transport. Before that lazy fetch, the original run, attempt,
revision, CI workflow, successful protected producer and complete artifact
inventory are checked again. Archive digests, exact part inventory, extraction
bounds and NAR verification remain unchanged. API, signature, manifest and import
failures do not trigger another identity, registry selection or approval waiver.

| Path | Primary metadata download | Bulk artifact download | Artifact restore | Fresh scan |
| --- | --- | --- | --- | --- |
| Before | 1 | 1 | 0 or 1 | 1 |
| Already-local hit | 1 | 0 | 0 | 1 |
| Configured-cache hit | 1 | 0 | 0 | 1 |
| Cache miss | 1 | 1 | 1 | 1 |

These counts refer to artifacts. On Linux, qualification requests the first
32 MiB of a large companion ZIP, then four disjoint ranges under one shared
deadline. A server returning the entire ZIP on the first request needs no
further requests. The complete archive digest must match before extraction.
The separate installer download and its boot evidence checks are unchanged.

Restore checks every part and the complete tar digest before unpacking. It
rechecks the authenticated prefixes while reading the parts directly, avoiding
a second full-sized tar file. A mismatch, including in trailing data, stops
the import. Logs separate download, ZIP digest, extraction, authentication,
unpacking, Nix copy and recursive verification times.

The qualification job can fetch a fresh Grype database while restoring the
closure. Only a successful restore forwards the single-use, same-job handoff.
The scan rechecks the bytes, tool, run, attempt and revision, then requires a
live update check, database integrity, age and working Nix and npm canaries.
Missing or invalid handoffs start with an empty database. RustSec runs alongside
the canary with its own fresh database. Both scanners must still succeed.
Database preparation overlaps restore, so only the final wait contributes
additional wall time. No database or approval is shared across jobs.

A configured-cache hit can still download NARs; this is not a zero-network or
wire-byte savings claim. A cache miss can add up to 15 seconds for the probe;
an availability race after a successful probe can add up to 120 seconds before
artifact fallback (plus existing process-group cleanup). Old producers that
bundled their transport in the primary artifact cannot avoid those bundled
bytes. No cache is populated by this PR's workflows, and no trust setting,
credential, permission, security gate, provenance contract or timeout is widened.
The existing fresh database scan and shipped-file/npm applicability checks still
run once, against realized outputs. This never reuses findings approval.

The bounded fixtures assert zero bulk transfers/imports for a hit and exactly
one lazy fetch/import for a miss, with authentication before any cache work.
They reject changed roots, NARs, producer attempts/revisions and incomplete
artifact inventories. A real tiny subprocess verifies the no-build command
contract, cache-probe failure, timeout cleanup and rejection of derivation or
non-store arguments without running Nix or downloading a closure locally.

Hosted validation must report `transportSource` from the restore receipt and
compare metadata download, substitution/fallback and scan times on equivalent
products. A same-root queue should preserve all inventory/root/boot coverage and
fresh scanner checks. Cold-cache fallback must also pass. Neither fixture work
counts nor a single warm run proves broad runner headroom or total merge savings.
Full realization, installer boot and all twenty audit obligations remain intact.
Avoid refreshing a long-running lock-update PR's head unless necessary: a changed
head correctly requires new CI and review, and this PR does not reuse unsigned
PR build artifacts as protected evidence.

References: [Nix realisation](https://nix.dev/manual/nix/stable/command-ref/nix-store/realise)
and [Nix build/cache settings](https://nix.dev/manual/nix/stable/command-ref/conf-file).

The local public-cache descriptor probe returned HTTP 403; no alternate identity
or route was attempted. Current hit rate and hosted timing benefit remain
unverified. In particular, this is not evidence that all sixty current roots are
available from the configured caches.
