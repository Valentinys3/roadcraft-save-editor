"""End-to-end GUI integration tests using fully synthetic saves (zero personal data)."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gui_app import RoadCraftSaveEditorApp
from ssf1 import list_backups, load_save_file, pack_ssf1, write_atomic

PROJECT_DIR = Path(__file__).resolve().parent.parent


def _make_synthetic_save_with_unowned_dlc_maps() -> bytes:
    """Create a realistic CompleteSave containing standard, current DLC, and unseen future DLC maps."""
    payload = {
        "SslType": "SaveObject",
        "SslValue": {
            "companyName": "TestCompany",
            "money": 250000,
            "xp": 15000,
            "lastLoadedLevel": "rb_map_13_frozen_peaks",
            "unlockedLevels": [
                "rb_map_01_storm_preparation",
                "rb_map_11_spring_renewal",
                "rb_map_13_frozen_peaks",
                "dlc_volcano_expansion",
            ],
            "recoveryCoins": {
                "rb_map_01_storm_preparation": 100,
                "rb_map_11_spring_renewal": 0,
                "rb_map_13_frozen_peaks": 0,
                "dlc_volcano_expansion": 5,
            },
            "fobsResources": {
                "rb_map_01_storm_preparation": {"resources": [0, 0, 0, 0, 10, 5, 2, 1]},
                "rb_map_11_spring_renewal": {"resources": [0, 0, 0, 0, 35, 36, 39, 34, 28, 0, 0, 0]},
                "rb_map_13_frozen_peaks": {
                    "resources": [0, 0, 0, 0, 12, 8, 4, 2, 1, 7, 0, 0, 0, 0, 0, 3]
                },
                "dlc_volcano_expansion": {"resources": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0]},
            },
            "extraUnknownFutureField": {"keepMe": True, "nested": [1, 2, 3]},
        },
    }
    return pack_ssf1(payload)


class TestGuiIntegration(unittest.TestCase):
    def test_en_default_unowned_dlc_maps_language_toggle_and_backup_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            app_dir = tmp_path / "app"
            app_dir.mkdir()
            shutil.copy2(PROJECT_DIR / "labels.json", app_dir / "labels.json")

            storage_root = tmp_path / "storage"
            slot0_dir = storage_root / "steam" / "user" / "76561198000000000" / "Main" / "save" / "SLOT_0"
            slot1_dir = storage_root / "steam" / "user" / "76561198000000000" / "Main" / "save" / "SLOT_1"
            slot0_dir.mkdir(parents=True)
            slot1_dir.mkdir(parents=True)

            slot0_save = slot0_dir / "CompleteSave"
            slot1_save = slot1_dir / "CompleteSave"
            write_atomic(slot0_save, _make_synthetic_save_with_unowned_dlc_maps())
            write_atomic(
                slot1_save,
                pack_ssf1({"SslType": "SaveObject", "SslValue": {"companyName": "EmptySlot", "money": 0, "xp": 0}}),
            )

            with (
                patch("gui_app.is_game_running", return_value=False),
                patch("gui_app.messagebox.showinfo"),
                patch("gui_app.messagebox.showerror") as mock_err,
            ):
                app = RoadCraftSaveEditorApp(app_dir=app_dir, steam_root=storage_root)
                app.withdraw()
                app.update_idletasks()
                try:
                    # Default language is EN
                    self.assertEqual(app.lang, "en")
                    self.assertIn("Save Editor", app.title())

                    # Explicitly load SLOT_0 (with unseen DLC maps)
                    app.load_file(slot0_save)
                    self.assertEqual(len(app.slots), 2)

                    # ALL maps (known + unseen DLC + non-rb_map_* ID) are loaded dynamically
                    for map_id in (
                        "rb_map_01_storm_preparation",
                        "rb_map_11_spring_renewal",
                        "rb_map_13_frozen_peaks",
                        "dlc_volcano_expansion",
                    ):
                        self.assertIn(map_id, app.coin_vars)
                        self.assertIn(map_id, app.res_map_ids)

                    # Bulk set only 0 -> 150 affects both Spring Renewal & Frozen Peaks, leaving others intact
                    app.bulk_coins_var.set("150")
                    app._bulk_set_coins(only_zero=True)
                    self.assertEqual(app.coin_vars["rb_map_11_spring_renewal"].get(), "150")
                    self.assertEqual(app.coin_vars["rb_map_13_frozen_peaks"].get(), "150")
                    self.assertEqual(app.coin_vars["dlc_volcano_expansion"].get(), "5")

                    # Unseen future DLC map with 16-slot resources array loads & preserves non-zero slot [15]
                    self.assertEqual(app.current_res_map, "rb_map_13_frozen_peaks")
                    self.assertIn(9, app.res_vars)
                    self.assertIn(15, app.res_vars)
                    self.assertEqual(app.res_vars[15].get(), "3")

                    app.bulk_res_var.set("99")
                    app._bulk_fill_primary_resources()

                    # Live language toggle EN -> RU -> EN preserves all edits
                    app.toggle_language()
                    self.assertEqual(app.lang, "ru")
                    self.assertIn("Редактор сохранений", app.title())
                    self.assertEqual(app.coin_vars["rb_map_13_frozen_peaks"].get(), "150")
                    app.toggle_language()
                    self.assertEqual(app.lang, "en")

                    # Raw JSON search does not falsely mark dirty
                    app.tab_raw._search_term.set("FROZEN_PEAKS")
                    app.tab_raw.find_next()
                    self.assertFalse(app.tab_raw.is_dirty)

                    # Save & verify backup created outside SLOT_0
                    app.save_current_file()
                    mock_err.assert_not_called()

                    baks = list_backups(slot0_save, app.backup_root)
                    self.assertEqual(len(baks), 1)
                    self.assertEqual(list(slot0_dir.iterdir()), [slot0_save])

                    # Reload from disk and verify exact edits, 16-element array length, and untouched future fields
                    reloaded, _ = load_save_file(slot0_save)
                    sv = reloaded["SslValue"]
                    self.assertEqual(sv["recoveryCoins"]["rb_map_13_frozen_peaks"], 150)
                    self.assertEqual(sv["recoveryCoins"]["rb_map_11_spring_renewal"], 150)
                    self.assertEqual(sv["recoveryCoins"]["dlc_volcano_expansion"], 5)
                    res_arr = sv["fobsResources"]["rb_map_13_frozen_peaks"]["resources"]
                    self.assertEqual(len(res_arr), 16)
                    self.assertEqual(res_arr[4:9], [99, 99, 99, 99, 99])
                    self.assertEqual(res_arr[9], 7)
                    self.assertEqual(res_arr[15], 3)
                    self.assertEqual(sv["extraUnknownFutureField"], {"keepMe": True, "nested": [1, 2, 3]})

                    # Empty slot loads cleanly
                    app.load_file(slot1_save)
                    self.assertEqual(app.coin_vars, {})

                    # Restore backup restores original values
                    app.load_file(slot0_save)
                    app._restore_selected_backup(baks[0])
                    restored, _ = load_save_file(slot0_save)
                    self.assertEqual(restored["SslValue"]["recoveryCoins"]["rb_map_13_frozen_peaks"], 0)
                finally:
                    app._on_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
