#!/usr/bin/env python3
"""Check caffeine's X timer lifecycle using only isolated fake commands."""
import ctypes
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "lib" / "caffeine.sh"
MOCK = r'''
import os
from pathlib import Path
import signal
import sys

state = Path(os.environ["CAFFEINE_TEST_STATE"])
name = Path(sys.argv[0]).name
with (state / "calls").open("a") as log:
    log.write(name + " " + " ".join(sys.argv[1:]) + "\n")
if name == "systemctl":
    sys.exit(0 if (state / "active").exists() else 3)
if name == "systemd-inhibit":
    (state / "inhibitor-pid").write_text(str(os.getpid()))
    # Stand in for the inhibitor and sleep without creating another process.
    signal.pause()
'''


class CaffeineTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.state = self.base / "state"
        self.state.mkdir()
        for name in ("systemctl", "systemd-run", "systemd-inhibit", "xset",
                     "xautolock", "idle-screen", "notify-send", "pkill", "killall"):
            path = self.bin / name
            path.write_text(f"#!{sys.executable}\n" + MOCK)
            path.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}",
                        CAFFEINE_TEST_STATE=str(self.state),
                        CAFFEINE_SYSTEMCTL=str(self.bin / "systemctl"),
                        CAFFEINE_SYSTEMD_RUN=str(self.bin / "systemd-run"),
                        CAFFEINE_SYSTEMD_INHIBIT=str(self.bin / "systemd-inhibit"))

    def calls(self):
        path = self.state / "calls"
        return path.read_text().splitlines() if path.exists() else []

    def run_cli(self, command):
        result = subprocess.run(["bash", str(SCRIPT), command], env=self.env,
                                capture_output=True, text=True, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_hold_disables_timers_and_term_restores_custom_configuration(self):
        # Reap a transient-unit child even if Bash exits before its inhibitor.
        libc = ctypes.CDLL(None, use_errno=True)
        original = ctypes.c_int()
        self.assertEqual(libc.prctl(37, ctypes.byref(original), 0, 0, 0), 0)
        self.assertEqual(libc.prctl(36, 1, 0, 0, 0), 0)
        self.addCleanup(lambda: libc.prctl(36, original.value, 0, 0, 0))
        process = subprocess.Popen(["bash", str(SCRIPT), "hold"], env=self.env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, start_new_session=True)
        def cleanup():
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate(timeout=3)
            pid_file = self.state / "inhibitor-pid"
            if pid_file.exists():
                try:
                    os.waitpid(int(pid_file.read_text()), 0)
                except ChildProcessError:
                    pass
        self.addCleanup(cleanup)
        deadline = time.monotonic() + 3
        while not (self.state / "inhibitor-pid").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue((self.state / "inhibitor-pid").exists(), self.calls())
        self.assertEqual(self.calls()[:3], ["xautolock -disable", "xset s off -dpms",
                                           "idle-screen cancel"])
        self.assertIn("systemd-inhibit --what=idle --mode=block --who=caffeine "
                      "--why=Caffeine is on sleep infinity", self.calls())
        inhibitor = int((self.state / "inhibitor-pid").read_text())
        os.killpg(process.pid, signal.SIGTERM)
        output, error = process.communicate(timeout=3)
        self.assertIn(process.returncode, (0, 143), output + error)
        self.assertEqual(self.calls()[-2:], ["idle-screen configure", "xautolock -enable"])
        self.assertFalse(any(call.startswith(("pkill ", "killall ")) for call in self.calls()))
        self.assertNotIn("xset s reset", self.calls())
        # The whole transient unit is terminated by systemd, including inhibitor.
        try:
            os.waitpid(inhibitor, 0)
        except ChildProcessError:
            pass  # Bash already reaped its own child.
        self.assertFalse(Path(f"/proc/{inhibitor}").exists())

    def test_on_starts_transient_unit_only_when_inactive(self):
        self.run_cli("on")
        self.assertTrue(any(call.startswith("systemd-run --user --quiet --collect --unit=caffeine ")
                            and "--property=PartOf=graphical-session.target " in call
                            and call.endswith(" hold") for call in self.calls()))
        (self.state / "active").touch()
        (self.state / "calls").write_text("")
        self.run_cli("on")
        self.assertFalse(any(call.startswith("systemd-run ") for call in self.calls()))

    def test_off_stops_unit_without_touching_locker_or_x_directly(self):
        (self.state / "active").touch()
        self.run_cli("off")
        self.assertEqual(self.calls()[:2], ["systemctl --user --quiet is-active caffeine",
                                           "systemctl --user stop caffeine"])
        self.assertFalse(any(call.startswith(("xset ", "pkill ", "killall ", "xautolock "))
                             for call in self.calls()))


if __name__ == "__main__":
    unittest.main()
