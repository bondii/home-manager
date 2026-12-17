#!/usr/bin/env python3
"""Synthetic-VM fixture preparation. Never use on a physical installation."""

import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def require_vm():
    if os.geteuid() != 0:
        raise RuntimeError('Fixture preparation requires root inside the guest')
    vendor = Path('/sys/class/dmi/id/sys_vendor').read_text().strip()
    serial = Path('/sys/class/block/nvme0n1/device/serial')
    if not serial.exists():
        serial = Path('/sys/class/nvme/nvme0/serial')
    if 'QEMU' not in vendor or serial.read_text().strip() != 'SYNTHETIC-ONLY':
        raise RuntimeError('This helper is confined to the synthetic QEMU guest')
    if subprocess.run(['systemd-detect-virt', '--vm', '--quiet'], check=False).returncode:
        raise RuntimeError('Virtual-machine evidence is required')


def command(*args):
    subprocess.run(args, check=True)


def prepare():
    manifest = json.loads(Path('/etc/thinkpad-manifest.json').read_text())
    cli = Path(manifest['cli'])
    if not str(cli).startswith('/nix/store/') or cli.is_symlink():
        raise RuntimeError('Expected immutable production Python source')
    sys.path.insert(0, str(cli))
    import backup
    import disk
    inventory = disk.inspect_disk()
    if inventory['device'] != '/dev/nvme0n1':
        raise RuntimeError('Unexpected synthetic target name')
    for number in ('1', '4'):
        if inventory['parts'][number] != '/dev/nvme0n1p' + number:
            raise RuntimeError('Unexpected synthetic FAT name')
    # These settings touch this VM private OVMF variable store only. They are
    # fixture inputs, never a production installer action.
    for name, value in (('LoaderEntryDefault', 'arch.conf'), ('LoaderConfigTimeout', '3')):
        destination = backup.EFI_DIR / (name + '-' + backup.LOADER_GUID)
        if destination.exists():
            raise RuntimeError('Prepare requires a fresh OVMF variable baseline')
        with destination.open('xb') as stream:
            stream.write((7).to_bytes(4, 'little') + (value + '\0').encode('utf-16le'))
    mount = Path('/vm-backup')
    mount.mkdir(mode=0o700, exist_ok=False)
    backup_device = Path('/dev/disk/by-label/installer-backup').resolve(strict=True)
    if not str(backup_device).startswith('/dev/sd'):
        raise RuntimeError('Unexpected virtual backup ancestry')
    command('mount', '-o', 'nodev,nosuid,noexec', str(backup_device), str(mount))
    os.chmod(mount, 0o700)
    for location, number in (('/efi', '1'), ('/boot', '4')):
        Path(location).mkdir(mode=0o700, exist_ok=True)
        command('mount', '-o', 'umask=0077,nodev,nosuid,noexec', inventory['parts'][number], location)
    try:
        backup.create(mount, inventory)
        # Record only nonsecret synthetic identities for the operator's report.
        with (mount / 'fixture-prepared.json').open('x') as stream:
            json.dump({'synthetic': True, 'fingerprint': inventory['fingerprint'],
                       'windows_end': inventory['windows_end'],
                       'backup_cli_phase_exercised': False}, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
    finally:
        command('umount', '/boot')
        command('umount', '/efi')
        command('umount', str(mount))
    print('Synthetic preparation complete. Save the printed backup digest externally, then shut down this VM and seal its baseline.')


def interrupt(args):
    path = Path(args.journal)
    if path.is_symlink() or not path.is_file() or path.stat().st_uid != 0:
        raise RuntimeError('Expected an existing root-owned journal')
    process = Path('/proc', str(args.pid))
    if process.stat().st_uid != 0:
        raise RuntimeError('Expected root-owned installer process')
    # Signal only the exact root-owned PID supplied by the local operator. The
    # helper never retries or mutates journal data, and never records secrets.
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        state = json.loads(path.read_text())
        observed = state.get('pending') if args.when == 'intent' else state.get('done')
        if observed == args.stage:
            os.kill(args.pid, signal.SIGSTOP)
            print('Installer paused at observed state. Inspect it, then use host QMP power-cut for abrupt loss, or kill this PID for process failure.')
            return
        time.sleep(0.01)
    raise RuntimeError('Requested journal state was not observed within the deadline')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    sub.add_parser('prepare')
    interrupt_parser = sub.add_parser('interrupt')
    interrupt_parser.add_argument('--journal', required=True)
    interrupt_parser.add_argument('--pid', required=True, type=int)
    interrupt_parser.add_argument('--stage', required=True)
    interrupt_parser.add_argument('--when', choices=('intent', 'complete'), default='complete')
    interrupt_parser.add_argument('--timeout', type=int, default=600)
    args = parser.parse_args()
    require_vm()
    if args.mode == 'prepare':
        prepare()
    else:
        interrupt(args)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f'vm-fixture: {error}', file=sys.stderr)
        sys.exit(1)
