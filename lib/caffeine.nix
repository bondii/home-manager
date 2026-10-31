{
  pkgs,
  systemctl ? "/usr/bin/systemctl",
  systemdRun ? "/usr/bin/systemd-run",
  systemdInhibit ? "/usr/bin/systemd-inhibit",
}:

pkgs.writeShellApplication {
  name = "caffeine";
  runtimeInputs = [
    pkgs.coreutils
    pkgs.libnotify
    pkgs.xautolock
    pkgs.xset
  ];
  text = ''
    export CAFFEINE_SYSTEMCTL=${pkgs.lib.escapeShellArg systemctl}
    export CAFFEINE_SYSTEMD_RUN=${pkgs.lib.escapeShellArg systemdRun}
    export CAFFEINE_SYSTEMD_INHIBIT=${pkgs.lib.escapeShellArg systemdInhibit}
    ${builtins.readFile ./caffeine.sh}
  '';
}
