{ lib, ... }:
let
  devHosts = [
    "vesselcare.opac.localhost"
    "moduleapi.opac.localhost"
    "useraccess.opac.localhost"
  ];
in
{
  networking = {
    networkmanager.enable = true;
    firewall.enable = true;
    hosts = {
      "127.0.0.1" = devHosts;
      "::1" = devHosts;
    };
  };
  services = {
    avahi = {
      enable = true;
      nssmdns4 = true;
      # Discovery requires multicast replies on UDP 5353.
      openFirewall = true;
      settings.publish.disable-publishing = true;
    };
    tailscale.enable = true;
    mullvad-vpn = {
      enable = true;
      gui.enable = true;
    };
  };
  systemd.services = {
    tailscaled.wantedBy = lib.mkForce [ ];
    mullvad-daemon.wantedBy = lib.mkForce [ ];
  };
}
