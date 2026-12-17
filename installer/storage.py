"""Checked storage transitions. Only fresh runs can reach constructors."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
from contextlib import contextmanager

from disk import LAYOUT, inspect_disk
from journal import require, private, publish, read_state, STAGES
import backup

GIB = 1 << 30
ROOT = Path("/mnt")
CRYPT = "/dev/mapper/cryptroot"
SWAP = "/dev/nixos/swap"
SYSTEM = "/dev/nixos/system"
SUBS = {
    "": "@",
    "home": "@home",
    "nix": "@nix",
    "var/log": "@log",
    "home/.snapshots": "@homeSnapshots",
}
FAT = {"efi": 1, "boot": 4}


def run(*args, interactive=False, data=None):
    # NixOS tooling creates system directories and expects a normal system
    # umask. Backup and journal operations keep the private parent umask.
    mask = 0o022 if args[0] in ("nixos-install", "nixos-enter") else 0o077
    if interactive:
        subprocess.run(args, check=True, umask=mask)
        return ""
    return subprocess.run(
        args,
        check=True,
        text=True,
        input=data,
        umask=mask,
        stdin=None if data is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
    ).stdout.strip()


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def number(path):
    info = os.stat(path)
    require(stat.S_ISBLK(info.st_mode), "Expected block device")
    return info.st_rdev


def check_parent(node, parent):
    real = Path(node).resolve(strict=True)
    require(number(real) == number(node), "Device link changed")
    children = list((Path("/sys/class/block") / real.name / "slaves").iterdir())
    require(
        len(children) == 1 and number("/dev/" + children[0].name) == number(parent),
        "Device ancestry changed",
    )


def signatures(path):
    return json.loads(run("wipefs", "--no-act", "--json", path))["signatures"]


def blank(path):
    require(not signatures(path), "Unexpected signature, do not erase or retry")


def signature(path, kind, uid, label=None):
    rows = signatures(path)
    require(
        rows and all(r["type"] == kind for r in rows),
        "Conflicting filesystem signatures",
    )
    info = dict(
        line.split("=", 1)
        for line in run("blkid", "-p", "-o", "export", path).splitlines()
        if "=" in line
    )
    require(
        info.get("TYPE") == kind
        and info.get("UUID") == uid
        and (not label or info.get("LABEL") == label),
        "Wrong filesystem identity",
    )


def lvm_report(tool, fields):
    result = json.loads(
        run(
            tool,
            "--devices",
            CRYPT,
            "--readonly",
            "--reportformat",
            "json",
            "--units",
            "b",
            "--nosuffix",
            "-o",
            fields,
        )
    )
    return result["report"][0][tool[:-1]]


def lvm_evidence(stage):
    (pv,) = lvm_report("pvs", "pv_name,pv_uuid,pv_size,vg_name")
    require(
        number(pv.pop("pv_name")) == number(CRYPT) and int(pv["pv_size"]) > 36 * GIB,
        "Unexpected PV",
    )
    result = {"pv": pv}
    if stage == "pv":
        require(not pv["vg_name"], "PV already belongs to a VG")
        return result
    (vg,) = lvm_report("vgs", "vg_name,vg_uuid,pv_count,vg_size,vg_free,vg_extent_size")
    require(
        pv["vg_name"] == vg["vg_name"] == "nixos" and int(vg["pv_count"]) == 1,
        "Unexpected VG ancestry",
    )
    result["vg"] = vg
    lvs = lvm_report("lvs", "lv_name,lv_uuid,lv_size,vg_uuid,segtype")
    names = (
        [] if stage == "vg" else ["swap"] if stage == "swap-lv" else ["swap", "system"]
    )
    require(sorted(lv["lv_name"] for lv in lvs) == names, "Wrong LV set")
    for lv in lvs:
        name = lv["lv_name"]
        require(
            lv["vg_uuid"] == vg["vg_uuid"] and lv["segtype"] == "linear",
            "Unexpected LV layout",
        )
        if name == "swap":
            require(int(lv["lv_size"]) == 36 * GIB, "Wrong swap size")
        result[name] = lv
    require(
        sum(int(lv["lv_size"]) for lv in lvs) + int(vg["vg_free"])
        == int(vg["vg_size"]),
        "Extent mismatch",
    )
    if len(names) == 2:
        require(int(vg["vg_free"]) == 0, "Unallocated system extents")
    return result


def same_plan(current, state, appended):
    for k in ("windows_end", "start", "end"):
        require(current[k] == state[k], "Windows bounds changed")
    require(current["fingerprint"] == state["disk"], "Disk fingerprint changed")
    expected = state["gpt"]
    if appended:
        expected = {
            **expected,
            "partitions": expected["partitions"] + [state["proposed"]],
        }
    require(current["gpt"] == expected, "Partition map changed")


def proposed(disk, uid):
    return {
        "number": 7,
        "uuid": uid,
        "flags": 0,
        "start": disk["start"],
        "end": disk["end"],
        **LAYOUT["new_partition"],
    }


def directory(parent, relative):
    for component in Path(relative).parts:
        require(component not in ("/", ".."), "Unsafe path")
        parent = parent / component
        try:
            parent.mkdir()
        except FileExistsError:
            pass
        else:
            parent.chmod(0o755)
        require(stat.S_ISDIR(parent.lstat().st_mode), "Refusing symlink traversal")
    return parent


def mount_info(path):
    (row,) = json.loads(
        run(
            "findmnt",
            "--json",
            "--mountpoint",
            path,
            "-o",
            "SOURCE,FSTYPE,OPTIONS,FSROOT,ID",
        )
    )["filesystems"]
    return row


def verify_mount(path, node, sub, readonly=False):
    row = mount_info(path)
    options = set(row["options"].split(","))
    require(
        number(row["source"].split("[")[0]) == number(node)
        and ("ro" if readonly else "rw") in options,
        "Mount source or access mode mismatch",
    )
    if sub:
        require(
            row["fstype"] == "btrfs"
            and row["fsroot"] == "/" + sub
            and {"noatime", "ssd"} <= options
            and any(o.startswith("compress=zstd") for o in options)
            and not any(o.startswith("discard") for o in options),
            "Btrfs options or subvolume mismatch",
        )
    elif sub is None:
        require(
            row["fstype"] == "vfat"
            and {"nodev", "nosuid", "noexec", "fmask=0077", "dmask=0077"} <= options,
            "FAT mount is insufficiently restricted",
        )
    else:
        require(
            row["fstype"] == "btrfs" and row["fsroot"] == "/", "Wrong filesystem root"
        )
    return row["id"]


class Storage:
    def __init__(self, path, initial, state, evidence, target):
        self.path = path
        self.journal = path / "run.json"
        self.initial = initial
        self.state = state
        self.target = target
        self.evidence = evidence
        self.external = path.stat().st_dev
        self.disk_number = number(initial["device"])
        self.mounts = []
        self.devices = {}
        self.child = initial["parts"].get("7")
        self.header = path / "luks-header.img"

    def check_external(self):
        require(self.path.stat().st_dev == self.external, "Backup mount changed")
        backup.validate_dir(self.path, self.initial)
        if self.state is None:
            return
        require(read_state(self.journal) == self.state, "Journal changed")
        private(self.path / "post-shrink.gpt")
        require(
            sha(self.path / "post-shrink.gpt") == self.state["post"],
            "Post-shrink backup changed",
        )

    def guard(self):
        self.check_external()
        current = inspect_disk(
            owned=True, partuuid=self.state["partuuid"] if self.child else None
        )
        if self.state is None:
            require(
                current["fingerprint"] == self.initial["fingerprint"]
                and current["gpt"] == self.initial["gpt"],
                "Disk changed before approval",
            )
        else:
            same_plan(current, self.state, bool(self.child))
        require(
            current["device"] == self.initial["device"]
            and number(current["device"]) == self.disk_number,
            "Disk path or device number changed",
        )
        require(
            all(current["parts"][k] == v for k, v in self.initial["parts"].items()),
            "Device renumbered",
        )
        require(
            not current["mapper_collision"] or CRYPT in self.devices,
            "Unowned cryptroot",
        )
        require(
            not current["vg_collision"] or (CRYPT in self.devices and self.at("vg")),
            "Unexpected VG",
        )
        require(
            current["major_minor"] == self.initial["major_minor"], "Disk number changed"
        )
        if self.child:
            require(current["parts"]["7"] == self.child, "New partition replaced")
            if self.at("luks"):
                signature(self.child, "crypto_LUKS", self.state["luks"])
            if self.at("header"):
                private(self.header)
                require(
                    sha(self.header) == self.state["header"], "Header backup changed"
                )
        if self.child:
            # Even in our private mount namespace dm devices remain global.
            for dev in (self.child, *self.devices):
                holder_dir = (
                    Path("/sys/class/block") / Path(dev).resolve().name / "holders"
                )
                expect = {
                    Path(key).resolve().name
                    for key in self.devices
                    if (self.child if key == CRYPT else CRYPT) == dev
                }
                require(
                    {p.name for p in holder_dir.iterdir()} == expect,
                    "Unexpected device holder",
                )
        for dev in self.devices:
            self.check_device(dev)
        if CRYPT in self.devices and self.at("pv"):
            require(
                lvm_evidence(self.state["done"]) == self.state["lvm"],
                "LVM identity drift",
            )
        if SWAP in self.devices and self.at("swap"):
            signature(SWAP, "swap", self.state["swap"], "nixos-swap")
        if SYSTEM in self.devices and self.at("btrfs"):
            signature(SYSTEM, "btrfs", self.state["btrfs"], "nixos-system")
        for record in self.mounts:
            self.check_mount(record)
        require(
            all(
                m["target"] in {str(r[0]) for r in self.mounts}
                for m in current["target_mounts"]
            ),
            "Unexpected active mount",
        )
        return current

    def at(self, stage):
        return self.state is not None and STAGES.index(
            self.state["done"]
        ) >= STAGES.index(stage)

    @contextmanager
    def transition(self, stage):
        self.guard()
        require(
            STAGES[STAGES.index(self.state["done"]) + 1] == stage,
            "Unexpected transition",
        )
        self.state["pending"] = stage
        publish(self.journal, self.state)
        print("Intent recorded for", stage, flush=True)
        self.guard()
        before = self.state.copy()
        yield
        run("sync")
        require(read_state(self.journal) == before, "Journal changed during operation")
        self.state.update(done=stage, pending=None)
        require(self.path.stat().st_dev == self.external, "Backup unavailable")
        backup.validate_dir(self.path, self.initial)
        publish(self.journal, self.state)
        self.guard()
        print("Verified", stage, flush=True)

    def check_device(self, dev):
        require(number(dev) == self.devices[dev], "Mapper replaced")
        check_parent(dev, self.child if dev == CRYPT else CRYPT)
        dm = Path("/sys/class/block") / Path(dev).resolve().name / "dm/uuid"
        if dev == CRYPT:
            expected = (
                "CRYPT-LUKS2-" + self.state["luks"].replace("-", "") + "-cryptroot"
            )
        else:
            ids = self.state["lvm"]
            expected = "LVM-" + (
                ids["vg"]["vg_uuid"] + ids[Path(dev).name]["lv_uuid"]
            ).replace("-", "")
        require(dm.read_text().strip() == expected, "Device mapper identity mismatch")

    def own(self, dev):
        run("udevadm", "settle")
        self.devices[dev] = number(dev)
        self.check_device(dev)

    def check_mount(self, record):
        path, node, sub, ro, identity = record
        require(verify_mount(path, node, sub, ro) == identity, "Mount replaced")

    def mount(self, relative, sub, ro=False):
        self.guard()
        dest = directory(ROOT, relative)
        require(
            not os.path.ismount(dest) and not any(dest.iterdir()), "Mountpoint occupied"
        )
        if sub is None:
            n = FAT[relative]
            node = "/dev/disk/by-partuuid/" + LAYOUT["partitions"][n - 1]["uuid"]
            require(
                str(Path(node).resolve()) == self.initial["parts"][str(n)],
                "Boot link changed",
            )
            opts = ("ro" if ro else "rw") + ",nodev,nosuid,noexec,umask=0077"
            kind = "vfat"
        else:
            node = SYSTEM
            kind = "btrfs"
            opts = "compress=zstd,noatime,ssd,nodiscard," + (
                "subvol=" + sub if sub else "subvolid=5"
            )
        run("mount", "-t", kind, "-o", opts, node, dest)
        self.mounts.append((dest, node, sub, ro, verify_mount(dest, node, sub, ro)))

    def unmount(self):
        record = self.mounts[-1]
        self.check_mount(record)
        run("umount", record[0])
        self.mounts.pop()

    def cleanup(self):
        while self.mounts:
            self.unmount()
        for dev in reversed(list(self.devices)):
            self.check_device(dev)
            if dev == CRYPT:
                run("cryptsetup", "close", "cryptroot")
            else:
                run("lvchange", "--devices", CRYPT, "-an", dev)
            del self.devices[dev]

    def inspect_boot(self, installed=False):
        for rel, n in FAT.items():
            run("fsck.fat", "-n", self.initial["parts"][str(n)])
            self.mount(rel, None, True)
        backup.check_boot(
            self.evidence, ROOT / "efi", ROOT / "boot", self.target, installed=installed
        )
        self.unmount()
        self.unmount()
        if not self.mounts:
            # Both directories were made in the empty live scratch directory.
            for name in FAT:
                (ROOT / name).rmdir()

    def unlock(self):
        self.guard()
        run(
            "cryptsetup",
            "open",
            "--type",
            "luks2",
            self.child,
            "cryptroot",
            interactive=True,
        )
        self.own(CRYPT)

    def create(self):
        s = self.state
        with self.transition("partition"):
            p = s["proposed"]
            line = f'start={p["start"]}, size={p["end"] - p["start"]}, type={p["type"]}, uuid={p["uuid"]}, name="{p["name"]}"\n'
            run(
                "sfdisk",
                "--append",
                "--lock=yes",
                "--wipe",
                "never",
                "--wipe-partitions",
                "never",
                self.initial["device"],
                data=line,
            )
            run("udevadm", "settle")
            current = inspect_disk(owned=True, partuuid=s["partuuid"])
            same_plan(current, s, True)
            self.child = current["parts"]["7"]
            blank(self.child)
        with self.transition("luks"):
            blank(self.child)
            run(
                "cryptsetup",
                "luksFormat",
                "--type",
                "luks2",
                "--verify-passphrase",
                "--uuid",
                s["luks"],
                self.child,
                interactive=True,
            )
            run("udevadm", "settle")
            signature(self.child, "crypto_LUKS", s["luks"])
        self.unlock()
        with self.transition("header"):
            require(not os.path.lexists(self.header), "Header destination occupied")
            run(
                "cryptsetup",
                "luksHeaderBackup",
                self.child,
                "--header-backup-file",
                self.header,
            )
            private(self.header)
            require(
                run("cryptsetup", "luksUUID", self.header) == s["luks"],
                "Invalid header backup",
            )
            s["header"] = sha(self.header)
        for stage, cmd in (
            ("pv", ["pvcreate", "--zero", "n", CRYPT]),
            ("vg", ["vgcreate", "nixos", CRYPT]),
            ("swap-lv", ["lvcreate", "-Zn", "-Wn", "-L", "36G", "-n", "swap", "nixos"]),
            (
                "system-lv",
                ["lvcreate", "-Zn", "-Wn", "-l", "100%FREE", "-n", "system", "nixos"],
            ),
        ):
            with self.transition(stage):
                if stage == "pv":
                    blank(CRYPT)
                run(cmd[0], "--devices", CRYPT, *cmd[1:])
                run("udevadm", "settle")
                observed = lvm_evidence(stage)
                for k, fields in (
                    ("pv", ["pv_uuid"]),
                    ("vg", ["vg_uuid"]),
                    ("swap", ["lv_uuid"]),
                ):
                    for field in fields:
                        if k in s["lvm"]:
                            require(
                                s["lvm"][k][field] == observed[k][field],
                                "LVM ID changed",
                            )
                s["lvm"] = observed
                if stage.endswith("-lv"):
                    self.own(SWAP if stage == "swap-lv" else SYSTEM)
        with self.transition("swap"):
            blank(SWAP)
            run("mkswap", "-U", s["swap"], "-L", "nixos-swap", SWAP)
            signature(SWAP, "swap", s["swap"], "nixos-swap")
        with self.transition("btrfs"):
            blank(SYSTEM)
            run("mkfs.btrfs", "-K", "-U", s["btrfs"], "-L", "nixos-system", SYSTEM)
            signature(SYSTEM, "btrfs", s["btrfs"], "nixos-system")
        with self.transition("subvolumes"):
            self.mount("", "")
            for name in SUBS.values():
                self.guard()
                run("btrfs", "subvolume", "create", ROOT / name)
                if name != "@homeSnapshots":
                    (ROOT / name).chmod(0o755)
            self.verify_subvolumes()
            self.unmount()

    def verify_subvolumes(self):
        names = [
            line.split(" path ", 1)[1]
            for line in run("btrfs", "subvolume", "list", ROOT).splitlines()
        ]
        require(sorted(names) == sorted(SUBS.values()), "Wrong subvolume set")

    def reopen(self):
        self.unlock()
        for dev in (SWAP, SYSTEM):
            self.guard()
            run("lvchange", "--devices", CRYPT, "-ay", dev)
            self.own(dev)
        self.guard()
        self.mount("", "")
        self.verify_subvolumes()
        self.unmount()

    def mount_system(self, needed):
        for relative, sub in SUBS.items():
            self.mount(relative, sub)
        self.guard()
        snap = ROOT / "home/.snapshots"
        os.chown(snap, 0, 1000)
        os.chmod(snap, 0o750)
        require(
            shutil.disk_usage(ROOT / "nix").free >= needed,
            "Insufficient target space for closure and growth",
        )
        if not self.at("install"):
            require(
                not any((ROOT / "nix").iterdir())
                and not os.path.lexists(ROOT / "etc")
                and not any(p.name != ".snapshots" for p in (ROOT / "home").iterdir()),
                "Target contains prior installation or user data",
            )
