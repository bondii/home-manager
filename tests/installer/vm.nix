{ pkgs, iso }:
let
  source = pkgs.lib.fileset.toSource {
    root = ./vm;
    fileset = pkgs.lib.fileset.fileFilter (file: file.hasExt "py") ./vm;
  };
in
pkgs.writeShellApplication {
  name = "installer-vm";
  runtimeInputs = with pkgs; [
    python3
    qemu_full
    dosfstools
    mtools
    btrfs-progs
    util-linux
    e2fsprogs
    coreutils
  ];
  text = ''
    exec python3 ${source}/harness.py \
      --layout ${../../installer/layout.json} \
      --iso-directory ${iso}/iso \
      --ovmf-code ${pkgs.OVMFFull.fd}/FV/OVMF_CODE.fd \
      --ovmf-vars ${pkgs.OVMFFull.fd}/FV/OVMF_VARS.fd "$@"
  '';
}
