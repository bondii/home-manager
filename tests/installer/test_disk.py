"""Pure identity, geometry and GPT tests. No host block devices are accessed."""

import binascii
import copy
import importlib.util
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
import uuid
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("disk", ROOT / "installer/disk.py")
disk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(disk)


def fixture(shrink=200 * 1024**3):
    layout = disk.LAYOUT
    parts = []
    observations = {}
    devices = []
    paths = {}
    for p in layout["partitions"]:
        part = {k: v for k, v in p.items() if k not in ("bytes", "signature")}
        part["end"] = part["start"] + p["bytes"] // 512
        if p["number"] == 3:
            part["end"] -= shrink // 512
        parts.append(part)
        n = str(p["number"])
        path = f"/dev/nvme0n1p{n}"
        paths[n] = path
        observations[n] = {
            "parent": "/dev/nvme0n1",
            "bytes": (part["end"] - part["start"]) * 512,
            "signature": copy.deepcopy(p["signature"]),
            "signature_types": (
                [p["signature"]["type"]] if p["signature"]["type"] else []
            ),
        }
        devices.append(
            {
                "path": path,
                "partuuid": p["uuid"],
                "uuid": p["signature"]["uuid"],
                "partlabel": p["name"],
            }
        )
    return {
        **copy.deepcopy(layout["disk"]),
        "serial": "SYNTHETIC-ONLY",
        "device": "/dev/nvme0n1",
        "parts": paths,
        "uefi": True,
        "secure_boot": False,
        "gpt": {"guid": layout["disk"]["guid"], "partitions": parts},
        "partition_observations": observations,
        "all_devices": devices,
        "free_ranges": [[parts[2]["end"], layout["partitions"][4]["start"]]],
        "target_mounts": [],
        "target_swaps": [],
        "unexpected_holders": [],
        "active_users": [],
        "unsafe_namespace": False,
        "vg_collision": False,
        "mapper_collision": False,
    }


def gpt_image(path):
    """Small synthetic table solely for parser tests with no machine identity."""
    sectors, sector = 4096, 512
    array = bytearray(128 * 128)
    array[:16] = uuid.UUID(disk.LAYOUT["new_partition"]["type"]).bytes_le
    array[16:32] = uuid.UUID("11111111-2222-4333-8444-555555555555").bytes_le
    struct.pack_into("<QQQ", array, 32, 2048, 3071, 0)
    name = "nixos-crypt".encode("utf-16-le")
    array[56 : 56 + len(name)] = name
    crc = binascii.crc32(array) & 0xFFFFFFFF
    guid = uuid.UUID(disk.LAYOUT["disk"]["guid"]).bytes_le

    def header(lba, other, entries):
        data = bytearray(sector)
        struct.pack_into(
            "<8sIIIIQQQQ16sQIII",
            data,
            0,
            b"EFI PART",
            0x10000,
            92,
            0,
            0,
            lba,
            other,
            34,
            sectors - 34,
            guid,
            entries,
            128,
            128,
            crc,
        )
        struct.pack_into("<I", data, 16, binascii.crc32(data[:92]) & 0xFFFFFFFF)
        return data

    with open(path, "wb") as stream:
        stream.truncate(sectors * sector)
        mbr = bytearray(sector)
        mbr[450] = 0xEE
        struct.pack_into("<II", mbr, 454, 1, sectors - 1)
        mbr[510:512] = b"\x55\xaa"
        stream.write(mbr)
        stream.seek(sector)
        stream.write(header(1, sectors - 1, 2))
        stream.write(array)
        stream.seek((sectors - 33) * sector)
        stream.write(array)
        stream.write(header(sectors - 1, 1, sectors - 33))
    return sectors * sector


class GeometryTests(unittest.TestCase):
    def test_independent_free_space_units_and_lengths(self):
        listing = (
            "Units: sectors of 1 * 512 = 512 bytes\n"
            "   Start   End   Sectors Size\n"
            "443830272 972312575 528482304 270582939648\n"
        )
        self.assertEqual(disk.free_intervals(listing), [[443830272, 972312576]])
        for bad in ("512", "Start", "528482304", "270582939648"):
            with self.assertRaises(RuntimeError):
                disk.free_intervals(listing.replace(bad, "4096"))

    def test_exact_alignment_and_old_gap_exclusion(self):
        end = disk.LAYOUT["windows_original_end"]
        start, stop = disk.plan_range(end - 200 * 1024**3 // 512 + 17)
        self.assertEqual(start % 2048, 0)
        self.assertEqual(stop, end)
        self.assertLess(stop, disk.LAYOUT["partitions"][4]["start"])
        self.assertEqual(start, end - 200 * 1024**3 // 512 + 2048)

    def test_minimum_boundary(self):
        end = disk.LAYOUT["windows_original_end"]
        minimum = disk.LAYOUT["minimum_bytes"] // 512
        self.assertEqual(disk.plan_range(end - minimum), (end - minimum, end))
        with self.assertRaises(RuntimeError):
            disk.plan_range(end - minimum + 1)

    def test_no_shrink_enlargement_invalid_types(self):
        for value in (
            disk.LAYOUT["windows_original_end"],
            10**20,
            0,
            -1,
            1.5,
            True,
            "20; touch /tmp/unsafe",
            None,
        ):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                disk.plan_range(value)


class IdentityTests(unittest.TestCase):
    def test_valid(self):
        result = disk.validate_inventory(fixture())
        self.assertEqual(len(result["fingerprint"]), 64)
        self.assertEqual(result["end"], disk.LAYOUT["windows_original_end"])
        self.assertEqual(json.loads(json.dumps(result)), result)

    def test_fixed_fingerprint_across_windows_resize(self):
        a, b = fixture(), fixture(220 * 1024**3)
        self.assertEqual(
            disk.validate_inventory(a)["fingerprint"],
            disk.validate_inventory(b)["fingerprint"],
        )

    def test_moved_windows_wrong_metadata_and_sizes(self):
        for index in range(6):
            for field in ("start", "uuid", "type", "name", "flags", "end"):
                value = fixture()
                p = value["gpt"]["partitions"][index]
                if field == "end" and index == 2:
                    p[field] = disk.LAYOUT["windows_original_end"] + 1
                else:
                    p[field] = p[field] + 1 if isinstance(p[field], int) else "invalid"
                with (
                    self.subTest(index=index, field=field),
                    self.assertRaises(RuntimeError),
                ):
                    disk.validate_inventory(value)

    def test_hardware(self):
        for field in (
            "bytes",
            "model",
            "logical_sector",
            "physical_sector",
            "dmi_product",
            "uefi",
            "secure_boot",
        ):
            value = fixture()
            value[field] = None
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                disk.validate_inventory(value)

    def test_duplicate_original_and_filesystem_identity(self):
        for field in ("partuuid", "uuid"):
            value = fixture()
            duplicate = {
                "path": "/dev/other",
                "partuuid": "",
                "uuid": "",
                "partlabel": "",
            }
            duplicate[field] = value["all_devices"][0][field]
            value["all_devices"].append(duplicate)
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                disk.validate_inventory(value)

    def test_blockers(self):
        for field, bad in (
            ("target_swaps", ["/dev/nvme0n1p5"]),
            ("target_mounts", [{"number": 6, "target": "/arch"}]),
            ("unexpected_holders", ["/dev/dm-1"]),
            ("active_users", ["/dev/nvme0n1"]),
            ("unsafe_namespace", True),
            ("vg_collision", True),
            ("mapper_collision", True),
            ("free_ranges", [[968118272, 972312576]]),
        ):
            value = fixture()
            value[field] = bad
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                disk.validate_inventory(value)

    def test_signature_and_parent_and_extra_partition(self):
        for field, bad in (
            ("signature_types", ["vfat", "crypto_LUKS"]),
            ("signature", {"type": "vfat", "uuid": "WRONG"}),
            ("parent", "/dev/other"),
            ("bytes", 123),
        ):
            value = fixture()
            value["partition_observations"]["1"][field] = bad
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                disk.validate_inventory(value)
        value = fixture()
        value["gpt"]["partitions"].append(copy.deepcopy(value["gpt"]["partitions"][0]))
        with self.assertRaises(RuntimeError):
            disk.validate_inventory(value)

    def test_arch_mounts_and_unchanged_windows(self):
        value = fixture(0)
        value["target_mounts"] = [
            {"number": 6, "target": "/"},
            {"number": 1, "target": "/efi"},
            {"number": 4, "target": "/boot"},
        ]
        result = disk.validate_inventory(value, arch=True)
        self.assertIsNone(result["start"])
        with self.assertRaises(RuntimeError):
            disk.validate_inventory(value)
        value["target_mounts"].pop()
        with self.assertRaises(RuntimeError):
            disk.validate_inventory(value, arch=True)

    def test_resume_new_partition(self):
        value = fixture()
        baseline = disk.validate_inventory(value)
        new_uuid = "11111111-2222-4333-8444-555555555555"
        new = {
            "number": 7,
            "uuid": new_uuid,
            "start": baseline["start"],
            "end": baseline["end"],
            "type": disk.LAYOUT["new_partition"]["type"],
            "name": "nixos-crypt",
            "flags": 0,
        }
        value["gpt"]["partitions"].append(new)
        value["all_devices"].append(
            {
                "path": "/dev/nvme0n1p7",
                "partuuid": new_uuid,
                "partlabel": "nixos-crypt",
                "uuid": "",
            }
        )
        value["parts"]["7"] = "/dev/nvme0n1p7"
        self.assertEqual(
            disk.validate_inventory(value, partuuid=new_uuid)["fingerprint"],
            baseline["fingerprint"],
        )
        with self.assertRaises(RuntimeError):
            disk.validate_inventory(value)
        new["end"] += 1
        with self.assertRaises(RuntimeError):
            disk.validate_inventory(value, partuuid=new_uuid)

    def test_arch_allows_only_original_swap(self):
        value = fixture(0)
        value["target_mounts"] = [
            {"number": 6, "target": "/"},
            {"number": 1, "target": "/efi"},
            {"number": 4, "target": "/boot"},
        ]
        value["target_swaps"] = [value["parts"]["5"]]
        disk.validate_inventory(value, arch=True)
        value["target_swaps"] = ["/swapfile"]
        with self.assertRaises(RuntimeError):
            disk.validate_inventory(value, arch=True)

    def test_owned_boot_mounts_require_correct_partition(self):
        value = fixture()
        value["target_mounts"] = [
            {"number": 1, "target": "/mnt/efi"},
            {"number": 4, "target": "/mnt/boot"},
        ]
        disk.validate_inventory(value, owned=True)
        value["target_mounts"][0]["target"] = "/mnt/boot"
        with self.assertRaises(RuntimeError):
            disk.validate_inventory(value, owned=True)

    def test_malformed_data_rejected_as_runtime_error(self):
        for value in (
            {},
            {"gpt": None},
            {**fixture(), "gpt": {}},
            {
                **fixture(),
                "gpt": {"guid": disk.LAYOUT["disk"]["guid"], "partitions": None},
            },
        ):
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                disk.validate_inventory(value)

    def test_owned_never_allows_arch_mount(self):
        value = fixture()
        value["target_mounts"] = [{"number": 6, "target": "/mnt"}]
        with self.assertRaises(RuntimeError):
            disk.validate_inventory(value, owned=True)

    def test_validation_invokes_no_tools(self):
        with patch.object(
            disk.subprocess, "run", side_effect=AssertionError("Unexpected tool call")
        ):
            disk.validate_inventory(fixture())
            for key in ("active_users", "target_swaps", "unexpected_holders"):
                value = fixture()
                value[key] = ["blocked"]
                with self.assertRaises(RuntimeError):
                    disk.validate_inventory(value)


class ObservationCommandTests(unittest.TestCase):
    def test_command_is_read_only_invocation_without_shell_or_input(self):
        completed = disk.subprocess.CompletedProcess(
            ["probe"], 0, stdout="observed", stderr=""
        )
        with patch.object(disk.subprocess, "run", return_value=completed) as run:
            self.assertEqual(disk.command(["probe", "literal;$(data)"]), "observed")
        args, kwargs = run.call_args
        self.assertEqual(args, (["probe", "literal;$(data)"],))
        self.assertNotIn("shell", kwargs)
        self.assertEqual(kwargs["stdin"], disk.subprocess.DEVNULL)
        self.assertFalse(kwargs["check"])

    def test_command_failure_rejects(self):
        completed = disk.subprocess.CompletedProcess(
            ["probe"], 3, stdout="", stderr="error"
        )
        with patch.object(disk.subprocess, "run", return_value=completed):
            with self.assertRaises(RuntimeError):
                disk.command(["probe"])


class GPTTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "synthetic.img"
        self.size = gpt_image(self.path)

    def read(self):
        fd = os.open(self.path, os.O_RDONLY)
        try:
            return disk.read_gpt(fd, self.size)
        finally:
            os.close(fd)

    def test_copies_and_fields(self):
        table = self.read()
        self.assertEqual(table["guid"], disk.LAYOUT["disk"]["guid"])
        self.assertEqual(table["partitions"][0]["end"], 3072)
        self.assertEqual(table["partitions"][0]["name"], "nixos-crypt")

    def test_header_array_backup_and_mbr_corruption(self):
        for offset in (
            450,
            510,
            512,
            512 + 16,
            1024,
            self.size - 512,
            self.size - 1024,
        ):
            gpt_image(self.path)
            with self.path.open("r+b") as stream:
                stream.seek(offset)
                value = stream.read(1)[0] ^ 1
                stream.seek(offset)
                stream.write(bytes([value]))
            with self.subTest(offset=offset), self.assertRaises(RuntimeError):
                self.read()

    def test_short_reads(self):
        with self.path.open("r+b") as stream:
            stream.truncate(1024)
        with self.assertRaises(RuntimeError):
            self.read()


if __name__ == "__main__":
    unittest.main()
