{
  pkgs,
  planRunner,
  packerXenserver,
  ciNix,
  appliance,
  lockFile,
  packageSourceRoots,
  applicabilityCommand,
  distributionRoots,
  installerQualification,
  devenv,
  commands,
  common,
}: let
  inherit (common) mkCommand commonInputs spdxSchema boundedGh publicCacheWorker validatePlan classifyPaths;
in {
  cache-doctor = mkCommand {
    name = "cache-doctor";
    prefix = ''
      export PYTHONPATH=${../../../ci/authority/_source/decisions}
      export MAESTRO_CACHE_DOCTOR_SOURCE=${../_source/cache-doctor.py}
    '';
    runtimeInputs = [pkgs.python3 devenv];
    source = ../_source/cache-doctor.sh;
  };
  codeql-rust-toolchain = let
    toolchain = pkgs.runCommand "maestro-codeql-rust-toolchain" {} ''
      mkdir -p "$out/bin" "$out/lib/rustlib/src/rust"
      ln -s ${pkgs.cargo}/bin/cargo "$out/bin/cargo"
      ln -s ${pkgs.rustc}/bin/rustc "$out/bin/rustc"
      ln -s ${pkgs.rustc}/bin/rustdoc "$out/bin/rustdoc"
      ln -s ${pkgs.rustPlatform.rustLibSrc} "$out/lib/rustlib/src/rust/library"
    '';
  in
    mkCommand {
      name = "codeql-rust-toolchain";
      prefix = ''
        MAESTRO_CODEQL_RUST_TOOLCHAIN=${toolchain}
        MAESTRO_CODEQL_RUSTUP=${pkgs.rustup}/bin/rustup
        MAESTRO_CODEQL_RUST_SRC=${pkgs.rustPlatform.rustLibSrc}
        export MAESTRO_CODEQL_RUST_TOOLCHAIN MAESTRO_CODEQL_RUSTUP MAESTRO_CODEQL_RUST_SRC
      '';
      runtimeInputs = commonInputs ++ [pkgs.rustup];
      source = ../_source/codeql-rust-toolchain.sh;
    };
  fix-hashes = mkCommand {
    name = "fix-hashes";
    runtimeInputs = commonInputs;
    source = ../_source/fix-hashes.sh;
  };
  lock-validate = mkCommand {
    name = "lock-validate";
    runtimeInputs = commonInputs;
    source = ../_source/lock-validate.sh;
  };
  open-update-pr = mkCommand {
    name = "open-update-pr";
    prefix = ''
      export MAESTRO_UPDATE_PR_POLICY=${../../../ci/authority/_source/ci-admission-policy.json}
    '';
    runtimeInputs = commonInputs;
    source = ../_source/open-update-pr.sh;
  };
  open-staged-pr = mkCommand {
    name = "open-staged-pr";
    prefix = ''
      export MAESTRO_OPEN_STAGED_PR_SOURCE=${../_source/open-staged-pr.py}
    '';
    runtimeInputs = [pkgs.python3 pkgs.gh];
    source = ../_source/open-staged-pr.sh;
  };
  prepare-xo-intake = mkCommand {
    name = "prepare-xo-intake";
    runtimeInputs = commonInputs ++ [pkgs.gnutar pkgs.diffutils commands.decision-handoff-fetch];
    source = ../_source/prepare-xo-intake.sh;
  };
  trusted-update = mkCommand {
    name = "trusted-update";
    runtimeInputs = commonInputs;
    source = ../_source/trusted-update.sh;
  };
  update-locks = mkCommand {
    name = "update-locks";
    prefix = ''
      export MAESTRO_DETERMINATE_RELEASE=${../../../../.github/actions/setup-nix/determinate-release.py}
    '';
    runtimeInputs = commonInputs ++ [pkgs.python3];
    source = ../_source/update-locks.sh;
  };
}
