{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.pontus.features;
  autorandrHotplug = pkgs.writeShellApplication {
    name = "autorandr-hotplug";
    runtimeInputs = [
      pkgs.autorandr
      pkgs.gawk
      pkgs.xrandr
    ];
    # A Thunderbolt monitor may drop HPD for ~3 s right after its first
    # modeset. The rebuilt DP tunnel only seems to come up if the output is
    # off by then, so stop driving disconnected outputs before matching.
    text = ''
      xrandr | awk '/ disconnected [0-9]+x[0-9]+\+/ { print $1 }' |
        while read -r output; do
          xrandr --output "$output" --off
        done
      autorandr --change
    '';
  };
in
lib.mkIf cfg.laptop (
  lib.mkMerge [
    {
      home.packages = with pkgs; [
        yubikey-manager
        libfido2
      ];
    }
    (lib.mkIf cfg.gui {
      home.packages = with pkgs; [
        arandr
        xrandr
        xplugd
        libnotify
        yubioath-flutter
      ];
      systemd.user.services.xplugd = {
        Unit = {
          Description = "xplugd: autorandr on display hotplug";
          PartOf = [ "graphical-session.target" ];
          After = [ "graphical-session.target" ];
        };
        Service = {
          # Apply the initial docked layout as well as future hotplug events.
          ExecStartPre = "-${autorandrHotplug}/bin/autorandr-hotplug";
          ExecStart = "${pkgs.xplugd}/bin/xplugd -n ${autorandrHotplug}/bin/autorandr-hotplug";
          Restart = "on-failure";
        };
        Install.WantedBy = [ "graphical-session.target" ];
      };
      programs.autorandr = {
        enable = true;
        hooks.postswitch.notify = ''${pkgs.libnotify}/bin/notify-send "Skärmprofil" "$AUTORANDR_CURRENT_PROFILE"'';
      };
    })
  ]
)
