# Recover the ThinkPad boot menu and NixOS

For an interrupted guided run, start with the [stage evidence and resume rules](../installer/README.md). Verify the separately retained digest and the complete backup set as described in [guided installation](guided-installer.md). Its archives use relative file names. Do not apply a pre-shrink GPT to a resized or installed disk. The manual unlock steps below are for deliberate recovery only, outside an installer run.

Keep the NixOS 26.11 installer, the external backup from [installation.md](installation.md), the LUKS passphrase and the Windows BitLocker recovery key accessible. This runbook describes manual rollout actions. Repository builds do not execute them. Preserve the existing Windows and Arch installations during recovery.

## Select another system or restore Arch selection

Hold Space while systemd-boot starts to show its menu. Select `Arch Linux`, `Arch Linux (LTS)`, `Arch Linux (debug)` or Windows manually. A failed NixOS generation does not require changing partitions.

From a successfully booted Linux system using UEFI and the shared boot mounts, restore the observed persistent Arch default and three-second timeout.

```sh
sudo bootctl --esp-path=/efi --boot-path=/boot set-default arch.conf
sudo bootctl --esp-path=/efi --boot-path=/boot set-timeout 3
sudo bootctl --esp-path=/efi --boot-path=/boot status
```

This overrides `/efi/loader/loader.conf`. The repository keeps `canTouchEfiVariables = false`, so manual EFI selection remains a rollout decision. To return to the declarative NixOS default after another successful test boot, run `set-default ''` and `set-timeout ''`. These empty arguments remove the overrides. [bootctl documentation](https://www.freedesktop.org/software/systemd/man/latest/bootctl.html) describes these commands.

If systemd-boot cannot start, use the ThinkPad F12 firmware boot menu to select the existing Linux Boot Manager or Windows Boot Manager. Leave Secure Boot disabled. If the original firmware entry still points to a working loader, no firmware rewrite is needed.

## Roll back a NixOS generation

Choose a previous NixOS generation in systemd-boot. After login, inspect generations before choosing a permanent rollback.

```sh
sudo nix-env --profile /nix/var/nix/profiles/system --list-generations
sudo nixos-rebuild switch --rollback
```

The rollback command activates the previous system and updates its boot selection. It is an explicit live recovery action. If switching services is unsuitable, `sudo nixos-rebuild boot --rollback` updates the next boot without activating services now, then perform a normal shutdown and boot.

Home Manager is integrated into the NixOS generation. Rollback restores its declarative configuration, while personal data and application migrations remain on disk. A home snapshot can restore selected files, but it does not roll back root, `/nix`, containers or VM disks. Avoid overwriting a running browser/database with older files.

Keep the most recent known-good generation until acceptance is complete. If `/boot` space is low, inspect `df -h /boot /efi`, `du -sh /boot/EFI/nixos` and the generation list. Reduce the declarative generation limit deliberately and rebuild only when enough temporary space remains. Do not delete Arch kernels, initrds or Windows files to make room. The five-generation setting is an upper bound and does not reserve space.

## Unlock and mount NixOS from the installer

Boot the official installer in UEFI mode, become root and inspect identifiers before mounting. Do not format anything during recovery.

```sh
sudo -i
test -d /sys/firmware/efi
lsblk -o NAME,SIZE,FSTYPE,UUID,PARTUUID,PARTLABEL,MOUNTPOINTS
cryptsetup open /dev/disk/by-partlabel/nixos-crypt cryptroot
cryptsetup status cryptroot
vgchange -ay nixos
pvs -o pv_name,vg_name
lvs -o vg_name,lv_name,lv_size,devices
```

Check that `cryptroot` maps the recorded new partition and the `nixos` VG uses only that mapping. Match the label to the PARTUUID saved during installation. Do not activate Arch swap. Mount the five NixOS Btrfs subvolumes and the two shared boot partitions using the commands in [installation.md](installation.md#5-mount-and-inspect-the-target-system). Verify `findmnt -R /mnt` before entering the installed system.

If no previous generation boots, enter the mounted installation, inspect available generations and select a known-good one.

```sh
nixos-enter --root /mnt
nix-env --profile /nix/var/nix/profiles/system --list-generations
```

Choose the reviewed generation number with `nix-env --profile /nix/var/nix/profiles/system --switch-generation N`, substituting its real number, then run `/nix/var/nix/profiles/system/bin/switch-to-configuration boot`. This writes boot artifacts for that installed generation. Exit the chroot, verify `bootctl --esp-path=/mnt/efi --boot-path=/mnt/boot list`, unmount and boot it. Preserve an Arch default override until a successful test.

If the problem is a configuration defect, edit the existing checkout at `/home/pontus/.config/home-manager`, run evaluation and build checks, and use `nixos-rebuild boot --flake /home/pontus/.config/home-manager#ProgrammeringsPontus` from the entered installation. The existing mounted boot partitions must be present. Keep the known-good generation and avoid activation until ready.

A lost account password can be reset interactively with `nixos-enter --root /mnt -c 'passwd pontus'` after unlocking the new encrypted storage. No password or hash belongs in Git.

## Restore the shared boot files

Use this path when loader files were damaged or changed, after identifying the specific broken files. Both partitions are shared, so the complete pre-install backup represents the original Arch/Windows state. Restoring it can overwrite newer boot binaries or configuration. Review differences first.

From the installer, mount the existing ESP and XBOOTLDR at separate recovery directories. Inspect their PARTUUIDs and the backup destination before copying.

```sh
mkdir -p /mnt-esp /mnt-xboot
mount /dev/disk/by-partuuid/2723cb61-bacc-4662-80be-0e64eafada37 /mnt-esp
mount /dev/disk/by-partuuid/94d34654-7e9f-49c0-b893-558c244f53f9 /mnt-xboot
findmnt --mountpoint /mnt-esp
findmnt --mountpoint /mnt-xboot
ls /mnt-xboot/loader/entries
ls /mnt-esp/EFI
```

Set `backup` to the mounted external backup directory from installation, verify `sha256sum -c "$backup/boot-backups.sha256"` using its original paths or explicitly verify each archive, then inspect both archive listings. Restore only reviewed missing or damaged files with `tar -C /mnt-esp -xpf "$backup/esp.tar" PATH` or the corresponding XBOOTLDR archive and relative path. For a deliberate complete original-file restoration, omit `PATH` after reviewing both archives. Extraction overlays existing files, preserving additional NixOS files. It does not wipe the partitions.

The original loader configuration lives in `/efi/loader/loader.conf`. Original Arch entries and their referenced kernels/initrds live in `/boot`. Windows uses `EFI/Microsoft/Boot/bootmgfw.efi` on the ESP. The backup includes the original systemd-boot and fallback EFI binaries. Restore coherent entry/artifact sets and inspect `bootctl --esp-path=/mnt-esp --boot-path=/mnt-xboot list` afterwards. `sync`, unmount the two partitions, and test the original entries.

If bootloader binaries need reinstalling rather than restoring, first verify backups and use the explicitly mounted paths. A manually authorized `bootctl --esp-path=/mnt-esp --boot-path=/mnt-xboot --variables=no install` installs the installer's systemd-boot without changing firmware registration. It can replace shared loader files, so compare `/mnt-esp/loader/loader.conf` afterwards and restore the intended Arch default. Avoid `bootctl remove`, blanket cleanup, partition recreation or formatting.

If the firmware entry itself is missing, restoring files does not recreate it. Use the firmware's boot-from-file facility for `EFI/systemd/systemd-bootx64.efi` or `EFI/BOOT/BOOTX64.EFI` where available. Firmware registration repair is a separate explicit administrator action. Compare the saved `efibootmgr -v` output and the verified ESP before considering it.

## Encryption, resume and data problems

If the passphrase fails, confirm the selected partition's PARTUUID and keyboard layout first. `cryptsetup luksDump` can inspect a LUKS header. Header restoration is destructive to the current header and must be considered only after confirming header damage, the exact partition and a matching private backup. A header backup does not replace the passphrase and is not a data backup.

If hibernation fails, keep using a normal full shutdown until fixed. Check `swapon --show`, `cat /sys/power/resume`, `lsblk -o NAME,MAJ:MIN,SIZE,FSTYPE` and `journalctl -b -1`. Resume must target the 36 GiB NixOS swap LV inside LUKS. Never substitute Arch swap. Do not boot another OS against filesystems belonging to a hibernated system. Do not manually mount or alter the encrypted system while a valid hibernation image must still be resumed.

For home snapshots, inspect `snapper -c home list` and restore selected files after closing the applications that own them. Copy recoverable current data to private external storage first. Count retention does not guarantee free disk space. Files under `/nix`, `/var/log`, root and Arch are outside the configured home snapshot scope. Consult [migration.md](migration.md) for data restoration and [acceptance.md](acceptance.md) before retrying physical rollout checks.
