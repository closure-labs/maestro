{
  pkgs,
  lib,
  devenv,
}: let
  # A substituted runtime closure excludes build-time sources. Materialize
  # literal patches through the outer evaluator before the native evaluator.
  sourcePatches = builtins.filter builtins.isPath (pkgs.coreutils.patches or []);
  jobs = builtins.attrNames (import ./task-modules.nix).jobs;
  xo = (builtins.fromJSON (builtins.readFile ../../../../.tack/pins.lock.json)).xo-nixpkg or {};
  publicArchive =
    (xo.public or false)
    && (xo.type or null) == "github"
    && (xo.host or "github.com") == "github.com"
    && (xo.owner or null) == "closure-labs"
    && (xo.repo or null) == "xo-nixpkg"
    && builtins.match "[0-9a-f]{40}" (xo.rev or "") != null
    && builtins.match "sha256-[A-Za-z0-9+/]{43}=" (xo.narHash or "") != null;
in
  pkgs.writeShellApplication {
    name = "devenv";
    runtimeInputs = [pkgs.coreutils];
    text = ''
      ${lib.concatMapStringsSep "\n" (patch: "test -r ${lib.escapeShellArg "${patch}"}") sourcePatches}
      prefetch=
      if [[ ''${GITHUB_ACTIONS:-} == true && ''${GITHUB_REPOSITORY:-} == closure-labs/maestro &&
            ''${GITHUB_REF:-} == refs/* &&
            ''${GITHUB_WORKFLOW_REF:-} == "closure-labs/maestro/.github/workflows/ci.yml@''${GITHUB_REF:-}" &&
            ''${GITHUB_EVENT_NAME:-} =~ ^(pull_request|merge_group|push|schedule|workflow_dispatch)$ &&
            ''${1:-} == tasks && ''${2:-} == run ]]; then
        ${lib.optionalString publicArchive ''
        # Populate fetchTarball's fixed-output path during native devenv startup.
        # Tack still owns evaluation and verifies the pin on every fallback.
        if [[ ''${GITHUB_JOB:-} == qualification && $# == 8 &&
              $3 == --mode && $4 == single && $5 == --option && $6 == 'packages:pkgs!' &&
              -z $7 && $8 == ci:build:appliance &&
              ''${MAESTRO_CI_NIX_BIN:-} == /* && -x $MAESTRO_CI_NIX_BIN ]]; then
          echo 'Maestro XO source prefetch started' >&2
          timeout --kill-after=1s 8s env -i HOME="$HOME" NIX_USER_CONF_FILES=/dev/null \
            "$MAESTRO_CI_NIX_BIN" --extra-experimental-features nix-command \
            --option substituters https://cache.nixos.org/ --option netrc-file /dev/null --option access-tokens "" \
            store prefetch-file --unpack --name source --expected-hash ${lib.escapeShellArg xo.narHash} \
            'https://github.com/closure-labs/xo-nixpkg/archive/${xo.rev}.tar.gz' </dev/null >&2 &
          prefetch=$!
          reap_prefetch() {
            if [[ $(jobs -pr) == "$prefetch" ]]; then
              kill "$prefetch" 2>/dev/null || true
            fi
            wait "$prefetch" 2>/dev/null || true
          }
          trap reap_prefetch EXIT
        fi
      ''}
        case ''${GITHUB_JOB:-} in
          ${lib.concatMapStringsSep "|" lib.escapeShellArg jobs})
            set -- tasks run --option maestroTaskSet:string "$GITHUB_JOB" "''${@:3}"
            ;;
        esac
      fi
      if [[ -n $prefetch ]]; then
        ${lib.getExe devenv} "$@"
      else
        exec ${lib.getExe devenv} "$@"
      fi
    '';
  }
