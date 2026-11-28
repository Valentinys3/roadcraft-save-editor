"""Entry point for RoadCraft CompleteSave (SSF1) Editor."""

from __future__ import annotations

import sys
from pathlib import Path

from gui_app import RoadCraftSaveEditorApp


def get_app_dir() -> Path:
    """Return directory for external editable files (labels.json, backups/)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_bundled_labels_path() -> Path | None:
    """Return fallback labels.json bundled inside a PyInstaller onefile executable."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "labels.json"
        if candidate.is_file():
            return candidate
    return None


def main() -> None:
    app = RoadCraftSaveEditorApp(
        app_dir=get_app_dir(),
        labels_fallback_path=get_bundled_labels_path(),
    )
    app.mainloop()


if __name__ == "__main__":
    main()
