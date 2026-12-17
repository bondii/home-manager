# Interrupted installation

The private directory supplied with `--backup-dir` holds immutable `backup-UUID` sets and, only after storage approval, a separate `post-shrink.gpt`, `run.json` and sensitive `luks-header.img`. Preserve the directory exactly. Never delete or edit the journal to unlock a retry. The separately kept digest authenticates the backup manifest. The journal is an observation to corroborate, never permission to initialize media. Use the same image, AC power and trusted external filesystem. Re-enter the digest and approvals. Do not mount the target yourself before resume.

| Last durable evidence | Next action |
| --- | --- |
| No intent, six matching originals and no run files | A fresh install can plan the Windows-released area. Cancellation at the first storage phrase leaves the internal disk unchanged. |
| Prepared, pending or completed partition, LUKS, header, PV, VG, either LV, swap or Btrfs | Stop for manual review. Preserve both GPT copies, recorded GUIDs, header and LVM evidence. The automatic path never repeats initialization, even on a seemingly empty partition. |
| Pending subvolumes | Inspect manually. An incomplete set cannot establish a safe boundary. |
| Completed subvolumes or pending/completed mounts | Recheck the post-shrink backup, exact maps, LUKS UUID, header digest, mapper, PV/VG/LV identities, sizes and filesystem UUIDs. Open interactively, activate only matching LVs and verify all subvolumes. Require no existing installation or home data. Remount and request shared boot approval again. |
| Pending install, including closure transfer or first loader write | Stop. Inspect both boot volumes and the target profile. Never retry installation blindly. Use the verified archives for deliberate recovery of specific files. |
| Completed install or pending accounts | Require the exact profile and reviewed installed boot artifacts. Complete password entry interactively and lock root. |
| Completed accounts | Revalidate account state and install source only at an unused path. |
| Pending source | Stop for manual inspection. Never merge with or overwrite a partial export. |
| Completed source or pending verification | Verify the export, storage, accounts, profile, boot files, firmware and backups again. |
| Verified or pending cleanup completion | Repeat checks, flush and close only resources opened by this invocation. |
| Complete | Verification only. A second installation and resume both refuse. |

Every row assumes a matching version, image, disk, backup, permissions and independently verified observed state. Missing evidence, an unexpected signature, failed flush or an unexplained difference means stop. If power or media failed, retain the last available journal and all evidence. After a process failure inspect remaining resources before rebooting recovery media. Never force an unmount, wipe a signature, automatically restore a header, or write a pre-shrink GPT over a resized disk.

Power loss with either FAT volume mounted writable can leave its dirty bit set even after account completion. A failed read-only FAT check blocks resume regardless of the journal. Keep the volumes unmounted and inspect them with `fsck.fat -n` on their verified PARTUUID paths. Review the backup and observed differences before any separately authorized repair. Never clear a dirty bit merely to pass this check.

See the [guided operator runbook](../docs/guided-installer.md), [manual recovery guide](../docs/recovery.md) and [disposable test matrix](../tests/installer/vm/README.md).
