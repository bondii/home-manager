#!/usr/bin/env python3
"""Exercise wake suppression against isolated ACPI and PCI files."""
import fcntl
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "lib/disable-acpi-wake-usbc.sh"
SOURCES = ("XHC0", "XHC3", "XHC4", "NHI0", "NHI1")
CONTROLLERS = ("0000:c6:00.0", "0000:c6:00.3", "0000:c6:00.4",
               "0000:c6:00.5", "0000:c6:00.6")


class WakeTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.acpi = self.root / "wakeup"
        self.pci = self.root / "pci"
        self.lock = self.root / "lock"
        self.environment = dict(os.environ, WAKE_ACPI_FILE=str(self.acpi),
                                WAKE_PCI_ROOT=str(self.pci),
                                WAKE_LOCK_FILE=str(self.lock))

    def table(self, enabled=()):
        return "Device\tS-state\tStatus\tSysfs node\n" + "".join(
            f"{name}\tS3\t*{'enabled' if name in enabled else 'disabled'}\tpci:test\n"
            for name in (*SOURCES, "OTHER"))

    def run_helper(self):
        completed = subprocess.run(["bash", str(SCRIPT)], env=self.environment,
                                   capture_output=True, text=True, timeout=5)
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_each_enabled_source_is_selected(self):
        # A regular fixture records the last command sent to the ACPI interface.
        # Give each case one enabled target so no fake kernel toggling is needed.
        for source in SOURCES:
            with self.subTest(source=source):
                self.acpi.write_text(self.table((source, "OTHER")))
                self.run_helper()
                self.assertEqual(self.acpi.read_text(), source + "\n")

    def test_disabled_and_unrelated_sources_are_untouched(self):
        table = self.table(("OTHER",))
        self.acpi.write_text(table)
        self.run_helper()
        self.run_helper()
        self.assertEqual(self.acpi.read_text(), table)

    def test_repeat_after_kernel_reports_disabled_does_not_toggle(self):
        self.acpi.write_text(self.table(("XHC0",)))
        self.run_helper()
        self.assertEqual(self.acpi.read_text(), "XHC0\n")
        # Simulate the kernel's new state after the first command.
        disabled = self.table()
        self.acpi.write_text(disabled)
        self.run_helper()
        self.assertEqual(self.acpi.read_text(), disabled)

    def test_absent_sources_and_acpi_are_safe(self):
        self.run_helper()
        self.assertFalse(self.acpi.exists())
        self.acpi.write_text("OTHER S3 *enabled pci:test\n")
        self.run_helper()
        self.assertEqual(self.acpi.read_text(), "OTHER S3 *enabled pci:test\n")

    def test_exact_status_and_name_match(self):
        content = "XHC00 S3 *enabled pci:test\nXHC0 S3 disabled pci:test\n"
        self.acpi.write_text(content)
        self.run_helper()
        self.assertEqual(self.acpi.read_text(), content)

    def test_all_five_pci_controllers_only(self):
        nodes = {}
        for controller in (*CONTROLLERS, "0000:c4:00.4"):
            node = self.pci / controller / "power/wakeup"
            node.parent.mkdir(parents=True)
            node.write_text("enabled\n")
            nodes[controller] = node
        self.run_helper()
        self.run_helper()
        for controller in CONTROLLERS:
            self.assertEqual(nodes[controller].read_text(), "disabled\n")
        self.assertEqual(nodes["0000:c4:00.4"].read_text(), "enabled\n")

    def test_waiting_caller_reads_state_after_shared_lock(self):
        # Hold the same flock used by a simultaneous resume/power event.
        # Change the fake kernel state while another helper is waiting.
        with self.lock.open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.acpi.write_text(self.table(("XHC0",)))
            with subprocess.Popen(["bash", str(SCRIPT)], env=self.environment,
                                  stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) as child:
                try:
                    time.sleep(0.1)
                    self.assertIsNone(child.poll())
                    disabled = self.table()
                    self.acpi.write_text(disabled)
                    fcntl.flock(held, fcntl.LOCK_UN)
                    _, errors = child.communicate(timeout=5)
                    self.assertEqual(child.returncode, 0, errors)
                    self.assertEqual(self.acpi.read_text(), disabled)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.communicate()


if __name__ == "__main__":
    unittest.main()
