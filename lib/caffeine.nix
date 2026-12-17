{
  pkgs,
  systemctl ? "${pkgs.systemd}/bin/systemctl",
  systemdRun ? "${pkgs.systemd}/bin/systemd-run",
  systemdInhibit ? "${pkgs.systemd}/bin/systemd-inhibit",
  idleScreen ? import ./idleScreen.nix { inherit pkgs; },
}:

pkgs.writeShellApplication {
  name = "caffeine";
  runtimeInputs = [
    pkgs.coreutils
    pkgs.libnotify
    pkgs.xautolock
    pkgs.xset
    idleScreen
  ];
  text = ''
    export CAFFEINE_SYSTEMCTL=${pkgs.lib.escapeShellArg systemctl}
    export CAFFEINE_SYSTEMD_RUN=${pkgs.lib.escapeShellArg systemdRun}
    export CAFFEINE_SYSTEMD_INHIBIT=${pkgs.lib.escapeShellArg systemdInhibit}
    ${builtins.readFile ./caffeine.sh}
  '';
}
