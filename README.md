# RoadCraft Save Editor (SSF1)

A lightweight, standalone desktop save editor for **RoadCraft** (PC — Steam & Epic Games). Unpacks `CompleteSave` (`SSF1` + MD5 + `zlib` JSON), lets you edit profile stats, recovery/service tokens, warehouse resources, or raw JSON, and safely repacks the file with a recalculated MD5 checksum.

## Features
- **Dynamic DLC & future-map support:** No hardcoded map list — automatically reads every map present in your save file (including DLC maps like *Spring Renewal*, *Autumn Finds*, and future expansions) and preserves each map's exact resource array length.
- **Auto-discovery (Steam & Epic Games):** Automatically detects `SLOT_0`–`SLOT_3` under `%LOCALAPPDATA%\Saber\RoadCraftGame\storage\` or lets you open any `CompleteSave` file manually.
- **Safe backups outside save slots:** Automatically creates timestamped `.bak` backups in a local `backups/` folder (outside `SLOT_*` so Steam/Epic Cloud is never polluted), plus a built-in **Backups** restore dialog.
- **Running game detection:** Warns you if `Roadcraft - Retail.exe` is currently running to prevent save overwrite or cloud conflicts.
- **Three tabs:**
  1. **Profile & Tokens** — edit `companyName`, `money`, `xp`, and per-map `recoveryCoins` (with quick *All maps* and *Only 0 → value* actions).
  2. **Warehouse Resources** — edit per-map `fobsResources` (*Logs*, *Steel Beams*, *Concrete Slabs*, *Steel Pipes*, *Concrete Piles*, plus optional view of all array slots).
  3. **Raw JSON** — full JSON editor with case-insensitive search (`Ctrl+F`), pretty-formatting, syntax validation, and sync back to GUI tabs.
- **Bilingual UI (EN / RU):** English by default, with a one-click `RU` / `EN` toggle in the top bar.
- **Customizable labels (`labels.json`):** Rename maps or add names for future DLCs without rebuilding.

## Quick Start

### Option 1: Standalone `.exe` (Nexus Mods release)
1. **Close RoadCraft** completely.
2. Extract the archive and run `RoadCraftSaveEditor.exe`.
3. Select your save slot, adjust tokens/resources, and click **Save** (`Ctrl+S`).

### Option 2: Run from Python source (Python 3.12+, zero third-party dependencies)
```powershell
python main.py
```
Or double-click `start.bat`.

## Running Tests
```powershell
python -m unittest discover -s tests -v
```

## Building Standalone `.exe` (Reproducible Build)
Requires Python 3.12+ and PyInstaller (`pip install pyinstaller`):
```powershell
python -m PyInstaller --noconfirm --clean --onefile --windowed --name RoadCraftSaveEditor --add-data "labels.json;." main.py
```
The compiled executable is written to `dist/RoadCraftSaveEditor.exe`.

## Disclaimer
Always close the game before editing saves. Although the editor validates MD5 checksums and creates automatic backups before every write, use at your own risk.
