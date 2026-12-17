# Install NixOS on the ThinkPad T16 Gen 4

For the private offline image use the [guided installer](guided-installer.md). The steps below are the independent manual route. Never mix their storage operations.

This runbook is a separate, manually performed rollout of the `nix-os` branch. Repository tests do not perform these steps. Read [migration.md](migration.md), [recovery.md](recovery.md) and [acceptance.md](acceptance.md) before starting. Keep the installer and an independent backup available throughout the migration.

The machine is `ProgrammeringsPontus`, ThinkPad T16 Gen 4 model `21QN004DMX`, with an approximately 1 TiB NVMe disk. Secure Boot stays disabled. The intended result has Windows, Arch and NixOS independently bootable.

## 1. Prepare backups and Windows

1. Make a verified backup of personal files, repositories, credentials, application profiles, container volumes and VM disks. Test reading selected files from the backup. Snapshots on the internal disk do not protect against a partitioning mistake or disk failure.
2. Save the BitLocker recovery key somewhere accessible without this laptop and confirm its key identifier matches Windows. Treat the key as a secret. Microsoft documents [BitLocker recovery](https://learn.microsoft.com/en-us/windows/security/operating-system-security/data-protection/bitlocker/recovery-process).
3. Save the disk partition table, `lsblk` output, current firmware boot entries, boot partitions and existing Arch configuration to an external backup. On Arch, replace the backup path with a mounted external filesystem, confirm it with `findmnt -T`, then run these commands manually.

   ```sh
   backup=/run/media/pontus/EXTERNAL/thinkpad-before-nixos
   findmnt -T "$(dirname "$backup")"
   mkdir -p "$backup"
   sudo sfdisk --dump /dev/nvme0n1 > "$backup/partition-table.sfdisk"
   lsblk -o NAME,SIZE,FSTYPE,UUID,PARTUUID,PARTLABEL > "$backup/lsblk.txt"
   sudo efibootmgr -v > "$backup/firmware-boot.txt"
   sudo bootctl --esp-path=/efi --boot-path=/boot status > "$backup/bootctl-status.txt"
   sudo bootctl --esp-path=/efi --boot-path=/boot list > "$backup/bootctl-list.txt"
   sudo tar -C /efi -cpf "$backup/esp.tar" .
   sudo tar -C /boot -cpf "$backup/xbootldr.tar" .
   sudo tar -tf "$backup/esp.tar"
   sudo tar -tf "$backup/xbootldr.tar"
   sha256sum "$backup/esp.tar" "$backup/xbootldr.tar" > "$backup/boot-backups.sha256"
   ```

   Keep an additional private backup of `/etc`, the selected home data, the explicitly installed Arch package list and CUPS configuration. These may contain secrets. Never add them to this repository. Record the observed persistent EFI overrides, `arch.conf` and three seconds. The loader files themselves currently specify a different timeout, so retain both the files and `bootctl` evidence.
4. In Windows, disable Fast Startup through Power Options. Disable Windows hibernation if needed with an administrator terminal using `powercfg /h off`. Save work first. Follow Windows guidance for BitLocker during disk changes, including suspending and later resuming protection if Windows requires it.
5. Use Windows Disk Management to shrink the Windows volume. Release at least 150 GiB, preferably 200–300 GiB, after comparing the built system and selected data sizes. Leave the released area unallocated. If shrinking fails or space is insufficient, stop and reconsider the layout. Keep Arch partitions intact.
6. Boot Windows once after resizing, confirm it works and that BitLocker protection is restored. Perform a full shutdown with `shutdown /s /t 0`. Never switch operating systems while another installation is hibernated. This also applies after NixOS or Arch hibernation.

## 2. Verify the repository and capacity

On Arch, use the existing Git checkout and verify `git branch --show-current` prints `nix-os`. Preserve the original Arch branch. New source files must be visible to Git before flake evaluation. Use ordinary Git flake references such as `.`. A `path:` reference can copy ignored credentials and disk images into the public Nix store, and the repository guard rejects it.

```sh
nix flake check --no-build --no-update-lock-file
nix build --dry-run --no-link \
  .#nixosConfigurations.ProgrammeringsPontus.config.system.build.toplevel
nix build --dry-run --no-link \
  '.#homeConfigurations.pontus@ssh-minimal.activationPackage'
df -h / /nix/store /boot /efi
```

Arch had approximately 28 GiB available during planning. Compare Nix's additional download/unpacked estimates with available space and leave room for build temporary files and normal Arch use. Estimates omit some build-time requirements. Use another build machine or defer the build to the new storage if headroom is insufficient. Do not remove generations or snapshots automatically.

When capacity permits, complete the two builds and checks. They do not activate the system.

```sh
nix build --no-link \
  .#nixosConfigurations.ProgrammeringsPontus.config.system.build.toplevel
nix build --no-link \
  '.#homeConfigurations.pontus@ssh-minimal.activationPackage'
nix flake check --no-update-lock-file
```

For a completed toplevel, inspect its closure and boot artifacts. Kernel/initrd space is separate from the complete closure. Re-evaluate these measurements after changing the kernel or initrd.

```sh
system_path=$(nix path-info .#nixosConfigurations.ProgrammeringsPontus.config.system.build.toplevel)
nix path-info -Sh "$system_path"
du -Lh "$system_path/kernel" "$system_path/initrd"
du -sh /boot/* /efi/EFI/*
df -h /boot /efi
```

The initial 26.11 kernel and initrd built from this checkout measured 14.0 MiB and 28.8 MiB respectively. Five distinct pairs of that size would use about 214 MiB before overhead. The measured XBOOTLDR free space was 1.9 GiB and the ESP had 222 MiB free. Check again at installation.

The 2 GiB XBOOTLDR already contains Arch kernels and initrds. Budget for up to five distinct NixOS kernel/initrd pairs plus temporary update space and existing Arch files. Shared artifacts can reduce actual usage. Five generations are an upper limit, not a guarantee of fit. If space is insufficient, reduce `boot.loader.systemd-boot.configurationLimit` in the repository before installation and rebuild. Keep at least one known-good NixOS generation after installation. Preserve every Arch and Windows boot file.

## 3. Boot the installer and inspect targets

Download an official x86_64 NixOS **26.11** installer from [NixOS downloads](https://nixos.org/download/), verify its published checksum, write it to a USB drive and boot it in UEFI mode. Use the [NixOS manual installation guide](https://nixos.org/manual/nixos/stable/#sec-installation-manual) alongside this machine-specific layout. Avoid automatic disk-layout choices in a graphical installer.

Become root in the live installer. The following commands are intended for a root Bash shell. Connect networking, then inspect the disk before making changes.

```sh
sudo -i
bash
test -d /sys/firmware/efi || { echo 'Stop: installer is not booted in UEFI mode'; exit 1; }
lsblk -o NAME,PATH,SIZE,FSTYPE,UUID,PARTUUID,PARTLABEL,MOUNTPOINTS
parted /dev/nvme0n1 unit GiB print free
swapon --show
```

Use the identifiers below to confirm that this is the expected disk. Partition numbering is observational. The new partition may receive number 7 while occupying the hole released from Windows before partition 4.

| Existing use | Expected size | PARTUUID |
| --- | --- | --- |
| EFI, mounted at `/efi` | 260 MiB | `2723cb61-bacc-4662-80be-0e64eafada37` |
| Microsoft reserved | 16 MiB | `0d58870e-26b1-4aca-9df5-86c4e68fc4ed` |
| Windows BitLocker | Smaller after shrinking | `c24dee17-a600-448c-bf2b-de24ae64ec67` |
| XBOOTLDR, mounted at `/boot` | 2 GiB | `94d34654-7e9f-49c0-b893-558c244f53f9` |
| Arch swap | 33 GiB | `52381766-59a8-45ce-9c49-9f1bd861faf9` |
| Arch Btrfs | 455.3 GiB | `81281df3-af6c-47d6-847d-6610246a80bf` |

Stop if any existing identifier, boundary or expected filesystem differs. Confirm the new free area corresponds exactly to the Windows shrink. Do not mount Arch Btrfs or Windows during installation. If the live environment activated Arch swap, disable that specific swap with `swapoff /dev/disk/by-partuuid/52381766-59a8-45ce-9c49-9f1bd861faf9` and verify `swapon --show` again. Never run `swapon -a` from Arch's fstab.

## 4. Create only the new storage

This section destroys data on its explicitly selected targets. It is an interactive rollout procedure. Execute each stage only after checking its target and output. It is not a script to paste as a whole, and it is not safe to repeat after installation.

Open `cfdisk /dev/nvme0n1`. Select only the verified free area released from Windows. Create one partition there, use the Linux LUKS type and give it the GPT partition name `nixos-crypt`. If the interface cannot set the name, use `parted /dev/nvme0n1 name N nixos-crypt` with the newly created partition number after inspecting the table. Review the complete pending table before writing. Do not initialize a new partition table, move existing boundaries or format either boot partition.

After writing, run `udevadm settle` and inspect again.

```sh
lsblk -o NAME,PATH,SIZE,FSTYPE,PARTUUID,PARTLABEL,MOUNTPOINTS
parted /dev/nvme0n1 unit GiB print free
readlink -f /dev/disk/by-partlabel/nixos-crypt
lsblk -nrpo NAME,PARTLABEL /dev/nvme0n1
```

Verify exactly one partition on this disk has label `nixos-crypt`, it lies entirely in the released range, and all six original partition boundaries and identifiers are preserved. Save the new partition's PARTUUID privately with the backup. Labels are not proof of a safe target by themselves.

Resolve the reviewed partition and inspect signatures. The expected new target has no filesystem signature. If signatures exist, stop and establish why before any formatting.

```sh
new_partition=$(readlink -f /dev/disk/by-partlabel/nixos-crypt)
test -b "$new_partition" || exit 1
test "$(lsblk -dnro PKNAME "$new_partition")" = nvme0n1 || exit 1
test "$(lsblk -dnro TYPE "$new_partition")" = part || exit 1
test "$(lsblk -nrpo PARTLABEL | grep -cx nixos-crypt)" = 1 || exit 1
test "$(lsblk -dnro PARTLABEL "$new_partition")" = nixos-crypt || exit 1
new_uuid=$(blkid -s PARTUUID -o value "$new_partition")
case "$new_uuid" in
  ''|2723cb61-bacc-4662-80be-0e64eafada37|0d58870e-26b1-4aca-9df5-86c4e68fc4ed|c24dee17-a600-448c-bf2b-de24ae64ec67|94d34654-7e9f-49c0-b893-558c244f53f9|52381766-59a8-45ce-9c49-9f1bd861faf9|81281df3-af6c-47d6-847d-6610246a80bf)
    echo 'Stop, target is missing an identifier or belongs to the original layout'
    exit 1
    ;;
esac
lsblk -o NAME,SIZE,FSTYPE,PARTUUID,PARTLABEL,MOUNTPOINTS "$new_partition"
wipefs --no-act "$new_partition"
pvs
vgs
lvs
```

Confirm `/mnt` is unused and unmounted before creating any filesystems. Check the live console keymap. The configured initrd uses `sv-latin1`. Set `loadkeys sv-latin1` on the installer console and check a non-secret sample before entering a passphrase.

Confirm no existing volume group named `nixos`, no mapping named `cryptroot`, and no mounted filesystem or active swap on the selected partition. Match the displayed PARTUUID to the just-recorded new identifier. Then create LUKS2 with a strong passphrase.

```sh
cryptsetup luksFormat --type luks2 "$new_partition"
cryptsetup open "$new_partition" cryptroot
cryptsetup status cryptroot
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS "$new_partition"
```

Back up the LUKS header to the external private backup with `cryptsetup luksHeaderBackup "$new_partition" --header-backup-file /PATH/ON/EXTERNAL/nixos-luks-header.img`. Protect that backup as sensitive material. Inspect `cryptsetup status` to confirm `cryptroot` maps the new partition before creating LVM.

```sh
pvcreate /dev/mapper/cryptroot
vgcreate nixos /dev/mapper/cryptroot
lvcreate -L 36G -n swap nixos
lvcreate -l 100%FREE -n system nixos
pvs -o pv_name,vg_name,pv_size
lvs -o vg_name,lv_name,lv_size,devices
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS "$new_partition"
```

Confirm both LVs belong exclusively to `/dev/mapper/cryptroot`, with swap exactly 36 GiB. Formatting is limited to these two newly created LVs.

```sh
mkswap -L nixos-swap /dev/nixos/swap
mkfs.btrfs -L nixos-system /dev/nixos/system
mount /dev/nixos/system /mnt
for subvolume in @ @home @nix @log @homeSnapshots; do
  btrfs subvolume create "/mnt/$subvolume"
done
btrfs subvolume list /mnt
umount /mnt
```

## 5. Mount and inspect the target system

```sh
mount -o subvol=@,compress=zstd:3,noatime,ssd /dev/nixos/system /mnt
mkdir -p /mnt/home /mnt/nix /mnt/var/log /mnt/boot /mnt/efi
mount -o subvol=@home,compress=zstd:3,noatime,ssd /dev/nixos/system /mnt/home
mkdir -p /mnt/home/.snapshots
mount -o subvol=@nix,compress=zstd:3,noatime,ssd /dev/nixos/system /mnt/nix
mount -o subvol=@log,compress=zstd:3,noatime,ssd /dev/nixos/system /mnt/var/log
mount -o subvol=@homeSnapshots,compress=zstd:3,noatime,ssd /dev/nixos/system /mnt/home/.snapshots
mount -o umask=0077 /dev/disk/by-partuuid/2723cb61-bacc-4662-80be-0e64eafada37 /mnt/efi
mount -o umask=0077 /dev/disk/by-partuuid/94d34654-7e9f-49c0-b893-558c244f53f9 /mnt/boot
findmnt -R /mnt
lsblk -o NAME,SIZE,FSTYPE,UUID,PARTUUID,MOUNTPOINTS
swapon --show
df -h /mnt /mnt/nix /mnt/boot /mnt/efi
```

Inspect all seven mounts. The five Btrfs mounts use only the NixOS system LV. `/mnt/efi` and `/mnt/boot` must be the two existing FAT filesystems. No formatting command is used on either. Keep the Arch swap inactive. The new swap can remain inactive during installation. Set the snapshot directory permissions with `chmod 0750 /mnt/home/.snapshots` and `chown 0:1000 /mnt/home/.snapshots` after verifying that mount. Periodic TRIM passes discard information through LUKS, so an observer of the encrypted disk can infer which blocks are unused.

Verify the boot backup checksums and compare the existing `arch.conf`, `arch-lts.conf`, `arch-debug.conf`, their referenced kernels/initrds and `EFI/Microsoft/Boot/bootmgfw.efi` with the backups. Save a fresh backup if anything changed since the first backup. Ensure the external backup is independent of every `/mnt` filesystem.

## 6. Install the approved flake

Bring a clean copy of this repository, including `flake.lock`, to the installer. A Git clone of the reviewed `nix-os` branch is suitable. The installer needs the actual reviewed implementation commit, including new files, rather than an older remote branch. Record the commit and inspect `git status --short` before installation. Keep private data outside the checkout.

Copy that checkout into `/mnt/home/pontus/.config/home-manager` so the repository keeps its established location. Set `repo=/mnt/home/pontus/.config/home-manager` and inspect `"$repo/hosts/thinkpad/filesystems.nix"` against the mounted layout. Do not overwrite the repository's hardware or filesystem modules with `nixos-generate-config` output.

```sh
repo=/mnt/home/pontus/.config/home-manager
git -C "$repo" branch --show-current
git -C "$repo" status --short
nix --extra-experimental-features 'nix-command flakes' flake check \
  --no-build --no-update-lock-file "$repo"
nix --extra-experimental-features 'nix-command flakes' build --dry-run --no-link \
  "$repo#nixosConfigurations.ProgrammeringsPontus.config.system.build.toplevel"
```

Recheck capacity for the system closure and selected data. The Btrfs filesystem is shared by root, home, Nix, logs and home snapshots. Its nominal partition size includes a 36 GiB swap allocation and encryption/LVM overhead. Keep space for Nix generations, builds, snapshots and normal work. The retention settings limit snapshot counts and do not impose a disk quota.

Before installation, `bootctl --esp-path=/mnt/efi --boot-path=/mnt/boot status` should confirm the existing Arch default override. Preserve that override through the first boot test. If it is absent, establish the existing Arch default explicitly with `bootctl --esp-path=/mnt/efi --boot-path=/mnt/boot set-default arch.conf` before installation. This manual rollout action controls selection while the NixOS loader files are installed.

```sh
nixos-install --root /mnt --no-root-passwd \
  --flake "$repo#ProgrammeringsPontus"
nixos-enter --root /mnt -c 'passwd pontus'
nixos-enter --root /mnt -c 'passwd --lock root'
chown 1000:1000 /mnt/home/pontus /mnt/home/pontus/.config
chown -R 1000:1000 /mnt/home/pontus/.config/home-manager
```

Set a strong account password interactively. Passwords and hashes stay outside this repository. Root remains locked and `pontus` administers through sudo. The install updates shared loader binaries and `/efi/loader/loader.conf`, adds NixOS entries and preserves existing Arch/Windows files. The configuration disables automatic firmware boot registration changes.

Inspect the result before rebooting.

```sh
bootctl --esp-path=/mnt/efi --boot-path=/mnt/boot list
cat /mnt/efi/loader/loader.conf
ls -lh /mnt/boot/loader/entries
du -sh /mnt/boot/EFI/nixos
df -h /mnt/boot /mnt/efi
ls /mnt/boot/loader/entries/arch.conf /mnt/boot/loader/entries/arch-lts.conf /mnt/boot/loader/entries/arch-debug.conf
ls /mnt/efi/EFI/Microsoft/Boot/bootmgfw.efi
sync
umount -R /mnt
systemctl poweroff
```

## 7. Test boot before changing the default

Remove the installer and power on. Hold Space to display systemd-boot if necessary, then manually select the new NixOS entry. Keep the persistent `arch.conf` override until NixOS has booted successfully. The passphrase should unlock the new LUKS partition once, LVM should activate, and LightDM should allow `pontus` to log in with the newly set password.

Confirm the running system before making it the default.

```sh
cat /etc/os-release
hostname
id
for target in / /home /nix /var/log /home/.snapshots /boot /efi; do
  findmnt --mountpoint "$target" -o TARGET,SOURCE,FSTYPE,OPTIONS
done
swapon --show
cat /sys/power/resume
lsblk -o NAME,MAJ:MIN,SIZE,FSTYPE,PARTUUID,MOUNTPOINTS
systemctl --failed
systemctl --user --failed
```

`swapon` must list only the NixOS swap LV. Match the resume major/minor to that LV. Arch Btrfs and swap stay outside normal NixOS mounts. Complete the essential login, lock and storage checks in [acceptance.md](acceptance.md). If a check fails, use [recovery.md](recovery.md) and keep Arch as default.

After a successful NixOS test boot, clear the two persistent EFI overrides manually. Empty arguments remove the selected default and timeout overrides, allowing the declarative NixOS loader configuration to apply. See [bootctl](https://www.freedesktop.org/software/systemd/man/latest/bootctl.html).

```sh
sudo bootctl --esp-path=/efi --boot-path=/boot set-default ''
sudo bootctl --esp-path=/efi --boot-path=/boot set-timeout ''
sudo bootctl --esp-path=/efi --boot-path=/boot status
cat /efi/loader/loader.conf
```

The loader should now select NixOS with a five-second timeout and editing disabled. [recovery.md](recovery.md) includes the reverse commands.

## 8. Migrate data and prove triple boot

Follow [migration.md](migration.md) for selective restoration. Restore local wallpaper and greeter branding after confirming the initial fallback desktop works. Transfer credentials, browser state, private certificates and VPN state through private storage. Recreate containers and import VM definitions with their data. Check database consistency before copying persistent volumes.

Fully shut down NixOS. Boot Windows, verify normal login and BitLocker behavior, then fully shut it down. Boot Arch, verify its own root/home/swap and its preserved normal/LTS/debug menu entries. Fully shut down again, then boot NixOS and finish [acceptance.md](acceptance.md), including hibernation and resume. Resume a hibernated OS before booting another OS. Preserve Arch and the external backup throughout acceptance.
