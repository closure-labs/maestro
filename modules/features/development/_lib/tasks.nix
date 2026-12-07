{...}: let
  inherit (import ./task-helpers.nix {}) withFlake runFlakePackage;
in {
  tasks = {
    "flake:write".exec = runFlakePackage "write-flake" "";
    "ci:codeql:rust-toolchain".exec = runFlakePackage "maestro-ci-codeql-rust-toolchain" "";
    "automation:fix-hashes".exec = runFlakePackage "maestro-ci-fix-hashes" "";
    "automation:update-locks".exec = runFlakePackage "maestro-ci-update-locks" "";
    "automation:validate-locks".exec = runFlakePackage "maestro-ci-lock-validate" "";
    "automation:open-lock-update-pr".exec =
      runFlakePackage "maestro-ci-open-update-pr" "flake.lock devenv.lock";
    "automation:validate-staged-pr".exec = runFlakePackage "maestro-ci-open-staged-pr" "validate";
    "automation:open-staged-pr".exec = runFlakePackage "maestro-ci-open-staged-pr" "publish";
    "automation:prepare-xo-intake".exec = runFlakePackage "maestro-ci-prepare-xo-intake" "";
    "automation:open-xo-intake-pr".exec =
      runFlakePackage "maestro-ci-open-update-pr" ".tack/pins.lock.json modules/ci/security/_source/xo-handoff.json";
  };
}
