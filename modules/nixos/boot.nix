{ pkgs, ... }:
{
  boot = {
    kernelPackages = pkgs.linuxPackages_latest;
    kernelParams = [ "amd_pstate=active" ];
    loader = {
      timeout = 5;
      efi = {
        efiSysMountPoint = "/efi";
        canTouchEfiVariables = false;
      };
      systemd-boot = {
        enable = true;
        xbootldrMountPoint = "/boot";
        editor = false;
        configurationLimit = 5;
      };
    };
  };
}
