{...}: {
  den.aspects.platform.nixos = {
    key = "modules/features/platform/nix/nixos";
    imports = [
      (
        # SPDX-License-Identifier: Apache-2.0
        {
          inputs,
          lib,
          pkgs,
          ...
        }: let
          # Retain the official output for cache preflight/provenance; the installed
          # runtime below is rebuilt from the same source with appliance dependencies.
          determinateSource = inputs.determinate.inputs.nix;
          upstreamDeterminateNix = determinateSource.packages.${pkgs.stdenv.hostPlatform.system}.default;
          # Use the upstream public source-build interface with patched appliance
          # dependencies. This rebuilds the actual linked runtime, including Nix's
          # libarchive/OpenSSL consumers; changing a CLI package would not do that.
          determinateComponents =
            (determinateSource.lib.makeComponents {
              # Match Nixpkgs' Nix dependency selection for scoped IPv6 URLs.
              # https://github.com/NixOS/nix/issues/16180
              pkgs = pkgs.extend (_: prev: {boost = prev.boost189;});
            }).overrideScope (_: prev: {
              # The Nixpkgs Cargo hook requires system zstd. Retain
              # Determinate's Wasmtime source and evaluator-specific patch.
              wasmtime = (pkgs.callPackage "${determinateSource}/packaging/wasmtime.nix" {}).overrideAttrs (old: {
                nativeBuildInputs = (old.nativeBuildInputs or []) ++ [pkgs.pkg-config];
                buildInputs = (old.buildInputs or []) ++ [pkgs.zstd];
              });
              # Keep Meson's output separate from libstore's build/ sources.
              nix-store = prev.nix-store.overrideAttrs (_: {mesonBuildDir = "meson-build";});
              # Keep exception forwarding working for consumers that load
              # libnixutil transitively, after the C++ runtime.
              nix-util = prev.nix-util.overrideAttrs (old: {
                postPatch =
                  (old.postPatch or "")
                  + ''
                    # The unpack hook only makes src/libutil writable.
                    chmod u+w ../../nix-meson-build-support/common/cxa-throw{,/interpose-cxa-throw.cc}
                    patch --fuzz=0 -d ../.. -p1 < ${./_source/determinate-cxa-throw.patch}
                  '';
              });
            });
          patchedDeterminateNix = determinateComponents.nix-everything;
          determinateNix = pkgs.symlinkJoin {
            name = "determinate-nix-${upstreamDeterminateNix.version}";
            # This exact wrapper and its patched runtime are signed cache roots.
            # symlinkJoin otherwise forces a local realization on every runner.
            allowSubstitutes = true;
            preferLocalBuild = false;
            paths = [patchedDeterminateNix.out];
            passthru = {
              upstream = upstreamDeterminateNix;
              patched = patchedDeterminateNix;
              inherit (upstreamDeterminateNix) pname version;
            };
            meta =
              (upstreamDeterminateNix.meta or {})
              // {
                outputsToInstall = ["out"];
              };
          };
        in {
          imports = [inputs.determinate.nixosModules.default];

          nix = {
            package = lib.mkForce determinateNix;
            settings = {
              extra-substituters = [
                "https://install.determinate.systems"
                "https://maestro.cachix.org"
                "https://xen-orchestra-ce.cachix.org"
                "https://devenv.cachix.org"
                "https://nix-community.cachix.org"
              ];
              extra-trusted-public-keys = [
                "cache.flakehub.com-3:hJuILl5sVK4iKm86JzgdXW12Y2Hwd5G07qKtHTOcDCM="
                "maestro.cachix.org-1:fGFZFVwe2ZHEBENWZLHVzERZrz2c50ru+g0UewH68I0="
                "xen-orchestra-ce.cachix.org-1:WAOajkFLXWTaFiwMbLidlGa5kWB7Icu29eJnYbeMG7E="
                "devenv.cachix.org-1:w1cLUi8dv3hnoSPGAuibQv+f9TZLr6cv/Hm9XgU50cw="
                "nix-community.cachix.org-1:mB9FSh9qf2dCimDSUo8Zy7bkq5CX+/rkCWyvRCYg3Fs="
              ];
              trusted-users = [
                "root"
                "@wheel"
              ];
            };
            gc = {
              automatic = true;
              dates = "weekly";
              options = "--delete-older-than 30d";
            };
          };
        }
      )
    ];
  };
}
