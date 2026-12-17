{ inputs, ... }:
{
  home-manager = {
    useGlobalPkgs = true;
    useUserPackages = true;
    extraSpecialArgs = {
      inherit inputs;
      hostName = "ProgrammeringsPontus";
    };
    users.pontus = {
      imports = [
        (import ../../lib/homeModules.nix {
          inherit inputs;
          hostName = "ProgrammeringsPontus";
          features = {
            stylix = true;
            gui = true;
            dev = true;
            nixvim = true;
            laptop = true;
            fonts = true;
          };
        })
        ./monitors.nix
        ../../modules/home/work.nix
      ];
      # Integrated Home Manager shares NixOS pkgs and cannot apply overlays.
      stylix.overlays.enable = false;
      home.stateVersion = "25.05";
    };
  };
}
