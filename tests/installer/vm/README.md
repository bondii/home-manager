# Disposable release image verification

This harness uses regular files for every guest disk and private OVMF variable store. It attaches no host block device, host firmware variables, shared directories, network interface or USB passthrough. Its fixtures contain invented boot files and a minimal BitLocker identification header. They contain no Windows installation, Arch installation, user sectors or real credentials. Production installer checks stay enabled.

The full suite is operator driven through a QEMU console. The harness automates fixture creation, isolation, snapshots, abrupt guest power cuts and disk/boot/firmware observation. A successful harness invocation alone does not establish a successful installation. Keep the guest observations and stage results alongside the generated reports.

## Commands and capacity

Run the cheap helper tests without an ISO or VM.

```sh
python3 -B tests/installer/vm/test_harness.py
```

The seven tests exercise GPT copies and CRCs, unchanged original metadata, the old gap exclusion, sparse copying and symlink rejection, synthetic BitLocker recognition, real QCOW2 write observation and firmware value extraction. QEMU utilities and `blkid` tests skip explicitly if their tools are unavailable. The packaged command supplies those tools.

Build the image and harness separately from ordinary CI.

```sh
nix build --no-link .#thinkpad-installer
harness=$(nix build --no-link --print-out-paths .#installer-vm)
"$harness/bin/installer-vm" self-test
```

Use a new private work directory outside every Git checkout. Set `work` to a new name on trusted scratch storage. The early fixture and boot-only cases require 2 GiB free for sparse filesystem metadata and comparison scratch. Each full write case requires 40 GiB free before launch. This budget covers the measured 26.3 GiB target, virtual backup growth, approximately 2.3 GiB temporary FAT inspection and headroom. It excludes the already built ISO. Recheck the target closure after changes and use more space when its size increases. Each case gets fresh overlays and can consume another target closure. Existing case directories are retained. The harness never deletes previous cases or collects Nix generations.

```sh
work=/PATH/ON/TRUSTED/SCRATCH/new-installer-vm-run
"$harness/bin/installer-vm" prepare --work-dir "$work"
"$harness/bin/installer-vm" launch --work-dir "$work" --case prepare
```

The synthetic NVMe has the exact byte size, original GPT IDs, starts, names, flags and filesystem IDs from `installer/layout.json`. Windows is shortened by exactly 250 GiB. The old 2 GiB gap remains outside the released range. QEMU supplies the pinned product name and NVMe model, 512-byte sectors and synthetic serial `SYNTHETIC-ONLY`. The virtual backup is a separate 8 GiB USB-backed ext4 image. The ISO is a read-only removable drive. The harness uses KVM when accessible and TCG otherwise. TCG installation and installed desktop boot can take substantially longer.

For an early boot-only check before preparing and sealing firmware, use a fresh `boot` case. It requires the same small scratch allowance. The unprepared firmware comparison is diagnostic because OVMF still needs to discover its initial boot entries.

```sh
"$harness/bin/installer-vm" launch --work-dir "$work" --case boot --headless
```

From another terminal, capture the boot console, then stop only that disposable guest.

```sh
"$harness/bin/installer-vm" capture --work-dir "$work/boot"
"$harness/bin/installer-vm" power-cut --work-dir "$work/boot"
"$harness/bin/installer-vm" observe --work-dir "$work" --case boot
```

`capture` creates a private `screen.ppm` and refuses to replace it. Capture only harmless boot or inventory screens. Do not capture passphrase or password entry. No serial transcript is recorded. Keep screenshots and reports private because the release image contains approved machine configuration values.

## Prepare a reusable synthetic baseline

Inside the preparation guest, use the local console, become root, and confirm the synthetic serial before proceeding.

```sh
sudo -i
openvt -s -- bash -l
tty
cat /sys/class/nvme/nvme0/serial
mkdir -m 0700 /fixture-input
mount -o ro,nodev,nosuid,noexec /dev/disk/by-label/installer-backup /fixture-input
cp /fixture-input/vm-fixture.py /run/vm-fixture.py
umount /fixture-input
python3 /run/vm-fixture.py prepare
```

The fixture helper additionally requires QEMU DMI vendor, synthetic NVMe serial and virtual-machine detection. It refuses physical execution. It writes the `arch.conf` and three-second persistent overrides only in the private guest OVMF store, mounts the synthetic FAT volumes and invokes the production backup library to create and verify a backup set. Save its printed digest separately from the virtual backup media. It also checks that the private OVMF boot order and entries are present. Stop if firmware initialization did not produce them. Review this baseline before sealing it.

This phase exercises the backup library with synthetic live evidence. It does not exercise the Arch-only CLI preparation gate or prove real Arch mount validation. The synthetic BitLocker header exercises identification only. Physical Windows shrink, BitLocker protection and recovery remain manual acceptance tasks.

Shut down the preparation guest normally, then seal its stopped disks and private variables.

```sh
poweroff
```

On the host, after QEMU exits, run the following command.

```sh
"$harness/bin/installer-vm" seal --work-dir "$work"
```

Do not reuse the preparation overlay after sealing. It retains its original backing filename, which now names the sealed baseline. All actual test cases start from the newly sealed baseline.

## Preview, cancellation and full install

Launch each case with a distinct fresh name and observe it after the guest stops.

```sh
"$harness/bin/installer-vm" launch --work-dir "$work" --case preview
"$harness/bin/installer-vm" observe --work-dir "$work" --case preview
"$harness/bin/installer-vm" launch --work-dir "$work" --case cancel
"$harness/bin/installer-vm" observe --work-dir "$work" --case cancel
"$harness/bin/installer-vm" launch --work-dir "$work" --case install
```

In the guest, confirm `swapon --show` is empty immediately after boot, and inspect `findmnt` before invoking the CLI. Check `/proc/cmdline` and failed services. Set `loadkeys sv-latin1` and type a harmless Swedish sample. Check that SSH is disabled, no internal filesystems are mounted, no storage mappings or VGs were activated and no network device is available. The host block report must show no NVMe writes during boot, preview or cancellation. A final empty-swap observation cannot prove swap was never activated during boot. Review boot logs and evaluated safeguards as well, and record this limitation if continuous boot observation is unavailable.

For CLI cases, mount only the virtual external backup. Read its UUID with `lsblk` and verify the mount before using it. Keep the saved digest available.

```sh
sudo -i
openvt -s -- bash -l
tty
mkdir -m 0700 /vm-backup
mount -o nodev,nosuid,noexec /dev/disk/by-label/installer-backup /vm-backup
chmod 0700 /vm-backup
install-thinkpad --check
install-thinkpad --dry-run
```

Use `install-thinkpad --install --backup-dir /vm-backup` for installation. Review the printed fingerprint, aligned range, capacity and irreversible commands. The typed creation phrase has the form `CREATE <fingerprint> <start>-<inclusive last>`. Shared boot approval uses `WRITE ESP XBOOTLDR`. Cancel the first storage approval in the cancellation case, then repeat cancellation at the separate shared boot approval in a distinct case copy. Save both results. Use newly invented disposable passphrases and user passwords. Enter them only in the guest terminal. Do not place them in host commands, artifacts, screenshots or transcripts.

Record the exact target profile, seven mount sources and options, filesystem identities, 36 GiB encrypted swap size, user password status, locked root status, sudo behavior, source export identity and backup verification. Check every referenced boot file, the persistent Arch default and timeout, firmware order and preserved-file comparison. Confirm that a second fresh `--install` refuses the existing state.

After a successful stopped install, boot the same case without attaching the ISO.

```sh
"$harness/bin/installer-vm" launch --work-dir "$work" --case install --reuse --installed
```

Hold Space and manually select NixOS. Unlock with the disposable passphrase, log in as `pontus`, test sudo and inspect the running generation, mounts, swap and resume device. The dummy Arch/Windows files cannot boot. Their hash preservation is the result this fixture can establish. Shut down the guest normally and observe the case again. Keep each `block-report.json` under a distinct filename before rerunning observation, since reports refuse replacement.

## Interruption matrix

Start each interruption case from the sealed baseline, install through the chosen stage and interrupt only that guest. The known journal stages are `partition`, `luks`, `header`, `pv`, `vg`, `swap-lv`, `system-lv`, `swap`, `btrfs`, `subvolumes`, `mounts`, `install`, `accounts`, `source`, `verified` and `complete`. The external journal is `run.json` beneath the selected backup directory.

A second guest console can observe a stage and stop the installer PID. Supply the actual root-owned installer Python PID from `ps`. The helper checks the VM again and reads the journal without changing it.

```sh
python3 /run/vm-fixture.py interrupt --journal /vm-backup/run.json --pid ACTUAL_PID --stage partition --when complete
```

Use `--when intent` to stop after durable intent but before proven completion. Stage transitions can occur faster than polling. If the helper misses the requested stage, the case is unverified and must be repeated with direct observation. A stopped process holds its resources. From the host, `installer-vm power-cut --work-dir "$work/partition"` quits QEMU abruptly, exercising loss of guest memory and unflushed writes. For a process-only failure, send a terminating signal to the exact stopped PID inside the guest, then observe cleanup separately. Do not infer a storage stage completed from its journal alone.

| Case | Failure to inject | Required observation on reopening |
| --- | --- | --- |
| `partition` | Immediately after GPT append and between intent/completion | Both GPT copies and all originals preserved, no guessed formatting |
| `luks` | After LUKS creation, including before journal completion | Known header identity or conservative refusal, never repeat `luksFormat` |
| `header` | Missing header backup or interrupted durable publication | Refuse progress until sensitive matching backup is proven |
| `pv`, `vg`, `swap-lv`, `system-lv` | Mid-LVM operation | Exact ownership evidence required, ambiguous partial state refuses continuation |
| `swap`, `btrfs` | After LV formatting | Refuse ambiguous formats, never repeat an initialization |
| `subvolumes`, `mounts` | After creation or partial mounting | Only known matching resources can be reopened or cleaned up |
| `transfer` | During closure transfer within `install` | No network fetch, exact profile evidence, conservative pending-install handling |
| `boot-write` | First actual shared boot-file write | Report partial boot writes, refuse blind reinstallation, permit deliberate manual file recovery |
| `accounts` | During or after password setup | Explicit account completion required, no hash output or persisted secrets |
| `source` | During export publication | No overwrite or symlink traversal, incomplete export prevents completion |
| `power-loss` | Durable intent followed by abrupt QEMU quit | Journal data checked against independently observed postconditions |
| `missing-backup` | Unmount the virtual backup before a subsequent transition | Abort before the next write, do not continue on a replacement directory |
| `tampered-journal` | Change a copy of the root-private journal or its mode | Reject schema, permission, provenance or identity mismatch |
| `second-install` | Invoke fresh install against complete or partial state | Refuse without writes |
| `boot-recovery` | Deliberately damage one synthetic preserved boot file | Verified backup restores only that reviewed file in the VM |

For the transfer and first-boot-write cases, inspect the actual filesystem and process position in the guest. The coarse `install` journal stage alone cannot establish that the specific operation occurred. No production fault-injection flag is provided. If the failure timing cannot be observed, record those cases as blocked.

Resume with the same case overlays and normal ISO attached.

```sh
"$harness/bin/installer-vm" launch --work-dir "$work" --case partition --reuse
```

Then use the normal `--resume --backup-dir /vm-backup` flow. Early ambiguous storage stages may intentionally refuse continuation and require the documented manual operator recovery. Check that no initialization or automatic restoration is repeated. For a stage claimed safe to continue, demonstrate completion and installed-system boot. Keep a per-case result recording the observed interruption, last durable state, independent postcondition, allowed next action, outcome and report filename.

## Interpreting observations

Compare firmware immediately after installation **before** removing the ISO. OVMF may replace its USB boot entry with an NVMe entry when QEMU removes the USB and changes the boot index. Keep that failed comparison visible. Repeat the same device change on a copy of the never-installed boot-only fixture. Compare both complete firmware maps and check every difference against the live baseline. Any unexplained change blocks acceptance.

The pinned target selects AMDGPU. QEMU's standard VGA can leave Xorg without a usable screen. Use Ctrl+Alt+F3 for console authentication and check `systemctl --failed`, the Xorg log and Home Manager separately. Record a failed display manager and defer graphical acceptance to matching hardware.

`observe` reads the stopped QCOW2 file, checks allocated extents against the regular-file baseline in bounded chunks and reports exact changed 512-byte LBA ranges. Boot, preview and cancellation permit zero internal writes. Write cases permit GPT bookkeeping and the exact aligned new range. Cases that reach shared boot writes also permit the two FAT partition ranges, with protected-file hashes checked separately. It extracts FAT files through mtools and parses protected firmware selections from the private EDK2 variable-store file. Unknown or absent firmware evidence fails preservation. Inspect new FAT files against the installer’s allowed path list and inspect every NixOS boot entry reference independently.

A passing block-preservation result proves only the reported write boundary. The report always leaves `release_image_complete_verification` false because login, account, installed boot, secret handling, precise failure timing and recovery need the additional recorded guest evidence. Review hashes, firmware selections and every unexpected change. Scan private artifacts for the exact disposable secrets locally without printing those secrets or their matches. Remove them from any deliverable. No physical readiness claim follows from these fixtures.

All generated disks, overlays, variable stores, captures, backups and reports stay beneath the external work directory. Retain the release ISO hash and byte length from `fixture.json`. Never flash any USB device as part of this test procedure.
