#!/usr/bin/env python3
"""Exercise the idle notifier without an X server or a user systemd instance."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "lib" / "idle-screen.py"
MOCK = r'''
import os
from pathlib import Path
import sys
import time

state = Path(os.environ["IDLE_TEST_STATE"])
name = Path(sys.argv[0]).name
with (state / "calls").open("a") as log:
    log.write(name + " " + " ".join(sys.argv[1:]) + "\n")
if name == "xprintidle":
    counter = state / "queries"
    count = int(counter.read_text()) + 1 if counter.exists() else 1
    counter.write_text(str(count))
    if (state / "query-delay").exists():
        time.sleep(float((state / "query-delay").read_text()))
    if (state / "query-fail").exists():
        sys.exit(1)
    sequence = state / "sequence"
    values = sequence.read_text().splitlines() if sequence.exists() else []
    print(values[min(count - 1, len(values) - 1)] if values else (state / "idle").read_text())
elif name == "systemctl":
    counter = state / "active-queries"
    count = int(counter.read_text()) + 1 if counter.exists() else 1
    counter.write_text(str(count))
    if count == 2 and (state / "reset-on-active-check").exists():
        (state / "idle").write_text("0")
    sys.exit(0 if (state / "active").exists() else 3)
elif name == "xset" and sys.argv[1:] == ["dpms", "force", "off"]:
    sys.exit(1 if (state / "dpms-fail").exists() else 0)
'''


class IdleScreenTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.state = self.base / "state"
        self.state.mkdir()
        self.runtime = self.base / "runtime"
        self.runtime.mkdir()
        self.write("idle", "600000")
        for name in ("xset", "xprintidle", "systemctl"):
            path = self.bin / name
            path.write_text(f"#!{sys.executable}\n" + MOCK)
            path.chmod(0o755)
        self.env = dict(os.environ, PATH=f"{self.bin}:{os.environ['PATH']}",
                        IDLE_TEST_STATE=str(self.state), XDG_RUNTIME_DIR=str(self.runtime),
                        IDLE_SCREEN_SYSTEMCTL=str(self.bin / "systemctl"))
        self.env.pop("IDLE_SCREEN_BLANK_AFTER", None)
        self.env.pop("IDLE_SCREEN_LOCK_AFTER", None)

    def write(self, name, value=""):
        temporary = self.state / (name + ".pending")
        temporary.write_text(value)
        temporary.replace(self.state / name)

    def calls(self):
        path = self.state / "calls"
        return path.read_text().splitlines() if path.exists() else []

    def wait_for(self, predicate):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        self.fail(f"condition was not met; calls: {self.calls()}")

    def run_cli(self, command):
        result = subprocess.run([sys.executable, str(SCRIPT), command], env=self.env,
                                capture_output=True, text=True, timeout=4)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def start(self):
        process = subprocess.Popen([sys.executable, str(SCRIPT), "notify"], env=self.env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                   start_new_session=True)
        def cleanup():
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=3)
        self.addCleanup(cleanup)
        return process

    def finish(self, process):
        output, error = process.communicate(timeout=3)
        self.assertEqual(process.returncode, 0, output + error)

    def assert_no_lock(self):
        self.assertNotIn("xset s activate", self.calls())

    def test_configure_sets_ten_minute_blank_and_five_minute_grace(self):
        self.run_cli("configure")
        self.assertEqual(self.calls(), ["xset s 600 300", "xset +dpms dpms 0 0 0"])

    def test_blanks_at_ten_minutes_and_locks_at_fifteen(self):
        process = self.start()
        self.wait_for(lambda: "xset dpms force off" in self.calls())
        self.assertIsNone(process.poll())
        self.assert_no_lock()
        count = self.calls().count("xprintidle ")
        self.write("idle", "899999")
        self.wait_for(lambda: self.calls().count("xprintidle ") >= count + 2)
        self.assert_no_lock()
        self.write("idle", "900000")
        self.finish(process)
        actions = [call for call in self.calls() if call.startswith("xset ")]
        self.assertEqual(actions, ["xset dpms force off", "xset s activate"])

    def test_queued_notifier_after_input_does_nothing(self):
        self.write("idle", "0")
        self.run_cli("notify")
        self.assertFalse(any(call.startswith("xset ") for call in self.calls()))

    def test_wake_signals_cancel_without_sleep_child(self):
        for sent_signal in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sent_signal):
                self.write("calls")
                process = self.start()
                self.wait_for(lambda: "xset dpms force off" in self.calls())
                # Waiting uses Python sleep, so the notifier leaves no timer child.
                children = Path(f"/proc/{process.pid}/task/{process.pid}/children")
                self.wait_for(lambda: not children.read_text().strip())
                started = time.monotonic()
                process.send_signal(sent_signal)
                self.finish(process)
                self.assertLess(time.monotonic() - started, 1)
                self.assert_no_lock()

    def test_idle_reset_cancels_pending_deadline(self):
        process = self.start()
        self.wait_for(lambda: "xset dpms force off" in self.calls())
        self.write("idle", "0")
        self.finish(process)
        self.assert_no_lock()

    def test_final_idle_recheck_prevents_stale_lock(self):
        self.write("idle", "900000")
        self.write("reset-on-active-check")
        self.run_cli("notify")
        self.assertIn("xset dpms force off", self.calls())
        self.assert_no_lock()

    def test_bad_or_failed_idle_query_requests_lock(self):
        for value in ("garbage", "-1", "1.5", "١٢٣", "failed"):
            with self.subTest(value=value):
                self.write("calls")
                self.write("idle", value)
                if value == "failed":
                    self.write("query-fail")
                self.run_cli("notify")
                self.assertEqual(self.calls().count("xset s activate"), 1)

    def test_failed_idle_query_after_cancellation_does_not_lock(self):
        self.write("query-delay", "0.2")
        self.write("query-fail")
        process = self.start()
        self.wait_for(lambda: (self.state / "queries").exists())
        process.send_signal(signal.SIGTERM)
        self.finish(process)
        self.assert_no_lock()

    def test_caffeine_active_before_start_prevents_blank_and_lock(self):
        self.write("active")
        self.write("query-fail")
        self.run_cli("notify")
        self.assertEqual(self.calls(), ["systemctl --user --quiet is-active caffeine"])

    def test_caffeine_becoming_active_suppresses_fail_closed_lock(self):
        self.write("query-delay", "0.2")
        self.write("query-fail")
        process = self.start()
        self.wait_for(lambda: (self.state / "queries").exists())
        self.write("active")
        self.finish(process)
        self.assert_no_lock()

    def test_dpms_failure_still_waits_for_lock_deadline(self):
        self.write("dpms-fail")
        process = self.start()
        self.wait_for(lambda: "xset dpms force off" in self.calls())
        self.assert_no_lock()
        self.assertIsNone(process.poll())
        self.write("idle", "900000")
        self.finish(process)
        self.assertIn("xset s activate", self.calls())

    def test_generation_cancel_stops_old_notifier_and_next_episode_works(self):
        process = self.start()
        self.wait_for(lambda: "xset dpms force off" in self.calls())
        self.run_cli("cancel")
        self.finish(process)
        self.assert_no_lock()
        self.write("calls")
        self.write("idle", "900000")
        self.run_cli("notify")
        self.assertEqual(self.calls().count("xset dpms force off"), 1)
        self.assertEqual(self.calls().count("xset s activate"), 1)


if __name__ == "__main__":
    unittest.main()
