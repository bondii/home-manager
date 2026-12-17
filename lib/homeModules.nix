{
  inputs,
  hostName,
  features ? { },
}:
{
  imports = [
    ../modules/home/core/options.nix
    ../modules/home/core/base.nix
    ../modules/home/programs/git.nix
    ../modules/home/programs/nix.nix
    ../modules/home/programs/zsh.nix
    ../modules/home/programs/ssh.nix
    ../modules/home/programs/fzf.nix
    ../modules/home/programs/starship.nix
    ../modules/home/programs/yamllint.nix
    ../modules/home/programs/worktrunk.nix
    ../modules/home/features/dev.nix
    ../modules/home/features/gui.nix
    ../modules/home/programs/firefox.nix
    ../modules/home/features/stylix.nix
    inputs.stylix.homeModules.stylix
    inputs.nixvim.homeModules.nixvim
    ../modules/home/programs/nvim.nix
    ../modules/home/features/laptop.nix
  ];

  pontus = {
    inherit hostName;
    features = inputs.nixpkgs.lib.mapAttrs (_: inputs.nixpkgs.lib.mkDefault) features;
  };
}
