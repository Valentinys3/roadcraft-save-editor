"""Unit and round-trip tests for ssf1.py (100% self-contained, no personal data)."""

from __future__ import annotations

import copy
import os
import tempfile
import unittest
from pathlib import Path

from ssf1 import (
    SSF1Error,
    create_backup,
    find_steam_save_slots,
    format_map_label,
    format_resource_label,
    get_all_known_map_ids,
    list_backups,
    load_labels,
    load_save_file,
    pack_ssf1,
    pack_ssf1_bytes,
    pack_ssf1_raw,
    restore_backup,
    unpack_ssf1,
    unpack_ssf1_raw,
    write_atomic,
)

PROJECT_DIR = Path(__file__).resolve().parent.parent


class TestSSF1Codec(unittest.TestCase):
    def test_synthetic_roundtrip_and_edits(self) -> None:
        sample = {
            "SslType": "SaveObject",
            "SslValue": {
                "companyName": "DemoBuilders",
                "money": 123456,
                "xp": 7890,
                "lastLoadedLevel": "rb_map_11_spring_renewal",
                "recoveryCoins": {
                    "rb_map_01_storm_preparation": 100,
                    "rb_map_11_spring_renewal": 0,
                    "rb_map_15_future_dlc": 5,
                },
                "fobsResources": {
                    "rb_map_11_spring_renewal": {"resources": [0, 0, 0, 0, 40, 40, 40, 40, 30, 0, 0, 0]},
                    "rb_map_05_dam_break": {"resources": [0, 0, 0, 0, 0, 0, 0, 0]},
                },
            },
        }
        packed = pack_ssf1(sample)
        unpacked, meta = unpack_ssf1(packed)
        self.assertEqual(unpacked, sample)
        self.assertEqual(meta.flag, 3)
        self.assertEqual(len(meta.md5_hex), 32)

        raw_text, meta2 = unpack_ssf1_raw(packed)
        self.assertEqual(pack_ssf1_bytes(raw_text.encode("utf-8"), flag=meta2.flag), packed)

        packed_pretty = pack_ssf1_raw('{\n  "SslType": "SaveObject",\n  "SslValue": {"money": 42}\n}')
        unpacked2, _ = unpack_ssf1(packed_pretty)
        self.assertEqual(unpacked2["SslValue"]["money"], 42)

    def test_validation_errors(self) -> None:
        valid = bytearray(pack_ssf1({"SslType": "SaveObject", "SslValue": {"money": 10}}))

        bad_magic = bytearray(valid)
        bad_magic[0:4] = b"XXXX"
        with self.assertRaises(SSF1Error):
            unpack_ssf1(bytes(bad_magic))

        tampered = bytearray(valid)
        tampered[-1] ^= 0xFF
        with self.assertRaises(SSF1Error):
            unpack_ssf1(bytes(tampered))

        with self.assertRaises(SSF1Error):
            unpack_ssf1(bytes(valid[:30]))

        # Invalid raw JSON
        with self.assertRaises(SSF1Error):
            pack_ssf1_raw("{not valid json")

    def test_multichunk_large_saves_and_chunk_size_preservation(self) -> None:
        """Reproduce large multi-chunk SSF1 saves (like >512 KB JSON split into 3+ zlib chunks)."""
        large_buildings = [
            {
                "name": f"building_item_{i:04d}",
                "position": {"x": i * 1.25, "y": 10.5, "z": -i * 0.75},
                "isDone": (i % 2 == 0),
                "notes": "roadcraft_multichunk_payload_" + ("x" * 120),
            }
            for i in range(4500)
        ]
        large_save = {
            "SslType": "SaveObject",
            "SslValue": {
                "companyName": "BigCampaignCo",
                "money": 999999,
                "xp": 123456,
                "recoveryCoins": {
                    "rb_map_11_spring_renewal": 0,
                    "rb_map_13_oasis_delta": 5,
                },
                "fobsResources": {
                    "rb_map_11_spring_renewal": {"resources": [0, 0, 0, 0, 10, 20, 30, 40, 50, 0, 0, 0]},
                },
                "buildings": {"rb_map_11_spring_renewal": large_buildings},
            },
        }

        # Test both 256 KiB and 512 KiB chunk sizes
        for chunk_sz in (262_144, 524_288):
            with self.subTest(chunk_size=chunk_sz):
                packed = pack_ssf1(large_save, chunk_size=chunk_sz)
                unpacked, meta = unpack_ssf1(packed)
                self.assertGreaterEqual(meta.chunk_count, 2)
                self.assertEqual(meta.chunk_size, chunk_sz)
                self.assertEqual(unpacked, large_save)

                # Byte-exact roundtrip preserving chunk_size
                raw_text, meta_raw = unpack_ssf1_raw(packed)
                repacked = pack_ssf1_bytes(
                    raw_text.encode("utf-8"),
                    flag=meta_raw.flag,
                    chunk_size=meta_raw.chunk_size,
                )
                self.assertEqual(repacked, packed)

                # Edit & repack with detected chunk_size
                unpacked["SslValue"]["recoveryCoins"]["rb_map_11_spring_renewal"] = 150
                edited_bytes = pack_ssf1(unpacked, flag=meta.flag, chunk_size=meta.chunk_size)
                after, meta_after = unpack_ssf1(edited_bytes)
                self.assertEqual(meta_after.chunk_size, chunk_sz)
                self.assertEqual(after["SslValue"]["recoveryCoins"]["rb_map_11_spring_renewal"], 150)

        # Truncated second chunk must raise SSF1Error cleanly
        import hashlib
        import struct

        packed_3 = pack_ssf1(large_save, chunk_size=262_144)
        truncated_body = packed_3[53:-20]
        bad_header = (
            b"SSF1"
            + struct.pack("<QQ", len(truncated_body), len(packed_3))
            + hashlib.md5(truncated_body).hexdigest().encode("ascii")
            + bytes([3])
        )
        with self.assertRaises(SSF1Error):
            unpack_ssf1(bad_header + truncated_body)

    def test_optional_local_sample_saves_via_env(self) -> None:
        """Optionally verify byte-exact container roundtrip if ROADCRAFT_SAMPLE_SAVES_DIR is set."""
        env_dir = os.environ.get("ROADCRAFT_SAMPLE_SAVES_DIR")
        if not env_dir:
            return
        sample_dir = Path(env_dir)
        if not sample_dir.is_dir():
            return

        for sample_path in sorted(sample_dir.glob("SLOT_*_CompleteSave")):
            with self.subTest(sample=sample_path.name):
                original = sample_path.read_bytes()
                raw_text, meta = unpack_ssf1_raw(original)
                self.assertEqual(pack_ssf1_bytes(raw_text.encode("utf-8"), flag=meta.flag), original)

                parsed, meta = unpack_ssf1(original)
                edited = copy.deepcopy(parsed)
                unpacked_again, _ = unpack_ssf1(pack_ssf1(edited, flag=meta.flag))
                self.assertEqual(unpacked_again, edited)

    def test_backups_and_multi_store_slot_discovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            storage_root = tmp_path / "storage"
            steam_slot_dir = storage_root / "steam" / "user" / "76561198000000000" / "Main" / "save" / "SLOT_0"
            epic_slot_dir = storage_root / "egs" / "user" / "epic_user_demo_id" / "Main" / "save" / "SLOT_0"
            steam_slot_dir.mkdir(parents=True)
            epic_slot_dir.mkdir(parents=True)

            steam_save = steam_slot_dir / "CompleteSave"
            epic_save = epic_slot_dir / "CompleteSave"
            backup_root = tmp_path / "backups"

            v1 = pack_ssf1(
                {
                    "SslType": "SaveObject",
                    "SslValue": {
                        "companyName": "Alpha",
                        "money": 100,
                        "xp": 50,
                        "recoveryCoins": {"rb_map_11_spring_renewal": 0},
                    },
                }
            )
            v_epic = pack_ssf1(
                {
                    "SslType": "SaveObject",
                    "SslValue": {
                        "companyName": "EpicCorp",
                        "money": 5000,
                        "xp": 250,
                        "recoveryCoins": {"rb_map_14_arctic_port": 3},
                    },
                }
            )
            write_atomic(steam_save, v1)
            write_atomic(epic_save, v_epic)

            # Multi-store discovery finds BOTH Steam and Epic slots
            slots = find_steam_save_slots(storage_root)
            self.assertEqual(len(slots), 2)
            platforms = {s.platform for s in slots}
            self.assertEqual(platforms, {"steam", "egs"})

            # Direct steam user root also works
            steam_only = find_steam_save_slots(storage_root / "steam" / "user")
            self.assertEqual(len(steam_only), 1)
            self.assertEqual(steam_only[0].company_name, "Alpha")

            # Backup goes OUTSIDE SLOT_0
            bak = create_backup(steam_save, backup_root)
            self.assertTrue(bak.is_file())
            self.assertFalse(str(bak).startswith(str(steam_slot_dir)))
            self.assertEqual(list(steam_slot_dir.iterdir()), [steam_save])

            # Overwrite and restore
            v2 = pack_ssf1({"SslType": "SaveObject", "SslValue": {"companyName": "Beta", "money": 999}})
            write_atomic(steam_save, v2)
            baks = list_backups(steam_save, backup_root)
            self.assertEqual(len(baks), 1)
            restore_backup(baks[0], steam_save)
            parsed_restored, _ = load_save_file(steam_save)
            self.assertEqual(parsed_restored["SslValue"]["companyName"], "Alpha")

            # Corrupted backup is rejected
            bad_bak = backup_root / "corrupt.bak"
            bad_bak.write_bytes(b"corrupted data")
            with self.assertRaises(SSF1Error):
                restore_backup(bad_bak, steam_save)

    def test_dynamic_unknown_and_future_dlc_maps(self) -> None:
        labels = load_labels(PROJECT_DIR / "labels.json")
        self.assertIn("Spring Renewal", format_map_label("rb_map_11_spring_renewal", labels, lang="en"))
        self.assertIn("Весеннее возрождение", format_map_label("rb_map_11_spring_renewal", labels, lang="ru"))

        # Future numbered DLC map not in labels.json
        future_en = format_map_label("rb_map_15_winter_valley", labels, lang="en")
        future_ru = format_map_label("rb_map_15_winter_valley", labels, lang="ru")
        self.assertIn("Map 15: Winter Valley", future_en)
        self.assertIn("Карта 15: Winter Valley", future_ru)

        # Arbitrary non-rb_map_* DLC ID
        custom_en = format_map_label("dlc_volcano_island", labels, lang="en")
        self.assertIn("Dlc Volcano Island", custom_en)
        self.assertIn("dlc_volcano_island", custom_en)

        # Resource labels (known + unknown future index 15)
        self.assertEqual(format_resource_label(4, labels, lang="en"), "[4] Logs")
        self.assertEqual(format_resource_label(6, labels, lang="en"), "[6] Concrete Slabs")
        self.assertEqual(format_resource_label(7, labels, lang="en"), "[7] Steel Pipes")
        self.assertEqual(format_resource_label(8, labels, lang="en"), "[8] Concrete Piles")
        self.assertEqual(format_resource_label(15, labels, lang="en"), "[15] Resource #15")

        obj = {
            "SslValue": {
                "lastLoadedLevel": "dlc_volcano_island",
                "recoveryCoins": {"rb_map_15_winter_valley": 0, "rb_map_02_storm_aftermath": 10},
                "fobsResources": {"rb_map_13_frozen_peaks": {"resources": [0] * 16}},
                "unlockedLevels": ["rb_map_14_coastal_harbor"],
            }
        }
        self.assertEqual(
            get_all_known_map_ids(obj),
            [
                "rb_map_02_storm_aftermath",
                "rb_map_13_frozen_peaks",
                "rb_map_14_coastal_harbor",
                "rb_map_15_winter_valley",
                "dlc_volcano_island",
            ],
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
