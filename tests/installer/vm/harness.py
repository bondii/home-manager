#!/usr/bin/env python3
"""Offline, regular-file-only QEMU fixtures and write observation.

This harness never opens host block devices. It intentionally keeps production
installer checks enabled. A local operator drives the guest's interactive console.
"""

import argparse
import binascii
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import errno
import uuid

SECTOR = 512
CASE_NAMES = (
    "boot", "preview", "cancel", "install", "partition", "luks", "header",
    "pv", "vg", "swap-lv", "system-lv", "swap", "btrfs", "subvolumes",
    "mounts", "transfer", "boot-write", "accounts", "source", "power-loss",
    "missing-backup", "tampered-journal", "second-install", "boot-recovery",
)
READ_ONLY = {"boot", "preview", "cancel"}
MIN_FREE = 2 * 1024**3
INSTALL_FREE = 40 * 1024**3


def run(*args, **kwargs):
    return subprocess.run([str(x) for x in args], check=True, **kwargs)


def regular(path):
    path = Path(path)
    if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode):
        raise RuntimeError(f"Expected a regular file, got {path}")
    return path.resolve(strict=True)


def digest(path):
    result = hashlib.sha256()
    with regular(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def json_write(path, data):
    with Path(path).open("x") as stream:
        json.dump(data, stream, indent=2, sort_keys=True)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def sparse_copy(source, destination, offset=0):
    """Copy only allocated source extents into a newly created sparse fixture."""
    with regular(source).open("rb") as src, regular(destination).open("r+b") as dst:
        size = os.fstat(src.fileno()).st_size
        position = 0
        while position < size:
            try:
                start = os.lseek(src.fileno(), position, os.SEEK_DATA)
            except OSError as error:
                if error.errno == errno.ENXIO:  # The sparse tail.
                    break
                raise
            end = min(os.lseek(src.fileno(), start, os.SEEK_HOLE), size)
            src.seek(start)
            dst.seek(offset + start)
            while start < end:
                chunk = src.read(min(1024 * 1024, end - start))
                if not chunk:
                    raise RuntimeError("Unexpected end of fixture extent")
                dst.write(chunk)
                start += len(chunk)
            position = end
        dst.flush()
        os.fsync(dst.fileno())


def make_sparse(path, size):
    with Path(path).open("xb") as stream:
        stream.truncate(size)


def gpt_header(current, alternate, entries_lba, total, disk_guid, table):
    header = bytearray(SECTOR)
    struct.pack_into("<8sIIIIQQQQ16sQIII", header, 0, b"EFI PART", 0x10000,
                     92, 0, 0, current, alternate, 34, total - 34,
                     uuid.UUID(disk_guid).bytes_le, entries_lba, 128, 128,
                     binascii.crc32(table) & 0xFFFFFFFF)
    struct.pack_into("<I", header, 16, binascii.crc32(header[:92]) & 0xFFFFFFFF)
    return header


def write_gpt(path, layout, windows_end):
    total = layout["disk"]["bytes"] // SECTOR
    entries = bytearray(128 * 128)
    for part in layout["partitions"]:
        end = (windows_end if part["number"] == 3 else
               part["start"] + part["bytes"] // SECTOR)
        name = part["name"].encode("utf-16le")
        if len(name) > 72 or end <= part["start"]:
            raise RuntimeError("Invalid fixture partition")
        struct.pack_into("<16s16sQQQ72s", entries, (part["number"] - 1) * 128,
                         uuid.UUID(part["type"]).bytes_le,
                         uuid.UUID(part["uuid"]).bytes_le,
                         part["start"], end - 1, part["flags"], name)
    mbr = bytearray(SECTOR)
    struct.pack_into("<B3sB3sII", mbr, 446, 0, b"\x00\x02\x00", 0xEE,
                     b"\xff\xff\xff", 1, min(total - 1, 0xFFFFFFFF))
    mbr[510:512] = b"\x55\xaa"
    with regular(path).open("r+b") as disk:
        for offset, data in (
            (0, mbr),
            (SECTOR, gpt_header(1, total - 1, 2, total, layout["disk"]["guid"], entries)),
            (2 * SECTOR, entries),
            ((total - 33) * SECTOR, entries),
            ((total - 1) * SECTOR,
             gpt_header(total - 1, 1, total - 33, total, layout["disk"]["guid"], entries)),
        ):
            disk.seek(offset)
            disk.write(data)
        disk.flush()
        os.fsync(disk.fileno())


def bitlocker_fixture(path, size):
    """Identification header only. It contains no encrypted Windows filesystem."""
    make_sparse(path, size)
    header = bytearray(512)
    header[:3] = bytes.fromhex("eb5890")
    header[3:11] = b"-FVE-FS-"
    struct.pack_into("<H", header, 11, 512)
    header[13] = 8
    # Do not synthesize the DOS MBR signature at 0x1fe. The BitLocker
    # probe needs the FVE fields only and the installer rejects dual signatures.
    # libblkid checks the aligned metadata pointer and its FVE signature.
    struct.pack_into("<Q", header, 0xB0, 0x1000)
    with path.open("r+b") as stream:
        stream.write(header)
        stream.seek(0x1000)
        stream.write(b"-FVE-FS-" + bytes(0x68))


def seed_fat(path, part, work, esp):
    make_sparse(path, part["bytes"])
    fat_id = part["signature"]["uuid"].replace("-", "")
    run("mkfs.fat", "-F", "32", "-i", fat_id, path, stdout=subprocess.DEVNULL)
    tree = work / ("esp-tree" if esp else "xboot-tree")
    tree.mkdir()
    contents = ({
        "EFI/Microsoft/Boot/bootmgfw.efi": b"Synthetic Windows loader fixture\n",
        "EFI/systemd/systemd-bootx64.efi": b"Synthetic original loader fixture\n",
        "EFI/BOOT/BOOTX64.EFI": b"Synthetic original fallback fixture\n",
        "loader/loader.conf": b"default arch.conf\ntimeout 3\neditor no\n",
    } if esp else {
        "loader/entries/arch.conf": b"title Arch fixture\nlinux /vmlinuz-linux\ninitrd /amd-ucode.img\ninitrd /initramfs-linux.img\noptions root=UUID=a4947f34-64e8-4411-abe3-1a8832098371 rw\n",
        "loader/entries/arch-lts.conf": b"title Arch LTS fixture\nlinux /vmlinuz-linux-lts\ninitrd /amd-ucode.img\ninitrd /initramfs-linux-lts.img\n",
        "loader/entries/arch-debug.conf": b"title Arch debug fixture\nlinux /vmlinuz-linux\ninitrd /amd-ucode.img\ninitrd /initramfs-linux.img\noptions debug\n",
        "vmlinuz-linux": b"Synthetic Arch kernel\n",
        "vmlinuz-linux-lts": b"Synthetic Arch LTS kernel\n",
        "amd-ucode.img": b"Synthetic AMD microcode\n",
        "initramfs-linux.img": b"Synthetic Arch initrd\n",
        "initramfs-linux-lts.img": b"Synthetic Arch LTS initrd\n",
    })
    for name, data in contents.items():
        item = tree / name
        item.parent.mkdir(parents=True, exist_ok=True)
        item.write_bytes(data)
    for item in sorted(tree.iterdir()):
        run("mcopy", "-s", "-i", path, item, "::/", stdout=subprocess.DEVNULL)
    return {name: hashlib.sha256(value).hexdigest() for name, value in contents.items()}


def create_fixture(args):
    work = Path(args.work_dir).absolute()
    if work.exists() or work.is_symlink():
        raise RuntimeError("Fixture work directory must be a fresh name")
    if not work.parent.is_dir() or work.parent.is_symlink():
        raise RuntimeError("Fixture parent must be an existing directory")
    if any((ancestor / ".git").exists() for ancestor in work.parents):
        raise RuntimeError("VM artifacts must be outside Git checkouts")
    free = shutil.disk_usage(work.parent).free
    if free < MIN_FREE:
        raise RuntimeError(f"Need at least {MIN_FREE} free bytes for sparse fixture metadata and scratch, have {free}")
    layout = json.loads(regular(args.layout).read_text())
    if layout["disk"]["logical_sector"] != 512:
        raise RuntimeError("Fixture implementation requires 512-byte sectors")
    work.mkdir(mode=0o700)
    os.chmod(work, 0o700)
    fixture = work / "nvme.raw"
    make_sparse(fixture, layout["disk"]["bytes"])
    # Release exactly 250 GiB from Windows, preserving the original 2 GiB gap.
    windows_end = layout["windows_original_end"] - 250 * 1024**3 // SECTOR
    write_gpt(fixture, layout, windows_end)
    trees = {}
    with tempfile.TemporaryDirectory(prefix="seed-", dir=work) as temporary:
        scratch = Path(temporary)
        for part in layout["partitions"]:
            name = part["number"]
            image = scratch / f"p{name}.raw"
            if name in (1, 4):
                trees[str(name)] = seed_fat(image, part, scratch, name == 1)
            elif name == 3:
                bitlocker_fixture(image, (windows_end - part["start"]) * SECTOR)
            elif name == 5:
                make_sparse(image, part["bytes"])
                run("mkswap", "--uuid", part["signature"]["uuid"], image,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif name == 6:
                make_sparse(image, part["bytes"])
                run("mkfs.btrfs", "--uuid", part["signature"]["uuid"], image,
                    stdout=subprocess.DEVNULL)
            else:
                continue
            sparse_copy(image, fixture, part["start"] * SECTOR)
    backup = work / "backup.raw"
    make_sparse(backup, 8 * 1024**3)
    run("mkfs.ext4", "-q", "-L", "installer-backup", backup)
    helper = regular(Path(__file__).with_name("guest.py"))
    run("debugfs", "-w", "-R", f"write {helper} /vm-fixture.py", backup,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    run("debugfs", "-w", "-R", "set_inode_field <2> mode 040700", backup,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    shutil.copyfile(regular(args.ovmf_vars), work / "vars.fd")
    shutil.copyfile(regular(args.ovmf_code), work / "code.fd")
    isos = list(Path(args.iso_directory).glob("*.iso"))
    if len(isos) != 1:
        raise RuntimeError("Expected exactly one ISO")
    iso = regular(isos[0])
    json_write(work / "fixture.json", {
        "version": 1, "layout": layout, "windows_end": windows_end,
        "iso": str(iso), "iso_sha256": digest(iso), "iso_bytes": iso.stat().st_size,
        "protected_files": trees, "fixture_kind": "synthetic-identification-only",
        "initial_free_bytes": free,
    })
    print(f"Created synthetic fixture at {work}. Launch the preparation guest, then seal it.")


def load_work(path):
    work = Path(path).resolve(strict=True)
    if "," in str(work) or "\n" in str(work):
        raise RuntimeError("Resolved work path cannot contain commas or newlines")
    info = work.stat()
    if not work.is_dir() or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise RuntimeError("Work directory must be owned by this user with mode 0700")
    data = json.loads(regular(work / "fixture.json").read_text())
    if data["version"] != 1:
        raise RuntimeError("Unsupported fixture version")
    return work, data


def create_overlay(base, output):
    run("qemu-img", "create", "-q", "-f", "qcow2", "-F", "raw", "-b", regular(base), output)


def qmp(work, command, arguments=None):
    path = work / "qmp.sock"
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(10)
        connection.connect(str(path))
        stream = connection.makefile("rwb", buffering=0)
        json.loads(stream.readline())
        for request in ("qmp_capabilities", command):
            message = {"execute": request}
            if request == command and arguments is not None:
                message["arguments"] = arguments
            stream.write(json.dumps(message).encode() + b"\n")
            while True:
                response = json.loads(stream.readline())
                if "error" in response:
                    raise RuntimeError(str(response["error"]))
                if "return" in response:
                    break
        return response["return"]


def launch(args):
    work, data = load_work(args.work_dir)
    name = args.case
    if name not in READ_ONLY | {"prepare"} and not (work / "sealed.json").is_file():
        raise RuntimeError("Complete and seal fixture preparation first")
    if args.installed and not args.reuse:
        raise RuntimeError("Installed boot requires an existing stopped case")
    required = MIN_FREE if name in READ_ONLY or name == "prepare" else INSTALL_FREE
    if args.installed:
        # The installed closure is already allocated in the overlay.
        required = 8 * 1024**3
    free = shutil.disk_usage(work).free
    if free < required:
        raise RuntimeError(f"Case needs {required} free bytes for payload, backup, FAT comparison and headroom, have {free}")
    case = work / name
    if args.reuse:
        if not (case / "qemu-exit.json").is_file():
            raise RuntimeError("Reuse requires a case with a recorded stopped guest")
        (case / "qemu-exit.json").unlink()
    else:
        case.mkdir(mode=0o700)
        create_overlay(work / "nvme.raw", case / "nvme.qcow2")
        create_overlay(work / "backup.raw", case / "backup.qcow2")
        shutil.copyfile(regular(work / "vars.fd"), case / "vars.fd")
    disk = data["layout"]["disk"]
    accel = "kvm" if os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg"
    iso = regular(data["iso"])
    if digest(iso) != data["iso_sha256"]:
        raise RuntimeError("ISO identity changed")
    # JSON block specifications prevent QEMU's comma parser interpreting paths.
    blocks = [
        {"driver": "file", "filename": str(regular(case / "nvme.qcow2")), "node-name": "nvme-file"},
        {"driver": "qcow2", "file": "nvme-file", "node-name": "nvme"},
        {"driver": "file", "filename": str(regular(case / "backup.qcow2")), "node-name": "backup-file"},
        {"driver": "qcow2", "file": "backup-file", "node-name": "backup"},
        {"driver": "file", "filename": str(iso), "node-name": "iso", "read-only": True},
    ]
    command = ["qemu-system-x86_64", "-machine", f"q35,smm=on,accel={accel}", "-global", "driver=cfi.pflash01,property=secure,value=on", "-m", "8192", "-smp", "4",
               "-nic", "none", "-no-reboot", "-smbios", f"type=1,manufacturer=QEMU,product={disk['dmi_product']}",
               "-drive", f"if=pflash,format=raw,unit=0,readonly=on,file={work / 'code.fd'}",
               "-drive", f"if=pflash,format=raw,unit=1,file={case / 'vars.fd'}",
               "-device", f"nvme,drive=nvme,serial=SYNTHETIC-ONLY,model={disk['model']},logical_block_size=512,physical_block_size=512",
               "-device", "qemu-xhci", "-device", "usb-storage,drive=backup,removable=on",
               "-qmp", f"unix:{case / 'qmp.sock'},server=on,wait=off",
               "-monitor", "none", "-serial", "none", "-display", "none" if args.headless else "gtk"]
    if args.installed:
        command[command.index("-device") + 1] += ",bootindex=1"
        blocks.pop()
    else:
        command.extend(["-device", "usb-storage,drive=iso,removable=on,bootindex=1"])
    for specification in blocks:
        command.extend(["-blockdev", json.dumps(specification, separators=(",", ":"))])
    number = len(list(case.glob("invocation-*.json"))) + 1
    json_write(case / f"invocation-{number}.json", {"qemu": command, "acceleration": accel,
                                         "iso_sha256": data["iso_sha256"]})
    print("Use the graphical local console. No serial transcript is recorded.")
    print(f"Abrupt disposable-guest power cut from another terminal: installer-vm power-cut --work-dir {case}")
    result = subprocess.run(command, check=False)
    json_write(case / "qemu-exit.json", {"exit_code": result.returncode})
    return result.returncode


def seal(args):
    work, data = load_work(args.work_dir)
    if (work / "sealed.json").exists():
        raise RuntimeError("Already sealed")
    case = work / "prepare"
    if not (case / "qemu-exit.json").is_file() or (case / "qmp.sock").exists():
        # QEMU normally removes its socket. A stale socket is safe to inspect,
        # but never assume that the guest has stopped from its PID alone.
        if (case / "qmp.sock").exists():
            try:
                qmp(case, "query-status")
            except (ConnectionRefusedError, FileNotFoundError):
                pass
            else:
                raise RuntimeError("Preparation guest is still running")
        elif not (case / "qemu-exit.json").is_file():
            raise RuntimeError("Preparation guest has no recorded exit")
    for name in ("nvme", "backup"):
        destination = work / f"{name}-sealed.raw"
        run("qemu-img", "convert", "-f", "qcow2", "-O", "raw", "-S", "4096",
            regular(case / f"{name}.qcow2"), destination)
        os.replace(destination, work / f"{name}.raw")
    shutil.copyfile(regular(case / "vars.fd"), work / "vars.fd")
    json_write(work / "sealed.json", {"version": 1, "iso_sha256": data["iso_sha256"],
                                      "vars_sha256": digest(work / "vars.fd")})
    print("Sealed prepared synthetic baseline. Each case receives fresh overlays.")


def merge_ranges(ranges):
    merged = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def read_extent(overlay, target, position, length):
    # qemu-img dd counts input blocks from the beginning, including skip.
    block = math.gcd(position, length, 1024**2)
    run("qemu-img", "dd", "-f", "qcow2", "-O", "raw", f"bs={block}",
        f"skip={position // block}", f"count={(position + length) // block}",
        f"if={regular(overlay)}", f"of={target}", stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    if regular(target).stat().st_size != length:
        raise RuntimeError("Short QEMU extent read")


def changed_ranges(base, overlay, temporary):
    mapped = json.loads(run("qemu-img", "map", "--output=json", "-f", "qcow2", overlay,
                            capture_output=True, text=True).stdout)
    changes = []
    with regular(base).open("rb") as original:
        # Host fragmentation can split one contiguous guest write into thousands
        # of extents. Batch adjacent guest sectors without skipping any bytes.
        ranges = [(x["start"], x["start"] + x["length"]) for x in mapped if x["depth"] == 0]
        if any(a % SECTOR or b % SECTOR or b <= a for a, b in ranges):
            raise RuntimeError("Invalid QEMU mapping")
        spans = merge_ranges(ranges)
        if sum(b - a for a, b in ranges) != sum(b - a for a, b in spans):
            raise RuntimeError("Overlapping QEMU mappings")
        for position, end in spans:
            while position < end:
                length = min(32 * 1024**2, end - position)
                read_extent(overlay, temporary, position, length)
                observed = regular(temporary).read_bytes()
                original.seek(position)
                expected = original.read(length)
                if len(observed) != length or len(expected) != length:
                    raise RuntimeError("Short comparison read")
                for offset in range(0, length, SECTOR):
                    if observed[offset:offset + SECTOR] != expected[offset:offset + SECTOR]:
                        sector = (position + offset) // SECTOR
                        if changes and changes[-1][1] == sector:
                            changes[-1][1] = sector + 1
                        else:
                            changes.append([sector, sector + 1])
                position += length
    return merge_ranges(changes)


def allowed_ranges(data, case):
    if case in READ_ONLY:
        return []
    layout = data["layout"]
    sectors = layout["disk"]["bytes"] // SECTOR
    alignment = layout["alignment_sectors"]
    start = ((data["windows_end"] + alignment - 1) // alignment) * alignment
    end = (layout["windows_original_end"] // alignment) * alignment
    ranges = [[0, 34], [sectors - 33, sectors], [start, end]]
    if case in {"install", "transfer", "boot-write", "accounts", "source", "power-loss",
                "missing-backup", "tampered-journal", "second-install", "boot-recovery"}:
        for part in layout["partitions"]:
            if part["number"] in (1, 4):
                ranges.append([part["start"], part["start"] + part["bytes"] // SECTOR])
    return merge_ranges(ranges)


def firmware_selections(path):
    """Read added EDK2 variable records without opening host firmware variables."""
    data = regular(path).read_bytes()
    result = {}
    for match in re.finditer(b"\xaa\x55", data):
        offset = match.start()
        if data[offset + 2:offset + 3] != b"\x3f":
            continue
        for header, name_offset, data_offset, guid_offset in ((60, 36, 40, 44), (32, 8, 12, 16)):
            if offset + header > len(data):
                continue
            name_size = struct.unpack_from("<I", data, offset + name_offset)[0]
            value_size = struct.unpack_from("<I", data, offset + data_offset)[0]
            if not (2 <= name_size <= 1024 and name_size % 2 == 0 and value_size <= 65536):
                continue
            end = offset + header + name_size + value_size
            if end > len(data):
                continue
            try:
                name = data[offset + header:offset + header + name_size].decode("utf-16le")
            except UnicodeError:
                continue
            if not name.endswith("\0"):
                continue
            name = name[:-1]
            if not re.fullmatch(r"Boot(?:Order|Next|[0-9A-Fa-f]{4})|Loader(?:EntryDefault|ConfigTimeout|EntryOneShot|ConfigTimeoutOneShot)", name):
                continue
            vendor = str(uuid.UUID(bytes_le=data[offset + guid_offset:offset + guid_offset + 16]))
            value = data[offset + header + name_size:end]
            attributes = struct.unpack_from("<I", data, offset + 4)[0]
            result[name + "-" + vendor] = {"attributes": attributes, "data": value.hex()}
            break
    return result


def inspect_boot_files(work, data, case):
    result = {}
    with tempfile.TemporaryDirectory(prefix="fat-observation-", dir=work) as temporary:
        scratch = Path(temporary)
        for part in data["layout"]["partitions"]:
            if part["number"] not in (1, 4):
                continue
            image = scratch / f"p{part['number']}.raw"
            read_extent(case / "nvme.qcow2", image, part["start"] * SECTOR, part["bytes"])
            tree = scratch / f"p{part['number']}"
            tree.mkdir()
            run("mcopy", "-s", "-i", image, "::/*", tree,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            hashes = {}
            for item in tree.rglob("*"):
                if item.is_symlink():
                    raise RuntimeError("Unexpected FAT extraction symlink")
                if item.is_file():
                    hashes[item.relative_to(tree).as_posix()] = digest(item)
            expected = data["protected_files"][str(part["number"])]
            reviewed = {"loader/loader.conf", "EFI/systemd/systemd-bootx64.efi", "EFI/BOOT/BOOTX64.EFI"}
            bad = [name for name, value in expected.items()
                   if hashes.get(name) != value and (args_case_readonly(case) or name not in reviewed)]
            result[str(part["number"])] = {"observed_files": hashes,
                                          "protected_mismatches": bad,
                                          "new_files": sorted(set(hashes) - set(expected))}
    return result


def args_case_readonly(case):
    return case.name in READ_ONLY


def inspect_case(args):
    work, data = load_work(args.work_dir)
    case = work / args.case
    if not (case / "qemu-exit.json").is_file():
        raise RuntimeError("Observe only a stopped guest with a recorded exit")
    with tempfile.TemporaryDirectory(prefix="compare-", dir=work) as temporary:
        changes = changed_ranges(work / "nvme.raw", regular(case / "nvme.qcow2"),
                                 Path(temporary) / "chunk.raw")
    permitted = allowed_ranges(data, args.case)
    unexpected = [item for item in changes if not any(
        item[0] >= allowed[0] and item[1] <= allowed[1] for allowed in permitted)]
    boot = inspect_boot_files(work, data, case)
    before_vars = firmware_selections(work / "vars.fd")
    after_vars = firmware_selections(case / "vars.fd")
    firmware_passed = bool(before_vars) and before_vars == after_vars
    protected_passed = not any(item["protected_mismatches"] for item in boot.values())
    report = {"case": args.case, "changed_lba_ranges_half_open": changes,
              "allowed_lba_ranges_half_open": permitted, "unexpected_ranges": unexpected,
              "firmware_bytes_changed": digest(work / "vars.fd") != digest(case / "vars.fd"),
              "block_preservation_passed": not unexpected,
              "protected_files_passed": protected_passed,
              "boot_files": boot,
              "firmware_selections_passed": firmware_passed,
              "firmware_selections_before": before_vars,
              "firmware_selections_after": after_vars,
              "release_image_complete_verification": False,
              "required_additional_evidence": ["new boot paths and NixOS entry references",
                                                 "guest checks, secret scan and failure expectations"]}
    json_write(case / "block-report.json", report)
    print(json.dumps(report, indent=2))
    return int(bool(unexpected) or not protected_passed or not firmware_passed)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--layout", required=True)
    result.add_argument("--iso-directory", required=True)
    result.add_argument("--ovmf-code", required=True)
    result.add_argument("--ovmf-vars", required=True)
    commands = result.add_subparsers(dest="mode", required=True)
    commands.add_parser("self-test")
    for name in ("prepare", "launch", "seal", "observe", "power-cut", "capture"):
        command = commands.add_parser(name)
        command.add_argument("--work-dir", required=True)
        if name in ("launch", "observe"):
            command.add_argument("--case", choices=(("prepare",) + CASE_NAMES if name == "launch" else CASE_NAMES), required=True)
        if name == "launch":
            command.add_argument("--headless", action="store_true", help="No graphical window, for boot-only smoke observation via QMP")
            command.add_argument("--reuse", action="store_true", help="Continue an existing stopped disposable case")
            command.add_argument("--installed", action="store_true", help="Boot NVMe without attaching the installer ISO")
    return result


def main():
    os.umask(0o077)
    args = parser().parse_args()
    if args.mode == "self-test":
        import unittest
        os.environ["INSTALLER_VM_LAYOUT"] = args.layout
        suite = unittest.defaultTestLoader.discover(str(Path(__file__).parent), pattern="test_harness.py")
        return int(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
    if "," in args.work_dir or "\n" in args.work_dir:
        raise RuntimeError("Work path cannot contain commas or newlines")
    if args.mode == "prepare":
        create_fixture(args)
    elif args.mode == "launch":
        return launch(args)
    elif args.mode == "seal":
        seal(args)
    elif args.mode == "observe":
        return inspect_case(args)
    elif args.mode in {"power-cut", "capture"}:
        case = Path(args.work_dir).resolve(strict=True)
        # QMP is private to the supplied directory, and only quit is allowed.
        if case.stat().st_uid != os.getuid() or stat.S_IMODE(case.stat().st_mode) != 0o700:
            raise RuntimeError("Unsafe case directory")
        if args.mode == "power-cut":
            qmp(case, "quit")
        else:
            destination = case / "screen.ppm"
            if destination.exists():
                raise RuntimeError("Capture file already exists")
            qmp(case, "screendump", {"filename": str(destination)})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"installer-vm: {error}", file=sys.stderr)
        sys.exit(1)
