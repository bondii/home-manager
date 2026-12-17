"""Read-only ThinkPad identity checks and integral allocation planning.

The runtime invokes only observation commands. Tests supply synthetic observations
or regular temporary files to the pure validators, never a configurable device.
All returned sizes and partition endpoints use bytes and exclusive logical LBAs.
Caller must compare the complete result before each transition and separately
validate backups, live-media ancestry and resources it owns. ``owned`` only
permits expected installer mount locations. It never proves resource ownership.
"""

import binascii
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import uuid

LAYOUT = json.loads(Path(__file__).with_name("layout.json").read_text())


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def integer(value, name):
    require(type(value) is int and value >= 0, f"Invalid integer {name}")
    return value


def plan_range(windows_end):
    """Return the aligned half-open range released by Windows, excluding old gap."""
    integer(windows_end, "Windows end")
    original = LAYOUT["windows_original_end"]
    require(
        LAYOUT["partitions"][2]["start"] < windows_end < original,
        "Windows must be shortened in Windows with its start unchanged",
    )
    alignment = LAYOUT["alignment_sectors"]
    start = ((windows_end + alignment - 1) // alignment) * alignment
    end = (original // alignment) * alignment
    require(
        (end - start) * LAYOUT["disk"]["logical_sector"] >= LAYOUT["minimum_bytes"],
        "Windows released less than 150 GiB of aligned usable space",
    )
    return start, end


def _read(fd, count, offset):
    result = os.pread(fd, count, offset)
    require(len(result) == count, "Short read while validating GPT")
    return result


def read_gpt(fd, total_bytes, sector=512):
    """Validate protective MBR, both GPT headers and arrays without writing."""
    integer(total_bytes, "disk bytes")
    require(sector == 512 and total_bytes % sector == 0, "Unsupported GPT sector units")
    sectors = total_bytes // sector
    mbr = _read(fd, sector, 0)
    require(mbr[510:512] == b"\x55\xaa", "Missing protective MBR signature")
    mbr_entries = [mbr[446 + i * 16 : 462 + i * 16] for i in range(4)]
    protective = [p for p in mbr_entries if p[4] != 0]
    require(
        len(protective) == 1 and protective[0][4] == 0xEE,
        "Hybrid or missing protective MBR",
    )
    require(
        struct.unpack_from("<II", protective[0], 8)
        == (1, min(sectors - 1, 0xFFFFFFFF)),
        "Protective MBR range mismatch",
    )

    def header(lba, other):
        data = _read(fd, sector, lba * sector)
        signature, revision, size, crc, reserved = struct.unpack_from("<8sIIII", data)
        require(
            signature == b"EFI PART" and revision == 0x10000,
            "Unsupported GPT signature or revision",
        )
        require(92 <= size <= sector and reserved == 0, "Invalid GPT header shape")
        check = bytearray(data[:size])
        check[16:20] = b"\0" * 4
        require(binascii.crc32(check) & 0xFFFFFFFF == crc, "GPT header CRC mismatch")
        current, alternate, first, last = struct.unpack_from("<QQQQ", data, 24)
        guid = str(uuid.UUID(bytes_le=data[56:72]))
        require(data[56:72] != b"\0" * 16, "Missing GPT disk UUID")
        entries_lba, count, entry_size, entries_crc = struct.unpack_from(
            "<QIII", data, 72
        )
        require(current == lba and alternate == other, "GPT header location mismatch")
        require(34 <= first <= last < sectors - 1, "Invalid GPT usable range")
        require(1 <= count <= 4096 and entry_size == 128, "Unsupported GPT entry array")
        array_sectors = (count * entry_size + sector - 1) // sector
        require(
            (lba == 1 and 2 <= entries_lba and entries_lba + array_sectors <= first)
            or (
                lba == sectors - 1
                and last < entries_lba
                and entries_lba + array_sectors <= lba
            ),
            "GPT array outside metadata region",
        )
        array = _read(fd, count * entry_size, entries_lba * sector)
        require(
            binascii.crc32(array) & 0xFFFFFFFF == entries_crc, "GPT array CRC mismatch"
        )
        return {
            "guid": guid,
            "first": first,
            "last": last,
            "count": count,
            "entry_size": entry_size,
        }, array

    primary, array = header(1, sectors - 1)
    backup, backup_array = header(sectors - 1, 1)
    require(primary == backup and array == backup_array, "GPT copies disagree")
    partitions = []
    for i in range(primary["count"]):
        entry = array[i * 128 : (i + 1) * 128]
        if entry[:16] == b"\0" * 16:
            require(entry == b"\0" * 128, "Nonzero unused GPT entry")
            continue
        require(entry[16:32] != b"\0" * 16, "Missing GPT partition UUID")
        start, last, flags = struct.unpack_from("<QQQ", entry, 32)
        require(
            primary["first"] <= start <= last <= primary["last"],
            "GPT partition outside usable range",
        )
        try:
            name = entry[56:128].decode("utf-16-le").rstrip("\0")
        except UnicodeDecodeError as error:
            raise RuntimeError("Invalid GPT name encoding") from error
        require("\0" not in name, "Malformed GPT name")
        partitions.append(
            {
                "number": i + 1,
                "start": start,
                "end": last + 1,
                "uuid": str(uuid.UUID(bytes_le=entry[16:32])),
                "type": str(uuid.UUID(bytes_le=entry[:16])),
                "name": name,
                "flags": flags,
            }
        )
    ordered = sorted(partitions, key=lambda p: p["start"])
    require(
        all(a["end"] <= b["start"] for a, b in zip(ordered, ordered[1:])),
        "Overlapping GPT partitions",
    )
    require(
        len({p["uuid"] for p in partitions}) == len(partitions),
        "Duplicate GPT partition UUID",
    )
    return {**primary, "partitions": partitions}


def _validate_inventory(inventory, *, arch=False, partuuid=None, owned=False):
    """Validate normalized observations. Schema is produced by inspect_disk."""
    expected_disk = LAYOUT["disk"]
    require(
        isinstance(inventory.get("serial"), str) and bool(inventory["serial"].strip()),
        "Missing stable disk serial",
    )
    for key in ("bytes", "model", "logical_sector", "physical_sector", "dmi_product"):
        require(inventory.get(key) == expected_disk[key], f"Unexpected disk {key}")
    require(
        inventory.get("uefi") is True and inventory.get("secure_boot") is False,
        "UEFI with disabled Secure Boot is required",
    )
    require(
        inventory["gpt"]["guid"] == expected_disk["guid"], "Unexpected GPT disk GUID"
    )
    parts = inventory["gpt"]["partitions"]
    require(
        len(parts) == (7 if partuuid else 6),
        "Unexpected partition count or partial installation",
    )
    by_number = {p["number"]: p for p in parts}
    require(len(by_number) == len(parts), "Duplicate GPT entry number")
    original_ids = {p["uuid"] for p in LAYOUT["partitions"]}
    for expected in LAYOUT["partitions"]:
        actual = by_number.get(expected["number"], {})
        for key in ("number", "start", "uuid", "type", "name", "flags"):
            require(
                actual.get(key) == expected[key],
                f"Original partition {expected['number']} changed {key}",
            )
        size = actual["end"] - actual["start"]
        original_size = expected["bytes"] // expected_disk["logical_sector"]
        require(
            (
                0 < size <= original_size
                if expected["number"] == 3
                else size == original_size
            ),
            f"Original partition {expected['number']} changed size",
        )
        observation = inventory["partition_observations"].get(
            str(expected["number"]), {}
        )
        require(
            observation.get("parent") == inventory["device"],
            "Partition parent mismatch",
        )
        require(
            observation.get("bytes") == size * expected_disk["logical_sector"],
            "Partition size observations disagree",
        )
        signature = observation.get("signature", {})
        require(
            signature.get("type", "") == expected["signature"]["type"],
            f"Unexpected signature on original partition {expected['number']}",
        )
        if expected["signature"]["uuid"] is not None:
            require(
                signature.get("uuid", "") == expected["signature"]["uuid"],
                f"Filesystem UUID changed on original partition {expected['number']}",
            )
        require(
            observation.get("signature_types", [])
            == (
                [expected["signature"]["type"]] if expected["signature"]["type"] else []
            ),
            f"Ambiguous signatures on original partition {expected['number']}",
        )
    windows_end = by_number[3]["end"]
    if arch and windows_end == LAYOUT["windows_original_end"]:
        start = end = None
    else:
        start, end = plan_range(windows_end)
    if partuuid:
        try:
            require(
                str(uuid.UUID(partuuid)) == partuuid and partuuid not in original_ids,
                "Invalid new partition UUID",
            )
        except (ValueError, AttributeError) as error:
            raise RuntimeError("Invalid new partition UUID") from error
        new = [p for p in parts if p["uuid"] == partuuid]
        require(len(new) == 1, "Recorded new partition is missing or ambiguous")
        new = new[0]
        require(
            new["number"] == 7
            and new["start"] == start
            and new["end"] == end
            and new["type"] == LAYOUT["new_partition"]["type"]
            and new["name"] == LAYOUT["new_partition"]["name"]
            and new["flags"] == 0,
            "New partition differs from approved plan",
        )
    else:
        require(
            all(p["number"] in range(1, 7) for p in parts), "Unexpected GPT entries"
        )
        if start is not None:
            gaps = inventory.get("free_ranges", [])
            require(
                any(a <= start < end <= b for a, b in gaps),
                "Independent free-space evidence does not contain allocation",
            )
    all_devices = inventory["all_devices"]
    for expected in LAYOUT["partitions"]:
        matches = [
            d for d in all_devices if d.get("partuuid", "").lower() == expected["uuid"]
        ]
        require(
            len(matches) == 1
            and matches[0]["path"] == inventory["parts"][str(expected["number"])],
            "Missing or duplicate original PARTUUID anywhere",
        )
        fsuuid = expected["signature"]["uuid"]
        if fsuuid:
            require(
                len([d for d in all_devices if d.get("uuid") == fsuuid]) == 1,
                "Missing or duplicate original filesystem UUID anywhere",
            )
    labels = [d for d in all_devices if d.get("partlabel") == "nixos-crypt"]
    require(
        len(labels) == (1 if partuuid else 0),
        "Duplicate or unexpected nixos-crypt label",
    )
    if partuuid:
        require(
            labels[0].get("partuuid", "").lower() == partuuid
            and labels[0]["path"] == inventory["parts"]["7"],
            "New partition label identity disagrees",
        )
    require(
        all(
            arch and source == inventory["parts"]["5"]
            for source in inventory.get("target_swaps", [])
        ),
        "Target disk has active swap outside permitted Arch preparation",
    )
    require(not inventory.get("unexpected_holders"), "Target disk has unowned holders")
    require(not inventory.get("active_users"), "Target disk has active users")
    require(
        not inventory.get("unsafe_namespace"), "Unsafe or unobservable mount namespace"
    )
    for mount in inventory.get("target_mounts", []):
        number, target = mount["number"], mount["target"]
        if arch:
            require(
                (number == 6 and target in ("/", "/home", "/var/log", "/.snapshots"))
                or (number == 1 and target == "/efi")
                or (number == 4 and target == "/boot"),
                "Unexpected internal mount during Arch preparation",
            )
        else:
            require(
                owned
                and (
                    (
                        (number == 1 and target == "/mnt/efi")
                        or (number == 4 and target == "/mnt/boot")
                    )
                    or (
                        number not in range(1, 7)
                        and (target == "/mnt" or target.startswith("/mnt/"))
                    )
                ),
                "Target disk is mounted",
            )
    if arch:
        mounts = {
            (m["number"], m["target"]) for m in inventory.get("target_mounts", [])
        }
        require(
            {(6, "/"), (1, "/efi"), (4, "/boot")} <= mounts,
            "Arch root, ESP and XBOOTLDR mounts do not match contract",
        )
    if not owned:
        require(
            not inventory.get("vg_collision") and not inventory.get("mapper_collision"),
            "Conflicting nixos VG or cryptroot mapping",
        )
    identity = {
        key: inventory[key]
        for key in (
            "bytes",
            "model",
            "logical_sector",
            "physical_sector",
            "dmi_product",
            "serial",
        )
    }
    identity["guid"] = inventory["gpt"]["guid"]
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        **inventory,
        "fingerprint": fingerprint,
        "windows_end": windows_end,
        "start": start,
        "end": end,
    }


def command(args, *, acceptable=(0,)):
    result = subprocess.run(
        args, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False
    )
    require(result.returncode in acceptable, f"Observation command failed: {args[0]}")
    return result.stdout


def _json(args):
    try:
        return json.loads(command(args))
    except (ValueError, KeyError) as error:
        raise RuntimeError(f"Invalid observation from {args[0]}") from error


def _unescape_mount(value):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), value)


def free_intervals(output):
    lines = output.splitlines()
    require(
        "Units: sectors of 1 * 512 = 512 bytes" in lines, "Invalid free-space units"
    )
    headers = [
        i
        for i, line in enumerate(lines)
        if line.split() == ["Start", "End", "Sectors", "Size"]
    ]
    require(len(headers) == 1, "Missing free-space columns")
    ranges = []
    for row in lines[headers[0] + 1 :]:
        fields = row.split()
        require(
            len(fields) == 4 and all(s.isdecimal() for s in fields),
            "Invalid free-space row",
        )
        start, last, count, size = map(int, fields)
        require(
            0 < count == last + 1 - start and size == count * 512,
            "Inconsistent free-space size",
        )
        ranges.append([start, last + 1])
    return ranges


def _inspect_disk(*, arch=False, partuuid=None, owned=False):
    """Collect real observations using read-only system APIs and pinned utilities.

    Caller must provide sanitized PATH to packaged tools. No environment variable,
    marker, fixture path or target override is accepted by this production API.
    """
    require(os.geteuid() == 0, "Root is required to inspect complete disk evidence")
    rows = _json(
        [
            "lsblk",
            "--json",
            "--list",
            "--bytes",
            "--paths",
            "--output",
            "PATH,TYPE,PKNAME,MODEL,SERIAL,SIZE,LOG-SEC,PHY-SEC,PARTUUID,PARTLABEL,UUID,FSTYPE,MAJ:MIN,PTUUID",
        ]
    )["blockdevices"]
    for row in rows:
        row["path"] = os.path.realpath(row["path"])
        if row.get("pkname"):
            row["pkname"] = os.path.realpath(row["pkname"])
        for key in ("partuuid", "partlabel", "uuid", "fstype", "pkname"):
            row[key] = row.get(key) or ""
    candidates = [
        r
        for r in rows
        if r.get("type") == "disk"
        and (r.get("model") or "").strip() == LAYOUT["disk"]["model"]
    ]
    require(len(candidates) == 1, "Expected one uniquely identified Micron disk")
    disk = candidates[0]
    require(
        len(
            [
                r
                for r in rows
                if r.get("type") == "disk"
                and (r.get("ptuuid") or "").lower() == LAYOUT["disk"]["guid"]
            ]
        )
        == 1,
        "Missing or duplicate disk GUID anywhere",
    )
    device = disk["path"]
    require(
        device.startswith("/dev/") and os.path.realpath(device) == device,
        "Ambiguous disk path",
    )
    require(
        Path("/sys/class/block", Path(device).name, "device")
        .resolve()
        .as_posix()
        .find("/nvme/")
        >= 0,
        "Expected internal NVMe device ancestry",
    )
    st = os.stat(device)
    require(stat.S_ISBLK(st.st_mode), "Target is not a block device")
    require(
        command(["blockdev", "--getsize64", device]).strip() == str(disk["size"]),
        "Disk size observations disagree",
    )
    fd = os.open(device, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        require(os.fstat(fd).st_rdev == st.st_rdev, "Target changed while opening")
        gpt = read_gpt(fd, disk["size"], disk["log-sec"])
    finally:
        os.close(fd)
    table = _json(["sfdisk", "--json", device])["partitiontable"]
    require(
        table["label"] == "gpt"
        and table["id"].lower() == gpt["guid"]
        and table["unit"] == "sectors"
        and table["sectorsize"] == disk["log-sec"],
        "Independent GPT observation disagrees",
    )
    require(
        len(table["partitions"]) == len(gpt["partitions"]),
        "Independent GPT count disagrees",
    )
    by_uuid = {r["uuid"].lower(): r for r in table["partitions"]}
    parts, observations = {}, {}
    for part in gpt["partitions"]:
        row_matches = [r for r in rows if r["partuuid"].lower() == part["uuid"]]
        require(len(row_matches) == 1, "Partition identity missing or duplicated")
        row = row_matches[0]
        p = by_uuid.get(part["uuid"], {})
        require(
            p.get("start") == part["start"]
            and p.get("size") == part["end"] - part["start"]
            and p.get("type", "").lower() == part["type"]
            and p.get("name", "") == part["name"]
            and p.get("node") == row["path"],
            "Independent partition observation disagrees",
        )
        require(
            row["type"] == "part" and row["pkname"] == device, "Wrong partition parent"
        )
        require(
            os.path.realpath(row["path"]) == row["path"], "Ambiguous partition path"
        )
        link = Path("/dev/disk/by-partuuid", part["uuid"])
        require(
            link.is_symlink() and link.resolve().as_posix() == row["path"],
            "PARTUUID link disagrees",
        )
        if part["name"] == "nixos-crypt":
            require(
                Path("/dev/disk/by-partlabel/nixos-crypt").resolve().as_posix()
                == row["path"],
                "New partition label link disagrees",
            )
        signature_data = command(
            ["blkid", "--probe", "--output", "export", row["path"]], acceptable=(0, 2)
        )
        signature = dict(
            line.split("=", 1) for line in signature_data.splitlines() if "=" in line
        )
        wipes = _json(["wipefs", "--no-act", "--json", row["path"]])["signatures"]
        types = sorted({s["type"] for s in wipes})
        parts[str(part["number"])] = row["path"]
        observations[str(part["number"])] = {
            "parent": row["pkname"],
            "bytes": row["size"],
            "signature": {
                "type": signature.get("TYPE", ""),
                "uuid": signature.get("UUID", ""),
            },
            "signature_types": types,
        }
    # libparted can reopen the whole disk writable even for "print free".
    # Use libfdisk's read-only listing, independent of our raw GPT parser.
    free_ranges = (
        []
        if partuuid
        else free_intervals(command(["sfdisk", "--list-free", "--bytes", device]))
    )
    descendants = {device}
    changed = True
    while changed:
        before = len(descendants)
        descendants.update(r["path"] for r in rows if r["pkname"] in descendants)
        changed = len(descendants) != before
    target_swaps = []
    for line in Path("/proc/swaps").read_text().splitlines()[1:]:
        source = _unescape_mount(line.split()[0])
        resolved = os.path.realpath(source)
        if not stat.S_ISBLK(os.stat(resolved).st_mode):
            mount_source = command(
                ["findmnt", "--noheadings", "--output", "SOURCE", "--target", resolved]
            ).strip()
            require(len(mount_source.splitlines()) == 1, "Ambiguous swap-file ancestry")
            backing = os.path.realpath(mount_source.split("[", 1)[0])
            if backing in descendants:
                target_swaps.append(resolved)
        if resolved in descendants:
            target_swaps.append(resolved)
    mounts = []
    unsafe_namespace = False
    current_ns = os.stat("/proc/self/ns/mnt").st_ino
    if not owned and current_ns != os.stat("/proc/1/ns/mnt").st_ino:
        unsafe_namespace = True
    number_by_device = {path: int(number) for number, path in parts.items()}
    numbers = {
        r["maj:min"]: number_by_device.get(r["path"], 7)
        for r in rows
        if r["path"] in descendants
    }
    seen_ns = set()
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal():
            continue
        try:
            namespace = os.stat(process / "ns/mnt").st_ino
            if namespace in seen_ns:
                continue
            lines = (process / "mountinfo").read_text().splitlines()
            seen_ns.add(namespace)
        except FileNotFoundError:
            continue
        except PermissionError as error:
            raise RuntimeError("Cannot inspect all active mount namespaces") from error
        for line in lines:
            fields = line.split()
            separator = fields.index("-")
            source = os.path.realpath(_unescape_mount(fields[separator + 2]))
            number = numbers.get(fields[2])
            if number is None and source in descendants:
                number = number_by_device.get(source, 7)
            if number is not None:
                if namespace != current_ns and not arch:
                    unsafe_namespace = True
                item = {
                    "number": number,
                    "target": _unescape_mount(fields[4]),
                    "namespace": namespace,
                }
                if item not in mounts:
                    mounts.append(item)
    holders = []
    for path in descendants:
        holder_dir = Path("/sys/class/block", Path(path).name, "holders")
        require(holder_dir.is_dir(), "Cannot inspect target holders")
        for holder in holder_dir.iterdir():
            holder_path = "/dev/" + holder.name
            if not (
                owned
                and path != device
                and number_by_device.get(path, 7) not in range(1, 7)
            ):
                holders.append(holder_path)
    # Active opens are checked even on unmounted block devices. fuser returns 1
    # for no users. Arch preparation necessarily has active filesystem users.
    users = []
    if not arch:
        command(["udevadm", "settle", "--timeout=15"])
        for path in descendants:
            if (
                owned
                and path != device
                and number_by_device.get(path, 7) not in range(1, 7)
            ):
                continue
            if owned and number_by_device.get(path) in (1, 4):
                continue
            if command(["fuser", path], acceptable=(0, 1)).strip():
                users.append(path)
    secure_files = list(
        Path("/sys/firmware/efi/efivars").glob(
            "SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"
        )
    )
    secure = None
    if len(secure_files) == 1:
        data = secure_files[0].read_bytes()
        require(len(data) == 5 and data[4] in (0, 1), "Invalid Secure Boot evidence")
        secure = bool(data[4])
    vg_names = command(
        [
            "vgs",
            "--readonly",
            "--config",
            "devices { write_cache_state=0 } backup { backup=0 archive=0 }",
            "--noheadings",
            "--options",
            "vg_name",
        ]
    ).split()
    inventory = {
        "device": device,
        "major_minor": disk["maj:min"],
        "parts": parts,
        "serial": (disk.get("serial") or "").strip(),
        "bytes": disk["size"],
        "model": disk["model"].strip(),
        "logical_sector": disk["log-sec"],
        "physical_sector": disk["phy-sec"],
        "dmi_product": Path("/sys/class/dmi/id/product_name").read_text().strip(),
        "uefi": Path("/sys/firmware/efi").is_dir(),
        "secure_boot": secure,
        "gpt": gpt,
        "partition_observations": observations,
        "free_ranges": free_ranges,
        "all_devices": rows,
        "target_swaps": target_swaps,
        "target_mounts": mounts,
        "unexpected_holders": holders,
        "active_users": users,
        "unsafe_namespace": unsafe_namespace,
        "vg_collision": "nixos" in vg_names,
        "mapper_collision": Path("/dev/mapper/cryptroot").exists(),
    }
    require(bool(inventory["serial"]), "Missing stable disk serial")
    require(os.stat(device).st_rdev == st.st_rdev, "Target changed during inventory")
    return validate_inventory(inventory, arch=arch, partuuid=partuuid, owned=owned)


def validate_inventory(inventory, *, arch=False, partuuid=None, owned=False):
    """Validate normalized data and consistently reject malformed observations."""
    try:
        return _validate_inventory(inventory, arch=arch, partuuid=partuuid, owned=owned)
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise RuntimeError("Malformed or unavailable inventory evidence") from error


def inspect_disk(*, arch=False, partuuid=None, owned=False):
    """Read and validate production evidence, with no configurable target."""
    try:
        return _inspect_disk(arch=arch, partuuid=partuuid, owned=owned)
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise RuntimeError("Malformed or unavailable disk evidence") from error
