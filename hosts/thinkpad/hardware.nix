{ modulesPath, ... }:
{
  imports = [ (modulesPath + "/installer/scan/not-detected.nix") ];
  nixpkgs.hostPlatform = "x86_64-linux";
  boot.initrd.availableKernelModules = [
    "nvme"
    "xhci_pci"
    "thunderbolt"
    "usb_storage"
    "uas"
    "sd_mod"
    "usbhid"
  ];
  boot.kernelModules = [
    "kvm-amd"
    "mt7925e"
    "r8169"
  ];
  services.libinput.touchpad.naturalScrolling = true;
  services.xserver.inputClassSections = [
    ''
      Identifier "Elan TrackPoint"
      MatchProduct "TPPS/2 Elan TrackPoint"
      Driver "libinput"
      Option "AccelSpeed" "0.3"
      Option "AccelProfile" "flat"
      Option "ScrollPixelDistance" "50"
    ''
    ''
      Identifier "Kensington SlimBlade Pro"
      MatchProduct "Kensington SlimBlade Pro Trackball(2.4GHz Receiver)"
      MatchIsPointer "on"
      Option "TransformationMatrix" "0.4 0 0 0 0.4 0 0 0 1"
    ''
  ];
}
