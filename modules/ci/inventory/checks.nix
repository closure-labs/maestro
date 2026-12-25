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
      pkgs.findutils
      pkgs.git
      pkgs.gnugrep
      pkgs.gnused
      pkgs.jq
    ];
  in {
    checks = {
      sbomnix-runtime =
        pkgs.runCommandLocal "maestro-sbomnix-runtime" {
          allowSubstitutes = true;
          nativeBuildInputs = fixtureInputs;
        } ''
          export MAESTRO_SBOMNIX=${lib.getExe packages.sbomnix}
          bash ${../checks/_tests/sbomnix-runtime.sh}
          bash ${../checks/_tests/sbomnix-lock-root.sh}
          MAESTRO_BATCH_SOURCE=${packages.sbomnix}/${pkgs.python3.sitePackages}/sbomnix/deriver_batch.py \
            ${pkgs.python3}/bin/python3 -I -B ${./_tests/test_deriver_batch.py}
          ${pkgs.python3}/bin/python3 -I -B ${./_tests/test_scanner_inventory.py} \
            "${packages.sbomnix}/${pkgs.python3.sitePackages}:${pkgs.python3.pkgs.makePythonPath packages.sbomnix.propagatedBuildInputs}"
          MAESTRO_PROFILE_CLIENT=${./_source/profile-client.py} \
            ${pkgs.python3}/bin/python3 -I -B ${./_tests/test_inventory_profile.py}
          touch "$out"
        '';
    };
  };
}
