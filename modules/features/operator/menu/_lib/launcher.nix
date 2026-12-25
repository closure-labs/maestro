# SPDX-License-Identifier: Apache-2.0
# Keep the checkout default outside the compiled, cacheable menu package.
{
  pkgs,
  menu,
  repoDir,
}:
pkgs.runCommand "maestro-menu-launcher" {
  nativeBuildInputs = [pkgs.makeWrapper];
  meta.mainProgram = "maestro-menu";
} ''
  makeWrapper ${menu}/bin/maestro-menu "$out/bin/maestro-menu" \
    --set-default MAESTRO_SYSTEM_ROOT ${pkgs.lib.escapeShellArg repoDir}
''
