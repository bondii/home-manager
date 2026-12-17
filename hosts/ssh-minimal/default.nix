{
  mkHome,
  ...
}:
let
  user = {
    name = "pontus";
    homeDirectory = "/home/pontus";
    stateVersion = "25.05";
  };
  system = "x86_64-linux";
in
mkHome {
  inherit system user;
  hostName = "ssh-minimal";
  extraModules = [ ../../modules/home/work.nix ];
  features = {
    stylix = true;
    gui = false;
    dev = true;
    nixvim = true;
    laptop = false;
    fonts = false;
  };
}
