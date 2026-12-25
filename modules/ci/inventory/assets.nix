{...}: {
  perSystem = {
    pkgs,
    ciNix,
    config,
    ...
  }: {
    packages.maestro-ci-inventory-assets = pkgs.writeShellApplication {
      name = "maestro-ci-inventory-assets";
      runtimeInputs = [pkgs.git ciNix pkgs.coreutils pkgs.gnugrep pkgs.jq pkgs.check-jsonschema config.packages.maestro-ci-verify-state config.packages.maestro-ci-verify-inventory config.packages.maestro-ci-security-inventory];
      text = ''
        export MAESTRO_CI_TIME=${pkgs.time}/bin/time
        ${builtins.readFile ../checks/_source/measure-phase.sh}
        MAESTRO_PROFILE_PYTHON=${pkgs.python3}/bin/python3
        MAESTRO_PROFILE_CLIENT=${./_source/profile-client.py}
        export MAESTRO_SPDX_SCHEMA=${pkgs.fetchurl {
          url = "https://raw.githubusercontent.com/spdx/spdx-spec/v2.3/schemas/spdx-schema.json";
          hash = "sha256-I5IIt6woezz12amvI/nWmGOXEQKl4Vh6J6OYtDSQuJs=";
        }}
        ${builtins.readFile ./_source/assets.sh}
        if [[ ''${GITHUB_EVENT_NAME:-} == workflow_dispatch && ''${GITHUB_REF:-} == refs/heads/codex/staging/otel-pilot && $QUALIFICATION_MODE == qualify-media ]]; then
          distribution=$(nix eval --accept-flake-config --raw "$flake_ref#packages.x86_64-linux.distribution-inventory.outPath")
          "$MAESTRO_PROFILE_PYTHON" -I -B ${./_tests/compare-derivers.py} "$MAESTRO_PROFILE_CLIENT" \
            "${config.packages.sbomnix}/${pkgs.python3.sitePackages}:${pkgs.python3.pkgs.makePythonPath config.packages.sbomnix.propagatedBuildInputs}" \
            "$distribution" "$diagnostics/derivers.json"
        fi
      '';
    };
  };
}
