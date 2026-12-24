{
  pkgs,
  lib,
  devenv,
}: let
  # A substituted runtime closure excludes build-time sources. Materialize
  # literal patches through the outer evaluator before the native evaluator.
  sourcePatches = builtins.filter builtins.isPath (pkgs.coreutils.patches or []);
  jobs = builtins.attrNames (import ./task-modules.nix).jobs;
in
  pkgs.writeShellApplication {
    name = "devenv";
    runtimeInputs = [pkgs.coreutils];
    text = ''
      ${lib.concatMapStringsSep "\n" (patch: "test -r ${lib.escapeShellArg "${patch}"}") sourcePatches}
      if [[ ''${GITHUB_ACTIONS:-} == true && ''${GITHUB_REPOSITORY:-} == closure-labs/maestro &&
            ''${GITHUB_REF:-} == refs/* &&
            ''${GITHUB_WORKFLOW_REF:-} == "closure-labs/maestro/.github/workflows/ci.yml@''${GITHUB_REF:-}" &&
            ''${GITHUB_EVENT_NAME:-} =~ ^(pull_request|merge_group|push|schedule|workflow_dispatch)$ &&
            ''${1:-} == tasks && ''${2:-} == run ]]; then
        case ''${GITHUB_JOB:-} in
          ${lib.concatMapStringsSep "|" lib.escapeShellArg jobs})
            set -- tasks run --option maestroTaskSet:string "$GITHUB_JOB" "''${@:3}"
            ;;
        esac
      fi
      exec ${lib.getExe devenv} "$@"
    '';
  }
