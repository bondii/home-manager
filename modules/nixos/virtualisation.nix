{ pkgs, ... }:
{
  virtualisation = {
    docker.enable = true;
    # Current QEMU supplies OVMF images and libvirt firmware metadata.
    libvirtd.enable = true;
  };
  programs.virt-manager.enable = true;
  environment.systemPackages = with pkgs; [
    docker-compose
    docker-buildx
  ];
}
