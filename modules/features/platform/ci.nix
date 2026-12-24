{...}: {
  maestro.ci.targets = {
    nixosConfigurations-maestro-config-nix-package = {
      owner = "features/platform";
      attribute = "nixosConfigurations.maestro.config.nix.package";
      name = "maestro-determinate-nix";
      phases = ["publish"];
      order.publish = 7;
    };
  };
}
