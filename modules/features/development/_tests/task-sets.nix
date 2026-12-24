{lib}: let
  modules = import ../_lib/task-modules.nix;
  # Only exercise the local task options. Do not instantiate packages or
  # evaluate a second copy of the developer shell or application flake.
  evaluate = definitions:
    (lib.evalModules {
      specialArgs.pkgs = {};
      modules =
        [
          {
            options = {
              tasks = lib.mkOption {type = lib.types.attrsOf lib.types.attrs;};
              packages = lib.mkOption {type = lib.types.raw;};
              cachix.pull = lib.mkOption {type = lib.types.raw;};
            };
          }
        ]
        ++ definitions;
    }).config.tasks;
  # Match the scalar and replacement-list overrides emitted by devenv.
  scoped = job:
    evaluate [
      ../_lib/devenv.nix
      {
        maestroTaskSet = lib.mkForce job;
        packages = lib.mkForce [];
      }
    ];
  all = evaluate modules.all;
  forJob = job: _: let
    tasks = scoped job;
    names = builtins.attrNames tasks;
    unchanged = name:
      tasks.${name}
      == all.${name}
      && builtins.all (dependency: builtins.hasAttr dependency tasks)
      ((tasks.${name}.after or []) ++ (tasks.${name}.before or []));
  in
    assert builtins.all unchanged names;
    assert builtins.length names < builtins.length (builtins.attrNames all); names;
in
  assert evaluate [../_lib/devenv.nix] == all;
  assert scoped "signing" == all;
  assert scoped "../unknown" == all; {
    full = builtins.attrNames all;
    jobs = builtins.mapAttrs forJob modules.jobs;
  }
