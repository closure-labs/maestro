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
  native-public-probe = mkCommand {
    name = "native-public-probe";
    prefix = import ./native-context.nix {inherit publicCacheWorker;};
    runtimeInputs = commonInputs ++ [pkgs.python3];
    source = ../_source/native-public-probe.sh;
  };
  native-refresh = mkCommand {
    name = "native-refresh";
    prefix = import ./native-context.nix {inherit publicCacheWorker;};
    runtimeInputs = commonInputs ++ [pkgs.python3 commands.security-scan];
    source = ../_source/native-refresh.sh;
  };
  native-publication = mkCommand {
    name = "native-publication";
    prefix = import ./native-context.nix {inherit publicCacheWorker;};
    runtimeInputs = commonInputs ++ [pkgs.python3 pkgs.cachix pkgs.curl commands.release-attestations];
    source = ../_source/native-publication.sh;
  };
  native-prepare = mkCommand {
    name = "native-prepare";
    prefix = ''
      export PYTHONDONTWRITEBYTECODE=1
      export MAESTRO_DECISION_CORE=${../../authority/_source/decisions}
      export MAESTRO_SECURITY_NATIVE_CHECK_SOURCE=${../_source/security-native-check.py}
      export MAESTRO_NATIVE_PREPARE_POLICY=${../../authority/_source/decision-policy.json}
      export MAESTRO_NATIVE_PREPARE_SOURCE=${../_source/native-prepare.py}
    '';
    runtimeInputs = commonInputs ++ [pkgs.python3];
    source = ../_source/native-prepare.sh;
  };
  security-native-check = mkCommand {
    name = "security-native-check";
    prefix = ''
      MAESTRO_DECISION_CORE=${../../authority/_source/decisions}
      MAESTRO_SECURITY_NATIVE_CHECK_SOURCE=${../_source/security-native-check.py}
      export MAESTRO_DECISION_CORE MAESTRO_SECURITY_NATIVE_CHECK_SOURCE
    '';
    # The verifier reads local evidence and policy with the Python standard library.
    runtimeInputs = [pkgs.python3];
    source = ../_source/security-native-check.sh;
  };
  source-security = mkCommand {
    name = "source-security";
    runtimeInputs = commonInputs ++ [pkgs.gitleaks pkgs.python3 pkgs.yq-go pkgs.curl pkgs.gnutar pkgs.gzip];
    source = ../_source/source-security.sh;
  };
  security-verdict = mkCommand {
    name = "security-verdict";
    prefix = ''
      MAESTRO_SECURITY_VERDICT_SOURCE=${../_source/security-verdict.py}
      export MAESTRO_SECURITY_VERDICT_SOURCE
    '';
    runtimeInputs = commonInputs ++ [pkgs.python3];
    source = ../_source/security-verdict.sh;
  };
  security-prefetch = mkCommand {
    name = "security-prefetch";
    prefix = ''
      export MAESTRO_GRYPE_HANDOFF_SOURCE=${../_source/grype-handoff.py}
    '';
    runtimeInputs = [pkgs.python3 pkgs.grype];
    source = ../_source/security-prefetch.sh;
  };
  security-scan = mkCommand {
    name = "security-scan";
    prefix = ''
      export MAESTRO_GRYPE_HANDOFF_SOURCE=${../_source/grype-handoff.py}
      export MAESTRO_CI_TIME=${pkgs.time}/bin/time
      ${builtins.readFile ../../checks/_source/measure-phase.sh}
      MAESTRO_SECURITY_POLICY="''${MAESTRO_SYSTEM_ROOT:-$PWD}/modules/ci/security/_source/security-policy.json"
      export MAESTRO_SECURITY_POLICY
      export MAESTRO_FINGERPRINTS_CORE=${../../authority/_source/decisions}
      MAESTRO_SECURITY_NORMALIZE_SOURCE=${../_source/security-normalize.py}
      export MAESTRO_SECURITY_NORMALIZE_SOURCE
    '';
    runtimeInputs =
      commonInputs
      ++ [
        pkgs.grype
        pkgs.cargo-audit
        commands.security-verdict
        commands.security-applicability
        (pkgs.python3.withPackages (pythonPackages: [pythonPackages.cvss]))
      ];
    source = ../_source/security-scan.sh;
  };
  security-latest = mkCommand {
    name = "security-latest";
    runtimeInputs = commonInputs ++ [commands.download-installer commands.security-scan];
    source = ../_source/security-latest.sh;
  };
  policy-drift = mkCommand {
    name = "policy-drift";
    prefix = ''
      MAESTRO_GITHUB_SECURITY_POLICY=${../../authority/_source/github/security-policy.json}
      MAESTRO_MAIN_RULESET=${../../authority/_source/github/main-ruleset.json}
      export MAESTRO_GITHUB_SECURITY_POLICY MAESTRO_MAIN_RULESET
    '';
    runtimeInputs = commonInputs;
    source = ../_source/policy-drift.sh;
  };
}
