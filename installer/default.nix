{
  inputs,
  pkgs,
  system,
  thinkpad,
}:
let
  inherit (pkgs) lib;
  tools = with pkgs; [
    bash
    shadow
    coreutils
    util-linux
    gptfdisk
    jq
    cryptsetup
    lvm2
    btrfs-progs
    dosfstools
    systemd
    efibootmgr
    kbd
    gnutar
    git
    nix
    nixos-install
    nixos-enter
    findutils
    gnugrep
    gawk
    gnused
    diffutils
    procps
    psmisc
  ];
  # Isolate imports as well as subprocess lookup. The standalone command has no
  # reference to the payload, the source export or the live system.
  program = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.fileFilter (file: file.hasExt "py" || file.name == "layout.json") ./.;
  };
  cli = pkgs.writeShellApplication {
    name = "install-thinkpad";
    inheritPath = false;
    runtimeInputs = tools;
    text = ''
      exec ${pkgs.coreutils}/bin/env -i PATH="$PATH" HOME=/root TERM=linux LC_ALL=C.UTF-8 \
        NIX_CONFIG='experimental-features = nix-command
      substituters =' \
        ${pkgs.python3}/bin/python3 -IB -c \
        'import sys; sys.path.insert(0, "${program}"); import wizard; sys.exit(wizard.main(sys.argv[1:]))' "$@"
    '';
  };
  target = thinkpad.config.system.build.toplevel;
  revision = inputs.self.rev or (inputs.self.dirtyRev or "development");
  export = pkgs.runCommand "thinkpad-source" { } ''
    mkdir "$out"
    cd ${inputs.self}
    cp -R .github .gitignore AGENTS.md README.md docs flake.{nix,lock} hosts installer lib modules tests "$out/"
    test -z "$(find "$out" ! -type f ! -type d -print -quit)"
    test -z "$(find "$out" \( -name .git -o -name .codex -o -name .claude -o -name '.env*' -o -name '*.qcow2' -o -name '*.pem' -o -name '*.key' -o -name '*.iso' \) -print -quit)"
    if grep -rEq -- '-----BEGIN ([A-Z0-9]+ )?PRIVATE KEY-----|ghp_[A-Za-z0-9]{36}' "$out"; then exit 1; fi
    printf '%s\n' '${revision}' > "$out/REVISION"
  '';
  manifest = pkgs.writeText "thinkpad-manifest.json" (
    builtins.toJSON {
      inherit target revision;
      source = export;
      cli = program;
      layout = 1; # GPT attributes exceed the Nix signed integer range.
      layoutHash = builtins.hashFile "sha256" ./layout.json;
      lock = builtins.hashFile "sha256" ../flake.lock;
      closure = pkgs.closureInfo { rootPaths = [ target ]; };
    }
  );
  live = import ./iso.nix {
    inherit inputs system thinkpad;
    packages = [
      cli
      pkgs.python3
    ]
    ++ tools;
    etc."thinkpad-manifest.json".source = manifest;
  };
  cfg = live.config;
in
{
  inherit cli;
  iso = cfg.system.build.isoImage;
  check =
    assert !cfg.services.openssh.enable && !cfg.services.udisks2.enable;
    assert !cfg.services.lvm.enable && !cfg.boot.initrd.services.lvm.enable && !cfg.boot.swraid.enable;
    assert cfg.swapDevices == [ ] && cfg.boot.resumeDevice == "";
    assert lib.all (x: builtins.elem x cfg.boot.kernelParams) [
      "systemd.gpt_auto=0"
      "noresume"
    ];
    assert !cfg.isoImage.includeSystemBuildDependencies && !cfg.system.installer.channel.enable;
    assert builtins.elem target cfg.isoImage.storeContents;
    assert cfg.console.keyMap == thinkpad.config.console.keyMap;
    assert !thinkpad.config.boot.loader.efi.canTouchEfiVariables;
    pkgs.runCommand "check-thinkpad-installer"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.util-linux
        ];
      }
      ''
        cd ${../.}
        export PYTHONPATH=$PWD/installer
        python -B -m unittest discover -s tests/installer -v
        ${cli}/bin/install-thinkpad --help
        touch "$out"
      '';
}
