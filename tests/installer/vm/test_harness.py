"""Cheap real-file tests. No virtual machine, mounts or host device access."""

import binascii
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import uuid

SPEC = importlib.util.spec_from_file_location('vm_harness', Path(__file__).with_name('harness.py'))
H = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(H)
LAYOUT = Path(os.environ.get('INSTALLER_VM_LAYOUT', Path(__file__).resolve().parents[3] / 'installer/layout.json'))


class HarnessTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='installer-vm-unit-')
        self.work = Path(self.temporary.name)
        self.layout = json.loads(LAYOUT.read_text())

    def tearDown(self):
        self.temporary.cleanup()

    def test_exact_gpt_copies_and_windows_only_shrink(self):
        path = self.work / 'disk.raw'
        size = self.layout['disk']['bytes']
        H.make_sparse(path, size)
        end = self.layout['windows_original_end'] - 250 * 1024**3 // 512
        H.write_gpt(path, self.layout, end)
        with path.open('rb') as stream:
            stream.seek(512)
            primary = bytearray(stream.read(512))
            stream.seek(size - 512)
            secondary = bytearray(stream.read(512))
            stream.seek(1024)
            entries = stream.read(16384)
            stream.seek(size - 33 * 512)
            self.assertEqual(entries, stream.read(16384))
        for header in (primary, secondary):
            self.assertEqual(header[:8], b'EFI PART')
            recorded = struct.unpack_from('<I', header, 16)[0]
            struct.pack_into('<I', header, 16, 0)
            self.assertEqual(recorded, binascii.crc32(header[:92]) & 0xFFFFFFFF)
            self.assertEqual(struct.unpack_from('<I', header, 88)[0], binascii.crc32(entries) & 0xFFFFFFFF)
        for part in self.layout['partitions']:
            values = struct.unpack_from('<16s16sQQQ72s', entries, (part['number'] - 1) * 128)
            self.assertEqual(str(uuid.UUID(bytes_le=values[0])), part['type'])
            self.assertEqual(str(uuid.UUID(bytes_le=values[1])), part['uuid'])
            self.assertEqual(values[2], part['start'])
            self.assertEqual(values[3] + 1, end if part['number'] == 3 else part['start'] + part['bytes'] // 512)
            self.assertEqual(values[4], part['flags'])
        self.assertLess(path.stat().st_blocks * 512, 1024 * 1024)

    def test_protected_old_gap_is_excluded(self):
        data = {'layout': self.layout, 'windows_end': self.layout['windows_original_end'] - 250 * 1024**3 // 512}
        allowed = H.allowed_ranges(data, 'partition')
        self.assertFalse(any(start <= 968118272 and end > 968118272 for start, end in allowed))
        self.assertFalse(any(start <= 972312575 < end for start, end in allowed))
        self.assertEqual(H.allowed_ranges(data, 'preview'), [])

    def test_sparse_copy_and_symlink_refusal(self):
        source, target = self.work / 'source', self.work / 'target'
        H.make_sparse(source, 64 * 1024**2)
        H.make_sparse(target, 128 * 1024**2)
        with source.open('r+b') as stream:
            stream.seek(32 * 1024**2)
            stream.write(b'fixture')
        H.sparse_copy(source, target, 8 * 1024**2)
        with target.open('rb') as stream:
            stream.seek(40 * 1024**2)
            self.assertEqual(stream.read(7), b'fixture')
        self.assertLess(target.stat().st_blocks * 512, 1024 * 1024)
        link = self.work / 'link'
        link.symlink_to(source)
        with self.assertRaises(RuntimeError):
            H.regular(link)

    @unittest.skipUnless(shutil.which('blkid'), 'blkid required for synthetic identification')
    def test_synthetic_bitlocker_identifies_without_real_sectors(self):
        image = self.work / 'windows.raw'
        H.bitlocker_fixture(image, 16 * 1024**2)
        result = subprocess.run(['blkid', '-p', '-s', 'TYPE', '-o', 'value', str(image)], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), 'BitLocker')
        signatures = json.loads(subprocess.check_output(['wipefs','-nJ',str(image)]))['signatures']
        self.assertEqual([row['type'] for row in signatures], ['BitLocker'])
        self.assertLess(image.stat().st_blocks * 512, 1024 * 1024)

    @unittest.skipUnless(shutil.which('qemu-img') and shutil.which('qemu-io'), 'QEMU utilities required')
    def test_real_qcow_overlay_observes_exact_changed_sectors(self):
        base, overlay = self.work / 'base.raw', self.work / 'case.qcow2'
        H.make_sparse(base, 4 * 1024**2)
        H.create_overlay(base, overlay)
        subprocess.run(['qemu-io', '-f', 'qcow2', '-c', 'write -P 90 1048576 512', str(overlay)], check=True, stdout=subprocess.DEVNULL)
        self.assertEqual(H.changed_ranges(base, overlay, self.work / 'chunk.raw'), [[2048, 2049]])
        with base.open('rb') as stream:
            stream.seek(1048576)
            self.assertEqual(stream.read(512), bytes(512))

    @unittest.skipUnless(shutil.which('mkfs.fat') and shutil.which('mcopy') and shutil.which('blkid'), 'FAT tools required')
    def test_seeded_fat_id_and_preserved_file_tree(self):
        part = self.layout['partitions'][0]
        image = self.work / 'esp.raw'
        expected = H.seed_fat(image, part, self.work, True)
        observed = subprocess.run(['blkid', '-p', '-s', 'UUID', '-o', 'value', str(image)], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(observed, part['signature']['uuid'])
        extracted = self.work / 'extract'
        extracted.mkdir()
        subprocess.run(['mcopy', '-s', '-i', str(image), '::/*', str(extracted)], check=True)
        hashes = {item.relative_to(extracted).as_posix(): H.digest(item) for item in extracted.rglob('*') if item.is_file()}
        self.assertEqual(hashes, expected)

    def test_authenticated_firmware_values(self):
        name = 'LoaderEntryDefault\0'.encode('utf-16le')
        value = 'arch.conf\0'.encode('utf-16le')
        vendor = uuid.UUID('4a67b082-0a4c-41cf-b6c7-440b29bb8c4f')
        header = bytearray(60)
        struct.pack_into('<HBBI', header, 0, 0x55AA, 0x3F, 0, 7)
        struct.pack_into('<II', header, 36, len(name), len(value))
        header[44:60] = vendor.bytes_le
        path = self.work / 'vars.fd'
        path.write_bytes(bytes(32) + header + name + value)
        self.assertEqual(H.firmware_selections(path), {'LoaderEntryDefault-' + str(vendor): {'attributes': 7, 'data': value.hex()}})


if __name__ == '__main__':
    unittest.main(verbosity=2)
