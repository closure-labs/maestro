{pkgs}: let
  qemu = pkgs.qemu.override {
    hostCpuTargets = ["x86_64-softmmu"];
    minimal = true;
    enableBlobs = true;
    enableTools = true;
    seccompSupport = true;
    numaSupport = false;
  };
  # Both the daemon in the appliance and the host Python bindings come from
  # this one multi-output build. The appliance depends on guestfsd, so the
  # host library cannot point back to it at compile time.
  guestfs =
    (pkgs.libguestfs.override {
      inherit qemu;
      appliance = null;
    }).overrideAttrs (old: {
      configureFlags = old.configureFlags ++ ["--without-libvirt" "--with-default-backend=direct"];
    });
  appliance = import ./appliance.nix {inherit pkgs guestfs;};
  guestEnvironment = ''
    export LIBGUESTFS_PATH=${appliance}
    export LIBGUESTFS_BACKEND=direct
    export LIBGUESTFS_BACKEND_SETTINGS=force_tcg
    export LIBGUESTFS_HV=${qemu}/bin/qemu-system-x86_64
  '';
  # Nixpkgs disables its install check with appliance = null. Run the
  # pinned guestfish disk/partition/filesystem test once both outputs exist.
  guestfishCheck = pkgs.runCommand "maestro-file-restore-guestfish" {} ''
    (
      out=${guestfs}
      ${guestEnvironment}
      export LIBGUESTFS_DEBUG=1 LIBGUESTFS_TRACE=1
      ${guestfs.installCheckPhase}
    )
    touch "$out"
  '';
  python = pkgs.python3;
in
  pkgs.writeShellApplication {
    name = "maestro-file-restore";
    runtimeInputs = [pkgs.coreutils pkgs.util-linux];
    derivationArgs.postCheck = ''test -f ${guestfishCheck}'';
    text = ''
      ${guestEnvironment}
      export PYTHONPATH=${guestfs}/${pkgs.python3.sitePackages}
      # One bounded appliance per service account; the lock survives exec and
      # is released on every exit, cancellation and timeout.
      exec 9>"''${TMPDIR:?}/maestro-file-restore.lock"
      flock --exclusive --nonblock 9 || { echo 'file restore is busy' >&2; exit 75; }
      exec timeout --signal=TERM --kill-after=10s 15m \
        setpriv --no-new-privs --inh-caps=-all --ambient-caps=-all \
        ${python}/bin/python3 ${./restore.py} "$@"
    '';
    passthru = {inherit appliance guestfs guestfishCheck qemu;};
    meta.description = "Read-only XO file restore through a bounded unprivileged guest-kernel appliance";
  }
