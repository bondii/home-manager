{ pkgs, ... }:
let
  # Same Base 35 release and source hash as Nixpkgs' groff.
  urw = pkgs.fetchFromGitHub {
    name = "groff-urw-base35-fonts";
    owner = "ArtifexSoftware";
    repo = "urw-base35-fonts";
    tag = "20200910";
    hash = "sha256-YQl5IDtodcbTV3D6vtJi7CwxVtHHl58fG6qCAoSaP4U=";
  };
  branding = "/var/lib/greeter-branding";
in
{
  services = {
    displayManager.defaultSession = "none+i3";
    xserver = {
      enable = true;
      xkb = {
        layout = "us,se";
        options = "grp:caps_toggle";
      };
      windowManager.i3 = {
        enable = true;
        extraPackages = [ ];
      };
      displayManager.lightdm = {
        enable = true;
        extraSeatDefaults = "allow-guest=false";
        background = "${branding}/background.jpg";
        greeters.slick = {
          enable = true;
          extraConfig = ''
            logo=${branding}/logo.png
            show-hostname=false
            show-power=false
            show-a11y=false
            show-keyboard=false
            show-clock=false
          '';
        };
      };
    };
    # LightDM includes the login PAM stack, which unlocks GNOME Keyring.
    gnome.gnome-keyring.enable = true;
    gvfs.enable = true;
    udisks2.enable = true;
  };
  # Create only when missing. A locally restored image supersedes the link.
  systemd.tmpfiles.rules = [
    "d ${branding} 0755 root root -"
    "L ${branding}/background.jpg - - - - ${pkgs.nixos-artwork.wallpapers.simple-dark-gray-bottom.gnomeFilePath}"
  ];
  programs = {
    i3lock.enable = true;
    thunar = {
      enable = true;
      plugins = [ pkgs.thunar-archive-plugin ];
    };
  };
  environment.systemPackages = with pkgs; [
    file-roller
    libsecret
    xdg-utils
    xsel
    xinput
    pulseaudio
  ];
  fonts.packages = [
    (pkgs.runCommand "urw-base35" { } ''
      install -Dm644 -t "$out/share/fonts/opentype" ${urw}/fonts/*.otf
    '')
  ];
  xdg.portal = {
    enable = true;
    extraPortals = [ pkgs.xdg-desktop-portal-gtk ];
    config.common.default = "gtk";
  };
}
