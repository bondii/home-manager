{
  pkgs,
  blankAfter ? 600,
  lockAfter ? 900,
  systemctl ? "${pkgs.systemd}/bin/systemctl",
}:

assert blankAfter > 0 && lockAfter > blankAfter;
pkgs.writeShellApplication {
  name = "idle-screen";
  runtimeInputs = [
    pkgs.python3
    pkgs.xprintidle
    pkgs.xset
  ];
  text = ''
    export IDLE_SCREEN_BLANK_AFTER=${toString blankAfter}
    export IDLE_SCREEN_LOCK_AFTER=${toString lockAfter}
    export IDLE_SCREEN_SYSTEMCTL=${pkgs.lib.escapeShellArg systemctl}
    exec python3 ${./idle-screen.py} "$@"
  '';
}
