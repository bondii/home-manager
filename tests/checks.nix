{
  pkgs,
  ssh,
  thinkpad,
  mkHome,
}:
let
  system = thinkpad.config;
  desktop = system.home-manager.users.pontus;
  source = pkgs.lib.cleanSource ../.;
  featureChecks = import ./features.nix {
    inherit (pkgs) lib;
    inherit mkHome desktop system;
    ssh = ssh.config;
  };
  helper =
    name:
    pkgs.lib.findFirst (
      p: pkgs.lib.getName p == name
    ) (throw "Missing helper ${name}") desktop.home.packages;
  zshInit = pkgs.writeText "zsh-init.zsh" desktop.programs.zsh.initContent;
  customHooks =
    profile:
    pkgs.writeText "custom-activation.json" (
      builtins.toJSON {
        inherit (profile.home.activation) createNpmPrefix createNvimUndoDir;
      }
    );
in
{
  thinkpad = system.system.build.toplevel;
  home = desktop.home.activationPackage;
  ssh = ssh.activationPackage;
  # i3 can report errors while exiting successfully. Check its diagnostics too.
  i3 = pkgs.runCommand "check-i3" { } ''
    export XDG_RUNTIME_DIR="$TMPDIR"
    ${desktop.xsession.windowManager.i3.package}/bin/i3 -C -c ${
      desktop.xdg.configFile."i3/config".source
    } > diagnostics 2>&1 || {
      cat diagnostics
      exit 1
    }
    cat diagnostics
    if grep -q 'ERROR:' diagnostics; then exit 1; fi
    touch "$out"
  '';
  helpers =
    pkgs.runCommand "check-helpers"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.zsh
          pkgs.coreutils
          desktop.programs.git.package
        ];
      }
      ''
        python ${./test_helpers.py} ${helper "sf"}/bin/sf ${helper "sg"}/bin/sg ${helper "sfg"}/bin/sfg ${helper "opac-wt"}/bin/opac-wt
        python ${./test_zsh_helpers.py} ${zshInit}
        python ${./test_nix_guard.py} ${helper "nix"}/bin/nix
        touch "$out"
      '';
  features =
    assert featureChecks;
    assert builtins.elem pkgs.epson-escpr2 system.services.printing.drivers;
    pkgs.runCommand "check-features" { } ''
      test -f ${pkgs.epson-escpr2}/share/cups/model/epson-inkjet-printer-escpr2/Epson-XP-970_Series-epson-escpr2-en.ppd
      touch "$out"
    '';
  editor = pkgs.runCommand "check-editor" { nativeBuildInputs = [ pkgs.neovim-unwrapped ]; } ''
    export HOME="$TMPDIR/home"
    export NVIM_LOG_FILE="$TMPDIR/nvim.log"
    mkdir -p "$HOME"
    nvim --headless -u NONE -i NONE -l ${./test_nvim_lint.lua} ${../modules/home/programs/nvim/runtime.lua}
    touch "$out"
  '';
  activation = pkgs.runCommand "check-activation" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    python ${./test_activation.py} ${customHooks desktop} ${pkgs.bash}/bin/bash
    python ${./test_activation.py} ${customHooks ssh.config} ${pkgs.bash}/bin/bash
    touch "$out"
  '';
  wake =
    pkgs.runCommand "check-wake"
      {
        nativeBuildInputs = with pkgs; [
          python3
          bash
          coreutils
          gawk
          util-linux
          shellcheck
        ];
      }
      ''
        cd ${source}
        shellcheck lib/disable-acpi-wake-usbc.sh
        python -B -m unittest -v tests/test_wake.py
        touch "$out"
      '';
  locking =
    pkgs.runCommand "check-locking"
      {
        nativeBuildInputs = [
          pkgs.python3
          pkgs.bash
          pkgs.coreutils
          pkgs.shellcheck
        ];
      }
      ''
        cp -r ${source} source
        chmod -R u+w source
        cd source
        shellcheck lib/lock-pixel.sh lib/caffeine.sh lib/headset.sh
        shellcheck --shell=bash lib/nix-guard.sh
        python -W error::ResourceWarning -m unittest -v tests/test_lock.py tests/test_idle.py tests/test_caffeine.py
        touch "$out"
      '';
  formatting = pkgs.runCommand "check-formatting" { nativeBuildInputs = [ pkgs.nixfmt ]; } ''
    cd ${source}
    find . -name '*.nix' -print0 | xargs -0 nixfmt --check
    touch "$out"
  '';
  lint =
    pkgs.runCommand "check-lint"
      {
        nativeBuildInputs = [
          pkgs.statix
          pkgs.deadnix
        ];
      }
      ''
        cd ${source}
        statix check .
        deadnix --fail .
        touch "$out"
      '';
}
