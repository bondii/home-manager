{
  security.rtkit.enable = true;
  services.pipewire = {
    enable = true;
    alsa.enable = true;
    pulse.enable = true;
    wireplumber = {
      enable = true;
      extraConfig."51-manual-headset-profile"."wireplumber.settings"."bluetooth.autoswitch-to-headset-profile" =
        false;
    };
  };
}
