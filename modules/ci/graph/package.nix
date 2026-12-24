{...}: {
  perSystem = {
    pkgs,
    lib,
    ciNix,
    config,
    ...
  }: let
    graphSource = lib.fileset.toSource {
      root = ./_source;
      fileset = lib.fileset.unions [./_source/graph.py ./_source/bindings.py];
    };
  in {
    packages = {
      maestro-ci-graph = pkgs.writeShellApplication {
        name = "maestro-ci-graph";
        runtimeInputs = [pkgs.python3 pkgs.git];
        text = ''
          export PYTHONDONTWRITEBYTECODE=1
          exec python3 ${graphSource}/graph.py "$@"
        '';
      };
      maestro-ci-graph-plan = pkgs.writeShellApplication {
        name = "maestro-ci-graph-plan";
        runtimeInputs = [pkgs.coreutils pkgs.diffutils pkgs.git pkgs.gnutar pkgs.jq ciNix config.packages.maestro-ci-route config.packages.maestro-ci-audit-reuse];
        text = ''
          export PATH=${lib.makeBinPath [pkgs.python3]}:"$PATH"
          maestro-ci-graph() { python3 ${graphSource}/graph.py "$@"; }
          ${builtins.readFile ./_source/plan.sh}
        '';
      };
    };
    checks.ci-graph-fixtures =
      pkgs.runCommandLocal "maestro-ci-graph-fixtures" {
        allowSubstitutes = true;
        nativeBuildInputs = [pkgs.python3 pkgs.bash pkgs.coreutils pkgs.jq pkgs.git pkgs.gnutar pkgs.diffutils pkgs.yq-go pkgs.time];
        source = lib.fileset.toSource {
          root = ./.;
          fileset = lib.fileset.unions [
            ./_source/bindings.py
            ./_source/graph.py
            ./_source/plan.sh
            ./_source/route-plan.sh
            ./_source/result.py
            ./_source/transfer.py
            ./_source/summary.py
            ./_source/comparison.py
            ./_source/equivalence.py
            ./_tests/test_graph.py
            ./_tests/test_plan.py
            ./_tests/test_results.py
            ./_tests/test_inventory_scan.py
            ./_tests/test_boot_downloads.py
            ./_tests/test_local_boot_handoff.py
            ./_tests/test_queue_timeouts.py
            ./_tests/test_verdict.py
            ./_tests/test_signing.py
            ./_tests/test_summary.py
            ./_tests/test_comparison.py
            ./_tests/test_equivalence_identity.py
          ];
        };
      } ''
        export PYTHONDONTWRITEBYTECODE=1
        export MAESTRO_VERDICT_SOURCE=${../checks/_source/verdict.sh}
        export MAESTRO_SIGNER_SOURCE=${../../features/installer/_source/sign-check.sh}
        export MAESTRO_CI_WORKFLOW=${../../../.github/workflows/ci.yml}
        export MAESTRO_QUEUE_SECRET_WORKFLOW=${../../../.github/workflows/repository-secret-scan.yml}
        export MAESTRO_QUEUE_CODEQL_WORKFLOW=${../../../.github/workflows/codeql.yml}
        export MAESTRO_QUEUE_AUTHORITY_WORKFLOW=${../../../.github/workflows/decision-authority.yml}
        export MAESTRO_QUEUE_RULESET=${../authority/_source/github/main-ruleset.json}
        export MAESTRO_BOOT_EVIDENCE_SOURCE=${../../features/installer/_source/boot-evidence.py}
        export MAESTRO_INVENTORY_VERIFIER_SOURCE=${../../features/installer/_source/verify-inventory.sh}
        export MAESTRO_BOOT_COMMAND_SOURCE=${../../features/installer/_source/boot-media.sh}
        export MAESTRO_LOCAL_BOOT_RESULT_SOURCE=${../../features/installer/_source/verify-local-boot-result.py}
        export MAESTRO_DISTRIBUTION_CACHE_SOURCE=${./_source/distribution-cache.py}
        export MAESTRO_DECISION_CORE=${../authority/_source/decisions}
        export MAESTRO_TEST_MEASUREMENT_SOURCE=${../checks/_source/measure-phase.sh}
        export MAESTRO_ASSEMBLY_SOURCE=${../inventory/_source/assets.sh}
        export MAESTRO_TEST_SCANNER_SOURCE=${../security/_source/security-scan.sh}
        python3 -m unittest discover -s "$source/_tests" -p 'test_*.py'
        ${lib.getExe config.packages.maestro-ci-job-transfer} --help >/dev/null
        touch "$out"
      '';
  };
}
