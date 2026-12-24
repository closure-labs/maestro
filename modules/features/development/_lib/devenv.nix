{
  pkgs,
  lib,
  config,
  ...
}: let
  modules = import ./task-modules.nix;
  selected = modules.jobs.${config.maestroTaskSet} or modules.all;
in {
  # Native devenv evaluates in pure mode. The launcher supplies a fixed job
  # name through its typed CLI, never a path or an environment lookup.
  options.maestroTaskSet = lib.mkOption {
    type = lib.types.str;
    default = "";
    internal = true;
  };

  config = {
    tasks = lib.mkMerge (map (file: (import file {}).tasks) selected);
    packages = import ./packages.nix {inherit pkgs;};

    # Public pulls need no credentials. Publication remains an explicit task.
    cachix.pull = [
      "maestro"
      "xen-orchestra-ce"
      "nix-community"
    ];
  };
}
