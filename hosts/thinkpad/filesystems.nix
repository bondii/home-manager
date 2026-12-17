let
  btrfs = subvol: {
    device = "/dev/nixos/system";
    fsType = "btrfs";
    options = [
      "subvol=${subvol}"
      "compress=zstd"
      "noatime"
      "ssd"
      "nodiscard"
    ];
  };
  fat = id: {
    device = "/dev/disk/by-partuuid/${id}";
    fsType = "vfat";
    options = [
      "umask=0077"
      "nodev"
      "nosuid"
      "noexec"
    ];
  };
  swap = "/dev/nixos/swap";
in
{
  boot = {
    initrd.luks.devices.cryptroot = {
      device = "/dev/disk/by-partlabel/nixos-crypt";
      allowDiscards = true; # Permit periodic TRIM through dm-crypt.
    };
    initrd.services.lvm.enable = true;
    resumeDevice = swap;
    # Suppress systemd's GPT swap discovery in both the initrd and real root.
    kernelParams = [ "systemd.gpt_auto=0" ];
  };
  swapDevices = [ { device = swap; } ];
  fileSystems = {
    "/" = btrfs "@";
    "/home" = btrfs "@home";
    "/nix" = btrfs "@nix";
    "/var/log" = btrfs "@log";
    "/home/.snapshots" = btrfs "@homeSnapshots";
    "/efi" = fat "2723cb61-bacc-4662-80be-0e64eafada37";
    "/boot" = fat "94d34654-7e9f-49c0-b893-558c244f53f9";
  };
}
