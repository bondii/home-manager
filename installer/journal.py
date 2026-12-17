"""One private journal per external run directory. No command output or credentials."""

from contextlib import contextmanager
import fcntl
import json
import os
import re
import stat
import tempfile
import uuid

STAGES = (
    "prepared",
    "partition",
    "luks",
    "header",
    "pv",
    "vg",
    "swap-lv",
    "system-lv",
    "swap",
    "btrfs",
    "subvolumes",
    "mounts",
    "install",
    "accounts",
    "source",
    "verified",
    "complete",
)


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


@contextmanager
def locked(directory="/run"):
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def resume_boundary(done, pending):
    require(
        done in STAGES[10:-1],
        "No safe continuation. Inspect storage and backups manually.",
    )
    require(
        pending in (None, "mounts", "accounts", "verified", "complete"),
        "Ambiguous transition. Do not retry formatting or boot writes. See recovery guide.",
    )


def validate_state(s):
    require(
        type(s) is dict
        and set(s)
        == {
            "version",
            "image",
            "target",
            "backup",
            "disk",
            "windows_end",
            "start",
            "end",
            "partuuid",
            "luks",
            "swap",
            "btrfs",
            "lvm",
            "done",
            "pending",
            "gpt",
            "post",
            "header",
            "proposed",
        },
        "Unknown journal schema",
    )
    require(type(s["version"]) is int and s["version"] == 1, "Unknown journal version")
    for key in ("partuuid", "luks", "swap", "btrfs"):
        require(
            isinstance(s[key], str)
            and str(uuid.UUID(s[key])) == s[key]
            and uuid.UUID(s[key]).version == 4,
            "Invalid UUID",
        )
    for key in ("backup", "post", "header"):
        require(
            (key == "header" and s[key] is None and STAGES.index(s["done"]) < 3)
            or (isinstance(s[key], str) and re.fullmatch("[0-9a-f]{64}", s[key])),
            "Bad digest",
        )
    require(
        all(type(s[k]) is int and s[k] > 0 for k in ("start", "end", "windows_end")),
        "Invalid bounds",
    )
    require(
        s["done"] in STAGES
        and (
            s["pending"] is None
            or STAGES.index(s["pending"]) == STAGES.index(s["done"]) + 1
        ),
        "Out of order journal",
    )
    require(
        isinstance(s["lvm"], dict)
        and isinstance(s["gpt"], dict)
        and isinstance(s["proposed"], dict),
        "Invalid inventory",
    )
    for k in ("image", "target", "disk"):
        require(type(s[k]) is str and s[k], "Missing identity")
    return s


def private(path):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == 0
        and info.st_mode & 0o077 == 0
        and info.st_nlink == 1,
        "Unsafe state file",
    )
    return info


def read_state(path):
    require(private(path).st_size < 1048576, "Journal too large")

    def unique(items):
        require(len(dict(items)) == len(items), "Duplicate journal keys")
        return dict(items)

    return validate_state(json.loads(path.read_bytes(), object_pairs_hook=unique))


def publish(path, state, first=False):
    validate_state(state)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(json.dumps(state, sort_keys=True).encode())
        out.flush()
        os.fsync(out.fileno())
    if first:
        os.link(out.name, path)
        os.unlink(out.name)
    else:
        private(path)
        os.replace(out.name, path)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
