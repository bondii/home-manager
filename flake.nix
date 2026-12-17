{
  description = "ThinkPad NixOS and standalone SSH home";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.11";
    home-manager.url = "github:nix-community/home-manager/release-26.11";
    home-manager.inputs.nixpkgs.follows = "nixpkgs";

    stylix.url = "github:nix-community/stylix/release-26.11";
    stylix.inputs.nixpkgs.follows = "nixpkgs";

    nixvim.url = "github:nix-community/nixvim";

    # Pinned to the release whose Claude Code plugin hooks match this binary.
    worktrunk.url = "github:max-sixty/worktrunk/v0.81.0";
  };

  outputs =
    inputs:
    let
      mkHome = import ./lib/mkHome.nix { inherit inputs; };
      ssh = import ./hosts/ssh-minimal { inherit mkHome; };
      thinkpad = inputs.nixpkgs.lib.nixosSystem {
        inherit system;
        specialArgs = { inherit inputs; };
        modules = [
          inputs.home-manager.nixosModules.home-manager
          ./hosts/thinkpad
        ];
      };
      installer = import ./installer {
        inherit
          inputs
          pkgs
          system
          thinkpad
          ;
      };
      system = "x86_64-linux";
      pkgs = inputs.nixpkgs.legacyPackages.${system};
    in
    {
      lib.mkHome = mkHome;
      homeConfigurations."pontus@ssh-minimal" = ssh;
      nixosConfigurations.ProgrammeringsPontus = thinkpad;
      packages.${system} = {
        install-thinkpad = installer.cli;
        thinkpad-installer = installer.iso;
        installer-vm = import ./tests/installer/vm.nix {
          inherit pkgs;
          inherit (installer) iso;
        };
      };
      formatter.${system} = pkgs.nixfmt;
      devShells.${system}.default = pkgs.mkShell {
        packages = with pkgs; [
          nixfmt
          statix
          deadnix
          shellcheck
          python3
        ];
      };
      checks.${system} = {
        installer = installer.check;
      }
      // import ./tests/checks.nix {
        inherit
          pkgs
          ssh
          thinkpad
          mkHome
          ;
      };
    };
}
