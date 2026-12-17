{ pkgs, ... }:
{
  hardware = {
    enableRedistributableFirmware = true;
    cpu.amd.updateMicrocode = true;
    graphics.enable = true;
    bluetooth = {
      enable = true;
      powerOnBoot = false;
    };
  };
  services = {
    xserver.videoDrivers = [ "amdgpu" ];
    blueman.enable = true;
    fwupd.enable = true;
    hardware.bolt.enable = true;
    pcscd = {
      enable = true;
      plugins = [ pkgs.ccid ];
    };
    # Bazecor ships 60-dygma.rules for USB, HID and bootloader mode.
    udev.packages = [
      pkgs.bazecor
      pkgs.yubikey-personalization
    ];
  };
  environment.systemPackages = with pkgs; [
    bazecor
    pcsc-tools
    bluez
  ];
}
