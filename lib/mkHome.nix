{ inputs }:
{
  system,
  user,
  hostName,
  features ? { },
  extraModules ? [ ],
  extraSpecialArgs ? { },
}:
let
  pkgs = import inputs.nixpkgs {
    inherit system;
    config.allowUnfree = true;
  };
  shared = import ./homeModules.nix { inherit inputs hostName features; };
  userModule = {
    home = {
      username = user.name;
      inherit (user) homeDirectory stateVersion;
    };
  };
in
inputs.home-manager.lib.homeManagerConfiguration {
  inherit pkgs;
  modules = [
    shared
    userModule
  ]
  ++ extraModules;
  extraSpecialArgs = extraSpecialArgs // {
    # Compatibility only: consumers must use config.pontus.features for the
    # resolved values, which also include extraModules overrides.
    inherit
      inputs
      features
      hostName
      user
      ;
  };
}
