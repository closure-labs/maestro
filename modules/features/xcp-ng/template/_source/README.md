<!-- SPDX-License-Identifier: Apache-2.0 -->
# Packer deployment

The repository can build and deploy Maestro without installing Packer into a
profile or into the appliance:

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
  --memory-mb 4096 \
  --disk-size-mb 20480 \
  --operator-key ~/.ssh/id_ed25519.pub
```

Nix supplies Packer from pinned nixpkgs and builds the Vates XenServer plugin
at pinned version 0.11.4. Both live only in the caller's Nix store. Neither is
added to `nixosConfigurations.maestro`.

The helper saves non-secret pool settings to the ignored
`modules/features/xcp-ng/template/_source/local.pkrvars.json`. It never writes the XCP-ng password. Set
`XCP_HOSTPASSWORD` through the SecretOps runtime profile, or set
`XCP_PASSWORD_PASS_ENTRY` to a password-store entry that the deployer resolves
after configuration. `PKR_VAR_remote_password` remains supported; otherwise
the helper prompts without echo. These values are declared in
`secretspec.toml`. The builder removes password variables before preparing
the installer or running Packer initialization and injects the password only
into the Packer build process. Never put passwords in variable files or Nix
configuration.

The lower-level builder is also a first-class app. It consumes an existing
Packer variable file without running the interactive configuration step:

```bash
nix run --accept-flake-config .#build-template -- \
  -var-file=modules/features/xcp-ng/template/_source/local.pkrvars.json
```

Both apps use the same Nix-packaged Packer and XenServer plugin. Run them from
the checkout whose `modules/features/xcp-ng/template/_source/` sources and appliance flake should be built, or
set `MAESTRO_SYSTEM_ROOT` explicitly.

GitHub Actions builds the deployer, appliance packages, complete system, and
installer ISO. The complete, closure-preseeded ISO is retained for 90 days as
the `maestro-installer` workflow artifact; only the smaller reusable Maestro
packages are pushed to Cachix. `nix run --accept-flake-config
.#deploy-template` downloads the artifact from the newest successful `main`
workflow run into a temporary directory, verifies its SHA-256 checksum, and
passes it directly to Packer. Run `gh auth login` once before using the
deployer.

The Maestro, XO, devenv, nix-community and Determinate substituters and public
signing keys are declared directly in `flake.nix`.
The GitHub artifact is deliberately resolved by the flake app's runtime helper,
not declared as a flake input or pinned in `flake.lock`. It may briefly lag the
checkout while a newer `main` workflow is still running. Set
`INSTALLER_SOURCE=build` to build locally from the same published revision the
guest will install. Set `INSTALLER_ISO=/path/to/image.iso` to select the image
independently of the appliance source revision.

## What the build does

1. The deployer downloads the headless, UEFI-only installer built from
   `packages.x86_64-linux.installer-iso` by GitHub Actions and gives its
   checksum-verified path directly to Packer. Set `INSTALLER_SOURCE=build` to
   build it locally or `INSTALLER_ISO=/path/to/image.iso` to use an existing
   image. The ISO remains limited to the
   Xen unattended-install path and uses networkd for DHCP, but its Nix store is
   preseeded with the complete generic Maestro system closure, `maestro-menu`, and
   Xen Orchestra so first installation needs only source metadata and small
   machine-specific derivations from the network.
2. Packer uploads that ISO to the selected ISO SR and creates one UEFI VM with
   one disk and a DHCP network.
3. The live installer requires explicit destructive confirmation, partitions
   only that single Packer disk, clones `maestro`, writes the operator key, and
   generates the hardware module.
4. `nixos-install` installs `.#maestro`. Packer verifies cloud-init, Xen guest
   integration, Valkey, XO, TLS, and SSH on the first installed boot and again
   after reboot. Packer gives XO a fixed four-minute startup grace period on
   the first boot. The second verification retries its endpoint immediately.
5. The final provisioner restores key-only SSH, commits generated host policy,
   removes obsolete Nix generations and store paths with `nh clean all`, and
   removes build-time cloud-init state, machine identity, SSH host keys, the XO
   auto-generated HTTPS identity, and the XO-generated session secret. The
   XenServer plugin marks the VM as a native template.

The installer is the only component that creates or formats partitions. The
installed appliance continues to use `host/hardware-configuration.nix` as its
sole disk and filesystem declaration source; on a clone, cloud-init may extend
only the existing root partition and filesystem to consume a larger virtual
disk.

## Clone validation

Create two VMs from the same sealed template. Attach a Xen Orchestra NoCloud
config drive to each VM with an SSH key for `maestro`. Boot the clones,
authenticate using the injected key, and run the verifier on each clone.

```bash
sudo /home/maestro/maestro/modules/features/xcp-ng/template/_source/scripts/verify-clone.sh
```

The check requires a NoCloud datasource, machine and SSH identities, key-only
SSH, healthy Valkey and XO services, and a responding HTTPS endpoint. Compare
the machine IDs and SSH public host-key fingerprints locally. They must differ
between clones. With automatic TLS, the reported XO TLS public-key SHA-256
must also differ between clones. Reboot both clones, rerun the verifier, and
confirm the identities are stable on each clone.

For the default appliance, also check that each clone generated a unique XO
session secret. Capture the fingerprints in a private terminal with command
tracing disabled. Record only the comparison result in the lab evidence.

```bash
set +x
set -euo pipefail
session_fingerprint() {
  ssh "$1" 'sudo /home/maestro/maestro/modules/features/xcp-ng/template/_source/scripts/verify-clone.sh --session-fingerprint'
}
first=$(session_fingerprint maestro@CLONE_A)
second=$(session_fingerprint maestro@CLONE_B)
[[ $first =~ ^[[:xdigit:]]{64}$ && $second =~ ^[[:xdigit:]]{64}$ && $first != "$second" ]]
```

After rebooting and verifying XO on both clones again, compare the new
fingerprints with the previous ones before clearing the variables.

```bash
test "$(session_fingerprint maestro@CLONE_A)" = "$first"
test "$(session_fingerprint maestro@CLONE_B)" = "$second"
unset first second
```

Operator-managed certificates and session secrets follow the operator's own
rotation policy. The session check requires a generated secret on default lab
clones. Rebuild older templates and rotate any generated identities that were
shared by their clones. If selected media predates the cleanup required by
sealing, qualify or build fresh media.

The installer and template use key-only SSH throughout. Each build creates a
private Ed25519 key in a protected temporary directory on the builder. Packer
enrolls its public key through the VM console; the private key never enters the
guest or the Nix store. The temporary public key survives the first reboot and
is removed by sealing. The operator key remains authorized. The VM console is
a trusted administrative channel; an installer without enrollment has no remote
SSH access.

GitHub-backed builds require signed qualification state v5 and the complete
verified installer inventory from successful protected-main CI. Unsigned or
older state requires fresh qualification; there is no silent local fallback.
Packer installs the selected state's exact commit. With `INSTALLER_SOURCE=build`,
the checkout must be clean. Its HEAD must match the remote branch tip, or an
explicit full `REPO_REVISION` that the remote can serve. With
`INSTALLER_ISO`, the install revision defaults to the remote branch tip and an
explicit `REPO_REVISION` still takes precedence. Direct `install-maestro`
calls require `--revision SHA`. Packer also supplies `--bootstrap-key FILE`.
For release testing, follow the
[exact signed ISO procedure](../../../../../docs/installation.md#select-the-installer)
to verify the chosen CI artifact before passing it to Packer.
