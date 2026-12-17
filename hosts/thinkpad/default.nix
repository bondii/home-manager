{
  imports = [
    ./home.nix
    ./hardware.nix
    ./filesystems.nix
    ../../modules/nixos/core.nix
    ../../modules/nixos/boot.nix
    ../../modules/nixos/desktop.nix
    ../../modules/nixos/hardware.nix
    ../../modules/nixos/networking.nix
    ../../modules/nixos/audio.nix
    ../../modules/nixos/power.nix
    ../../modules/nixos/printing.nix
    ../../modules/nixos/virtualisation.nix
    ../../modules/nixos/snapshots.nix
  ];
  networking.hostName = "ProgrammeringsPontus";
  system.stateVersion = "26.11";
}
