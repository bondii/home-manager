{
  pkgs,
  pactl ? "${pkgs.pulseaudio}/bin/pactl",
}:

pkgs.writeShellApplication {
  name = "headset";
  runtimeInputs = [
    pkgs.coreutils
    pkgs.jq
  ];
  text = ''
    export HEADSET_PACTL=${pkgs.lib.escapeShellArg pactl}
    ${builtins.readFile ./headset.sh}
  '';
}
