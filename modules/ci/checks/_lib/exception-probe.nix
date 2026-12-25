{pkgs}: let
  probe = pkgs.runCommandLocal "maestro-exception-test" {nativeBuildInputs = [pkgs.stdenv.cc];} ''
    c++ -std=c++17 ${../../../../.github/upstream/exception.cc} -ldl -o "$out"
  '';
in
  pkgs.writeShellApplication {
    name = "maestro-exception-probe";
    text = ''
      # Force startup order. A late dlopen alone would resolve RTLD_NEXT
      # through the private dependencies of the newly loaded library.
      ulimit -c 0
      LD_PRELOAD="${pkgs.stdenv.cc.cc.lib}/lib/libstdc++.so.6:$1" exec ${probe} "$1"
    '';
  }
