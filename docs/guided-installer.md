# Guided offline installation for ProgrammeringsPontus

**Development workflow. Do not use a development image for physical installation.** Require a clean reviewed revision, verified image and complete [disposable verification matrix](../tests/installer/vm/README.md) before rollout. The [manual installation guide](installation.md) is a separate route. Do not combine their partitioning or boot steps.

## Private builds and evidence

Use an x86_64-linux builder and this Git checkout on the reviewed `nix-os` revision. The machine-specific export includes its configured Git identity, work service identifiers and device IDs. Keep all media and artifacts private. Review tracked files and links for secrets and personal files before building. Never use a raw path flake. Account for the coexisting temporary SquashFS and ISO, downloads, the target closure, separate writable guest disks and normal usage. No automatic cleanup is part of this procedure.

```bash
set -eu
git status --short --branch
test "$(git branch --show-current)" = nix-os
test -z "$(git status --porcelain)"
git ls-files -s | awk '$1 == "120000" {print}'
df -h / /nix/store /nix/var/nix/builds /tmp
nix build --dry-run --no-link .#thinkpad-installer
nix flake check --no-build --no-update-lock-file
nix develop --command statix check .
nix develop --command deadnix --fail .
nix build --no-link .#install-thinkpad .#checks.x86_64-linux.installer
target=$(nix build --no-link --print-out-paths .#nixosConfigurations.ProgrammeringsPontus.config.system.build.toplevel)
nix path-info -Sh "$target"
nix build --no-link '.#homeConfigurations.pontus@ssh-minimal.activationPackage'
nix flake check --no-update-lock-file
out=$(nix build --no-link --print-out-paths .#thinkpad-installer)
set -- "$out"/iso/*.iso
test "$#" -eq 1 && test -f "$1"
iso=$1
bytes=$(stat -Lc %s "$iso")
umask 077
record=$(mktemp -d "$HOME/thinkpad-release.XXXXXXXX")
git rev-parse HEAD > "$record/revision"
sha256sum flake.lock > "$record/lock.sha256"
printf '%s\n' "$target" > "$record/target"
printf '%s\n' "$bytes" > "$record/bytes"
sha256sum "$iso" | tee "$record/iso.sha256"
sha256sum -c "$record/iso.sha256"
printf 'Save this private release record separately %s\n' "$record"
nix run .#installer-vm -- self-test
```

Record build and tool versions, test outcomes and any skipped cases with the record. Check the actual image with `xorriso -indev "$iso" -report_el_torito plain -report_system_area plain`. Inspect the store registration, source export and installed profile inside the no-network guest. Verify `nix --offline store verify --recursive --no-trust "$target"` with the recorded target path. Verify that only intended configuration data is present, and no credentials, history, agent state or VM artifacts. Keep the image available in a protected location outside the checkout. A no-link build is not a permanent GC root.

## Arch preparation

1. Test restores of personal backups including credentials, repositories, private application data, container volumes, VM disks and firmware state. Keep the matching BitLocker key accessible off-device. The installer backup covers storage metadata and boot files only. Keep an independent recovery drive.
2. Build the CLI with `cli=$(nix build --no-link --print-out-paths .#install-thinkpad)`. From a local virtual console record `echo "$cli/bin/install-thinkpad"`. Use a root login on a real VT, with `tty` reporting `/dev/ttyN`. If sudo allocates a pseudoterminal run `openvt -s -- bash -l` from the local root shell and verify `tty` again. Exit both shells after use. In that shell set `tool` to the exact printed store executable. Run `"$tool" --help` and `"$tool" --check`. The unshrunk Arch inventory can pass preparation checks. `--dry-run` needs the released space.
3. Identify an already provisioned, trusted private external filesystem, separate from the installer stick and NVMe. Review `lsblk -o NAME,PATH,TYPE,MODEL,SERIAL,SIZE,TRAN,FSTYPE,UUID,MOUNTPOINTS`. For encrypted media unlock only the verified external partition with `cryptsetup open "$external_partition" thinkpad-backup` and set `external=/dev/mapper/thinkpad-backup`. Use the same procedure after booting the ISO. Never format the recovery medium.

```bash
set -eu
: "${external:?Set the verified external filesystem path}"
lsblk -s -o NAME,TYPE,SIZE,MODEL,TRAN,SERIAL "$external"
mkdir -m 0700 /run/thinkpad-backup
mount -o nodev,nosuid,noexec "$external" /run/thinkpad-backup
findmnt --mountpoint /run/thinkpad-backup
backup=/run/thinkpad-backup/pontus
# Create once on Arch. On the ISO use the existing directory.
mkdir -m 0700 "$backup"
"$tool" --backup --backup-dir "$backup"
```

Require a durable Linux filesystem with root-owned safe ancestors, a root-owned 0700 backup directory, at least three times the boot file sizes plus 256 MiB spare and room for the journal and header. Save the **printed manifest SHA-256 separately**. Independently compare `sha256sum "$setdir/manifest.json"` against it for the printed backup set path. From inside that set verify `jq -r '.files | to_entries[] | "\(.value)  \(.key)"' manifest.json | sha256sum -c -` and examine `tar -tf esp.tar` and `tar -tf xbootldr.tar`. Keep the original set. If Windows legitimately changes boot files, review differences and create and independently verify another set on Arch. Never edit a set. Flush and unmount the external medium with `sync`, `umount /run/thinkpad-backup` and, if applicable, `cryptsetup close thinkpad-backup`.

Disable Windows Fast Startup and hibernation as appropriate, follow Windows BitLocker precautions, and shrink **only in Windows Disk Management**. Leave the space unallocated. Release at least 150 GiB after alignment, preferably 200–300 GiB, including 36 GiB swap, the measured system, selected data, 2 GiB metadata and 32 GiB growth. Test Windows, restore protection and fully shut down with `shutdown /s /t 0`. Never switch operating systems with a hibernated installation.

## Later USB rollout by the owner

These destructive steps are outside build and VM testing. Verify the retained checksums and revision and the single ISO path above. Unplug the backup drive. Identify the expendable **whole** USB by comparing model, transport, serial and size before and after insertion. Verify every child is unmounted and unused, with no holders or swap. Stop if anything is unclear. Compare actual bytes even on a nominal 32 GB stick. Aim for 268435456 bytes spare. If it will not fit, use a 64 GB device.

```bash
set -eu
set -o pipefail
sha256sum -c "$record/iso.sha256"
test "$(sha256sum "$iso")" = "$(cat "$record/iso.sha256")"
lsblk -o PATH,TYPE,TRAN,MODEL,SERIAL,SIZE,MOUNTPOINTS
read -r -p 'Verified expendable USB whole-disk path: ' usb
test -b "$usb"
test "$(lsblk -dnro TYPE "$usb")" = disk
test "$(lsblk -dnro TRAN "$usb")" = usb
lsblk -o PATH,TYPE,TRAN,MODEL,SERIAL,SIZE,MOUNTPOINTS "$usb"
test -z "$(lsblk -nrpo MOUNTPOINTS "$usb" | tr -d '[:space:]')"
bytes=$(stat -Lc %s "$iso")
capacity=$(sudo blockdev --getsize64 "$usb")
test "$capacity" -ge "$bytes"
echo "$((capacity - bytes)) bytes spare"
read -r -p "Type ERASE $usb after checking all identities: " approval
test "$approval" = "ERASE $usb"
sudo dd if="$iso" of="$usb" bs=4M conv=fsync status=progress
sudo blockdev --flushbufs "$usb"
sudo head -c "$bytes" "$usb" | cmp - "$iso"
```

## Offline console and acceptance

Use F12, UEFI, Secure Boot disabled, AC power and no network. Use a local root VT. Check `swapon --show` is empty, `findmnt` shows no internal mounts and the live system matches the reviewed release. Stop on any unexpected activation. Run `loadkeys sv-latin1` and test harmless Swedish text. Mount the separate backup as above, skipping directory creation inside the backup filesystem. Set `backup=/run/thinkpad-backup/pontus`.

```bash
install-thinkpad --check
install-thinkpad --dry-run
install-thinkpad --install --backup-dir "$backup"
```

Help exits 0 without root. All other modes require root. Status 0 means the mode completed its stated checks, 1 means blocked, incomplete, failed or cancelled, 2 means invalid arguments. Check and preview defer boot inspection, full closure verification, trusted backup selection and human attestations. Read the proposed half-open range and inclusive last sector, exact bytes and boot plan. Compare the fingerprint with the backup. Enter the separately retained digest, data allowance and confirmations. The first creation phrase authorizes irreversible storage changes. Enter the LUKS passphrase directly into cryptsetup. Protect the header as sensitive even after passphrase changes. The separate `WRITE ESP XBOOTLDR` phrase authorizes shared boot writes. Allowed changes include the systemd and fallback EFI loaders, ESP loader.conf and random seed, XBOOTLDR loader/entries.srel (new type1 marker only), NixOS entries and kernel/initrd files. Existing NixOS namespaces block a fresh install because the pinned loader can delete stale artifacts there. Existing Arch and Microsoft files and EFI selections must survive.

If interrupted, follow the [resume table](../installer/README.md) and [recovery guide](recovery.md). Run `install-thinkpad --resume --backup-dir "$backup"` only at a proven boundary. `install-thinkpad --verify --backup-dir "$backup"` checks an already accessible target under `/mnt`. It never unlocks or mounts anything and reports incomplete after cleanup when the target is closed. The installer sets the user password interactively, locks root, verifies the source export and closes its own resources. It never reboots.

After success unmount the backup safely, power off manually, remove USB, hold Space and choose NixOS. Verify unlock, login, sudo, Home Manager, seven mounts, encrypted swap and recovery. Fully shut down between systems and confirm Windows, BitLocker and each Arch entry. Complete [physical acceptance](acceptance.md) and [selective migration](migration.md). Only after successful tests may the owner clear the persistent overrides as described in [manual installation, section 7](installation.md#7-test-boot-before-changing-the-default). Restore `arch.conf` and timeout 3 as described in recovery.

The writable `~/.config/home-manager` is an export with `REVISION`, not a clone. Before future rebuilds clone the verified private remote to a separate directory, check out the reviewed revision, compare `git rev-parse HEAD`, the lock digest and files against the export, and preserve local changes separately. Move the export aside to a fresh name before placing the verified checkout at the usual path. Never initialize or evaluate a raw working tree containing secrets.
