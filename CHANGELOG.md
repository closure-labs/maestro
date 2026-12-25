<!-- SPDX-License-Identifier: Apache-2.0 -->
# Changelog

All notable changes to published Maestro releases are documented here. This
project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
[Semantic Versioning](https://semver.org/spec/v2.0.0.html) beginning with
version 1.1.0. Earlier development records are preserved below and may not
correspond to published GitHub tags.

## [Unreleased]

### Added

- Check whether Determinate Nix workarounds can be removed with the hosted
  [upstream review task](docs/upstream-retirement.md).

- Show booted, running, and selected system closures, the running XO package,
  and appliance service states in `maestroctl status` and the console.

- Allow explicit opt-in to generation-owned XO configuration and packaged plugin
  discovery after qualifying a compatible xo-nixpkg release.

## [3.3.0] - 2026-12-06

### Fixed

- Verify the running CodeQL verdict job when GitHub still reports its workflow
  as queued, preserving exact-attempt scanner and review requirements.

- Generate the operator management CIDR policy during installation and clear
  generated XO TLS keys when sealing templates so clones receive distinct keys.

- Clear the generated Xen Orchestra session secret when sealing a template so
  NoCloud clones generate their own session secrets.

- Pin both scheduled security refresh jobs to the same policy commit. Defer a
  superseded refresh and retry after successful CI on current main.

- Let the protected cache publisher repair a cache with no selected roots yet
  present, using the authenticated closure and a cold readback.

- Keep routine authority evidence reads and queue inventory off the shared
  Decider API quota. Decider still authenticates reviewer eligibility, posts
  checks and enqueues the exact approved head.

### Changed

- Use NixOS and Home Manager 26.11. Fresh installations start at state version
  26.11, and bootstrap preserves the compatibility settings of existing guests.
- Build deferred updates before reboot and stage a specific boot generation.
  Bind local template media and installed source to the same published commit.
- Propose verified XO pin and handoff updates together through the Decider App.
  Weekly Nix and devenv lock PRs use the same verified App identity.
- Verify native upstream publication evidence before importing the XO pin and
  handoff. The default XO runtime remains Xen Orchestra CE 6.11.0.

- Run workflow lint, shell lint and CI fixtures alongside planning. Require
  preflight to pass before starting the repository audit or appliance
  qualification.

- Skip appliance and ISO qualification for eligible PRs and merge groups when
  the evaluated product and qualification policy match the base. Keep all
  repository checks and verify the graph proof in the required verdict.

- Run the independent public consumer check after completed stable-release
  publication and cache repairs for the shipped product.

- Consolidate CI from thirteen jobs to seven. Build, inventory, scan and installer
  boot share one Nix store with local digest-bound manifests; remove intermediate
  closure uploads, the split audit runner, migration-equivalence gate and
  decision-only shortcut. Keep all twenty audit obligations, native evidence,
  protected-main signing and the stable required verdict. Allow 30 minutes for
  cold evidence/verdict runners within the existing merge-queue budget.

- Accept the scanner's bounded observation fingerprints during native health
  refreshes, and keep release credential-boundary fixtures compatible with
  SHA-pinned Dependabot action updates.

- Keep maintainer authority pending while current CodeQL scanners run for queue,
  review and scanner events. Recheck live approval before granting authority and
  fail closed on scan errors or incomplete evidence.

- Give cold qualification-output evaluation the same bounded 15-minute budget
  as graph equivalence, without extending authentication or transfer deadlines.

- Reuse verified queue graph evaluations for identical protected-main pushes,
  and share an immutable Nix flake reference across hosted build and media
  qualification so restored media and generated files never enter the source snapshot.

- Check each CodeQL attempt once and reevaluate findings authority on scan and review
  events, without keeping a runner waiting for human approval. Gate all CodeQL
  findings through the existing protected-main maintainer authority check. One
  exact-head human approval explicitly accepts the bound
  findings and scanner identity, and automatically resumes the PR and queue;
  preserve independent eligibility, fresh analysis and all release risk gates.

- Track xo-nixpkg project releases with Tack. The appliance defaults to the
  pinned release's `latest` Xen Orchestra package, and `maestroctl update xoa`
  refreshes the Tack lock.

- Let a normal eligible GitHub Approve review accept CodeQL findings after the
  protected App has published the exact head-bound report. Keep approvals made
  before the report, changed findings/scanners, and unverified reruns blocked.

- Reuse successful exact-commit merge-queue repository audit evidence on main
  after verifying GitHub run/attempt provenance, artifact digest, freshness and
  all current graph output identities. Retain fresh preflight, formatting,
  security scans, approval checks and protected-main signing; fall back to the
  complete audit on a cache miss or failed verification.

- Bound merge-queue stage timeouts to a 315-minute critical path and propose a
  matching 360-minute queue response limit, preserving nonqueue build limits.


- Start complete repository validation alongside CI planning, then bind its
  same-attempt evidence to the authoritative graph before any release gates.
  Retain phase timings to profile validation without repeating checks.

- Prepare bounded CodeQL findings and exact-attempt verdict helpers plus an
  opt-in protected receipt producer, preserving unmarked legacy workflows.
  Workflow activation is separate; preparation accepts no findings and grants
  no publication authority.

- Correct one historical documentation false positive in secret scanning with an
  exact path-and-public-prose match; preserve detection of substituted or adjacent
  credentials and all other historical scan failures.


- Retry transient pinned Gitleaks and Secretspec download failures with bounded
  backoff while preserving checksum, version and scanner failure boundaries.

- Retire legacy hosted release/continuation and proposal reconciliation routes.
  Preserve native daily security refresh, hourly health reporting, maintainer
  authority and historical decisions; verify official signed release assets and
  cold cache integrity weekly without publication or findings acceptance.

- Add an explicit nonpublishing native release qualification route for exact ISO
  staging, final-name attestation readback, and bounded hosted disk/runtime
  measurements. Qualification accepts no findings and cannot publish a release.

- Refresh the pinned Xen Orchestra package source from XO 6.9.1 to 6.10.0,
  including its upstream Nixpkgs dependency; retain the appliance base pin and
  require fresh hosted build, boot, and security evidence before release.

- Propose an exact-head sole-maintainer code self-review acknowledgement for Dale,
  guarded by live team and repository maintainer inventories; retain independent
  decision review and document transition to independent review when the team grows.

- Fix the canonical repository-root lookup before native findings review, and
  retain bounded native findings-review failure receipts with fixed verification
  phase, subject, exit and HTTP status labels; preserve rejection and omit raw
  commands, stderr, credentials and any authorization.

- Verify retained installer boot beside the ISO already downloaded for refreshed
  evidence; hand off its exact same-attempt result instead of downloading the
  media again in the boot job, preserving original byte and provenance checks.

- Prefer exact authenticated Nix cache outputs during CI qualification reuse,
  downloading the original closure artifact only when substitution is unavailable;
  retain fresh scanning, producer authentication and complete NAR verification.

- Prepare standard release-signer attestation of the existing native staging
  receipt for later immutable retention and official-product refresh.

- Prepare inactive native versioned release promotion through direct jobs in the existing
  release signer, with fresh findings review, exact original ISO/SBOM evidence
  and no closure restore, rescan, re-export or historical decision selection.

- Prepare an explicit native official-release refresh route using signed existing
  release receipts, original boot/inventory verification and one fresh scan.

- Prepare an explicit release-specific human findings-review route for native
  local ISO staging, retaining strict standalone staging and all integrity checks.

- Skip reconciliation wakeups from unsuccessful continuation runs and retain
  fixed, nonsensitive diagnostics for ambiguous security selection and rejected
  continuation proofs, without changing their fail-closed verification.

- Prepare an inactive official-product locator using the existing signed release
  staging receipt, with no ledger selection, new packet format or active caller.

- Prepare explicit immutable-product/current-policy native verification so a
  reviewed risk decision can promote its exact artifact without requalification;
  keep the original strict default and all active callers unchanged.

- Prepare immutable release retention and authenticated retry readback of the
  existing staging receipt, with fresh findings approval for every invocation.

- Prepare an opt-in verified, versioned ISO handoff for standard GitHub release
  attestations without an extra ISO copy, public upload or publisher activation.

- Validate the complete twenty-check plan once in required CI, retire the
  temporary parallel flake/comparison experiment after recorded parity, and
  bind signed version 2 results to the original complete audit. Keep strict
  historical proof validation, installer boot, scanners and publication policy.

- Prepare native scheduled shipped-product refresh using standard release
  selection and same-invocation exact-producer health reuse, behind both native flags.

- Bind retained boot receipts to the original media source commit and run,
  keeping later inventory artifact assembly provenance separate.

- Prepare inactive native release asset staging with exact signed ISO/boot
  identity checks, authenticated SBOM reuse and verified existing installer
  splitting; add no public writer, workflow caller or risk acceptance.

- Stage native cache publication and public-consumer inputs behind a disabled
  manual cutover switch; enforce authenticated vulnerability verdicts regardless
  of report mode, permit only separately explicit independent human findings-risk
  acceptance of exact high/critical scopes, retain complete provenance/coverage/boot and cache-byte checks,
  and declare standard human-review protections for separately coordinated activation.

- Prepare inactive native evidence compatibility with bounded large-report
  parsing, one exact original executed-boot proof and an explicit signed
  ISO/inventory binding; keep publication policy and consumer wiring unchanged.

- Add an inactive, read-only native evidence preparation command and negative
  fixtures for the proposed standard-review cutover; keep all active publication
  gates, thresholds, workflows and historical decisions unchanged.

- Stream native closure-copy diagnostics without buffering copy output in memory;
  retain bounded failure stderr and temporary-disk snapshots while preserving
  native failure status, process deadlines and exact transport verification.

- Generate inventory and fresh native scans on one unprivileged hosted runner,
  preserving exact root/document bindings and final retained evidence while
  removing intermediate closure export/transfer/restore. Retain phase resource
  observations without changing comparison, boot, signing or authority gates.

- Compare full ordinary flake checks and essential product builds in a temporary
  non-required read-only CI workflow, using the existing declared caches/keys
  without changing current gates, publication or trust policy.

- Correct read-only packet-inspector login to pass an anonymous stdin handle
  through the bounded subprocess runner, with a 30-second login deadline and
  real subprocess fixtures for credential secrecy, timeout and output limits.

- Add a manual protected-main, package-read-only inspector for the exact reviewed
  interrupted recovery packet. Verify its original run/request, producer,
  artifact and complete descriptor inventory without closure downloads or
  decision writes; retain a bounded non-authorizing diagnostic receipt.

- Bound guarded recovery work by reusing only authenticated immutable historical
  provenance within one exact invocation. Keep every live graph, policy,
  authority and evidence check, and retain nonsensitive packet/proposal receipts
  for cancellation and uncertain-write readback without changing job timeouts.

- Suppress redundant decision reconciliation after an authenticated exact release
  continuation attempt skips finalization; preserve real product wakeups and all
  independent evidence and human authority checks.

- Add opt-in guarded recovery drafts for equal concurrent security decisions,
  binding the complete active parent set and exact protected graph/policy
  snapshot to fresh complete evidence and rationale. Preserve history, current
  human authority, ordinary ambiguity rejection and explicit queue transport.

- Declare signed, bounded Cachix scope for the compiled TUI, app/operator
  wrappers and patched inventory tool. Preserve complete distribution evidence
  and retained transport; verify only scoped closures as public-cache delivery.

- Reject locally expired, future or malformed native health before public cache
  inspection. Keep final signed provenance and live publication authority fresh;
  passing the early negative filter grants no authorization.

- Separate protected-main qualification evidence from its distribution closure
  artifact, reducing metadata-only downloads while retaining exact producer,
  archive, part, product and NAR validation for consumers that restore bytes.

- Automatically admit unprivileged Cargo and GitHub Actions Dependabot CI after
  verifying bot identity, current repository/head and protected workflow shape.
  Preserve normal PR readiness and exact-head human merge approval. Keep PR
  validation separate from App-token minting, OIDC, signing and CodeQL publication.

- Reserve 20 GiB of free space before hosted Nix jobs, reclaiming only unused
  Android/.NET runner SDKs when needed; keep complete validation and evidence.

- Scan exact PR and merge-queue commit ranges with pinned upstream Gitleaks,
  enforced by the required CI verdict independently of qualification reuse.
  Keep historical scans visible as nonblocking debt; remove custom finding
  post-filtering while preserving the narrow public-ledger identity policy.

- Download installer media once in the boot job when refreshing evidence.
  Continue verifying retained ISO bytes, original provenance and attestations,
  and the current inventory binding; signing still downloads its byte subjects.
- Prepare an inactive GitHub Free per-publication findings-risk review gate, with
  exact context binding, current-access checks and first-attempt-only approval.

- Keep immutable inventory identity independent of CI routing text, preserving
  exact roots, generator/verifier policy and fresh vulnerability scans while
  avoiding SBOM regeneration for workflow-only edits.
- Add a manual, nonpublishing native gate qualification path that cannot accept
  findings or access publication credentials.

- Prepare a default-off scheduled native refresh of the exact protected-main CI
  product, using original signed boot proofs and one existing closure restore
  without historical decision selection, SBOM regeneration or closure re-export.

### Fixed

- Keep the public release probe within its output bound by inspecting only
  verified ISO attestation statements. Include the failed verification stage
  in the probe receipt.

- Link maintainer authority checks to their workflow and CodeQL findings to
  their scan. Distinguish pending review from verification failure and
  suppress repeated identical checks.
- Enqueue ready allowlisted automation updates after CI or review verification
  using the Decider App's scoped merge-queue permission.

- Reuse the native exact original/fresh evidence selector in inactive release
  staging, allowing fresh health for unchanged artifacts without rebuilding
  them or accepting unreviewed findings.

- Reject ambiguous security decision graphs before authenticating superseded
  history. Keep historical provenance, current approval and final ledger refresh
  mandatory for otherwise valid graphs; conflicting decisions need reconciliation.

- Bound GitHub authority GET retries by a shared monotonic deadline and validated
  server retry delays. Reuse a validated immutable workflow within one admission
  operation while preserving all fresh authority reads.

- Route review wakeups through a unique GitHub-authenticated commit/PR association,
  retaining global checks for missing or ambiguous metadata and fresh authority
  checks before publishing any result.

- Wake decision reconciliation after review authority checks, and recheck on PR
  comments. Bind check results to the verified current head and require an
  independent human Super Admin approval. Evidence freshness remains mandatory
  for admission and publication.

## [3.2.0] - 2026-10-27

### Added

- Pass exact immutable product and protected current policy revisions separately
  in existing gated native consumers and manual read-only refresh.

- Prepare an inactive native versioned release writer that reuses exact asset
  reconciliation after mandatory findings review and ISO/SBOM/provenance checks,
  without historical ledger admission or activating a caller.

- Add a feature navigation map and evaluated CI graph so contributors can find
  each feature's policy, implementation, tests, and delivery outputs together.
- Add independent comparisons of all twenty audit outputs against the evaluated
  graph, with producer-bound receipts required by the CI verdict and release
  evidence.
- Add explicit verified-only trials for release write grouping, plus optional
  reuse of immutable verification and packet metadata within a gate or job.
  These experiments default to disabled and retain fresh authorization.

### Changed

- Organize the single appliance around feature-owned modules, packages, and
  fixtures. Generate the flake entry point with pinned flake-file and flake-parts
  while retaining Den v0.16.0 and existing public appliance outputs.
- Activate derivation-aware CI scheduling after hosted qualification and reuse
  acceptance. Bind each job to an authenticated route and exact product recipes;
  unknown or incompatible evidence requires complete qualification. All twenty
  audit obligations, fresh scans, and human approval requirements remain.
- Split appliance, installer, inventory, boot, scanning, and evidence verification
  into explicit jobs. Verify exact output identities, inventory documents, and
  booted ISO bytes when transferring products between jobs.
- Allow deterministic audit outputs to use approved binary caches. Cache misses
  still build; retained boot evidence remains distinct from a newly executed test.
- Publish new Maestro products through Cachix and GitHub releases. Retire rolling
  and versioned FlakeHub publication while preserving existing versions and
  historical receipt readers. Upstream FlakeHub input URLs remain supported.
- Automatically admit pending CI execution for draft and ready pull requests
  from the pinned Decider bot or live Super Admins. CI admission grants no review,
  merge, or publication authority.

### Fixed

- Keep installer content realization and transport in the installer phase,
  preserve complete source contexts, and transfer only inventory-covered outputs.
- Bind qualification reuse to exact derivation recipes and verifier identities,
  including when a changed recipe retains the same output path. Separate boot
  bindings from scheduler code so unrelated planning changes preserve valid
  retained boot evidence.
- Restore CLI source staging after feature relocation and consolidate repeated
  operator fixtures under their canonical audit owners.
- Group small release assets into bounded uploads with fresh authority checks
  and scoped token renewal before asset and completion work.
- Select the newest official release during automatic recovery, preserve explicit
  historical recovery, and reject conflicting products or suppressed releases.
- Ignore authenticated retired merge-queue collector events without posting an
  authority check; missing or ambiguous metadata and API failures still block.
- Capture expected routing rejections in fixtures so passing negative tests do
  not emit misleading live error annotations.

## [3.1.0] - 2026-10-25

### Added

- Add a hosted clean-store consumer that verifies published appliance roots,
  downloaded bytes and signatures through the pinned public caches. Operators
  can select an exact accepted product for recovery verification.
- Add publication summaries and credential-safe diagnostics for successful and
  failed runs. Full results are stored once per digest while every execution
  remains traceable; both legacy and compact diagnostic artifacts can be verified.
- Add measurements for publication stages, native gates, packet reads, retries,
  captured bytes and health expiry. HTTP attempts and wire bytes remain unknown
  where the transport cannot measure them reliably.
- Add controlled trials for read-only publication preflight, handoff metadata
  batching and public-cache connection reuse. Verified-only trials prevent
  product imports and destination writes while preserving live admission checks.
- Add decision-only evidence reuse and shadow eligibility checks behind a
  disabled runtime setting. Exact product identities, fresh observations and
  current human authorization remain required.
- Add an opt-in Devenv keyring prompt and read-only cache permission diagnostic.
  Optional credentials use the explicit runtime SecretSpec profile and stay out
  of Nix evaluation and the store.

### Changed

- Inspect admitted products and handoff metadata before transferring closures.
  Reuse verified immutable packet and decision bytes within a job while repeating
  live authorization checks at every required boundary.
- Batch handoff metadata reads through one validated manifest and descriptor,
  and support connection reuse within a public-cache inspection. Connection
  reuse shares a bounded two-request retry budget with its fallback.
- Reconcile publication destinations before uploading and verify remote
  identities before recording completion, retaining compatible receipt journals.
- Reuse unchanged installer qualification in merge queues. Changed media and
  forced or scheduled qualification still receive fresh builds.
- Separate scan inventory and advisory database work from fresh observations to
  avoid repeating unchanged work.
- Update the native Devenv toolchain to 2.4.0 with synchronized lockfiles. The
  existing weekly updater now follows Devenv's default branch.

### Fixed

- Verify public-cache dependency coverage before publication completes and bind
  repair uploads to the authenticated retained closure. Recover an exact admitted
  official product's cache without repeating GitHub or FlakeHub publication.
- Keep rolling products out of official-release recovery discovery, and select
  fresh observations for the exact admitted official product when reconciling
  its security findings.
- Accept refreshed upstream handoff observations for historical recovery only
  when the complete original product is unchanged. Resolve metadata-only XO
  identities through the pinned caches with hash and availability checks.
- Require separate exact-product approval for rolling and official publication,
  validate canonical identity types strictly, and recheck live human review
  before completing admission.
- Reject obsolete proposal parents before fetching review evidence and refresh
  parent selection when protected main advances during verification.
- Bound optional discovery and evidence recovery, stop discovery after finding
  authenticated matching media, clean up nested processes, and reconcile
  exact-head merge queue state safely across repeated attempts.
- Retry temporary GitHub authority read failures within a bounded budget while
  continuing to deny HTTP 403 responses immediately. Distinguish cache request
  blocks from rejected credentials without exposing headers or response bodies.
- Retain publication verification output, failed destination observations,
  helper failures and original exit status in hosted diagnostics.
- Read native multi-profile scan metadata within a dedicated 128 MiB limit while
  retaining the 16 MiB limit for other packet metadata and all integrity checks.
- Check complete source lines before exempting public SHA-256 ledger keys from
  secret-scanner findings, including keys split across large-document chunks.
  Other credential findings continue to block CI.

## [3.0.1] - 2026-10-20

### Security

- Enable protected publication after the initial appliance security baseline
  and official upstream handoff are verified; retain independent exact-product
  release approval and live admission checks.
- Require current Super Admin approval of complete security findings before
  distributing candidates, and a separate approval of each official release's
  exact product bytes. Preserve findings at every severity and block incomplete,
  stale, or unhealthy scanner evidence.
- Inventory all distributed appliance and operator/tool closures, including
  installed npm dependencies and RustSec findings. Recheck runtime exposure and
  independently verify the pinned XO product's provenance and current admission.
- Include installer runtime, initrd, and bootloader origins in retained security
  evidence, and require review of installer access-policy changes even when no
  vulnerabilities are reported.
- Use the organization Decider App for authority checks and short-lived queue
  credentials, with a separate read-only administration audit App.
- Run pinned CodeQL analysis for Actions, JavaScript/TypeScript, Python, and Rust;
  select the native Nix Rust toolchain for extractor subprocesses.

### Changed

- Export retained Nix closures with Zstandard to reduce CI transport preparation
  time while preserving exact product hashes, authenticated restore, and release
  approval. Already compressed NAR and installer uploads remain uncompressed by
  the artifact service.
- Refresh the XO input to use Nixpkgs' cached Node 22.23.3 and OpenSSL 3.5.9
  runtime without rebuilding the crypto stack.
- Pin the optimized XO runtime, removing native-addon build scaffolding while
  preserving validated Argon2, LevelDB, and FUSE support.
- Separate qualification from publication. Retain authenticated Nix closures and
  immutable release assets so publishers can restore verified products without
  builders and resume interrupted publication without replacing existing bytes.
- Rescan retained products daily while preserving their original product identity
  and approvals. Require review when findings or runtime exposure increase.
- Keep publication frozen during bootstrap until the initial human baselines
  and official XO handoff are configured; see `docs/ci-security.md` for activation.

### Fixed

- Create the publication report directory when validating retained candidates
  downloaded outside the producer's security-report directory.
- Enforce the public CI cache baseline after Determinate configuration while
  preserving explicitly accepted project caches and runtime-only credentials.

- Recover pending decision packets using GitHub's complete PR detail response,
  preserving exact-head and single-file checks when list responses omit counts.
- Diagnose private evidence registry failures with bounded error categories
  while keeping credentials and raw registry responses out of logs.
- Authenticate completed GitHub merge events when queued PR metadata retains
  a stale preview SHA, while preserving content, ancestry and human review.
- Keep immutable decision packet references stable when uploading identical
  evidence again, while preserving producer and scan timestamps.
- Authenticate complete security decision ledgers up to 16 MiB with bounded
  GitHub API output and exact Git object verification.
- Exclude only canonical security finding identity lines from generic secret
  detection; preserve credential detection and review changes to scanner rules.
- Preserve each shipped Nix output in the security inventory and retain plain
  schema and patch inputs by immutable file identity.
- Validate inventory aggregation links while preserving complete appliance and
  installer coverage in the distributed package evidence.
- Match imported XO native package identities to their exact validated Nix
  outputs while retaining the original supply evidence and dependency links.
- Run RustSec audits with the packaged audit binary without requiring Cargo in
  the scanner's environment.
- Verify the complete locked XO closure across the official NixOS, XO, and
  Maestro caches, with signature and content checks and all builders disabled.
- Reuse unchanged installer media by its evaluated ISO and boot-policy identities
  while allowing current supply evidence to refresh independently.
- Reopen weekly dependency update proposals after an earlier reused branch was
  merged or closed, and explicitly enqueue ready trusted updates with exact-head
  checks.
- Keep pinned local Actions compatible with the native workflow linters, retain
  fresh daily vulnerability databases through their publication window, and
  propagate scanner fixture failures.

## [3.0.0] - 2026-10-14

### Breaking changes

- Direct installation now requires `--revision` with a full immutable commit
  SHA. Use the updated `deploy-template` command for the managed Packer path;
  custom installer automation must pass the revision explicitly.
- Installer SSH uses a per-build Ed25519 key enrolled through the VM console.
  Fixed installer passwords are retired; custom Packer workflows must use the
  updated key enrollment and sealing steps.

### Security

- Isolate guest file restore in a bounded, read-only libguestfs RPC helper.
  Guest filesystem parsing and partition/LVM reads stay inside the isolated
  libguestfs appliance;
  the unprivileged host helper streams allowed files into bounded archives.
  Unavailable backends, traversal, links and special files fail closed.
- Run VHD parsing and FUSE mounts as XO. Protect mount roots and reject
  redirected storage paths, with runtime privilege, SSH, TLS and storage checks.
- Use the published XO 6.9.1 runtime with patched OpenSSL 3.5.9 LTS, patched
  appliance libraries and terminal Vim; verify the active crypto implementation.
- Bind native/npm findings to installed packages, immutable sources, derivations,
  patch hashes and appliance context. Preserve raw findings and accept only
  exact, expiring reviewed applicability decisions. npm findings remain visible
  in report mode and are deferred to upstream; no upstream safety claim or new
  deployment acceptance exception is introduced.
- Require protected-main provenance, checksums, matching qualification state and
  signed inventories for artifact reuse and release publication. Keep GitHub PR cache
  operations read-only and resolve credentials at execution time.

### Added

- Retain the native audit manifest, per-target timings and failure phase from the existing audit execution. Record qualification stage durations, exact derivations, build logs and verified-media reuse decisions. Suppress callbacks from unrelated producer branches before controller startup.

- Add audited local validation-cache publication through SecretSpec and `pass`.
  Successful declared outputs can be seeded to the dedicated Maestro Cachix
  cache for subsequent local and hosted runs.
- Add optional CI audit/qualification overlap and event-driven release
  continuation with an immutable, expiring request. Both remain opt-in and
  preserve the complete audit, scan, source, attestation and publication gates.
  The observed overlap pair saved 77 seconds of active time while using 191
  seconds more runner work; it does not establish a general speedup.
- Add runtime XO extra environment-file configuration and optional SecretOps
  password-store references for XCP-ng deployment credentials.

### Changed

- Allow appliance SSH/XO and installer SSH from all IPv4 and IPv6 clients by default
  (`maestro.operator.managementCIDRs = ["0.0.0.0/0" "::/0"]`) for initial deployment.
  Keep SSH key authentication enforced. Add a
  [hardening guide](docs/hardening.md) for restricting management ranges after
  deployment, validating new connections and recovering through the VM console.
- Use the dedicated Maestro cache, retaining XO, devenv and nix-community public
  cache pulls. GitHub publication uses `CACHIX_MAESTRO_AUTH_TOKEN` and the
  `CACHIX_MAESTRO_PUBKEY` variable; public pulls need no write credential.
- Reuse signed supply evidence independently of installer media, batch provenance
  lookups and retain cached CI/SBOM tooling. Size build concurrency to runner CPU
  and memory while preserving the setup-installed Determinate Nix executable.
- Refresh pinned flake/native inputs and fail promptly when prerequisite upstream
  cache publications are unavailable. Serialize release publication in FIFO order
  and preserve release-candidate identity across concurrent main updates.

### Fixed

- Deliver release continuation explicitly after candidate verdict success when
  GitHub suppresses token-created completion events. Bound the completion race,
  handle intentionally skipped audit/preparation ancestors, require successful
  candidate/context/security gates and preserve failed pilot journals.
- Invalidate installer reuse when the embedded appliance closure changes, so
  host management policy and other appliance changes reach newly qualified media.
- Verify final release ISO provenance and its exact SPDX attestation against the
  release source and signer before FlakeHub or GitHub publication. Reject caller
  source drift, changed installer content and mismatched SBOM evidence.
- Restart synchronous release orchestration after a prepared VERSION merge so
  final signing uses the new source identity; preserve the existing CI watch path.
- Preserve complete SBOM metadata with the captured hosted Nix CLI. Materialize
  lazy-tree source metadata when needed, select the actual root Nixpkgs input,
  and restore missing licenses, descriptions and source references while
  preserving package identities and dependencies.
- Decode current Nix derivation JSON and handle immutable patch metadata without
  accepting malformed inventory evidence.
- Keep local installer boot logs writable outside the Nix store and synchronize
  Packer consumers with the current qualification-state schema.
- Preserve guest LVM access, bounded isolated-restore cleanup and service
  readiness checks while retaining file-restore unit coverage.

## [2.0.0] - 2026-08-23

### Changed

- Rebrand the appliance from its former identity to Maestro as a clean 2.0
  boundary. The flake output, NixOS module namespace, operator account, host,
  filesystem state, installer and release artifacts now use `maestro`; the
  supported administration commands are `maestroctl` and `maestro-menu`.
  Compatibility aliases are intentionally not provided.
- Move released 1.x changelog entries into
  `docs/history/legacy-changelog.md`, while retaining the original text as
  historical release documentation.
- Advance qualification-state schema version to 5 and release-manifest schema
  version to 4 so pre-rebrand artifacts cannot be consumed as Maestro output.
- Move live GitHub references to `closure-labs/maestro` and
  `closure-labs/xo-nixpkg`, validate merge-group commits in CI, require GitHub's
  repository merge queue, and preserve every pending publication run with the
  organization-level FIFO concurrency queue. Publish rolling and versioned
  flakes from the matching `closure-labs/maestro` FlakeHub namespace.
- Cache checksummed system and Xen Orchestra supply evidence as a separate
  immutable artifact bound to the exact appliance closure, allowing media-only
  changes to build and boot a new installer without rerunning `sbomnix` while
  preserving the combined installer artifact and release interfaces.
- Build the installer SquashFS with explicit `zstd` level 1 compression,
  reducing compression from about 9m07s to 20s. The accepted installer size
  changed from 2.491 GB to 2.892 GB (about 16%) and remains under an enforced
  3.0 GB artifact budget.
- Keep Maestro CI on public Nix/Cachix substituters and run the required verdict
  directly with runner-provided `jq`, avoiding FlakeHub cache 401s and a second
  Nix/devenv bootstrap after qualification.

### Fixed

- Let failed same-repository Dependabot validation invoke the flake-packaged
  `maestro-ci-fix-hashes` command, remove the write token while Determinate Nix
  evaluates repairs, and push tracked fixes only to the exact PR head.

Released 1.x history is preserved in
[`docs/history/legacy-changelog.md`](docs/history/legacy-changelog.md).
