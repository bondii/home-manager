{ pkgs, ... }:
{
  # Shadows the system nix on PATH
  # and refuses `path:` flake references into git work trees, which copy
  # ignored files such as .env and .git into the world-readable /nix/store.
  home.packages = [ (import ../../../lib/nixGuard.nix { inherit pkgs; }) ];
}
