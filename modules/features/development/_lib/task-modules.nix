let
  graph = ../../../ci/graph/_lib/tasks.nix;
  installer = ../../installer/_lib/tasks.nix;
  appliance = ../../appliance/_lib/tasks.nix;
  inventory = ../../../ci/inventory/_lib/tasks.nix;
  authority = ../../../ci/authority/_lib/tasks.nix;
  security = ../../../ci/security/_lib/tasks.nix;
  checks = ../../../ci/checks/_lib/tasks.nix;
in {
  all = [
    graph
    installer
    appliance
    inventory
    ./tasks.nix
    authority
    security
    ../../../release/publication/_lib/tasks.nix
    checks
    ../../xcp-ng/template/_lib/tasks.nix
  ];

  # Keep the same shell across all steps in a job. No task, dependency or
  # command is redefined here. Signing always uses the complete set.
  jobs = {
    preflight = [checks];
    route = [graph];
    audit = [graph checks];
    qualification = [graph installer appliance inventory authority security];
    security = [graph security];
    verdict = [graph checks];
  };
}
