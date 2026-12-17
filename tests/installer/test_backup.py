"""Synthetic backup fixtures. No mounts, firmware or block devices are accessed."""

import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch


MODULE = Path(__file__).resolve().parents[2] / "installer/backup.py"
SPEC = importlib.util.spec_from_file_location("backup", MODULE)
backup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(backup)


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="thinkpad-backup-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.esp = self.root / "esp"
        self.boot = self.root / "boot"
        self.target = self.root / "target"
        self.destination = self.root / "external"
        for path in (self.esp, self.boot, self.target, self.destination):
            path.mkdir(mode=0o700)
        self.put(self.esp / "EFI/Microsoft/Boot/bootmgfw.efi", b"windows")
        self.put(self.esp / "EFI/systemd/systemd-bootx64.efi", b"old-loader")
        self.put(self.esp / "loader/loader.conf", b"default arch.conf\ntimeout 3\n")
        self.put(self.boot / "vmlinuz-linux", b"arch-kernel")
        self.put(self.boot / "initramfs-linux.img", b"arch-initrd")
        self.put(self.boot / "amd-ucode.img", b"arch-microcode")
        for name in ("arch.conf", "arch-lts.conf", "arch-debug.conf"):
            self.put(
                self.boot / "loader/entries" / name,
                b"linux /vmlinuz-linux\ninitrd /amd-ucode.img\ninitrd /initramfs-linux.img\n",
            )
        self.put(self.target / "kernel", b"nixos-kernel")
        self.put(self.target / "initrd", b"nixos-initrd")
        self.put(
            self.target / "sw/lib/systemd/boot/efi/systemd-bootx64.efi", b"new-loader"
        )
        self.disk = {
            "device": "/dev/fixture",
            "fingerprint": "fixture-disk",
            "parts": {"1": "/dev/fixture1", "4": "/dev/fixture4"},
            "windows_end": 968118272,
        }
        self.firmware = {"fixture": "00"}

    def put(self, path, data):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(0o600)

    def evidence(self):
        return {
            "trees": {
                "esp": backup.tree_hashes(self.esp),
                "xbootldr": backup.tree_hashes(self.boot),
            },
            "firmware": copy.deepcopy(self.firmware),
        }

    def check_boot(self, evidence, installed=False):
        with patch.object(backup, "firmware_snapshot", return_value=self.firmware):
            backup.check_boot(evidence, self.esp, self.boot, self.target, installed)

    def commands(self, *args):
        if args[0] == "sgdisk":
            self.put(Path(args[1].removeprefix("--backup=")), b"fake-binary-gpt")
            return b""
        if args[0] == "blockdev":
            return b"512\n"
        return (" ".join(args) + "\n").encode()

    @contextlib.contextmanager
    def synthetic_backup(self):
        original_read = backup.read_regular
        original_no_symlink = backup.no_symlink_path
        with (
            patch.object(backup, "validate_dir"),
            patch.object(backup, "verify_boot_mount"),
            patch.object(backup, "firmware_snapshot", return_value=self.firmware),
            patch.object(backup, "command", side_effect=self.commands),
            patch.object(
                backup,
                "read_regular",
                side_effect=lambda path, **kw: original_read(
                    path, **{**kw, "private": False}
                ),
            ),
            patch.object(
                backup,
                "no_symlink_path",
                side_effect=lambda path, **kw: original_no_symlink(
                    path, **{**kw, "private": False}
                ),
            ),
        ):
            yield

    def create(self):
        with (
            self.synthetic_backup(),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            manifest = backup.create(
                self.destination, self.disk, esp=self.esp, boot=self.boot
            )
        directory = self.destination / ("backup-" + manifest["id"])
        trusted = backup.digest((directory / "manifest.json").read_bytes())
        self.assertIn(trusted, output.getvalue())
        return directory, trusted

    def test_create_and_load_verified_set_and_keep_previous(self):
        first, trusted = self.create()
        original = {p.name: p.read_bytes() for p in first.iterdir()}
        second, _ = self.create()
        self.assertNotEqual(first, second)
        with self.synthetic_backup():
            loaded = backup.load(self.destination, self.disk, trusted)
        self.assertEqual(loaded["directory"], str(first))
        self.assertEqual(original, {p.name: p.read_bytes() for p in first.iterdir()})

    def test_tampering_and_missing_file_are_rejected_without_writes(self):
        directory, trusted = self.create()
        with self.synthetic_backup():
            (directory / "gpt.bin").write_bytes(b"tampered")
            before = {p.name: p.read_bytes() for p in directory.iterdir()}
            with self.assertRaisesRegex(RuntimeError, "checksum"):
                backup.load(self.destination, self.disk, trusted)
            self.assertEqual(
                before, {p.name: p.read_bytes() for p in directory.iterdir()}
            )
            (directory / "gpt.bin").unlink()
            with self.assertRaisesRegex(RuntimeError, "Unexpected files"):
                backup.load(self.destination, self.disk, trusted)

    def test_wrong_digest_disk_and_future_boundary(self):
        directory, trusted = self.create()
        with self.synthetic_backup():
            with self.assertRaisesRegex(RuntimeError, "exactly one"):
                backup.load(self.destination, self.disk, "0" * 64)
            other = {**self.disk, "fingerprint": "other-disk"}
            with self.assertRaisesRegex(RuntimeError, "different machine"):
                backup.load(self.destination, other, trusted)
            with self.assertRaisesRegex(RuntimeError, "SHA-256"):
                backup.load(self.destination, self.disk, "$(touch bad)")
            manifest = json.loads((directory / "manifest.json").read_bytes())
            manifest["windows_end"] = 968118273
            raw = backup.canonical_json(manifest)
            (directory / "manifest.json").write_bytes(raw)
            with self.assertRaisesRegex(RuntimeError, "boundary"):
                backup.load(self.destination, self.disk, backup.digest(raw))

    def test_symlink_evidence_is_never_followed(self):
        directory, trusted = self.create()
        (directory / "gpt.bin").unlink()
        (directory / "gpt.bin").symlink_to(self.target / "kernel")
        with self.synthetic_backup(), self.assertRaises(OSError):
            backup.load(self.destination, self.disk, trusted)
        linked = self.root / "linked"
        linked.symlink_to(self.destination, target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, "symlink"):
            backup.no_symlink_path(linked)

    def test_archive_rejects_traversal_links_duplicates_and_missing_files(self):
        cases = [
            (".. /bad", tarfile.REGTYPE),
            ("../escape", tarfile.REGTYPE),
            ("/absolute", tarfile.REGTYPE),
            ("link", tarfile.SYMTYPE),
            ("device", tarfile.CHRTYPE),
        ]
        for index, (name, kind) in enumerate(cases):
            archive_path = self.root / f"bad-{index}.tar"
            with tarfile.open(archive_path, "w") as archive:
                member = tarfile.TarInfo(name)
                member.type = kind
                if kind == tarfile.REGTYPE:
                    member.size = 3
                    archive.addfile(member, io.BytesIO(b"bad"))
                else:
                    member.linkname = "target"
                    archive.addfile(member)
            with self.assertRaises(RuntimeError):
                backup.verify_archive(archive_path, {})
        duplicate = self.root / "duplicate.tar"
        with tarfile.open(duplicate, "w") as archive:
            for _ in range(2):
                member = tarfile.TarInfo("file")
                member.size = 3
                archive.addfile(member, io.BytesIO(b"bad"))
        with self.assertRaisesRegex(RuntimeError, "Duplicate"):
            backup.verify_archive(duplicate, {"file": backup.digest(b"bad")})

    def test_read_only_boot_check_requires_exact_backup(self):
        evidence = self.evidence()
        self.check_boot(evidence)
        self.put(self.boot / "vmlinuz-linux", b"changed")
        with self.assertRaisesRegex(RuntimeError, "Unexpected boot file changes"):
            self.check_boot(evidence)

    def install_boot_fixture(self):
        self.put(self.boot / "EFI/nixos/kernel.efi", b"nixos-kernel")
        self.put(self.boot / "EFI/nixos/initrd.efi", b"nixos-initrd")
        self.put(
            self.boot / "loader/entries/nixos-generation.conf",
            (
                f"linux /EFI/nixos/kernel.efi\ninitrd /EFI/nixos/initrd.efi\n"
                f"options init={self.target}/init root=/dev/nixos/system\n"
            ).encode(),
        )
        self.put(
            self.esp / "loader/loader.conf",
            b"timeout 5\neditor 0\ndefault nixos-generation.conf\n",
        )
        self.put(self.esp / "EFI/systemd/systemd-bootx64.efi", b"new-loader")
        self.put(self.esp / "EFI/BOOT/BOOTX64.EFI", b"new-loader")
        self.put(self.esp / "loader/random-seed", b"new-random-data")
        self.put(self.boot / "loader/entries.srel", b"type1\n")

    def test_installed_allowlist_preserves_every_unrelated_file(self):
        evidence = self.evidence()
        self.install_boot_fixture()
        self.check_boot(evidence, installed=True)
        self.put(self.boot / "vmlinuz-linux", b"corrupt-arch")
        with self.assertRaisesRegex(RuntimeError, "xbootldr/vmlinuz-linux"):
            self.check_boot(evidence, installed=True)

    def test_installed_shared_loader_must_match_the_embedded_target(self):
        evidence = self.evidence()
        self.install_boot_fixture()
        self.put(self.esp / "EFI/BOOT/BOOTX64.EFI", b"corrupt-loader")
        with self.assertRaisesRegex(RuntimeError, "shared loader differs"):
            self.check_boot(evidence, installed=True)

    def test_installed_missing_reference_or_wrong_kernel_is_rejected(self):
        evidence = self.evidence()
        self.install_boot_fixture()
        self.put(self.boot / "EFI/nixos/kernel.efi", b"wrong-kernel")
        with self.assertRaisesRegex(RuntimeError, "kernel differs"):
            self.check_boot(evidence, installed=True)
        (self.boot / "EFI/nixos/kernel.efi").unlink()
        with self.assertRaises(OSError):
            self.check_boot(evidence, installed=True)

    def test_firmware_drift_and_missing_arch_reference_are_rejected(self):
        evidence = self.evidence()
        self.firmware["changed"] = "00"
        with self.assertRaisesRegex(RuntimeError, "firmware"):
            self.check_boot(evidence)
        self.firmware = evidence["firmware"]
        (self.boot / "amd-ucode.img").unlink()
        with self.assertRaises(OSError):
            self.check_boot(evidence)

    def test_insufficient_boot_capacity(self):
        class Space:
            f_bavail = 0
            f_frsize = 4096

        with patch.object(backup.os, "statvfs", return_value=Space()):
            with self.assertRaisesRegex(RuntimeError, "Insufficient boot space"):
                self.check_boot(self.evidence())

    def test_external_mount_rejects_internal_and_installer_ancestry(self):
        mount = {
            "target": str(self.destination),
            "source": "/dev/usb1",
            "fstype": "ext4",
            "options": "rw,nodev",
            "maj:min": "8:1",
        }
        external = {"8:0": {"type": "disk", "tran": "usb"}, "8:1": {"type": "part"}}
        internal = {"259:0": {"type": "disk", "tran": "nvme"}}
        with (
            patch.object(backup, "no_symlink_path", return_value=self.destination),
            patch.object(backup, "mount_info", return_value=mount),
            patch.object(backup, "mount_ancestry", return_value=external),
            patch.object(backup, "block_ancestry", return_value=internal),
            patch.object(backup.Path, "exists", return_value=False),
        ):
            backup.validate_dir(self.destination, self.disk)
            with patch.object(backup, "block_ancestry", return_value=external):
                with self.assertRaisesRegex(RuntimeError, "internal target"):
                    backup.validate_dir(self.destination, self.disk)
            live = {**mount, "target": "/iso"}
            with (
                patch.object(backup.Path, "exists", return_value=True),
                patch.object(backup, "mount_info", side_effect=[mount, live]),
            ):
                with self.assertRaisesRegex(RuntimeError, "Installer medium"):
                    backup.validate_dir(self.destination, self.disk)

    def test_transient_and_unmounted_destinations_fail(self):
        with patch.object(backup, "no_symlink_path", return_value=self.destination):
            for mount in (
                {"target": "/", "fstype": "ext4", "options": "rw"},
                {"target": str(self.destination), "fstype": "tmpfs", "options": "rw"},
            ):
                with patch.object(backup, "mount_info", return_value=mount):
                    with self.assertRaises(RuntimeError):
                        backup.validate_dir(self.destination, self.disk)

    def test_persistent_overrides_are_read_independently_of_boot_current(self):
        efivars = self.root / "efivars"
        efivars.mkdir()

        def variable(prefix, value):
            self.put(
                efivars / (prefix + "-" + backup.LOADER_GUID),
                b"\x07\0\0\0" + (value + "\0").encode("utf-16-le"),
            )

        variable("LoaderEntryDefault", "arch.conf")
        variable("LoaderConfigTimeout", "3")
        self.put(efivars / ("BootOrder-" + backup.GLOBAL_GUID), b"\x07\0\0\0\x01\0")
        self.put(efivars / ("Boot0001-" + backup.GLOBAL_GUID), b"\x07\0\0\0entry")
        with patch.object(backup, "EFI_DIR", efivars):
            before = backup.firmware_snapshot()
            self.put(
                efivars / ("BootCurrent-" + backup.GLOBAL_GUID),
                b"different-live-device",
            )
            self.assertEqual(backup.firmware_snapshot(), before)
            variable("LoaderEntryDefault", "nixos.conf")
            with self.assertRaisesRegex(RuntimeError, "Persistent Arch default"):
                backup.firmware_snapshot()
            variable("LoaderEntryDefault", "arch.conf")
            variable("LoaderEntryOneShot", "windows.conf")
            with self.assertRaisesRegex(RuntimeError, "one-shot"):
                backup.firmware_snapshot()

    def test_btrfs_backup_resolves_all_devices_and_rejects_missing_member(self):
        report = b"Label: none  uuid: fixture\n  Total devices 2 FS bytes used 0\n  devid 1 size 100 used 0 path /dev/usb1\n  devid 2 size 100 used 0 path /dev/usb2\n"
        with (
            patch.object(backup, "command", return_value=report),
            patch.object(
                backup, "block_ancestry", side_effect=[{"8:1": {}}, {"8:2": {}}]
            ),
        ):
            self.assertEqual(
                set(backup.mount_ancestry({"fstype": "btrfs", "target": "/external"})),
                {"8:1", "8:2"},
            )
        with patch.object(
            backup, "command", return_value=report.replace(b"/dev/usb2", b"missing")
        ):
            with self.assertRaisesRegex(RuntimeError, "every Btrfs"):
                backup.mount_ancestry({"fstype": "btrfs", "target": "/external"})

    def test_mutable_evidence_rejects_hardlinks_but_immutable_store_artifacts_allow_them(
        self,
    ):
        source = self.root / "file"
        source.write_bytes(b"data")
        linked = self.root / "hardlink"
        os.link(source, linked)
        with self.assertRaisesRegex(RuntimeError, "hard links"):
            backup.file_hash(source)
        self.assertEqual(
            backup.file_hash(source, immutable=True), backup.digest(b"data")
        )

    def test_duplicate_json_keys_are_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "Duplicate JSON"):
            backup.decode_json(b'{"schema":1,"schema":1}')

    def test_archive_command_failure_leaves_no_published_backup(self):
        with (
            self.synthetic_backup(),
            patch.object(backup, "archive_tree", side_effect=RuntimeError("injected")),
        ):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                backup.create(self.destination, self.disk, esp=self.esp, boot=self.boot)
        self.assertEqual(list(self.destination.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
