# Operations

Maestro commands operate directly on the single `.#maestro` appliance.

## Everyday commands

| Goal | Command |
|---|---|
| Check health | `maestroctl status` |
| Review local changes | `maestroctl diff` |
| Preview activation | `maestroctl apply --dry-run` |
| Build without activating | `maestroctl apply --build` |
| Build and activate | `maestroctl apply` |
| Use a new generation after reboot | `maestroctl boot` |
| Roll back | `maestroctl rollback --ask` |
| Follow XO logs | `maestroctl xo logs` |
| Open the console | `maestro-menu` |

For every available command and flag, see the [`maestroctl` reference](maestroctl.md).

## Apply a change

For a normal configuration change:

```bash
maestroctl diff
maestroctl apply --dry-run
maestroctl apply
```

Use `maestroctl boot` to build and stage the new generation for the next reboot.
The console update menu offers the same action. Editing the checkout afterwards
requires another build to change the staged generation.

## Roll back

```bash
maestroctl rollback --ask
```

The boot menu provides older generations for recovery. Maestro keeps up to ten
boot entries.

Generation rollback changes the software and system configuration. XO and Valkey
keep their application data on the guest's writable disk. Before changing XO
versions, export the XO configuration and take a consistent VM backup that
includes the appliance disk. Keep the operator checkout and separately supplied
TLS keys or runtime secrets in your recovery procedure. If a generation rollback
cannot read state written by the new version, restore the matching VM backup or
restore the XO configuration into a compatible appliance. Verify XO access and
backup-job configuration before resuming scheduled jobs.

## Update

Preview updates before changing the lock file:

```bash
maestroctl update flake --preview
maestroctl update xoa --preview
```

Apply either update with the same command minus `--preview`:

```bash
maestroctl update flake
maestroctl update xoa
```

Review `flake.lock` after a flake update and `.tack/pins.lock.json` after an
XO update. Apply the new generation and record the lock-file update with
`maestroctl commit`. These commands update a local appliance. The official
distribution process qualifies the XO pin and upstream handoff together.

## Upgrade an existing appliance

To qualify the 26.11 migration, rehearse on an isolated copy of a working
v3.2.0 appliance. In its operator checkout, confirm the published v3.2.0 commit
with `git merge-base --is-ancestor 9b2bfe50fcce4ec9ba6395ad569985a2ad1e9752 HEAD`.
Export the XO configuration and take a consistent backup of the whole guest,
including its EFI and root filesystems and XO and Valkey state. Keep a recovery copy
of the operator checkout and access to separately managed TLS keys and runtime
secrets. Keep the XCP-ng console available and record the last working boot
generation. Prevent the copy from running the same scheduled jobs as the source
appliance. Use lab storage and a disposable VM for backup and restore tests.

On the copy, start from the operator's existing clean checkout. Confirm that
`origin` is the intended Maestro repository. Run the commands in the same Bash
shell and resolve conflicts before continuing. Record the existing checkout SHA
and compatibility settings before fetching the exact candidate revision.

```bash
set -euo pipefail
cd /home/maestro/maestro
test -z "$(git status --porcelain)"
existing=$(git rev-parse --verify HEAD)
candidate=FULL_CANDIDATE_COMMIT_SHA
config=.#nixosConfigurations.maestro.config
nix_eval=(nix eval --accept-flake-config --no-write-lock-file --raw)
system_state=$("${nix_eval[@]}" "${config}.system.stateVersion")
home_state=$("${nix_eval[@]}" "${config}.home-manager.users.maestro.home.stateVersion")
git fetch --no-tags origin "$candidate"
test "$(git rev-parse FETCH_HEAD)" = "$candidate"
git switch -c qualify-26.11
if ! git merge --no-ff --no-commit "$candidate"; then
  test "$(git rev-parse --verify MERGE_HEAD)" = "$candidate"
  printf 'Resolve and stage the merge conflicts before continuing.\n'
fi
```

Resolve any merge conflicts and review the result against `$existing`,
including when Git reports no conflicts.
Preserve the generated `host/hardware-configuration.nix`, menu overrides, and
operator policy in `host/settings.nix`, including management networks, SSH keys,
and any configured XO overrides. Keep the appliance's existing
`system.stateVersion` and verify Home Manager's `home.stateVersion` as well.
An appliance using v3.2.0's default keeps `26.05` for both compatibility values
while running NixOS 26.11. Stage the resolved policy files and verify both
evaluated values before committing the host merge.

```bash
test "$(git rev-parse --verify MERGE_HEAD)" = "$candidate"
git diff --quiet "$existing" -- host/hardware-configuration.nix host/menu.nix
test "$("${nix_eval[@]}" "${config}.system.stateVersion")" = "$system_state"
test "$("${nix_eval[@]}" "${config}.home-manager.users.maestro.home.stateVersion")" = "$home_state"
git diff --cached --check
git commit -m "Integrate Maestro candidate $candidate"
```

Record both the upstream candidate SHA and the resulting host merge SHA. Run the
candidate CLI from the merged checkout so the deferred update uses the new
staging behavior even on the old generation.

```bash
old_system=$(readlink -e /run/current-system)
test "$(readlink -e /nix/var/nix/profiles/system)" = "$old_system"
MAESTRO_SYSTEM_ROOT="$PWD" nix run --accept-flake-config --no-write-lock-file \
  .#maestroctl -- boot
staged_system=$(readlink -e /nix/var/nix/profiles/system)
test "$staged_system" != "$old_system"
test "$(readlink -e /run/current-system)" = "$old_system"
printf 'Running closure: %s\nStaged closure: %s\n' "$old_system" "$staged_system"
```

Record the boot ID from `/proc/sys/kernel/random/boot_id` and the staged closure
before rebooting. After reboot, verify that the boot ID changed and
`/run/current-system` resolves to the exact staged closure. Check the NixOS
version, SSH access on the management networks, the Xen guest agent, XO HTTPS
and login, the expected pool inventory, and XO and Valkey state. Run a test
backup, a restore, and a VHD file restore through the appliance's configured
lab remotes. Where IPv4 and IPv6 are in use, check new connections from
allowed and denied clients as described in the
[hardening guide](hardening.md).

Exercise the old generation from the XCP-ng boot menu on the lab copy. Check
that it restores management access and can read XO state before enabling any
jobs. If the previous XO version cannot read the upgraded state, restore the
matching VM backup or restore the XO configuration into a compatible appliance.
Rehearse that recovery on the isolated copy and verify access, inventory, and
job configuration after restoring. Keep the previous boot generation and
backup available throughout the rehearsal.

After the lab passes for the exact candidate, upgrade one backed-up canary
using the same procedure. Observe one normal backup cycle and verify a restore
before expanding deployment. Hold the rollout and recover the canary if access,
boot, state, backup, or restore checks fail.

## Inspect logs

Follow Xen Orchestra and Valkey together:

```bash
maestroctl xo logs
```

Inspect an individual system service with `journalctl`, for example:

```bash
journalctl -u xo-server.service -b
journalctl -u xen-guest-agent.service -b
```

## Save repository changes

```bash
maestroctl diff
maestroctl commit "Describe the appliance change"
maestroctl history
```

## Storage cleanup

Automatic Nix garbage collection runs weekly and removes unreachable paths
older than 30 days. The console also provides manual cleanup.

Manual cleanup can remove generations that would otherwise be available for a
rollback. Check the generation list first:

```bash
maestroctl generations list
```

[Back to documentation](index.md)
