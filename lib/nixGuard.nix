{ pkgs }:

pkgs.writeShellApplication {
  name = "nix";
  # No runtimeInputs: they are prepended to PATH, which would leak into
  # everything the real nix starts (nix develop, nix run, nix shell).
  text = builtins.readFile ./nix-guard.sh;
}
