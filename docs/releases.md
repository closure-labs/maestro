<!-- SPDX-License-Identifier: Apache-2.0 -->
# Release Maestro

Maestro releases one appliance, `nixosConfigurations.maestro`. The GitHub release
promotes a qualified product from protected `main`. CI records the source,
installer, inventory, boot result, and scan evidence. Publishing requires a
separate human review of the exact findings for that product.

## Prepare the source

1. Start a clean `jj` change from protected `main`. Choose the release version
   and commit the stable `MAJOR.MINOR.PATCH` value to `VERSION`.
2. Update the README and affected guides. Move the current changelog into a
   dated section for the release, leave an `Unreleased` heading, and preserve
   previous release entries.
3. Push a release bookmark and open a pull request as `cl-decider[bot]` using a
   short-lived repository-scoped installation token. Verify the returned author.
   Independent maintainer review, CodeQL, **Required CI verdict**, and the normal
   protected merge queue remain required.

## Select the qualified product

After the merge, record the successful protected-main **CI** run ID, run attempt,
and full source SHA. The run must have signed native qualification evidence. If
it reused boot evidence, also record the original run ID, attempt, and source
SHA that produced and booted the exact ISO. A **CI** dispatch on `main` with
`force_artifact=true` can produce fresh media and an executed boot result.

Use **Security maintenance** to refresh findings for the same producer when
its original scan is stale. For a manual refresh, set `native_refresh=true` and
supply the product and any required original boot identities. Record the
successful refresh run ID and attempt.

Dispatch **Release Maestro** (`release.yml`) from `main` using these inputs.

| Inputs | Values |
| --- | --- |
| `native_run`, `native_attempt`, `native_revision` | Exact signed CI producer tuple |
| `native_boot_run`, `native_boot_attempt`, `native_boot_revision` | Original executed boot tuple when reusing boot evidence |
| `native_health_run`, `native_health_attempt` | Exact Security maintenance refresh tuple when supplying refreshed findings |
| `native_release_qualification_only` | Set to `true` for full-size staging and attestation qualification |
| `native_release` | Set to `true` for production publishing after the repository's `MAESTRO_NATIVE_RELEASE_ENABLED` gate is enabled |

Choose one mode per dispatch. Qualification exercises staging and creates
GitHub provenance and SPDX attestations for the versioned ISO. Its environment
approval authorizes that trial without accepting findings or publishing assets.

## Approve and publish

For a production run, inspect the findings summary and verify the selected
source, original evidence, and target version. Approval in
`findings-risk-review` accepts the findings displayed for that publication,
including any high or critical findings. The workflow reads `VERSION` from the
qualified source, verifies the exact booted ISO, stages its parts and original
SBOMs, signs the versioned ISO and staging receipt, and verifies the published
assets. The release tag points to the qualified source commit.

If publication is interrupted, dispatch a new first attempt with the same
product and original boot tuple and refresh the scan if needed. Review that
run's findings separately. The writer reconciles matching remote assets and
retains the original signed receipt. Advance `VERSION` to the next development
version through a separate protected pull request.

**Publish admitted Maestro candidate** (`publication.yml`) handles Cachix
publication separately. It has its own enable flag and findings review, and
publishes the roots named by the signed `cachePublication` scope.

## Evidence lifetime

CI retains the original inventory, boot, and transport artifacts for up to
90 days. A release's signed receipt continues to identify them after expiry.
Scheduled official-release security refresh and public consumer verification
still need the original evidence and stop when it expires. A fresh health scan
extends scan freshness while that evidence remains available. Plan qualification
and release verification around the original artifact expiry dates.

See [CI and security](ci-security.md) for evidence and authority contracts and
[native workflow retirement](native-cutover/workflow-retirement.md) for the
historical workflow changes and evidence limits.
