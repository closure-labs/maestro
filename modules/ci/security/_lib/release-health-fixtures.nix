{
  mkSourceCheck,
  pkgs,
}:
# The same derivation is required by preflight and the full security audit.
# Use only the synthetic CLI fixtures, without the packaged publication tools.
mkSourceCheck {
  name = "release-health-fixtures";
  exportCommands = false;
  nativeBuildInputs = [pkgs.bash pkgs.coreutils pkgs.findutils pkgs.python3];
  command = ''
    export PYTHONDONTWRITEBYTECODE=1
    python3 ./modules/release/publication/_tests/native-release-stage.py
    python3 ./modules/ci/security/_tests/native-health.py NativeHealth
  '';
}
