{ pkgs, ... }:
{
  nixpkgs.config.allowUnfree = true;
  nix.settings.experimental-features = [
    "nix-command"
    "flakes"
  ];
  time.timeZone = "Europe/Stockholm";
  i18n = {
    defaultLocale = "sv_SE.UTF-8";
    supportedLocales = [
      "sv_SE.UTF-8/UTF-8"
      "en_US.UTF-8/UTF-8"
    ];
  };
  console.keyMap = "sv-latin1";
  programs = {
    zsh.enable = true;
    ssh.startAgent = false; # Home Manager owns the agent.
    nix-ld.enable = true;
  };
  users.groups.pontus.gid = 1000;
  users.users.pontus = {
    isNormalUser = true;
    uid = 1000;
    group = "pontus";
    shell = pkgs.zsh;
    extraGroups = [
      "wheel"
      "networkmanager"
      "docker"
      "libvirtd"
      "lpadmin"
    ];
  };
  security.sudo.enable = true;
  services.timesyncd.enable = true;
  environment.systemPackages = with pkgs; [
    git
    efibootmgr
    btrfs-progs
    cryptsetup
    lvm2
    pciutils
    usbutils
    dmidecode
    ethtool
    smartmontools
    libva-utils
    vulkan-tools
    mesa-demos
    man-pages
    unzip
    stow
  ];
}
