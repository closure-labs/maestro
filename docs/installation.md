# Installation and Launch

Choose the path that matches your starting point:

| Starting point | Use |
|---|---|
| A new appliance from the verified installer | [Launch an XCP-ng template](#launch-an-xcp-ng-template) |
| A new appliance from this checkout | [Build locally](#build-locally) |
| An existing NixOS VM on XCP-ng | [Bootstrap the VM](#bootstrap-an-existing-nixos-vm) |

Creating a template is the recommended path. It gives you a clean appliance
that can be cloned whenever you need it.

## Launch an XCP-ng template

### Before you begin

You need:

- Nix with flakes enabled
- `gh`, authenticated with `gh auth login`
- access to the XCP-ng pool master
- a DHCP-enabled network
- an SSH public key for the `maestro` operator

### Deploy

```bash
git clone https://github.com/closure-labs/maestro.git
cd maestro

nix run --accept-flake-config .#deploy-template -- \
  --host XCP_POOL_MASTER \
  --iso-sr "ISO library" \
  --sr "Local storage" \
  --network "VM network" \
  --export-network "VM network" \
  --template-name Maestro \
  --operator-key ~/.ssh/id_ed25519.pub
```

The deployer prompts for XCP-ng details and the password. It stores reusable
non-secret answers in `modules/features/xcp-ng/template/_source/local.pkrvars.json` and accepts the password at
execution time.

> The installer erases the one virtual disk created for the temporary build
> VM. Check the selected storage and VM details before confirming.

### Create your appliance

When the build completes:

1. Clone the `Maestro` template in Xen Orchestra.
2. Attach a NoCloud config drive with an SSH key for `maestro`.
3. Boot the clone and note its IP address.
4. Continue with [Getting started](getting-started.md).

Each clone creates fresh machine and SSH host identities. With Maestro's
automatic XO TLS enabled, a newly sealed template also gives each clone a
fresh HTTPS key and certificate. XO also creates its own session secret on
each clone when the operator has not supplied one. Rebuild templates sealed
before these changes and check existing clones for shared identities before
putting them into service.

## Build locally

Build the current checkout's installer:

```bash
nix build --accept-flake-config .#installer-iso
```

The ISO is available at `result/iso/maestro-installer.iso`. To build and deploy
from the same immutable commit, start with a clean checkout whose `HEAD`
matches the remote installation branch. Use the launch command above with
`INSTALLER_SOURCE=build`:

```bash
INSTALLER_SOURCE=build \
  nix run --accept-flake-config .#deploy-template -- ...
```

To build an older published commit, check it out and set `REPO_REVISION` to its
full SHA. The builder verifies that the installation repository can fetch it.
Set `INSTALLER_ISO=/path/to/maestro-installer.iso` to supply your own image and
select the installed source independently.

## Qualify an installation on XCP-ng

Use a non-production XCP-ng pool or designated lab storage and DHCP network.
Work from a clean checkout of the full candidate commit. The repository the
guest will clone must serve that commit. The build creates a new UEFI VM and
one disposable virtual disk, installs Maestro, checks the installed guest on
two separate boots, and seals a lab template.

### Select the installer

For a source qualification, build the candidate's installer from the checkout.

```bash
set -euo pipefail
test -z "$(git status --porcelain)"
revision=$(git rev-parse --verify HEAD)
evidence=$(mktemp -d "${TMPDIR:-/tmp}/maestro-install-qualification.XXXXXX")
installer=(INSTALLER_SOURCE=build)
```

For a release, qualify the exact signed ISO selected for publication. In the
same shell, set `run` and `attempt` to the protected-main CI producer in the
[release procedure](releases.md#select-the-qualified-product). Verify the signed
state before following its installer reference, then verify the downloaded
inventory, including the ISO digest and attestations.

```bash
run=SIGNED_CI_RUN_ID
attempt=SIGNED_CI_ATTEMPT
export GITHUB_REPOSITORY=closure-labs/maestro

gh api "repos/$GITHUB_REPOSITORY/actions/runs/$run" \
  | jq -e --arg revision "$revision" --argjson attempt "$attempt" '
      .head_sha == $revision and .head_branch == "main" and
      .run_attempt == $attempt and .conclusion == "success"
    ' >/dev/null
gh run download "$run" --repo "$GITHUB_REPOSITORY" \
  --name maestro-qualification-state --dir "$evidence/state"
state="$evidence/state/maestro-qualification-state.json"
nix run --accept-flake-config .#maestro-ci-verify-state -- "$state" "$run"
test "$(jq -er .source_commit "$state")" = "$revision"

artifact_run=$(jq -er .artifact_run_id "$state")
artifact_revision=$(jq -er .artifact_source_commit "$state")
gh run download "$artifact_run" --repo "$GITHUB_REPOSITORY" \
  --name maestro-installer --dir "$evidence/installer"
nix run --accept-flake-config .#maestro-ci-verify-inventory -- \
  "$evidence/installer" "$artifact_revision"
jq -e --slurpfile selected "$state" '
  .artifact_run_id == $selected[0].artifact_run_id and
  .artifact_source_commit == $selected[0].artifact_source_commit and
  .media_input == $selected[0].media_input and
  .evidence_input == $selected[0].evidence_input
' "$evidence/installer/maestro-qualification-state.json" >/dev/null
installer=("INSTALLER_ISO=$evidence/installer/result-installer/iso/maestro-installer.iso")
```

Stop if the run, attempt, revision, or signed inventory does not match. When
CI retained boot evidence, record the original executed-boot run, attempt, and
revision alongside the selected CI producer. Compare the lab ISO SHA-256 with
the ISO staged for publication before approving the release.

### Install, boot and clone

```bash
env "${installer[@]}" REPO_REVISION="$revision" \
  nix run --accept-flake-config .#deploy-template -- \
  --host XCP_LAB_POOL_MASTER \
  --iso-sr "Lab ISO library" \
  --sr "Lab storage" \
  --network "Lab DHCP network" \
  --export-network "Lab DHCP network" \
  --branch CANDIDATE_BRANCH \
  --template-name "Maestro install test ${revision:0:12}" \
  --config "$evidence/packer.pkrvars.json" \
  --operator-key ~/.ssh/id_ed25519.pub 2>&1 | tee "$evidence/install.log"
```

Keep `install.log` with the qualification result. A pass requires the ISO
SHA-256, the exact source revision, two `Maestro installed boot` lines with
that revision and distinct boot IDs, and the NoCloud sealing success message.
The boot lines identify the running NixOS version, system closure, root
filesystem, and EFI system partition. Each boot also checks SSH, Valkey, XO
HTTPS, and the Xen guest agent. The hosted ISO boot check covers live media
reachability.

Boot two lab clones of the sealed template using NoCloud drives. Run the
[clone checks](../modules/features/xcp-ng/template/_source/README.md#clone-validation)
on each clone, then reboot and repeat them. For a fresh 26.11 installation,
verify that NixOS and Home Manager both use state version `26.11`. Record the
template and clone UUIDs, boot and identity comparison results, and the install
log. Remove the lab template and test clones when qualification is complete.
Use the [upgrade rehearsal](operations.md#upgrade-an-existing-appliance) to
check the existing-appliance path.

## Bootstrap an existing NixOS VM

This path starts with a bootable `x86_64` NixOS guest on XCP-ng with working
networking and `/etc/nixos/hardware-configuration.nix`.

From the VM:

```bash
git clone https://github.com/closure-labs/maestro.git /tmp/maestro-bootstrap
cd /tmp/maestro-bootstrap

sudo ./modules/features/installer/_source/bootstrap.sh \
  --repo-dir /home/maestro/maestro \
  --ssh-key 'ssh-ed25519 AAAA... operator@example'
```

Replace the example with your complete public key. Repeat `--ssh-key` to add
more than one key. Bootstrap reads the VM's existing `system.stateVersion`
from its NixOS configuration. If the configuration cannot be evaluated from
`/etc/nixos` or `NIXOS_CONFIG`, pass `--state-version` with the existing value.
Fresh installations from the installer ISO use `26.11`.

Bootstrap keeps the VM's generated disk and filesystem configuration, checks
the flake, activates `.#maestro`, and hands SSH access to the `maestro` operator.
Verify the key in a second session before closing the console.

Run `./modules/features/installer/_source/bootstrap.sh --help` for optional settings such as the time
zone, Git identity, branch, or a validation-only install.

## Artifact selection

The default template deployment downloads and verifies the latest successful
installer artifact. The [project reference](project-reference.md) explains its
checksums, SBOMs, attestations, immutable state, and cache reuse. The
[Packer reference](../modules/features/xcp-ng/template/_source/README.md) covers template construction,
validation, and sealing.

[Back to documentation](index.md)
