{ lib, system }:
let
  inherit (system)
    boot
    fileSystems
    services
    networking
    ;
  inherit (boot.loader) efi systemd-boot;
  home = services.snapper.configs.home;
  subvolumes = {
    "/" = "@";
    "/home" = "@home";
    "/nix" = "@nix";
    "/var/log" = "@log";
    "/home/.snapshots" = "@homeSnapshots";
  };
  account = system.users.users.pontus;
in
assert system.system.stateVersion == "26.11";
assert networking.hostName == "ProgrammeringsPontus";
assert account.uid == 1000 && system.users.groups.${account.group}.gid == 1000;
assert lib.all (g: builtins.elem g account.extraGroups) [
  "wheel"
  "docker"
  "libvirtd"
  "networkmanager"
];
assert system.home-manager.useGlobalPkgs && system.home-manager.useUserPackages;
assert builtins.attrNames boot.initrd.luks.devices == [ "cryptroot" ];
assert boot.initrd.luks.devices.cryptroot.device == "/dev/disk/by-partlabel/nixos-crypt";
assert boot.initrd.services.lvm.enable;
assert boot.resumeDevice == "/dev/nixos/swap";
assert map (s: s.device) system.swapDevices == [ boot.resumeDevice ];
assert builtins.elem "systemd.gpt_auto=0" boot.kernelParams;
assert
  builtins.attrNames fileSystems == builtins.attrNames (
    subvolumes
    // {
      "/efi" = null;
      "/boot" = null;
    }
  );
assert lib.all (
  mount:
  let
    fs = fileSystems.${mount};
  in
  fs.device == "/dev/nixos/system"
  && fs.fsType == "btrfs"
  && builtins.elem "subvol=${subvolumes.${mount}}" fs.options
  && builtins.elem "compress=zstd" fs.options
) (builtins.attrNames subvolumes);
assert fileSystems."/efi".device == "/dev/disk/by-partuuid/2723cb61-bacc-4662-80be-0e64eafada37";
assert fileSystems."/boot".device == "/dev/disk/by-partuuid/94d34654-7e9f-49c0-b893-558c244f53f9";
assert efi.efiSysMountPoint == "/efi" && !efi.canTouchEfiVariables;
assert systemd-boot.enable && systemd-boot.xbootldrMountPoint == "/boot";
assert boot.loader.timeout == 5 && !systemd-boot.editor && systemd-boot.configurationLimit == 5;
assert builtins.attrNames services.snapper.configs == [ "home" ];
assert home.SUBVOLUME == "/home" && home.TIMELINE_CREATE && home.TIMELINE_CLEANUP;
assert
  [
    home.TIMELINE_LIMIT_HOURLY
    home.TIMELINE_LIMIT_DAILY
    home.TIMELINE_LIMIT_WEEKLY
    home.TIMELINE_LIMIT_MONTHLY
    home.TIMELINE_LIMIT_YEARLY
  ] == [
    12
    7
    4
    3
    0
  ];
assert services.fstrim.enable && services.btrfs.autoScrub.enable;
assert system.programs.i3lock.enable && system.security.pam.services ? i3lock;
assert services.xserver.displayManager.lightdm.greeters.slick.enable;
assert
  !services.displayManager.autoLogin.enable && system.security.pam.services.login.enableGnomeKeyring;
assert services.xserver.windowManager.i3.enable && system.xdg.portal.enable;
assert services.pipewire.enable && services.pipewire.wireplumber.enable;
assert
  !services.pipewire.wireplumber.extraConfig."51-manual-headset-profile"."wireplumber.settings"."bluetooth.autoswitch-to-headset-profile";
assert
  networking.firewall.allowedTCPPorts == [ ] && networking.firewall.allowedUDPPorts == [ 5353 ];
assert
  services.avahi.enable
  && services.avahi.nssmdns4
  && services.avahi.settings.publish.disable-publishing;
assert builtins.elem "resume=/dev/nixos/swap" boot.kernelParams;
assert networking.firewall.enable && networking.networkmanager.enable && !services.openssh.enable;
assert services.tailscale.enable && services.mullvad-vpn.enable;
assert lib.all (name: system.systemd.services.${name}.wantedBy == [ ]) [
  "tailscaled"
  "mullvad-daemon"
];
assert system.virtualisation.docker.enable && system.virtualisation.libvirtd.enable;
assert !(system.virtualisation.docker.daemon.settings ? insecure-registries);
assert services.printing.enable && services.printing.cups-pdf.enable;
assert lib.all (key: services.logind.settings.Login.${key} == "ignore") [
  "HandleLidSwitch"
  "HandleLidSwitchExternalPower"
  "HandleLidSwitchDocked"
];
assert lib.all (profile: services.tlp.settings."AMDGPU_ABM_LEVEL_ON_${profile}" == 0) [
  "AC"
  "BAT"
  "SAV"
];
assert lib.all (name: builtins.elem "timers.target" system.systemd.timers.${name}.wantedBy) [
  "snapper-timeline"
  "snapper-cleanup"
];
assert services.tlp.enable && services.logind.settings.Login.IdleActionSec == "90min";
assert lib.hasInfix "disable-acpi-wake-usbc" system.powerManagement.resumeCommands;
true
