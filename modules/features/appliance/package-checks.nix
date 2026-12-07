{lib, ...}: {
  perSystem = {config, ...}: {
    checks.metadata = let
      inherit (config.packages) metadata;
      version = lib.removeSuffix "\n" (builtins.readFile ../../../VERSION);
    in
      assert lib.assertMsg (metadata.version == version) "Maestro metadata version must match VERSION"; metadata;
  };
}
