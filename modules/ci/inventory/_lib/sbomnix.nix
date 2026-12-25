# SPDX-License-Identifier: Apache-2.0
{
  pkgs,
  ciNix,
}:
# Reject wrapper drift rather than silently using a different Nix CLI.
let
  oldPath = "${pkgs.nix}/bin";
  countPath = path: arguments:
    builtins.foldl' (count: argument:
      count + builtins.length (pkgs.lib.splitString (builtins.unsafeDiscardStringContext path) argument) - 1)
    0
    arguments;
  runtimeAligned = pkgs.sbomnix.override {
    nix = ciNix;
  };
  # Keep the qualified scanner and nixmeta CLI. sbomnix 1.10 removed that CLI
  # and replaced the metadata implementation our patches and checks exercise.
  aligned = pkgs.python3.pkgs.buildPythonApplication (final: {
    inherit (runtimeAligned) pname makeWrapperArgs meta;
    version = "1.7.6";
    pyproject = true;
    src = pkgs.fetchFromGitHub {
      owner = "tiiuae";
      repo = "sbomnix";
      tag = "v${final.version}";
      hash = "sha256-LApJvPeyViGJiJPLu7dFBU79SbMKieLVFKbDtFHo7f4=";
      # Documentation contains Nix store path examples.
      postFetch = ''
        rm -fr "$out"/doc
        find "$out" -name '*.md' ! -name "README.md" -exec rm -f '{}' \;
      '';
    };
    build-system = [pkgs.python3.pkgs.setuptools];
    dependencies = with pkgs.python3.pkgs; [
      beautifulsoup4
      colorlog
      dfdiskcache
      graphviz
      filelock
      numpy
      packageurl-python
      packaging
      pandas
      pyrate-limiter
      requests
      requests-cache
      requests-ratelimiter
      reuse
      setuptools
      tabulate
    ];
    patches = [
      ../_source/sbomnix-materialize-metadata.patch
      ../_source/sbomnix-root-nixpkgs.patch
      ../_source/sbomnix-batch-derivers.patch
      ../_source/sbomnix-inventory.patch
    ];
    postPatch = ''
      cp ${../_source/deriver_batch.py} src/sbomnix/deriver_batch.py
      cp ${../_source/inventory_index.py} src/sbomnix/inventory_index.py
    '';
    pythonImportsCheck = ["sbomnix" "sbomnix.deriver_batch" "nixmeta"];
    # Upstream tests require network access. Our offline contract checks run separately.
    doCheck = false;
  });
in
  assert pkgs.lib.assertMsg (countPath oldPath pkgs.sbomnix.makeWrapperArgs == 1) "Review sbomnix's Nix runtime wrapper: expected exactly one pinned PATH entry";
  assert pkgs.lib.assertMsg (countPath "${ciNix}/bin" aligned.makeWrapperArgs == 1 && countPath oldPath aligned.makeWrapperArgs == 0) "sbomnix did not select the captured Nix adapter"; aligned
