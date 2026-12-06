{
  inputs,
  lib,
  ...
}: {
  perSystem = {
    pkgs,
    system,
    ...
  }: let
    packages = inputs.self.packages.${system};
    fixtureInputs = [
      pkgs.bash
      pkgs.coreutils
      pkgs.diffutils
      pkgs.findutils
      pkgs.git
      pkgs.gnugrep
      pkgs.gnused
      pkgs.jq
      pkgs.openssl
    ];
    mkSourceCheck = import ../../../ci/checks/_lib/source-check.nix {inherit pkgs lib inputs packages fixtureInputs;};
  in {
    checks = {
      packer-policy = mkSourceCheck {
        name = "packer-policy";
        exportCommands = false;
        source = lib.fileset.toSource {
          root = ../../../..;
          fileset = lib.fileset.unions [./_source ./_tests/tls-identity.sh ../../xo/_source/autocert.sh];
        };
        command = ''
          ${lib.getExe packages.maestro-ci-packer-validate}
          bash ./modules/features/xcp-ng/template/_tests/tls-identity.sh
        '';
      };
    };
  };
}
