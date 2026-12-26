{
  inputs,
  lib,
  ...
}: {
  perSystem = {
    pkgs,
    system,
    maestroCi,
    ...
  }: let
    packages = inputs.self.packages.${system};
    appliance = inputs.self.nixosConfigurations.maestro.config;
  in {
    checks = {
      ci-plan-contract = let
        plans = inputs.self.lib.ciPlans.${system};
        qualificationInputs = inputs.self.lib.ciQualificationInputs.${system};
        inventoryRoots = lib.sort builtins.lessThan (lib.unique (lib.concatMap
          (target: builtins.attrValues target.outputs)
          inputs.self.lib.ciGraph.${system}.transport.inventory));
        authenticatedRoots = lib.sort builtins.lessThan (lib.unique maestroCi.distributionRoots);
        installerRoots = lib.sort builtins.lessThan (lib.unique (lib.concatMap
          (target: builtins.attrValues target.outputs)
          inputs.self.lib.ciGraph.${system}.transport.installer));
        attributedInstallerRoots =
          lib.sort builtins.lessThan (lib.unique
            ([packages.installer-iso.outPath] ++ builtins.attrValues packages.distribution-inventory.qualification.roots));
        unsupportedInstaller = initrd:
          builtins.tryEval (import ../../features/installer/_lib/qualification.nix {
            inherit lib;
            installerIso = null;
            installerSystem = {
              inherit pkgs;
              config = {
                boot = {inherit initrd;};
                specialisation = {};
              };
            };
          });
      in
        assert !(unsupportedInstaller {
          enable = false;
          prepend = [];
        }).success;
        assert !(unsupportedInstaller {
          enable = true;
          prepend = ["unattributed-archive"];
        }).success;
        assert lib.assertMsg
        ((lib.mapAttrs (_: plan: {inherit (plan) name targets;}) plans)
          == builtins.fromJSON (builtins.readFile ./_lib/plans.json))
        "Generated native plan data is stale; run ci:graph:write-plans";
        assert lib.assertMsg (inventoryRoots == authenticatedRoots)
        "Transport roots must match the default outputs covered by authenticated native inventory";
        assert lib.assertMsg (installerRoots == attributedInstallerRoots)
        "Installer transport must carry the exact image and every attributed content origin";
        assert lib.assertMsg
        (!(builtins.any (target: target.attribute == "packages.x86_64-linux.distribution-inventory")
          inputs.self.lib.ciGraph.${system}.transport.appliance))
        "Installer inventory must not be realized by the appliance transport";
        assert builtins.length plans.publish.targets == 9;
        assert appliance.nix.package.outPath != appliance.nix.package.upstream.outPath;
        assert appliance.nix.package.allowSubstitutes && !appliance.nix.package.preferLocalBuild;
        assert appliance.maestro.xo.internal.fileRestorePackage.allowSubstitutes;
        assert builtins.elem appliance.nix.package.outPath authenticatedRoots;
        assert builtins.elem appliance.maestro.xo.internal.fileRestorePackage.outPath authenticatedRoots;
        assert builtins.attrNames inputs.self.nixosConfigurations == ["maestro"];
        assert packages.distribution-inventory.qualification.system != appliance.system.build.toplevel.outPath;
        assert builtins.all (binding: builtins.elem binding.root (builtins.attrValues packages.distribution-inventory.qualification.roots)) packages.distribution-inventory.qualification.bindings;
        assert inputs.self.lib.ciApplianceAdmission.${system}.determinate == appliance.nix.package.upstream.outPath;
        assert inputs.self.lib.ciApplianceAdmission.${system}.xo == packages.xen-orchestra-ce.outPath;
        assert qualificationInputs.evidence.toplevel == inputs.self.nixosConfigurations.maestro.config.system.build.toplevel.outPath;
        assert qualificationInputs.media.dependencies.installerIso == packages.installer-iso.outPath;
        assert qualificationInputs.media.derivations.installerIso == packages.installer-iso.drvPath;
        assert qualificationInputs.media.derivations.applianceToplevel == appliance.system.build.toplevel.drvPath;
        assert qualificationInputs.evidence.derivations.distribution == packages.distribution-inventory.drvPath;
        assert qualificationInputs.evidence.derivations.toplevel == appliance.system.build.toplevel.drvPath;
        assert !(qualificationInputs.media ? source);
          pkgs.runCommandLocal "maestro-ci-plan-contract" {
            allowSubstitutes = true;
            nativeBuildInputs = [pkgs.jq];
          } ''
            printf '%s\n' ${lib.escapeShellArg (builtins.toJSON plans)} > plans.json
            jq -e '
              (.validation.schemaVersion == 2) and
              (.validation.name == "maestro-validation") and
              (.validation.targets | length == 20) and
              (.media.schemaVersion == 2) and
              (.media.name == "maestro-media-qualification") and
              (.media.targets | length == 1) and
              (.evidence.schemaVersion == 2) and
              (.evidence.name == "maestro-evidence-qualification") and
              (.evidence.targets | map(.name) == ["toplevel", "sbomnix", "xen-orchestra-ce", "xen-orchestra-supply-protector"]) and
              (.publish.schemaVersion == 2) and
              (.publish.name == "maestro-publish") and
              (.publish.targets | length == 9)
            ' plans.json >/dev/null
            test -e ${inputs.self.checks.${system}.check-flake-file}
            test -e ${inputs.self.checks.${system}.ci-graph-fixtures}
            # The scanner tests produce a marker. Require it in the audit
            # alongside the other fixtures, keeping it out of the appliance.
            test -e ${inputs.self.checks.${system}.sbomnix-runtime}
            touch "$out"
          '';

      qualification-input-fixtures =
        pkgs.runCommandLocal "maestro-qualification-input-fixtures" {
          allowSubstitutes = true;
          nativeBuildInputs = [pkgs.bash pkgs.coreutils pkgs.gnused pkgs.jq];
          source = lib.fileset.toSource {
            root = ./.;
            fileset = ./_tests/qualification-inputs.sh;
          };
        } ''
          export MAESTRO_CI_QUALIFICATION_INPUTS=${lib.getExe packages.maestro-ci-qualification-inputs}
          bash "$source/_tests/qualification-inputs.sh"
          touch "$out"
        '';
    };
  };
}
