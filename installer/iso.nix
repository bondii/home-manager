{
  inputs,
  system,
  thinkpad,
  packages ? [ ],
  etc ? { },
}:
inputs.nixpkgs.lib.nixosSystem {
  inherit system;
  modules = [
    (inputs.nixpkgs + "/nixos/modules/installer/cd-dvd/installation-cd-minimal.nix")
    ({ lib, pkgs, ... }: {
      isoImage = {
        edition = "pontus";
        squashfsCompression = "zstd -Xcompression-level 6";
        storeContents = [ thinkpad.config.system.build.toplevel ];
        includeSystemBuildDependencies = false;
      };
      console.keyMap = "sv-latin1";
      services = {
        openssh.enable = lib.mkForce false;
        udisks2.enable = lib.mkForce false;
        lvm.enable = lib.mkForce false;
        # Keep mapper links and notifications, excluding the pvscan activation rule.
        udev.packages = [
          (pkgs.runCommand "manual-dm-rules" { } ''
            mkdir -p "$out/lib/udev/rules.d"
            cp ${pkgs.lvm2}/lib/udev/rules.d/{10,11,13,95}-*.rules "$out/lib/udev/rules.d/"
          '')
        ];
        getty.helpLine = lib.mkForce ''
          Offline ThinkPad installer. Test Swedish keys with harmless text first.
          Read install-thinkpad --help. No installation runs automatically.
        '';
      };
      system.installer.channel.enable = false;
      system.extraDependencies = lib.mkForce [ ];
      boot = {
        swraid.enable = lib.mkForce false;
        supportedFilesystems.zfs = lib.mkForce false;
        initrd.services.lvm.enable = lib.mkForce false;
        resumeDevice = lib.mkForce "";
        kernelParams = [
          "systemd.gpt_auto=0"
          "rd.systemd.gpt_auto=0"
          "noresume"
          "raid=noautodetect"
        ];
      };
      networking.networkmanager.enable = lib.mkForce false;
      networking.useDHCP = false;
      nix.settings.substituters = lib.mkForce [ ];
      environment = {
        inherit etc;
        systemPackages = packages;
      };
    })
  ];
}
