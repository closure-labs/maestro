# CI resilience rollout

The refactor preserves exact product approval, independently attested hosted
builders, protected-main authority and separately credentialed publication.
Source approval does not authorize a product. Reconciliation remains scheduling
only; every write repeats live authority.

## Package 1: publication correctness

Maestro resolves drafts through an authenticated listing (at most 1,000
releases), validates draft creation and retains its ID for subsequent reads.
Hosted asset hashes, notes, source, tag and inventory are still verified.
Both publishers require fresh public NAR metadata before returning success.
A weekly protected-main consumer downloads the latest accepted product into a
disposable store and verifies recursive contents, trust and exact root hashes.
The probe reports absence or conflicts as failures; it never writes public data.

XO #120 was already merged at the implementation baseline, and its guard is
preserved. Product #121's exact-head review and merge were independently read
back. Its successful publisher run is 39559655391. Fresh HTTP readback matched all eight cache roots to the approved hashes.
The public journal records cache, handoff and XO tag completion, and the public
OCI manifest digest was read back and verified. A green historical journal
alone is not proof of present remote state.

Independent QA and security review found no blocker. Native fixtures include
invalid draft inventories/responses, changed release IDs, partial recovery and
remote hash failures. An independent real-Nix consumer test also rejected a
wrong signing key and corrupt compressed NAR bytes. The weekly probe tests the
latest accepted product; an approved product still awaiting publication fails
this expectation rather than silently falling back to an older product.

For #119, complete retained and public NAR downloads match their respective
admitted hashes but differ at 124 latest, 126 stable and 131 rolling paths under
the same immutable store names. Every changed path is a retained Turbo build
log, embedded documentation asset or generated runtime source/bundle/map.
Generated mixin and locale indexes contain identical lines in different orders;
logs include elapsed build times and documentation includes timestamped search
assets. These are observed nondeterministic build outputs, never an exemption
from exact byte approval or remote conflict checks. The [file-hash comparison](benchmarks/xo-product-119-nar-comparison.json)
records each difference and verified NAR identity. Admitted records and public
objects remain unchanged; deterministic-build remediation is separate.

No percentage savings are claimed from the incident-heavy audit sample.

## Selective media qualification

The native router permits merge-group runs to consume verified qualifications
from successful protected-main CI, just as same-repository PRs and main pushes
can. Merge-group and PR runs never become trusted qualification producers.
The router compares evaluated modules/features/installer/_source/appliance identities and boot policy
before selecting reuse. An evidence-only change selects `refresh-evidence`,
which verifies the already booted ISO and refreshes the affected evidence.
Changed media or boot policy, missing or expired media artifacts, and explicit
forced builds still require a new media build and boot. Scheduled fresh-media
qualification retains its existing schedule. Forks and unknown event types
cannot opt into reuse. Repository audit, current security scans, independent
verification and live publication authority retain their existing gates.

The previous workflow excluded `merge_group` from reuse eligibility, forcing
the queue to rebuild and boot unchanged media. Event eligibility now lives in
the packaged router; workflow YAML supplies event metadata rather than deciding
whether qualification can be reused.

For eligible hosted PRs, queue entries and pushes, the first routing step may
leave a revision-bound request for the graph step. If the active comparison
already requires full qualification (for example, a changed target set),
the native resolver generates a fresh plan and state without searching old
runs. Otherwise it performs normal discovery. The final graph still checks
the resulting route. This request cannot skip validation, authorize reuse or
replace the separate repository-only proof.

Discovery authenticates each candidate's run and signed state before comparing
the media and evidence inputs. If neither matches, it skips the upstream
producer lookups for that state. Even a single match requires the complete
producer chain. A request timeout can leave time to try an older run. Once
the shared 90-second discovery budget expires, the resolver stops requesting
older runs and keeps any verified partial match for the normal fallback.

Discovery stops after finding authenticated matching media and checking that
candidate's evidence. When its evidence differs, the router refreshes evidence
instead of searching older runs until the optional deadline discards the useful
media result. Missing media still permits bounded discovery of older candidates;
invalid authenticated evidence still blocks. A stalled older-run fixture proves
that already verified matching media keeps the `refresh-evidence` route.

The hosted appliance task can prefetch the public XO source while devenv
starts. It uses the revision and NAR hash in `.tack/pins.lock.json`, with
an eight-second limit and no inherited tokens. A miss, failure or timeout
leaves the pinned Tack fetch in charge. The foreground task determines the
exit status.

In the CI evidence job, setup requests the two locked nixpkgs sources for
Maestro and devenv together from the default Nix cache. This step has a
25-second budget. Both tasks still load the flake normally and validate
their own inputs. The native evidence checker needs only Python at runtime.
The later graph binding still waits for the boot, plan and audit downloads.

## Package 2: bounded operations and queues

The weekly clean-store consumer uses the repository's Cachix cache and
`cache.nixos.org` with their pinned signing keys. Maestro also retains its existing
XO application cache and key. Cachix deliberately omits
dependencies already available from its official upstream. The probe substitutes
output paths into a new disposable store, disables local and remote builders,
then verifies recursive bytes, signatures and exact approved root NAR hashes.
It cannot satisfy a download from the runner's existing store.
Maestro publication readback uses that same approved cache set for every
dependency declared by public root metadata. Only an
explicit 404 permits trying the next cache; a conflicting or unavailable primary
object blocks completion. Fresh HTTP metadata bypasses runner narinfo caches,
and the existing receipt format records only exact matching root identities.
Eight concurrent reads share one absolute 120-second deadline, with at most
10,000 paths and 100,000 reference edges. Shared dependencies and cycles are
inspected once. The reader accepts omitted empty references as native Nix does,
requires a nonempty NAR URL, and rejects malformed reference paths. These are
provider metadata observations: a verified no-op establishes exact approved root
hashes and declared dependency coverage. The clean-store probe separately
establishes downloaded bytes and signatures.

The admitted producer 39482117917 supplied 60 matching public root hashes while
nine dependencies were absent from all three approved caches. The corrected
[metadata-only readback](benchmarks/maestro-recursive-cache-readback.json)
inspected 1,453 paths in 44 seconds and returned `partial`, without downloading
payloads or writing public data. Native dry-run exit status alone is not a
completeness proof: it can list unresolved paths and still exit successfully.

If any path is missing, repair authenticates the retained transport even when
the local roots already exist. It derives the complete retained path/NAR hash
inventory, imports and recursively verifies the local bytes, and compares the
local inventory to the retained identities. Fresh public inspection then checks
every retained path before selecting only missing uploads. Foreign reference
paths or conflicting dependency hashes block writes. Live authority is repeated
after handoff and immediately before cache upload; full recursive readback with
the retained identities precedes the completion receipt. Existing journals never
bypass current inspection. Consumer download/verification failures report fixed
stage, duration and error categories without raw command arguments or stderr.

An operator can repair an admitted official product's cache with
`publication.yml`'s optional `proposal_hash` input. The native resolver selects
that exact active accepted release-product record from protected main and reads
its authenticated retained metadata before any Actions download. When its original
observations have expired, run `security.yml` and supply that completed run as
`candidate_run` alongside the proposal hash. This explicit mode requires the exact
protected Security maintenance producer and its single unexpired official release
artifact. It checks current admission before downloading and requires the entire
canonical product identity to match after verified extraction. A malformed hash,
ineligible proposal, wrong producer, absent artifact or changed product blocks;
explicit selection never falls back to another candidate or old evidence. Ordinary
candidate-run and scheduled publication retain their existing behavior.

Fresh observations can expose findings beyond the currently accepted security
decision. To prepare their review, dispatch `decisions.yml` with the same
`proposal_hash` and fresh Security maintenance `candidate_run`. Its protected
resolver selects the official artifact for those exact admitted bytes, then the
existing native reconciler creates a complete authenticated security proposal
superseding the current decision. Without this selector, a Security producer
continues to select its ordinary weekly inventory report. Product approval
remains separate: the existing approval of unchanged bytes is retained, while
new or worsened findings require an exact-head human risk decision before cache
recovery can continue. Old approved proposals with stale parents cannot supply
that decision.

This mode uses the publication environment and serialized publisher, reserves
the native release tag's exact product identity before cache writes, and repeats
the full `release` authority/freshness gate for restoration, upload and journal
updates. A source review never substitutes for exact product approval. Cache
recovery does not stage hosted assets, change
tags or advance development. Existing receipts alone never bypass fresh remote
verification. After a verified cache checkpoint, run the clean-store consumer.

Transport uses monotonic remaining-time budgets, including across nested helper
processes. Metadata reads are bounded to 30 seconds, optional discovery and
receipts to 90 seconds, an eligible payload to 180 seconds, and the entire
optional pre-import phase to 300 seconds. Required evidence and upstream handoff
materialization share a 900-second total across transport fallbacks. Import and
recursive verification share 600 seconds after optional availability fallback
ends. Public-cache readback remains bounded to 120 seconds. Builders retain
their existing job policy.

Timeout cleanup sends TERM and then KILL within a ten-second grace, tracking
nested process identities so detached or reparented descendants cannot outlive
an outer supervisor. Optional pre-import availability failure becomes a miss;
invalid provenance, hashes and archives block, as do all import/verification
failures after import begins.

Queue reconciliation reads exact-head native state before mutations and handles
closed, merged, queued, changed-head, awaiting-review and awaiting-checks states.
Auto-merge and explicit enqueue both bind the expected head. An ambiguous
mutation is read back once; it is not blindly retried. API failure remains a
blocked result, with fixed diagnostics instead of raw service responses.

## Package 3: metadata and immutable bytes

Proposal review checks the current protected-main supersession parent before
fetching an OCI evidence packet. A stale security or exact-product parent blocks
without a payload download. A matching parent still requires the complete
packet, producer, attestation, finding/context and exact-product checks. After
verification, a fresh main revision read proves whether the immutable parent
selection is unchanged; an advance reloads the ledger and checks the parent
again. API failure blocks. This reuses only immutable ledger data within this
validation call, never a human approval, attestation result or publication gate.

Packet inspection, bounded metadata reads and full materialization are separate
APIs. An exact-run active publication/refresh is inspected before downloading
closure payloads. A prior successful publication suppresses bulk work only after
retained immutable observation expiry is checked. Missing retained metadata uses
the normal authenticated materialization path; API or integrity failure blocks.

Within one hosted job, materialization is keyed by OCI manifest digest, packet
digest, producer and verifier version. Every reuse revalidates the complete file
inventory, sizes, hashes and regular-file constraints, then provides regular
hard links to those job-local bytes. Callers repeat producer attestations and
live authority; no authorization result is cached. Changed jobs/attempts or
verifier inputs require new materialization. Corruption blocks rather than
silently redownloading evidence to hide it.

Scheduling records include exact source/controller revisions, run/attempt,
product/packet identities when known, fixed action/reason codes and an explicit
false authority claim. Version1 stage summaries record measured durations,
cache outcomes, transferred body bytes, freshness and destination/checkpoint
fields. Summaries exclude argv, credentials and raw API responses.

This package also deploys backward-compatible readers for legacy journal1 and
journal2 verified destination receipts. It does not emit journal2. Receipt
writers are a later rollout step, so rollback must retain these readers once
new receipts exist. A legacy completion record alone remains insufficient
proof of present remote state.

Native `scans.json` observations aggregate every profile and use a dedicated
128 MiB metadata allowance (a retained XO report measures 61 MiB). Every other
metadata member retains its 16 MiB limit. The 90-second metadata deadline, exact
manifest/packet/file digests and typed producer binding remain enforced; this
allowance never applies to closure payloads or nested filenames.

Decision ledger reads authenticate current main and a complete Git tree on every
call. The tree binds each regular decision path to its blob SHA and size, so the
reader fetches the blob directly rather than repeating a Contents lookup per
record. Within one hosted job, raw Git bytes are retained under `RUNNER_TEMP`,
scoped to repository, source revision, run, attempt, job and verifier source.
Every hit checks file type, size and Git object hash, then parses JSON again.
Missing entries are fetched normally; corrupt entries, unsafe paths and metadata
failures block. Local invocations without a complete hosted scope stay uncached.

Other document lookups still read authenticated Contents metadata every time.
Current main, reviews, team membership, permissions, provenance and authorization
results are never cached. Every publication boundary keeps its live gate.
The [matched ledger fixture](benchmarks/decision-ledger-api-reuse.json) records
eight API calls before and five after two reads of one non-inline record, with
identical results and fresh main/tree reads throughout. This is a credential-free
operation-count fixture, not a production throughput or quota guarantee.

## Package 4: independent destination recovery

A versioned destination result distinguishes authenticated absence, partial
inventory, verified identity, conflict and service unavailability. Cache
inspection precedes store import and uploads only missing paths; conflicting
NAR identities never overwrite existing public objects. Completion requires
fresh readback. XO's admitted retained packets use original signed metadata
bytes before any payload materialization, and OCI retries verify immutable
manifest/descriptor identities before copying absent content.

Maestro reconciles immutable hosted bytes. A current destination skips its
upload. FlakeHub publication has been removed; historical receipts remain
readable without making FlakeHub a required publication destination. Upstream handoff verification reads signed
metadata without downloading NARs. Native actual-XO identity still comes from
local or fresh public Nix metadata and is checked against the scanned runtime
context and independent upstream authority. Explicit Actions run recovery
keeps the historical full-artifact transport interface.

Official Maestro and XO destination checkpoints carry version1 verified
receipts in version2 CAS journals. Package3 readers must be deployed first.
An old completed step preserves history but never suppresses current remote
inspection. A matching proof repeats live authority without duplicate journal
writes. Rollback requires a reader that understands journal version2.

## Package 5: startup and notification boundaries

The decision-event relay is the sole new raw workflow command exception. Its
exact template has an empty permission map, one constant printf, no checkout,
no Nix, no artifacts, no credentials and no write. It signals activity only.
Protected-main authority re-authenticates current membership, exact reviewed
head and human decision using the unchanged workflow path and check signer.
Adversarial contract fixtures reject additions to the relay.

Controller and verdict tasks start with an empty development package profile;
each native leaf supplies its own runtime inputs. Reconciliation retains one
running and one coalesced pending wakeup, repair schedules and serialized
publication. Authority jobs retain per-event identity because each exact-head
check must complete. Qualification/audit overlap remains disabled by default.

## Package 6: classification and scan inputs

Five version1 dependency fingerprints separate raw inventory/generator inputs,
normalization, runtime context, fresh observations and attestation inputs.
They are additive diagnostics, never authorization. Existing authoritative
inventory, subject, context and product digests remain intact. Observations and
attestations are regenerated for each invocation; fingerprint equality does not
reuse either. XO raw-inventory reuse requires the exact closure/NAR identities,
derivation documents, generator bytes, verifier version, source tree and hosted
job identity. Every hit revalidates regular files and hashes.

XO maps current controller/test files explicitly and retains full validation
for unknown paths. Weekly complete validation disables Actions imports.
Maestro's existing fresh-media schedule and disabled audit/qualification
overlap are unchanged. CodeQL, Gitleaks, Zizmor and scanner canaries remain.

The XO advisory controller prepares one online, caller-anchored database for
three sequential reports, revalidates all snapshot bytes before/after use, and
keeps the stricter24-hour advisory age and4-hour preparation age. Admission
retains48 hours. The historical one-channel command, all three artifact names,
retention and applicability rationale remain available.

When a successful qualification exactly matches current source and producer
run/attempt, signed product/scans plus digest-bound inventory assets can extend
the advisory inputs. Original supply components, graph and properties are
retained; all distinct native instances and installed paths are included. Differential fixtures
prove no original coverage disappears. No eligible exact-source packet means
the original supply inventory path runs normally. Invalid provenance or hashes
block. This introduces no cross-tree Actions artifact reuse.

Protected-main qualification/refresh regenerates current sidecars, observations
and independent attestations after rollout. Historical decisions, signed
products and observations are never rewritten to manufacture fresh evidence.
Comparable fixture results show zero duplicate packet payload fetches, zero
closure transfers on a verified publication retry, one raw generation for two
identical job inputs, and one database preparation for three advisory reports.
These are operation counts, not production percentage savings claims.
