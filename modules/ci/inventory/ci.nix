{...}: {
  maestro.ci.targets = {
    packages-x86_64-linux-sbomnix = {
      owner = "ci/inventory";
      attribute = "packages.x86_64-linux.sbomnix";
      name = "sbomnix";
      phases = ["evidence" "publish"];
      order = {
        evidence = 1;
        publish = 1;
      };
      dependencies = [];
      requirements = ["deterministic"];
    };
  };
}
