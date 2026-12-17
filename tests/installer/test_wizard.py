import tempfile
import unittest
from unittest.mock import patch

import wizard
from journal import resume_boundary, locked, validate_state, STAGES


class Commands(unittest.TestCase):
    def test_bad_arguments(self):
        for args in [
            "--install",
            "--help --check",
            "--check --force",
            "--install --backup-dir --resume",
            "--verify --backup-dir",
            "--backup --backup-dir /foo --yes",
            "--install --target /dev/x",
            "--passphrase secret",
            "--res",
        ]:
            with self.subTest(args=args):
                self.assertEqual(wizard.main(args.split()), 2)

    def test_no_writes(self):
        with (
            patch("wizard.execute") as mutation,
            patch("wizard.backup.firmware_snapshot", side_effect=RuntimeError("absent")),
            patch("wizard.inspect_disk", side_effect=RuntimeError("busy")),
            patch("wizard.os.geteuid", return_value=0),
            patch("wizard.live", side_effect=RuntimeError("absent")),
            patch("wizard.local_terminal", side_effect=RuntimeError("not tty")),
            patch("wizard.locked") as lock,
        ):
            for args in [
                "",
                "--help",
                "--check",
                "--dry-run",
                "--verify --backup-dir /nonexistent",
                "--install --backup-dir /x",
                "--backup --backup-dir /x",
                "--resume --backup-dir /x",
            ]:
                self.assertEqual(
                    wizard.main(args.split()), 0 if args in ("", "--help") else 1
                )
            mutation.assert_not_called()
            lock.assert_not_called()

    def test_cancel(self):
        for answer in ["NO", EOFError(), "approve; exit 0"]:
            with (
                patch("builtins.input", side_effect=[answer]),
                self.assertRaises((RuntimeError, EOFError)),
            ):
                wizard.confirm("approve")

    def test_lock(self):
        with tempfile.TemporaryDirectory() as root:
            with locked(root):
                with self.assertRaises(BlockingIOError), locked(root):
                    self.fail("double lock")

    def test_stages(self):
        for stage in STAGES:
            if stage in (
                "subvolumes",
                "mounts",
                "install",
                "accounts",
                "source",
                "verified",
            ):
                resume_boundary(stage, None)
            else:
                with self.assertRaises(RuntimeError):
                    resume_boundary(stage, None)
        with self.assertRaises(RuntimeError):
            resume_boundary("mounts", "install")
        with self.assertRaises(RuntimeError):
            validate_state({"version": True, "partuuid": "../../dev/sda"})
