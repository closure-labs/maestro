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
  cacheConfig,
}: let
  inherit (common) mkCommand commonInputs spdxSchema boundedGh publicCacheWorker validatePlan classifyPaths;
in {
  preflight = pkgs.writeShellApplication {
    name = "maestro-ci-preflight";
    runtimeInputs = [ciNix];
    text = ''
      cd "''${MAESTRO_SYSTEM_ROOT:-$PWD}"
      exec nix build --accept-flake-config --no-write-lock-file --no-link --print-build-logs \
        .#checks.x86_64-linux.workflow-policy .#checks.x86_64-linux.shell-lint
    '';
  };
  flake-validation = mkCommand {
    name = "flake-validation";
    prefix = ''
      export MAESTRO_FLAKE_CACHE_URLS=${pkgs.lib.escapeShellArg (pkgs.lib.concatStringsSep " " cacheConfig.extra-substituters)}
      export MAESTRO_FLAKE_CACHE_KEYS=${pkgs.lib.escapeShellArg (pkgs.lib.concatStringsSep " " cacheConfig.extra-trusted-public-keys)}
    '';
    runtimeInputs = [ciNix];
    source = ../_source/flake-validation.sh;
  };
  cache-validation = mkCommand {
    name = "cache-validation";
    prefix = ''
      MAESTRO_CI_PLAN_CONTRACT=${../../graph/_lib/plans.json}
      export MAESTRO_CI_PLAN_CONTRACT
    '';
    runtimeInputs = commonInputs ++ [pkgs.cachix commands.decision-publication commands.decision-handoff];
    source = ../_source/cache-validation.sh;
  };
  audit-reuse = pkgs.writeShellApplication {
    name = "maestro-ci-audit-reuse";
    runtimeInputs = [pkgs.python3 pkgs.git boundedGh];
    text = ''
      export PYTHONDONTWRITEBYTECODE=1
      exec python3 ${../_source/audit-reuse.py}
    '';
  };
  repository-audit = mkCommand {
    name = "repository-audit";
    runtimeInputs = commonInputs ++ [planRunner commands.security-inventory-preflight commands.audit-reuse];
    source = ../_source/repository-audit.sh;
  };
  verdict = mkCommand {
    name = "verdict";
    runtimeInputs = with pkgs; [
      bash
      coreutils
      jq
    ];
    source = ../_source/verdict.sh;
  };
}
