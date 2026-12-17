"""Local front end for the pinned ThinkPad installation image."""

import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import uuid

import backup
from disk import inspect_disk, LAYOUT
from journal import locked, private, publish, read_state, require, resume_boundary
from storage import (
    Storage,
    run,
    sha,
    directory,
    ROOT,
    GIB,
    FAT,
    SUBS,
    proposed,
    same_plan,
    verify_mount,
    SYSTEM,
    SWAP,
    signature,
    lvm_evidence,
    check_parent,
    CRYPT,
)

MODES = ("check", "dry-run", "backup", "install", "resume", "verify")
HELP = """install-thinkpad   Local, interactive ThinkPad T16 Gen 4 AMD installer
  --check | --dry-run              inventory or preview, no writes
  --backup --backup-dir DIR        Arch only, create verified external backup
  --install --backup-dir DIR       matching live ISO only, create new storage
  --resume --backup-dir DIR        matching live ISO only, proven boundaries only
  --verify --backup-dir DIR        inspect already accessible target, no changes
All modes except help require root. Use a private external backup and keep
its digest separately. Test personal restores, BitLocker recovery and Swedish
keys first. Only Windows may shrink Windows. Installation is irreversible.
No force, unattended mode, device override, automatic rollback or reboot.
Exit 0 success, 1 blocked/incomplete/cancelled, 2 invalid command.
"""


def confirm(phrase):
    require(
        input(f"Type {phrase} to continue, anything else cancels\n> ") == phrase,
        "Cancelled",
    )


def local_terminal():
    require(
        all(os.isatty(fd) for fd in (0, 1, 2))
        and len({os.fstat(fd).st_rdev for fd in (0, 1, 2)}) == 1
        and re.fullmatch(r"/dev/tty[1-9][0-9]*", os.ttyname(0))
        and os.tcgetpgrp(0) == os.getpgrp(),
        "Use a foreground local virtual console (root VT, no pseudoterminal or redirects)",
    )


def live():
    booted = Path("/run/booted-system").resolve(strict=True)
    require(
        f"init={booted}/init" in Path("/proc/cmdline").read_text().split()
        and booted == Path("/run/current-system").resolve(strict=True),
        "Booted system does not match",
    )
    for path, kind in [("/iso", "iso9660"), ("/nix/.ro-store", "squashfs")]:
        require(
            run("findmnt", "-n", "-M", path, "-o", "FSTYPE") == kind
            and "ro" in run("findmnt", "-n", "-M", path, "-o", "OPTIONS").split(","),
            "Missing read-only live media",
        )
    name = "thinkpad-manifest.json"
    manifest = (booted / "etc" / name).resolve(strict=True)
    require(manifest == Path("/etc", name).resolve(strict=True), "Manifest mismatch")
    lower = Path("/nix/.ro-store") / manifest.relative_to("/nix/store")
    require(
        lower.is_file()
        and not lower.is_symlink()
        and manifest.read_bytes() == lower.read_bytes(),
        "Manifest not from immutable live media",
    )
    info = json.loads(lower.read_bytes())
    require(
        info["layout"] == LAYOUT["version"]
        and info["layoutHash"] == sha(Path(__file__).with_name("layout.json"))
        and Path(info["cli"]) == Path(__file__).parent,
        "Installer and live manifest differ",
    )
    require(
        sha(Path(info["source"]) / "flake.lock") == info["lock"], "Lockfile changed"
    )
    info["image"] = sha(lower)
    return info


def closure(info, verify=False):
    target = info["target"]
    registered = set(run("nix-store", "--query", "--requisites", target).splitlines())
    expected = set((Path(info["closure"]) / "store-paths").read_text().splitlines())
    require(
        target in expected and registered == expected, "Incomplete target registration"
    )
    if verify:
        run("nix", "--offline", "store", "verify", "--recursive", "--no-trust", target)
    return int(
        run("nix", "--offline", "path-info", "--closure-size", target).split()[-1]
    )


def budget(d, size, data):
    space = (d["end"] - d["start"]) * 512
    required = size + data + 36 * GIB + 2 * GIB + 32 * GIB
    print(
        f"Budget {required} bytes including storage overhead, data and 32 GiB growth. Available {space}."
    )
    require(space >= required, "Insufficient capacity for selected data and system")


def show(d):
    print(
        "Disk",
        d["device"],
        d["model"],
        d["bytes"],
        "bytes, fingerprint",
        d["fingerprint"],
    )
    if d["start"] is None:
        print("Pre-shrink layout. No allocation available.")
        return
    a, b = d["start"], d["end"]
    print(
        f"Windows ends at {d['windows_end']} exclusive. GPT 7 nixos-crypt [{a},{b}), last LBA {b - 1}, {(b - a) * 512} bytes."
    )
    print("LUKS2 cryptroot → VG nixos → swap 36 GiB, system remaining extents Btrfs")
    for rel, sub in SUBS.items():
        print(sub, "→ /" + rel, "compress=zstd,noatime,ssd,nodiscard")
    for rel, n in FAT.items():
        print(
            LAYOUT["partitions"][n - 1]["uuid"],
            "→ /" + rel,
            "existing FAT, umask=0077,nodev,nosuid,noexec",
        )
    print(
        "Checkpoints: external GPT backup, append, encrypt, header backup, LVM, filesystems, mounts,"
    )
    print(
        "separate boot approval, offline profile and loader, passwords, source, verify, cleanup."
    )
    print(
        "Shared systemd-boot and fallback binaries, loader.conf, loader metadata and NixOS entries/artifacts"
    )
    print(
        "may change. Preserve Windows and Arch files, arch.conf override, 3 seconds, EFI entries and order."
    )


def profile(target):
    profile = ROOT / "nix/var/nix/profiles/system"
    link = os.readlink(profile)
    require(
        re.fullmatch(r"system-\d+-link", link)
        and os.readlink(profile.parent / link) == str(target),
        "Target system profile differs",
    )
    for rel in ("init", "kernel", "initrd"):
        require(
            os.path.lexists(ROOT / target.relative_to("/") / rel),
            "Missing installed system artifact",
        )


def installed_file(relative):
    # Resolve absolute links under the target root, including /etc/static.
    pending = list(Path(relative).parts)
    current = ROOT
    hops = 0
    while pending:
        component = pending.pop(0)
        if component == "/":
            current = ROOT
        elif component == "..":
            require(current != ROOT, "Link escaped target")
            current = current.parent
        else:
            candidate = current / component
            if candidate.is_symlink():
                hops += 1
                require(hops <= 40, "Target symlink cycle")
                pending = list(Path(os.readlink(candidate)).parts) + pending
            else:
                current = candidate
    require(stat.S_ISREG(current.lstat().st_mode), "Expected installed regular file")
    return current


def account(complete=True):
    def fields(name, user):
        matches = [
            line.split(":")
            for line in installed_file("etc/" + name).read_text().splitlines()
            if line.startswith(user + ":")
        ]
        require(len(matches) == 1, "Missing or ambiguous target account")
        return matches[0]

    user = fields("passwd", "pontus")
    require(
        user[2:4] == ["1000", "1000"]
        and user[5] == "/home/pontus"
        and user[6].endswith("/zsh")
        and "pontus" in fields("group", "wheel")[3].split(","),
        "Incorrect target account or wheel membership",
    )
    if complete:
        require(
            fields("shadow", "pontus")[1].startswith("$")
            and fields("shadow", "root")[1].startswith(("!", "*")),
            "Account password or root lock incomplete",
        )
        require(
            re.search(
                r"(?m)^%wheel\s+ALL=\(ALL:ALL\)\s+SETENV: ALL$",
                installed_file("etc/sudoers").read_text(),
            ),
            "Missing sudo policy",
        )


def source_tree(source, copy=False):
    home = ROOT / "home/pontus"
    require(
        stat.S_ISDIR(home.lstat().st_mode) and home.stat().st_uid == 1000,
        "Missing target home",
    )
    config = home / ".config"
    if copy:
        directory(home, ".config")
        require(
            not os.path.lexists(config / "home-manager"), "Existing export destination"
        )
        os.chown(config, 1000, 1000)
    require(stat.S_ISDIR(config.lstat().st_mode), "Unsafe configuration directory")
    dest = config / "home-manager"
    if copy:
        dest.mkdir(mode=0o700)
    require(stat.S_ISDIR(dest.lstat().st_mode), "Unsafe export destination")
    for f in [source, *sorted(source.rglob("*"))]:
        p = dest / f.relative_to(source)
        require(not f.is_symlink(), "Unsafe export source")
        if copy:
            if f.is_dir():
                if p != dest:
                    p.mkdir()
            else:
                with f.open("rb") as src, p.open("xb") as out:
                    shutil.copyfileobj(src, out)
                p.chmod(0o755 if f.stat().st_mode & 0o111 else 0o644)
            os.chown(p, 1000, 1000)
        info = p.lstat()
        require(
            (info.st_uid, info.st_gid) == (1000, 1000)
            and (
                stat.S_ISDIR(info.st_mode)
                if f.is_dir()
                else stat.S_ISREG(info.st_mode) and sha(p) == sha(f)
            ),
            "Source export verification failed",
        )
    require(
        {p.relative_to(dest) for p in dest.rglob("*")}
        == {p.relative_to(source) for p in source.rglob("*")},
        "Unexpected files in export",
    )


def verify(d, s, info, evidence):
    same_plan(d, s, True)
    require(
        s["image"] == info["image"] and s["target"] == info["target"],
        "Wrong live image",
    )
    signature(d["parts"]["7"], "crypto_LUKS", s["luks"])
    check_parent(CRYPT, d["parts"]["7"])
    for node in (SWAP, SYSTEM):
        check_parent(node, CRYPT)
    require(lvm_evidence("complete") == s["lvm"], "LVM evidence differs")
    signature(SWAP, "swap", s["swap"], "nixos-swap")
    signature(SYSTEM, "btrfs", s["btrfs"], "nixos-system")
    for rel, sub in SUBS.items():
        verify_mount(ROOT / rel, SYSTEM, sub)
    snapshot = (ROOT / "home/.snapshots").stat()
    require(
        (snapshot.st_uid, snapshot.st_gid, stat.S_IMODE(snapshot.st_mode))
        == (0, 1000, 0o750),
        "Wrong snapshot permissions",
    )
    for rel, n in FAT.items():
        verify_mount(ROOT / rel, d["parts"][str(n)], None)
    target = Path(info["target"])
    profile(target)
    account()
    source_tree(Path(info["source"]))
    backup.check_boot(evidence, ROOT / "efi", ROOT / "boot", target, installed=True)


def arch_host():
    return "ID=arch" in Path("/etc/os-release").read_text().splitlines()


def readonly(mode, path):
    failures = []

    def report(label, fn):
        try:
            result = fn()
            print(label, "checked")
            return result
        except (
            RuntimeError,
            OSError,
            ValueError,
            KeyError,
            subprocess.SubprocessError,
        ) as error:
            failures.append(label)
            print(label, "blocked or inaccessible:", error)

    if path:
        backup.no_symlink_path(path, private=True)
    arch = arch_host()
    info = None if arch else report("Live media", live)
    s = (
        report("Journal", lambda: read_state(path / "run.json"))
        if mode == "verify"
        else None
    )
    d = report(
        "Disk",
        lambda: inspect_disk(
            arch=arch, partuuid=s["partuuid"] if s else None, owned=bool(s)
        ),
    )
    if d:
        show(d)
    report("Persistent boot overrides", backup.firmware_snapshot)
    if info:
        size = report("Closure registration", lambda: closure(info))
        if size and d and d["start"]:
            report("Minimum capacity", lambda: budget(d, size, 0))
    if mode == "verify":
        if d and s and info:
            evidence = report(
                "Backup checksums", lambda: backup.load(path, d, s["backup"])
            )
            if evidence:
                report("Accessible installation", lambda: verify(d, s, info, evidence))
        else:
            failures.append("target")
        print(
            "Verification requires an already unlocked and mounted /mnt. No resources were activated."
        )
    else:
        print(
            "Deferred: trusted external backup, personal data budget, AC and operator attestations,"
        )
        print(
            "installed files, full closure integrity, boot files and free space on the shared FAT volumes."
        )
        if arch and mode == "dry-run" and d and not d["start"]:
            failures.append("Windows shrink")
    return int(bool(failures))


def prepare(path, d, info, digest):
    for name in ("run.json", "post-shrink.gpt", "luks-header.img"):
        require(
            not os.path.lexists(path / name),
            "Existing or partial run. Refusing fresh installation.",
        )
    post = path / "post-shrink.gpt"
    run("sgdisk", "--backup=" + str(post), d["device"])
    private(post)
    require(post.stat().st_size >= 17408, "Incomplete GPT backup")
    run("sync", "-f", path)
    ids = {key: str(uuid.uuid4()) for key in ("partuuid", "luks", "swap", "btrfs")}
    s = dict(
        version=1,
        image=info["image"],
        target=info["target"],
        backup=digest,
        disk=d["fingerprint"],
        windows_end=d["windows_end"],
        start=d["start"],
        end=d["end"],
        gpt=d["gpt"],
        proposed=proposed(d, ids["partuuid"]),
        post=sha(post),
        header=None,
        lvm={},
        done="prepared",
        pending=None,
        **ids,
    )
    publish(path / "run.json", s, first=True)
    return s


def execute(mode, path):
    if mode == "backup":
        require(arch_host(), "Backup requires the running Arch system")
        d = inspect_disk(arch=True)
        backup.validate_dir(path, d)
        show(d)
        confirm("BACKUP " + str(path))
        again = inspect_disk(arch=True)
        require(
            again["fingerprint"] == d["fingerprint"] and again["gpt"] == d["gpt"],
            "Disk changed",
        )
        backup.create(path, again)
        return
    info = live()
    target = Path(info["target"])
    resume = mode == "resume"
    backup.no_symlink_path(path, private=True)
    s = read_state(path / "run.json") if resume else None
    if resume:
        print("Last verified stage", s["done"], "pending", s["pending"])
        resume_boundary(s["done"], s["pending"])
        require(
            s["image"] == info["image"] and s["target"] == str(target),
            "Image identity differs",
        )
    d = inspect_disk(partuuid=s["partuuid"] if resume else None)
    if resume:
        same_plan(d, s, True)
        require(s["proposed"] == proposed(d, s["partuuid"]), "Invalid proposed map")
    show(d)
    print("Embedded target", target, "revision", info["revision"])
    backup.validate_dir(path, d)
    digest = input("Enter separately retained backup SHA-256: ")
    evidence = backup.load(path, d, digest)
    if resume:
        require(digest == s["backup"], "Different backup selected")
    size = closure(info, True)
    data = int(input("Selected personal data, whole GiB (round up): "))
    require(data >= 0, "Invalid data budget")
    budget(d, size, data * GIB)
    run("loadkeys", "sv-latin1")
    print("Check Swedish keys with this harmless sample. Never enter a secret here.")
    confirm("åäö")
    print(
        "Confirm AC power, tested personal restores, matching accessible BitLocker key, successful post-shrink"
    )
    print(
        "Windows test, restored protection and full shutdown of every OS. Software cannot establish these facts."
    )
    confirm("PREREQUISITES VERIFIED")
    os.unshare(os.CLONE_NEWNS | os.CLONE_NEWNET)
    run("mount", "--make-rprivate", "/")
    ROOT.mkdir(exist_ok=True)
    require(
        stat.S_ISDIR(ROOT.lstat().st_mode)
        and not ROOT.is_mount()
        and not any(ROOT.iterdir()),
        "Need clean /mnt",
    )
    job = Storage(path, d, s, evidence, target)
    try:
        job.inspect_boot(job.at("install"))
        print(
            "Resume reopens proven storage only."
            if resume
            else "Next: append partition, luksFormat, pvcreate, vgcreate, lvcreate, mkswap and mkfs.btrfs. Irreversible."
        )
        confirm(
            ("RESUME " if resume else "CREATE ")
            + f"{d['fingerprint']} {d['start']}-{d['end'] - 1}"
        )
        job.guard()
        if resume:
            job.reopen()
        else:
            s = prepare(path, d, info, digest)
            job.state = s
            job.create()
        needed = (0 if job.at("install") else size) + data * GIB + 32 * GIB
        if not job.at("mounts"):
            with job.transition("mounts"):
                job.mount_system(needed)
        else:
            job.mount_system(needed)
        evidence = backup.load(path, d, digest)
        job.inspect_boot(job.at("install"))
        print(
            "Next: writable FAT mounts, shared loader replacement and NixOS entries. Cancel now to preserve both."
        )
        confirm("WRITE ESP XBOOTLDR")
        for rel in FAT:
            job.mount(rel, None)
        job.guard()
        backup.check_boot(
            evidence, ROOT / "efi", ROOT / "boot", target, installed=job.at("install")
        )
        if not job.at("install"):
            closure(info, True)
            backup.load(path, d, digest)
            with job.transition("install"):
                run(
                    "nixos-install",
                    "--root",
                    "/mnt",
                    "--no-channel-copy",
                    "--no-root-passwd",
                    "--system",
                    target,
                    interactive=True,
                )
                profile(target)
                run(
                    "nix",
                    "--offline",
                    "store",
                    "verify",
                    "--store",
                    "/mnt",
                    "--recursive",
                    "--no-trust",
                    target,
                )
                backup.check_boot(
                    evidence, ROOT / "efi", ROOT / "boot", target, installed=True
                )
        profile(target)
        if not job.at("accounts"):
            with job.transition("accounts"):
                account(False)
                run(
                    "nixos-enter",
                    "--root",
                    "/mnt",
                    "-c",
                    "passwd pontus",
                    interactive=True,
                )
                job.guard()
                run("nixos-enter", "--root", "/mnt", "-c", "passwd --lock root")
                account()
        account()
        if not job.at("source"):
            with job.transition("source"):
                source_tree(Path(info["source"]), True)

        def final_checks():
            verify(job.guard(), s, info, backup.load(path, d, digest))

        if job.at("verified"):
            final_checks()
        else:
            with job.transition("verified"):
                final_checks()
    finally:
        job.cleanup()
    with job.transition("complete"):
        run("sync")
    print(
        "Verified and closed. Shut down manually, remove USB, hold Space and choose NixOS. Keep Arch default."
    )


def main(args):
    if not args or args == ["--help"]:
        print(HELP)
        return 0
    if args[0] not in {"--" + mode for mode in MODES}:
        print(HELP, file=sys.stderr)
        return 2
    mode = args[0][2:]
    path = None
    if mode in ("check", "dry-run"):
        if len(args) != 1:
            return 2
    else:
        if (
            len(args) != 3
            or args[1] != "--backup-dir"
            or not args[2].startswith("/")
            or ".." in Path(args[2]).parts
        ):
            return 2
        path = Path(args[2])
    try:
        require(os.geteuid() == 0, "Root required")
        if mode in ("check", "dry-run", "verify"):
            return readonly(mode, path)
        local_terminal()
        os.umask(0o077)
        with locked():
            execute(mode, path)
        return 0
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        IndexError,
        TypeError,
        subprocess.SubprocessError,
        EOFError,
        KeyboardInterrupt,
    ) as error:
        print(
            "Stopped:",
            error,
            "No automatic retry. Check the last verified stage and recovery guide.",
            file=sys.stderr,
        )
        return 1
