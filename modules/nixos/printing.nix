{ pkgs, ... }:
{
  services.printing = {
    enable = true;
    openFirewall = false;
    # The XP-970 PPD ships in ESC/P-R 2. Keep the existing ESC/P-R driver too.
    drivers = [
      pkgs.epson-escpr
      pkgs.epson-escpr2
    ];
    cups-pdf.enable = true;
  };
}
