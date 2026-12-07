#!/usr/bin/env python3
"""Power off during xss-lock's notifier phase, then force locking at the idle deadline."""

import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


cancelled = False


def stop(_signal, _frame):
    global cancelled
    cancelled = True


def run(*args, capture=False):
    return subprocess.run(
        args,
        check=True,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
        text=True,
        timeout=2,
    )


def generation_file():
    directory = Path(os.environ["XDG_RUNTIME_DIR"]) / "idle-screen"
    directory.mkdir(mode=0o700, exist_ok=True)
    return directory / "generation"


def generation():
    try:
        return generation_file().read_text()
    except FileNotFoundError:
        return ""


def cancel():
    # Invalidate existing notifiers without signalling any locker or trusting a PID.
    target = generation_file()
    fd, temporary = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(str(time.monotonic_ns()))
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


def caffeine_on():
    try:
        run(
            os.environ.get("IDLE_SCREEN_SYSTEMCTL", "/usr/bin/systemctl"),
            "--user", "--quiet", "is-active", "caffeine",
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def idle_ms():
    value = run("xprintidle", capture=True).stdout.strip()
    if not value.isascii() or not value.isdecimal():
        raise ValueError("xprintidle did not return a nonnegative millisecond count")
    return int(value)


def notify(blank_after, lock_after):
    for signum in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, stop)
    episode = generation()

    def stopped():
        return cancelled or generation() != episode

    def activate():
        if stopped() or caffeine_on() or stopped():
            return
        run("xset", "s", "activate")

    if caffeine_on() or stopped():
        return
    try:
        if idle_ms() < blank_after * 1000 or stopped():
            return
        # xss-lock starts us AFTER the saver ON event. Only then force DPMS off:
        # autonomous DPMS could instead emit forced ON and bypass the notifier.
        try:
            run("xset", "dpms", "force", "off")
        except (OSError, subprocess.SubprocessError) as error:
            print(f"idle-screen: display power-off failed: {error}", file=sys.stderr)

        while not stopped():
            idle = idle_ms()
            if idle < blank_after * 1000:
                return
            remaining = lock_after - idle / 1000
            if remaining <= 0:
                # Check again after the systemctl call: input may have arrived
                # while checking caffeine. The notifier also receives TERM on wake.
                if caffeine_on() or stopped() or idle_ms() < lock_after * 1000:
                    return
                if not stopped():
                    run("xset", "s", "activate")
                return
            time.sleep(min(remaining, 0.25))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        # An unreadable idle clock must not silently disable locking. xautolock
        # remains an independent 15-minute fallback if forced activation fails.
        print(f"idle-screen: idle query failed; requesting lock: {error}", file=sys.stderr)
        activate()


def main():
    blank_after = int(os.environ.get("IDLE_SCREEN_BLANK_AFTER", "600"))
    lock_after = int(os.environ.get("IDLE_SCREEN_LOCK_AFTER", "900"))
    if not 0 < blank_after < lock_after:
        raise ValueError("expected 0 < blank timeout < lock timeout")
    if len(sys.argv) != 2 or sys.argv[1] not in ("configure", "notify", "cancel"):
        sys.exit("Usage: idle-screen configure|notify|cancel")
    if sys.argv[1] == "configure":
        # DPMS stays enabled for the notifier, with its own idle timers disabled.
        run("xset", "s", str(blank_after), str(lock_after - blank_after))
        run("xset", "+dpms", "dpms", "0", "0", "0")
    elif sys.argv[1] == "cancel":
        cancel()
    else:
        notify(blank_after, lock_after)


if __name__ == "__main__":
    main()
