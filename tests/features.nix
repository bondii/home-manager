{
  lib,
  mkHome,
  desktop,
  system,
  ssh,
}:
let
  mk =
    args:
    mkHome (
      {
        system = "x86_64-linux";
        hostName = "test";
        user = {
          name = "test";
          homeDirectory = "/tmp/hm-feature-test";
          stateVersion = "25.05";
        };
      }
      // args
    );
  empty = (mk { }).config;
  on =
    (mk {
      features = {
        nixvim = false;
      };
      extraModules = [ { pontus.features.nixvim = true; } ];
    }).config;
  off =
    (mk {
      features = {
        nixvim = true;
      };
      extraModules = [ { pontus.features.nixvim = false; } ];
    }).config;
  laptop = (mk { features.laptop = true; }).config;
  guiOnly = (mk { features.gui = true; }).config;
  names = c: map lib.getName c.home.packages;
  contains =
    needle: value:
    lib.hasInfix (builtins.unsafeDiscardStringContext needle) (
      if builtins.isList value then lib.concatStringsSep "\n" value else value
    );
  absent = c: packages: lib.all (name: !(builtins.elem name (names c))) packages;
  noEditor =
    c:
    !c.programs.nixvim.enable
    && !(c.programs.zsh.shellAliases ? nv)
    && !(c.xdg.configFile ? "vim/shared-maps.vim")
    && absent c [
      "sf"
      "sg"
      "sfg"
    ];
in
assert lib.all (value: !value) (builtins.attrValues empty.pontus.features);
assert builtins.length (builtins.attrNames empty.pontus.features) == 6;
assert noEditor empty && noEditor off;
assert on.programs.nixvim.enable && on.programs.zsh.shellAliases ? nv;
assert lib.all (value: value) (builtins.attrValues desktop.pontus.features);
assert ssh.pontus.features.dev && ssh.programs.nixvim.enable && !ssh.pontus.features.gui;
assert builtins.elem "worktrunk" (names desktop) && builtins.elem "worktrunk" (names ssh);
assert lib.all (c: builtins.elem "nix" (names c)) [
  desktop
  ssh
  empty
];
assert builtins.elem "headset" (names desktop) && builtins.elem "caffeine" (names desktop);
assert desktop.programs.zsh.shellAliases.hs == "headset";
assert !(ssh.programs.zsh.shellAliases ? hs) && !(empty.programs.zsh.shellAliases ? hs);
assert
  !(builtins.elem "worktrunk" (names empty)) && !(empty.xdg.configFile ? "worktrunk/config.toml");
assert absent ssh [
  "spotify"
  "pavucontrol"
  "headset"
  "caffeine"
  "google-chrome"
  "pgadmin4-wrapped"
  "mqtt-explorer"
  "rustdesk"
];
assert !(ssh.home.file ? ".pgadmin/config_local.py");
assert
  !ssh.services.picom.enable && !ssh.services.screen-locker.enable && !ssh.programs.kitty.enable;
assert
  !ssh.stylix.targets.gtk.enable
  && !ssh.stylix.targets.qt.enable
  && !ssh.stylix.targets.fontconfig.enable;
assert !laptop.programs.autorandr.enable && !(laptop.systemd.user.services ? xplugd);
assert builtins.elem "yubikey-manager" (names laptop) && builtins.elem "libfido2" (names laptop);
assert
  desktop.systemd.user.services.cloud-sql-proxy-dev == ssh.systemd.user.services.cloud-sql-proxy-dev;
assert
  desktop.systemd.user.services.cloud-sql-proxy-prod
  == ssh.systemd.user.services.cloud-sql-proxy-prod;
assert !((desktop.systemd.user.services.cloud-sql-proxy-prod.Install or { }) ? WantedBy);
assert absent guiOnly [
  "google-chrome"
  "pgadmin4-wrapped"
  "mqtt-explorer"
  "rustdesk"
];
assert lib.all (name: builtins.elem name (names desktop)) [
  "kitty-gl"
  "picom-gl"
  "imv-gl"
];
assert contains "--address 127.0.0.1 --port 1234"
  desktop.systemd.user.services.cloud-sql-proxy-dev.Service.ExecStart;
assert contains "--address 127.0.0.1 --port 4321"
  desktop.systemd.user.services.cloud-sql-proxy-prod.Service.ExecStart;
assert !((desktop.systemd.user.services.cloud-sql-proxy-dev.Install or { }) ? WantedBy);
assert contains "caffeine toggle"
  desktop.xsession.windowManager.i3.config.keybindings."Mod1+Shift+x";
assert lib.all (v: builtins.elem v desktop.xsession.importedVariables) [
  "DISPLAY"
  "XAUTHORITY"
];
assert desktop.systemd.user.services.xss-lock.Service.Environment == [ ];
assert builtins.elem "XDG_SESSION_ID" system.services.xserver.displayManager.importedVariables;
assert desktop.home.profileDirectory == "/etc/profiles/per-user/pontus";
assert desktop.home.sessionVariables.SUDO_EDITOR == "${desktop.home.profileDirectory}/bin/nvim";
assert desktop.programs.autorandr.enable && desktop.systemd.user.services ? xplugd;
assert desktop.services.ssh-agent.enable && !system.programs.ssh.startAgent;
assert !desktop.services.gnome-keyring.enable && !desktop.xdg.portal.enable;
assert desktop.home.stateVersion == "25.05" && ssh.home.stateVersion == "25.05";
assert import ./system.nix { inherit lib system; };
assert desktop.programs.rofi.settings.terminal == "kitty";
assert desktop.xsession.windowManager.i3.config.terminal == "kitty";
assert contains "${desktop.services.picom.package}/bin/picom"
  desktop.systemd.user.services.picom.Service.ExecStart;
assert contains desktop.pontus.gui.lockCommand
  desktop.xsession.windowManager.i3.config.keybindings."Mod1+x";
assert contains desktop.pontus.gui.lockCommand
  desktop.systemd.user.services.xss-lock.Service.ExecStart;
assert contains "--transfer-sleep-lock" desktop.systemd.user.services.xss-lock.Service.ExecStart;
assert desktop.services.screen-locker.xautolock.enable;
assert desktop.services.screen-locker.inactiveInterval == 15;
assert contains "-time 15" desktop.systemd.user.services.xautolock-session.Service.ExecStart;
assert contains "--notifier '" desktop.systemd.user.services.xss-lock.Service.ExecStart;
assert contains "/bin/idle-screen notify'" desktop.systemd.user.services.xss-lock.Service.ExecStart;
assert contains "/bin/idle-screen configure"
  desktop.systemd.user.services.xss-lock.Service.ExecStartPre;
assert !(ssh.systemd.user.services ? xss-lock) && !(ssh.systemd.user.services ? xautolock-session);
true
