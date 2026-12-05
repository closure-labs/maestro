# SPDX-License-Identifier: Apache-2.0
let
  libPath = builtins.getEnv "MAESTRO_FIXTURE_NIXPKGS_LIB";
  lib = import (
    if libPath == ""
    then <nixpkgs/lib>
    else libPath
  );
  settings = import (builtins.getEnv "MAESTRO_FIXTURE_SETTINGS") {inherit lib;};
  operator = settings.maestro.operator;
  firewall = settings.networking.firewall or {};
  accessModule = (import ../access.nix {}).den.aspects.operator.nixos;
  access = (builtins.head accessModule.imports) {
    inherit lib;
    config = {
      maestro.operator = operator;
      networking.firewall = {
        allowedTCPPorts = firewall.allowedTCPPorts or [];
        allowedTCPPortRanges = firewall.allowedTCPPortRanges or [];
      };
    };
  };
  defaults =
    (import ../../appliance/defaults.nix {
      inherit lib;
      den = {};
    }).den.default or {
    };
  nixos = lib.evalModules {
    modules = [
      {options.system.stateVersion = lib.mkOption {type = lib.types.str;};}
      (defaults.nixos or {})
      {inherit (settings) system;}
    ];
  };
  homeModule = (import ../shell/base.nix {}).den.aspects.operator.homeManager;
  homeSettings = (builtins.head homeModule.imports) {
    osConfig = {
      inherit (nixos.config) system;
      maestro.operator.username = "maestro";
    };
  };
  homeManager = lib.evalModules {
    modules = [
      {options.home.stateVersion = lib.mkOption {type = lib.types.str;};}
      (defaults.homeManager or {})
      {home.stateVersion = homeSettings.home.stateVersion;}
    ];
  };
in
  assert lib.all (rule: lib.assertMsg rule.assertion rule.message) access.config.assertions;
  assert operator.managementCIDRs == ["0.0.0.0/0" "::/0"];
  assert nixos.config.system.stateVersion == "25.11";
  assert homeManager.config.home.stateVersion == nixos.config.system.stateVersion; true
