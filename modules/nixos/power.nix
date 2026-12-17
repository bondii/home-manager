{ lib, pkgs, ... }:
let
  wakeHelper = pkgs.writeShellApplication {
    name = "disable-acpi-wake-usbc";
    runtimeInputs = [
      pkgs.gawk
      pkgs.util-linux
    ];
    text = builtins.readFile ../../lib/disable-acpi-wake-usbc.sh;
  };
  wakeCommand = lib.getExe wakeHelper;
  controllers = [
    "0000:c6:00.0"
    "0000:c6:00.3"
    "0000:c6:00.4"
    "0000:c6:00.5"
    "0000:c6:00.6"
  ];
in
{
  powerManagement = {
    enable = true;
    resumeCommands = wakeCommand;
  };
  services = {
    logind.settings.Login = {
      HandleLidSwitch = "ignore";
      HandleLidSwitchExternalPower = "ignore";
      HandleLidSwitchDocked = "ignore";
      IdleAction = "suspend";
      IdleActionSec = "90min";
    };
    tlp = {
      enable = true;
      # TLP 1.10.2 uses AC/BAT/SAV for performance/balanced/power-saver.
      # Verified against its defaults.conf and func.d/45-tlp-func-gpu.
      settings = {
        AMDGPU_ABM_LEVEL_ON_AC = 0;
        AMDGPU_ABM_LEVEL_ON_BAT = 0;
        AMDGPU_ABM_LEVEL_ON_SAV = 0;
      };
    };
    udev.extraRules =
      lib.concatMapStringsSep "\n" (controller: ''
        ACTION=="add|change", SUBSYSTEM=="pci", KERNEL=="${controller}", ATTR{power/wakeup}="disabled"
      '') controllers
      + ''
        ACTION=="change", SUBSYSTEM=="power_supply", RUN+="${wakeCommand}"
      '';
  };
  systemd.services.disable-acpi-wake-usbc = {
    description = "Disable USB-C controller wake sources";
    wantedBy = [ "multi-user.target" ];
    after = [ "tlp.service" ];
    serviceConfig = {
      Type = "oneshot";
      ExecStart = wakeCommand;
    };
  };
}
