{...}: {
  perSystem = {
    lib,
    pkgs,
    maestroCi,
    ...
  }: let
    inherit (maestroCi) commands;
  in {
    packages =
      lib.mapAttrs' (name: package: lib.nameValuePair "maestro-ci-${name}" package)
      (import ./_lib/commands.nix maestroCi)
      // {
        # Only the CI task that will scan in this job needs the scanner.
        maestro-ci-prepare-qualification = pkgs.writeShellScriptBin "maestro-ci-prepare-qualification" ''
          export MAESTRO_GRYPE_PREFETCH=${lib.getExe commands.security-prefetch}
          exec ${lib.getExe commands.qualification-restore} "$@"
        '';
      };
  };
}
