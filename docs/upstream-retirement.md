# Reviewing Determinate Nix workarounds

The [organization registry](https://github.com/closure-labs/.github/blob/main/registry.toml)
tracks upstream changes. The shared worker supplies a public `WATCH_ID` and
read-only GitHub access to a disposable checkout. The Maestro entry point is
the declared `ci:upstream` task. Run it only in hosted CI because it can
build the appliance's installed Nix package.

```sh
WATCH_ID=maestro-boost nix run --accept-flake-config .#devenv -- tasks run --mode single --option 'packages:pkgs!' '' ci:upstream
```

Each recipe checks the exact block before editing. The worker never updates
inputs or locks. A clean result needs no PR. A changed result must build the
appliance Nix wrapper and preserve a scoped IPv6 URL through its own flake
parser. Failed checks restore the edited files.

- `maestro-boost` waits for DeterminateSystems/nix-src issue 875, Nixpkgs PR
  601518 and a default Boost of at least 1.93. It removes only the local
  Boost 1.89 selection.
- `maestro-build` retries after the Determinate source or Nixpkgs pin changes.
  The candidate drops both the Wasmtime system-zstd adaptation and the
  separate Meson build directory. The installed package includes the
  upstream component tests.
- `maestro-cxa` retries after the Determinate source changes. Preflight then
  compiles and probes the unmodified exception interposer from that pin.
  The worker also finds the actual libnixutil loaded by the candidate CLI,
  loads libstdc++ first and verifies a thrown runtime error reaches its
  handler intact. The draft removes the patch and replaces its applicability
  check with the source-level regression test.

During the seven-day organization shadow period, compare the results with
existing CI and lock-update runs. Keep lock updates, XO intake, security
review and publication workflows independent. After cutover, only the
Decider App may open a draft. Normal CI, review and publication rules apply.

Run `python3 -B .github/upstream/test_prepare.py` locally for offline fixtures.
They exercise disposable source copies and never build an appliance.
