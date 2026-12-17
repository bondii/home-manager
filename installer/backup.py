"""Private external backup sets and read-only boot preservation evidence.

The caller owns its mutation lock, interactive authorization, validated disk
inventory and mounts. This module never mounts, unlocks, restores or repairs.
The digest printed by create must be retained through a separate trusted route.
"""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time
import uuid


SCHEMA = 1
EFI_DIR = Path("/sys/firmware/efi/efivars")
LOADER_GUID = "4a67b082-0a4c-41cf-b6c7-440b29bb8c4f"
GLOBAL_GUID = "8be4df61-93ca-11d2-aa0d-00e098032b8c"
FILES = frozenset(
    {
        "inventory.json",
        "sector-size.txt",
        "partition-table.sfdisk",
        "gpt.bin",
        "firmware-boot.txt",
        "bootctl-status.txt",
        "bootctl-list.txt",
        "esp.tar",
        "xbootldr.tar",
        "esp-files.json",
        "xbootldr-files.json",
        "firmware.json",
    }
)
DURABLE_FS = {"ext4", "btrfs", "xfs"}
RESERVE = 256 * 1024**2


def command(*args):
    """Use the caller's pinned, sanitized PATH. Never interpret shell syntax."""
    try:
        return subprocess.run(
            args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        ).stdout
    except (OSError, subprocess.CalledProcessError) as error:
        raise RuntimeError(f"Required command failed: {args[0]}") from error


def canonical_json(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def decode_json(data):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise RuntimeError("Duplicate JSON object key")
            result[key] = value
        return result

    try:
        return json.loads(data, object_pairs_hook=pairs)
    except (ValueError, UnicodeError) as error:
        raise RuntimeError("Malformed backup JSON") from error


def digest(data):
    return hashlib.sha256(data).hexdigest()


def no_symlink_path(path, *, private=False):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts or path == Path("/"):
        raise RuntimeError(
            "An absolute non-root backup path without traversal is required"
        )
    current = Path("/")
    for component in path.parts[1:]:
        current /= component
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise RuntimeError("Backup path contains a symlink or non-directory")
    info = path.stat()
    if private and (info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o700):
        raise RuntimeError("Backup directory must be owned by root with mode 0700")
    if private:
        for ancestor in path.parents:
            info = ancestor.stat()
            writable = stat.S_IMODE(info.st_mode) & 0o022
            if info.st_uid != 0 or (writable and not info.st_mode & stat.S_ISVTX):
                raise RuntimeError(
                    "Backup path has unsafe parent ownership or permissions"
                )
    return path


def mount_info(path):
    value = decode_json(
        command(
            "findmnt",
            "--json",
            "--target",
            str(path),
            "--output",
            "TARGET,SOURCE,FSTYPE,OPTIONS,MAJ:MIN",
        )
    )
    mounts = value.get("filesystems", [])
    if len(mounts) != 1:
        raise RuntimeError("Cannot prove the backing mount")
    return mounts[0]


def block_ancestry(source):
    """Return every kernel block identity, tracing dm-crypt and LVM parents."""
    value = decode_json(
        command(
            "lsblk",
            "--json",
            "--inverse",
            "--paths",
            "--output",
            "NAME,TYPE,TRAN,HOTPLUG,RM,MAJ:MIN",
            str(source),
        )
    )
    found = {}

    def walk(nodes):
        for node in nodes:
            name = node.get("name")
            if not isinstance(name, str) or not name.startswith("/dev/"):
                raise RuntimeError("Invalid backup block ancestry")
            if node.get("type") not in {"disk", "part", "crypt", "lvm", "rom"}:
                raise RuntimeError("Unsupported or ambiguous backup storage ancestry")
            identity = node.get("maj:min")
            if not isinstance(identity, str) or not re.fullmatch(r"\d+:\d+", identity):
                raise RuntimeError("Missing backup block identity")
            found[identity] = node
            walk(node.get("children", []))

    walk(value.get("blockdevices", []))
    if not found or not any(n.get("type") in {"disk", "rom"} for n in found.values()):
        raise RuntimeError("Cannot prove physical backup ancestry")
    return found


def mount_ancestry(mount):
    if mount.get("fstype") == "btrfs":
        # Btrfs uses anonymous mount device numbers and can span several disks.
        # Enumerate every member instead of trusting findmnt's primary source.
        report = command(
            "btrfs", "filesystem", "show", "--raw", mount["target"]
        ).decode("utf-8")
        total = re.search(r"Total devices (\d+) ", report)
        members = re.findall(
            r"devid\s+\d+\s+size\s+\d+\s+used\s+\d+\s+path\s+(/dev/[^\s]+)", report
        )
        if (
            total is None
            or int(total.group(1)) != len(members)
            or not members
            or "missing" in report.lower()
        ):
            raise RuntimeError("Cannot prove every Btrfs backup device")
        result = {}
        for member in members:
            result.update(block_ancestry(member))
        return result
    identity = mount.get("maj:min", "")
    if not re.fullmatch(r"\d+:\d+", identity):
        raise RuntimeError("Mount lacks a kernel block identity")
    return block_ancestry("/dev/block/" + identity)


def validate_dir(path, disk):
    """Validate an existing root-private directory on durable external storage."""
    path = no_symlink_path(path, private=True)
    mount = mount_info(path)
    if mount.get("fstype") not in DURABLE_FS or "rw" not in mount.get(
        "options", ""
    ).split(","):
        raise RuntimeError("Backup requires a writable durable Linux filesystem")
    mountpoint = Path(mount.get("target", "/"))
    if mountpoint == Path("/") or not path.is_relative_to(mountpoint):
        raise RuntimeError("Backup destination is not on an explicit external mount")
    ancestry = mount_ancestry(mount)
    target = block_ancestry(disk["device"])
    if ancestry.keys() & target.keys():
        raise RuntimeError("Backup destination is on the internal target disk")
    physical = [node for node in ancestry.values() if node["type"] in {"disk", "rom"}]
    if not physical or any(
        node["type"] != "disk"
        or not (
            node.get("tran") == "usb"
            or node.get("hotplug") in {True, 1, "1"}
            or node.get("rm") in {True, 1, "1"}
        )
        for node in physical
    ):
        raise RuntimeError("Backup backing disks are not demonstrably external")
    if Path("/iso").exists():
        live = mount_info(Path("/iso"))
        if Path(live["target"]) == Path("/iso"):
            if ancestry.keys() & mount_ancestry(live).keys():
                raise RuntimeError("Installer medium cannot hold the backup")
        else:
            raise RuntimeError("Cannot prove live media ancestry")
    available = os.statvfs(path).f_bavail * os.statvfs(path).f_frsize
    if available < RESERVE:
        raise RuntimeError("Backup filesystem lacks its required 256 MiB reserve")


def read_regular(path, *, private=False, limit=None, allow_hardlinks=False):
    """Reject symlinks, special files, hard links and replacement during reads."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or (
            not allow_hardlinks and before.st_nlink != 1
        ):
            raise RuntimeError(
                "Backup evidence must be a regular file without hard links"
            )
        if private and (before.st_uid != 0 or stat.S_IMODE(before.st_mode) != 0o600):
            raise RuntimeError("Backup evidence must be owned by root with mode 0600")
        if limit is not None and before.st_size > limit:
            raise RuntimeError("Backup evidence exceeds its size limit")
        data = stream.read()
        after = os.fstat(stream.fileno())
        if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
            after.st_ctime_ns,
        ):
            raise RuntimeError("Backup evidence changed while being read")
    current = Path(path).lstat()
    if current.st_dev != before.st_dev or current.st_ino != before.st_ino:
        raise RuntimeError("Backup evidence was replaced while being read")
    return data


def file_hash(path, *, immutable=False):
    return digest(read_regular(path, allow_hardlinks=immutable))


def tree_hashes(path):
    """Hash every regular file and reject links and non-regular filesystem nodes."""
    path = no_symlink_path(path)
    result = {}
    for root, dirs, names in os.walk(path, followlinks=False):
        for name in dirs + names:
            candidate = Path(root) / name
            info = candidate.lstat()
            if stat.S_ISDIR(info.st_mode):
                continue
            if not stat.S_ISREG(info.st_mode):
                raise RuntimeError("Boot filesystem contains a link or special file")
            rel = candidate.relative_to(path).as_posix()
            result[rel] = file_hash(candidate)
    return result


def safe_relative(name):
    value = PurePosixPath(name)
    if not name or value.is_absolute() or ".." in value.parts or "\\" in name:
        raise RuntimeError("Unsafe archive or boot entry path")
    return value


def archive_tree(source, destination, expected):
    with tarfile.open(destination, "x", format=tarfile.PAX_FORMAT) as archive:
        for root, dirs, names in os.walk(source, followlinks=False):
            for name in sorted(dirs + names):
                path = Path(root) / name
                rel = path.relative_to(source).as_posix()
                info = archive.gettarinfo(str(path), arcname=rel)
                if info.isdir():
                    archive.addfile(info)
                elif info.isfile():
                    data = read_regular(path)
                    if digest(data) != expected.get(rel):
                        raise RuntimeError("Boot files changed during backup")
                    import io

                    archive.addfile(info, io.BytesIO(data))
                else:
                    raise RuntimeError(
                        "Boot filesystem contains an unsafe archive member"
                    )
    os.chmod(destination, 0o600)


def verify_archive(path, expected, extract=None):
    """Inspect and hash members without writes, optionally extract to a fresh set."""
    observed = {}
    names = set()
    with tarfile.open(path, "r:") as archive:
        for member in archive:
            relative = safe_relative(member.name)
            if member.name in names:
                raise RuntimeError("Duplicate archive member")
            names.add(member.name)
            if not member.isfile() and not member.isdir():
                raise RuntimeError("Archive contains links or special members")
            if member.isdir():
                if extract is not None:
                    (extract / relative).mkdir(mode=0o700, parents=True, exist_ok=True)
                continue
            stream = archive.extractfile(member)
            if stream is None:
                raise RuntimeError("Unreadable archive member")
            data = stream.read()
            observed[member.name] = digest(data)
            if observed[member.name] != expected.get(member.name):
                raise RuntimeError("Archived boot content differs from the manifest")
            if extract is not None:
                output = extract / relative
                output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                write_new(output, data)
    if observed != expected:
        raise RuntimeError("Archive file inventory differs from the manifest")


def write_new(path, data):
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def firmware_snapshot():
    result = {}
    required = {
        "BootOrder-" + GLOBAL_GUID,
        "LoaderEntryDefault-" + LOADER_GUID,
        "LoaderConfigTimeout-" + LOADER_GUID,
    }
    for path in EFI_DIR.iterdir():
        name = path.name
        if (
            re.fullmatch(r"Boot[0-9A-Fa-f]{4}-" + GLOBAL_GUID, name)
            or name in {"BootOrder-" + GLOBAL_GUID, "BootNext-" + GLOBAL_GUID}
            or name
            in {
                prefix + "-" + LOADER_GUID
                for prefix in (
                    "LoaderEntryDefault",
                    "LoaderConfigTimeout",
                    "LoaderEntryOneShot",
                    "LoaderConfigTimeoutOneShot",
                )
            }
        ):
            # efivarfs reports zero sizes on some systems, so use the stream.
            result[name] = read_regular(path).hex()
    if not required <= result.keys():
        raise RuntimeError(
            "Required persistent firmware boot settings are inaccessible"
        )

    boot_order = bytes.fromhex(result["BootOrder-" + GLOBAL_GUID])
    if (
        len(boot_order) < 6
        or len(boot_order) % 2
        or not int.from_bytes(boot_order[:4], "little") & 1
    ):
        raise RuntimeError("Malformed persistent firmware boot order")
    for offset in range(4, len(boot_order), 2):
        number = int.from_bytes(boot_order[offset : offset + 2], "little")
        if f"Boot{number:04X}-" + GLOBAL_GUID not in result:
            raise RuntimeError("Firmware boot order references an inaccessible entry")

    def value(prefix):
        raw = bytes.fromhex(result.get(prefix + "-" + LOADER_GUID, ""))
        if not raw:
            return ""
        if len(raw) < 6 or not int.from_bytes(raw[:4], "little") & 1:
            raise RuntimeError("Loader override is not persistent")
        try:
            decoded = raw[4:].decode("utf-16-le").rstrip("\0")
        except UnicodeError as error:
            raise RuntimeError("Malformed loader override") from error
        if "\0" in decoded:
            raise RuntimeError("Malformed loader override")
        return decoded

    if (
        value("LoaderEntryDefault") != "arch.conf"
        or value("LoaderConfigTimeout") != "3"
    ):
        raise RuntimeError(
            "Persistent Arch default and three-second timeout are required"
        )
    if value("LoaderEntryOneShot") not in {"", "arch.conf"}:
        raise RuntimeError("Conflicting one-shot boot selection")
    if (
        value("LoaderConfigTimeoutOneShot") not in {"", "3"}
        or "BootNext-" + GLOBAL_GUID in result
    ):
        raise RuntimeError("Conflicting one-shot firmware selection or timeout")
    return result


def boot_references(base, entry):
    references = []
    try:
        text = read_regular(entry, limit=1024**2).decode("utf-8")
    except UnicodeError as error:
        raise RuntimeError("Boot entry is not valid UTF-8") from error
    for raw in text.splitlines():
        fields = raw.strip().split(None, 1)
        if len(fields) == 2 and fields[0].lower() in {
            "linux",
            "initrd",
            "efi",
            "devicetree",
        }:
            relative = safe_relative(fields[1].lstrip("/"))
            candidate = base / relative
            # A FAT tree cannot normally carry links, but test and evidence
            # handling still reject them before any content is trusted.
            no_symlink_path(candidate.parent)
            read_regular(candidate)
            references.append((fields[0].lower(), candidate))
    return text, references


def boot_prerequisites(esp, boot):
    for name in ("arch.conf", "arch-lts.conf", "arch-debug.conf"):
        _, references = boot_references(boot, boot / "loader/entries" / name)
        if not any(kind == "linux" for kind, _ in references) or not any(
            kind == "initrd" for kind, _ in references
        ):
            raise RuntimeError("Arch entry lacks kernel or initrd references")
    read_regular(esp / "EFI/Microsoft/Boot/bootmgfw.efi")
    firmware_snapshot()


def verify_boot_mount(path, expected_device):
    path = no_symlink_path(path)
    mount = mount_info(path)
    if Path(mount.get("target", "/")) != path or mount.get("fstype") != "vfat":
        raise RuntimeError("Expected boot filesystem is not mounted at its exact path")
    expected = os.stat(expected_device)
    if not stat.S_ISBLK(expected.st_mode):
        raise RuntimeError("Expected boot source is not a block device")
    identity = f"{os.major(expected.st_rdev)}:{os.minor(expected.st_rdev)}"
    if mount.get("maj:min") != identity:
        raise RuntimeError("Mounted boot filesystem has the wrong identity")


def create(path, disk, *, esp=Path("/efi"), boot=Path("/boot")):
    """Publish a fresh set. Caller must already be in the authorized Arch phase."""
    path, esp, boot = Path(path), Path(esp), Path(boot)
    validate_dir(path, disk)
    verify_boot_mount(esp, disk["parts"]["1"])
    verify_boot_mount(boot, disk["parts"]["4"])
    boot_prerequisites(esp, boot)
    trees = {"esp": tree_hashes(esp), "xbootldr": tree_hashes(boot)}
    required = sum((esp / key).stat().st_size for key in trees["esp"])
    required += sum((boot / key).stat().st_size for key in trees["xbootldr"])
    available = os.statvfs(path).f_bavail * os.statvfs(path).f_frsize
    if available < required * 3 + RESERVE:
        raise RuntimeError(
            "Backup filesystem lacks archive, extraction and reserve space"
        )
    identifier = str(uuid.uuid4())
    final = path / ("backup-" + identifier)
    if final.exists() or final.is_symlink():
        raise RuntimeError("Backup set name already exists")
    staging = Path(tempfile.mkdtemp(prefix=".backup-", dir=path))
    os.chmod(staging, 0o700)
    published = False
    try:
        write_new(staging / "inventory.json", canonical_json(disk))
        write_new(
            staging / "sector-size.txt", command("blockdev", "--getss", disk["device"])
        )
        write_new(
            staging / "partition-table.sfdisk",
            command("sfdisk", "--dump", disk["device"]),
        )
        command("sgdisk", "--backup=" + str(staging / "gpt.bin"), disk["device"])
        os.chmod(staging / "gpt.bin", 0o600)
        write_new(staging / "firmware-boot.txt", command("efibootmgr", "-v"))
        for mode in ("status", "list"):
            write_new(
                staging / ("bootctl-" + mode + ".txt"),
                command(
                    "bootctl",
                    "--esp-path=" + str(esp),
                    "--boot-path=" + str(boot),
                    "--no-pager",
                    mode,
                ),
            )
        firmware = firmware_snapshot()
        write_new(staging / "firmware.json", canonical_json(firmware))
        for key, source in (("esp", esp), ("xbootldr", boot)):
            write_new(staging / (key + "-files.json"), canonical_json(trees[key]))
            archive_tree(source, staging / (key + ".tar"), trees[key])
            extract = Path(tempfile.mkdtemp(prefix=".extract-", dir=staging))
            try:
                verify_archive(staging / (key + ".tar"), trees[key], extract)
                if tree_hashes(extract) != trees[key]:
                    raise RuntimeError("Backup extraction verification failed")
            finally:
                shutil.rmtree(extract)
        if tree_hashes(esp) != trees["esp"] or tree_hashes(boot) != trees["xbootldr"]:
            raise RuntimeError(
                "Boot files changed during backup, capture a fresh reviewed set"
            )
        if firmware_snapshot() != firmware:
            raise RuntimeError("Firmware settings changed during backup")
        manifest = {
            "schema": SCHEMA,
            "id": identifier,
            "created": int(time.time()),
            "fingerprint": disk["fingerprint"],
            "windows_end": disk["windows_end"],
            "files": {name: file_hash(staging / name) for name in sorted(FILES)},
            "trees": trees,
            "firmware": firmware,
        }
        raw = canonical_json(manifest)
        write_new(staging / "manifest.json", raw)
        for name in FILES:
            descriptor = os.open(staging / name, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        sync_directory(staging)
        validate_dir(path, disk)
        # UUID names plus a private, locked parent prevent replacement. Never
        # publish over any existing name, including a symlink.
        if final.exists() or final.is_symlink():
            raise RuntimeError("Backup set name appeared during creation")
        os.rename(staging, final)
        published = True
        sync_directory(path)
        print(
            f"Backup set {final}\nTrusted manifest SHA-256 {digest(raw)}\n"
            "Retain this digest separately from the backup medium."
        )
        return manifest
    finally:
        if not published and staging.exists():
            shutil.rmtree(staging)


def load(path, disk, trusted_digest):
    """Read and validate exactly one set selected by an independently kept digest."""
    path = Path(path)
    validate_dir(path, disk)
    if not isinstance(trusted_digest, str) or not re.fullmatch(
        r"[0-9a-f]{64}", trusted_digest
    ):
        raise RuntimeError("A trusted lowercase SHA-256 digest is required")
    matches = []
    for candidate in path.iterdir():
        if not re.fullmatch(r"backup-[0-9a-f-]{36}", candidate.name):
            continue
        no_symlink_path(candidate, private=True)
        raw = read_regular(candidate / "manifest.json", private=True, limit=8 * 1024**2)
        if digest(raw) == trusted_digest:
            matches.append((candidate, raw))
    if len(matches) != 1:
        raise RuntimeError("Trusted digest does not identify exactly one backup set")
    directory, raw = matches[0]
    manifest = decode_json(raw)
    expected_keys = {
        "schema",
        "id",
        "created",
        "fingerprint",
        "windows_end",
        "files",
        "trees",
        "firmware",
    }
    if (
        not isinstance(manifest, dict)
        or set(manifest) != expected_keys
        or manifest["schema"] != SCHEMA
    ):
        raise RuntimeError("Unknown backup manifest schema")
    try:
        valid_uuid = str(uuid.UUID(manifest["id"]))
    except (ValueError, TypeError, AttributeError) as error:
        raise RuntimeError("Invalid backup set identifier") from error
    if directory.name != "backup-" + valid_uuid:
        raise RuntimeError("Backup directory and manifest identifier differ")
    if manifest["fingerprint"] != disk["fingerprint"]:
        raise RuntimeError("Backup belongs to a different machine or disk")
    if (
        type(manifest["created"]) is not int
        or manifest["created"] > int(time.time()) + 300
        or type(manifest["windows_end"]) is not int
        or not disk["windows_end"] <= manifest["windows_end"] <= 968118272
    ):
        raise RuntimeError("Backup date or Windows boundary is inconsistent")
    if not isinstance(manifest["files"], dict) or set(manifest["files"]) != FILES:
        raise RuntimeError("Incomplete backup file inventory")
    if {child.name for child in directory.iterdir()} != FILES | {"manifest.json"}:
        raise RuntimeError("Unexpected files inside immutable backup set")
    for name, expected in manifest["files"].items():
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise RuntimeError("Invalid backup checksum")
        if digest(read_regular(directory / name, private=True)) != expected:
            raise RuntimeError("Backup checksum verification failed: " + name)
    if not isinstance(manifest["trees"], dict) or set(manifest["trees"]) != {
        "esp",
        "xbootldr",
    }:
        raise RuntimeError("Invalid boot file inventory")
    for key in ("esp", "xbootldr"):
        tree = manifest["trees"][key]
        if not isinstance(tree, dict):
            raise RuntimeError("Invalid boot file inventory")
        for name, checksum in tree.items():
            safe_relative(name)
            if not isinstance(checksum, str) or not re.fullmatch(
                r"[0-9a-f]{64}", checksum
            ):
                raise RuntimeError("Invalid boot file checksum")
        if decode_json(read_regular(directory / (key + "-files.json"))) != tree:
            raise RuntimeError("Boot file inventories disagree")
        verify_archive(directory / (key + ".tar"), tree)
    firmware = manifest["firmware"]
    if not isinstance(firmware, dict) or not firmware:
        raise RuntimeError("Invalid firmware inventory")
    for name, value in firmware.items():
        if (
            not isinstance(name, str)
            or not isinstance(value, str)
            or not re.fullmatch(r"(?:[0-9a-f]{2})+", value)
        ):
            raise RuntimeError("Invalid firmware inventory")
    if decode_json(read_regular(directory / "firmware.json")) != firmware:
        raise RuntimeError("Firmware inventories disagree")
    inventory = decode_json(read_regular(directory / "inventory.json"))
    if (
        inventory.get("fingerprint") != disk["fingerprint"]
        or inventory.get("windows_end") != manifest["windows_end"]
    ):
        raise RuntimeError("Backup inventories disagree")
    if read_regular(directory / "sector-size.txt").strip() != b"512":
        raise RuntimeError("Backup sector size differs from the contract")
    return {**manifest, "directory": str(directory), "digest": trusted_digest}


def check_boot(evidence, esp, boot, target, installed=False):
    """Compare accessible boot files and persistent firmware without any writes.

    target is the immutable system toplevel. Mount identity validation belongs to
    the caller immediately before each transition.
    """
    esp, boot, target = Path(esp), Path(boot), Path(target)
    boot_prerequisites(esp, boot)
    if firmware_snapshot() != evidence["firmware"]:
        raise RuntimeError("Protected firmware entries or loader selections changed")
    current = {"esp": tree_hashes(esp), "xbootldr": tree_hashes(boot)}
    changed = []
    shared = {
        "EFI/systemd/systemd-bootx64.efi",
        "EFI/BOOT/BOOTX64.EFI",
        "loader/loader.conf",
        "loader/random-seed",
    }

    def allowed(key, name):
        if key == "esp":
            return name in shared
        if name == "loader/entries.srel":
            return name not in evidence["trees"][key] and current[key].get(
                name
            ) == digest(b"type1\n")
        return name.startswith("EFI/nixos/") or bool(
            re.fullmatch(r"loader/entries/nixos-[^/]+\.conf", name)
        )

    for key in ("esp", "xbootldr"):
        for name in current[key].keys() | evidence["trees"][key].keys():
            if current[key].get(name) != evidence["trees"][key].get(name):
                if not installed or not allowed(key, name):
                    changed.append(key + "/" + name)
    if changed:
        raise RuntimeError(
            "Unexpected boot file changes: " + ", ".join(sorted(changed))
        )
    if not installed:
        if any(
            name.startswith("EFI/nixos/") or name.startswith("loader/entries/nixos")
            for tree in current.values()
            for name in tree
        ):
            raise RuntimeError("Existing NixOS boot artifacts require recovery review")
        pair_size = (target / "kernel").stat().st_size + (
            target / "initrd"
        ).stat().st_size
        boot_required = pair_size * 6 + 16 * 1024**2
        loader_size = (
            (target / "sw/lib/systemd/boot/efi/systemd-bootx64.efi").stat().st_size
        )
        for volume, needed in (
            (boot, boot_required),
            (esp, loader_size * 2 + 16 * 1024**2),
        ):
            free = os.statvfs(volume).f_bavail * os.statvfs(volume).f_frsize
            if free < needed:
                raise RuntimeError(
                    f"Insufficient boot space at {volume}: need {needed} bytes, have {free}"
                )
        return
    loader_source = (target / "sw/lib/systemd/boot/efi/systemd-bootx64.efi").resolve(
        strict=True
    )
    expected_loader = file_hash(loader_source, immutable=True)
    for relative in ("EFI/systemd/systemd-bootx64.efi", "EFI/BOOT/BOOTX64.EFI"):
        if file_hash(esp / relative) != expected_loader:
            raise RuntimeError(
                "Installed shared loader differs from the embedded target"
            )
    entries = sorted((boot / "loader/entries").glob("nixos-*.conf"))
    if not entries:
        raise RuntimeError("Installed NixOS boot entry is absent")
    matches = []
    for entry in entries:
        text, references = boot_references(boot, entry)
        options = [
            line.split(None, 1)[1]
            for line in text.splitlines()
            if line.strip().startswith("options ") and len(line.split(None, 1)) == 2
        ]
        if not any(
            "init=" + str(target / "init") in value.split() for value in options
        ):
            continue
        if not any(
            kind == "linux"
            and file_hash(path)
            == file_hash((target / "kernel").resolve(strict=True), immutable=True)
            for kind, path in references
        ):
            raise RuntimeError("NixOS entry kernel differs from the embedded target")
        if not any(
            kind == "initrd"
            and file_hash(path)
            == file_hash((target / "initrd").resolve(strict=True), immutable=True)
            for kind, path in references
        ):
            raise RuntimeError("NixOS entry initrd differs from the embedded target")
        matches.append(entry)
    if len(matches) != 1:
        raise RuntimeError("Cannot uniquely identify the embedded NixOS boot entry")
    loader = read_regular(esp / "loader/loader.conf").decode("utf-8")
    settings = {}
    for line in loader.splitlines():
        fields = line.strip().split(None, 1)
        if len(fields) == 2 and not fields[0].startswith("#"):
            if fields[0] in settings:
                raise RuntimeError("Duplicate loader configuration key")
            settings[fields[0]] = fields[1]
    if settings.get("timeout") != "5" or settings.get("editor") != "0":
        raise RuntimeError("Installed loader timeout or editor policy differs")
