"""Write boundaries exercised with mocked observations and disposable files only."""

from copy import deepcopy
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, call
import uuid

import journal
import storage
import wizard


class Transitions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.initial = dict(
            device="/dev/synthetic",
            major_minor="10:1",
            parts={"1": "/dev/synthetic1"},
            gpt={"partitions": []},
            windows_end=443830272,
            start=443830272,
            end=968118272,
            fingerprint="a" * 64,
            mapper_collision=False,
            vg_collision=False,
            target_mounts=[],
        )
        ids = {k: str(uuid.uuid4()) for k in ("partuuid", "luks", "swap", "btrfs")}
        self.state = dict(
            **ids,
            version=1,
            disk=self.initial["fingerprint"],
            target="/nix/store/system",
            image="c" * 64,
            backup="d" * 64,
            post="e" * 64,
            header=None,
            gpt=self.initial["gpt"],
            windows_end=443830272,
            start=443830272,
            end=968118272,
            done="prepared",
            pending=None,
            lvm={},
            proposed=storage.proposed(self.initial, ids["partuuid"]),
        )
        self.patch("storage.number", return_value=1)
        self.job = storage.Storage(
            self.path, self.initial, self.state, {}, Path("/synthetic")
        )
        self.external = self.patch("storage.Storage.check_external")
        self.inventory = self.patch(
            "storage.inspect_disk", return_value=deepcopy(self.initial)
        )
        self.run = self.patch("storage.run")
        self.changes = []
        self.patch(
            "storage.publish",
            side_effect=lambda path, state: self.changes.append(deepcopy(state)),
        )
        self.patch("storage.read_state", side_effect=lambda path: self.changes[-1])
        self.patch("storage.backup.validate_dir")

    def patch(self, name, **kwargs):
        p = patch(name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def test_device_drift_after_intent(self):
        self.inventory.side_effect = [
            self.initial,
            dict(self.initial, major_minor="10:2"),
        ]
        with self.assertRaisesRegex(RuntimeError, "number changed"):
            self.job.create()
        self.run.assert_not_called()
        self.assertEqual(self.changes[0]["pending"], "partition")

    def test_loss_before_next_write(self):
        self.external.side_effect = [None, RuntimeError("lost backup")]
        with self.assertRaisesRegex(RuntimeError, "lost backup"):
            self.job.create()
        self.run.assert_not_called()

    def test_command_failure_does_not_repeat_or_advance(self):
        self.run.side_effect = subprocess.CalledProcessError(1, ["sfdisk"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.job.create()
        self.run.assert_called_once()
        self.assertEqual(
            self.run.call_args.args,
            (
                "sfdisk",
                "--append",
                "--lock=yes",
                "--wipe",
                "never",
                "--wipe-partitions",
                "never",
                "/dev/synthetic",
            ),
        )
        self.assertIn("size=524288000", self.run.call_args.kwargs["data"])
        self.assertEqual([x["pending"] for x in self.changes], ["partition"])

    def test_completed_transition_flushes_before_advancing(self):
        events = []
        self.run.side_effect = lambda *args: events.append(args)
        with self.job.transition("partition"):
            self.assertEqual(self.changes[-1]["pending"], "partition")
            events.append(("operation",))
        self.assertEqual(events, [("operation",), ("sync",)])
        self.assertEqual(self.changes[-1]["done"], "partition")
        self.assertIsNone(self.changes[-1]["pending"])

    def test_cleanup_in_reverse_order_and_refuse_changed_mount(self):
        self.job.devices = {storage.CRYPT: 1, storage.SWAP: 2, storage.SYSTEM: 3}
        self.job.mounts = [("/mnt",), ("/mnt/boot",)]
        check = self.patch(
            "storage.Storage.check_mount", side_effect=RuntimeError("different mount")
        )
        self.patch("storage.Storage.check_device")
        with self.assertRaises(RuntimeError):
            self.job.cleanup()
        self.run.assert_not_called()
        check.side_effect = None
        self.job.cleanup()
        self.assertEqual(
            self.run.call_args_list,
            [
                call("umount", "/mnt/boot"),
                call("umount", "/mnt"),
                call("lvchange", "--devices", storage.CRYPT, "-an", storage.SYSTEM),
                call("lvchange", "--devices", storage.CRYPT, "-an", storage.SWAP),
                call("cryptsetup", "close", "cryptroot"),
            ],
        )

    def test_insufficient_capacity_and_journal_tamper(self):
        with self.assertRaises(RuntimeError):
            wizard.budget(self.initial, 27 * storage.GIB, 200 * storage.GIB)
        journal.validate_state(self.state)
        for key, value in [
            ("version", False),
            ("partuuid", "../../unsafe"),
            ("pending", "install"),
            ("extra", "bad"),
        ]:
            with self.assertRaises((ValueError, RuntimeError)):
                journal.validate_state({**self.state, key: value})
        self.run.assert_not_called()

    def test_target_absolute_links_cannot_read_live_sudoers(self):
        with patch("wizard.ROOT", self.path):
            (self.path / "etc").mkdir()
            (self.path / "etc/sudoers").symlink_to("/nix/store/policy")
            (self.path / "nix/store").mkdir(parents=True)
            policy = self.path / "nix/store/policy"
            policy.write_text("test-only")
            self.assertEqual(wizard.installed_file("etc/sudoers"), policy)

    def test_parser_never_evaluates_metacharacters(self):
        value = str(self.path / "$(touch bad);echo")
        with (
            patch("wizard.os.geteuid", return_value=0),
            patch("wizard.local_terminal"),
            patch("wizard.locked"),
            patch("wizard.execute") as execute,
            patch("wizard.os.umask"),
        ):
            self.assertEqual(wizard.main(["--backup", "--backup-dir", value]), 0)
            execute.assert_called_once_with("backup", Path(value))
        self.run.assert_not_called()
