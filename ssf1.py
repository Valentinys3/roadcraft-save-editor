"""RoadCraft CompleteSave (SSF1) binary codec, multi-store slot discovery, and safe backups."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

SSF1_MAGIC = b"SSF1"
SSF1_PREFIX_SIZE = 53  # 4 magic + 8 body_len + 8 raw_len + 32 md5 + 1 flag
SSF1_CHUNK_HEADER_SIZE = 8  # 4 chunk_raw_len + 4 chunk_comp_len
SSF1_HEADER_SIZE = SSF1_PREFIX_SIZE + SSF1_CHUNK_HEADER_SIZE  # 61 bytes minimum for 1 chunk
DEFAULT_CHUNK_SIZE = 524_288  # 512 KiB standard Saber SSF1 chunk size
DEFAULT_EXE_NAME = "Roadcraft - Retail.exe"


class SSF1Error(ValueError):
    """Raised when a CompleteSave file has an invalid SSF1 header, checksum, or payload."""


@dataclass(frozen=True)
class SSF1Meta:
    flag: int = 3
    raw_size: int = 0
    compressed_size: int = 0
    md5_hex: str = ""
    chunk_count: int = 1
    chunk_size: int = DEFAULT_CHUNK_SIZE


@dataclass
class SaveSlotInfo:
    path: Path
    steam_id: str
    slot_name: str
    size_bytes: int
    mtime: datetime
    platform: str = "steam"
    company_name: str = ""
    money: int | None = None
    xp: int | None = None
    last_level: str = ""
    error: str = ""

    def format_display_label(self, lang: str = "en") -> str:
        ts = self.mtime.strftime("%Y-%m-%d %H:%M")
        prefix = f"[{self.platform.upper()}] {self.slot_name}" if self.platform != "steam" else self.slot_name
        if self.error:
            err_tag = "[read error]" if lang == "en" else "[ошибка чтения]"
            return f"{prefix} ({ts}) — {err_tag}"
        unnamed = "unnamed" if lang == "en" else "без названия"
        comp = self.company_name or unnamed
        money_str = f"{self.money:,}".replace(",", " ") if self.money is not None else "?"
        return f"{prefix} | {comp} | {money_str}$ | {ts}"

    @property
    def display_label(self) -> str:
        return self.format_display_label("en")


def unpack_ssf1_raw(data: bytes) -> tuple[str, SSF1Meta]:
    """Validate and decompress a single- or multi-chunk SSF1 CompleteSave binary into UTF-8 JSON."""
    if len(data) < SSF1_HEADER_SIZE:
        raise SSF1Error(f"File is too short ({len(data)} bytes, minimum {SSF1_HEADER_SIZE}).")

    magic = data[0:4]
    if magic != SSF1_MAGIC:
        raise SSF1Error(f"Invalid magic header: expected {SSF1_MAGIC!r}, got {magic!r}.")

    body_len, raw_len_64 = struct.unpack_from("<QQ", data, 4)
    try:
        stored_md5 = data[20:52].decode("ascii").lower()
    except UnicodeDecodeError as exc:
        raise SSF1Error("Corrupted ASCII MD5 hash in header.") from exc

    flag = data[52]
    body = data[SSF1_PREFIX_SIZE:]
    if len(body) != body_len:
        raise SSF1Error(
            f"Payload length mismatch: header says {body_len}, actual {len(body)}."
        )

    actual_md5 = hashlib.md5(body).hexdigest().lower()
    if actual_md5 != stored_md5:
        raise SSF1Error(
            f"MD5 checksum mismatch: stored {stored_md5}, computed {actual_md5}."
        )

    raw_chunks: list[bytes] = []
    total_comp_size = 0
    pos = 0
    chunk_idx = 0

    while pos < len(body):
        if pos + SSF1_CHUNK_HEADER_SIZE > len(body):
            raise SSF1Error(
                f"Truncated chunk #{chunk_idx} header at body offset {pos} (body length {len(body)})."
            )
        chunk_raw_len, chunk_comp_len = struct.unpack_from("<II", body, pos)
        pos += SSF1_CHUNK_HEADER_SIZE

        if pos + chunk_comp_len > len(body):
            raise SSF1Error(
                f"Chunk #{chunk_idx} compressed length overflow: header says {chunk_comp_len}, "
                f"remaining {len(body) - pos} bytes."
            )

        chunk_comp = body[pos : pos + chunk_comp_len]
        pos += chunk_comp_len
        total_comp_size += chunk_comp_len

        try:
            chunk_raw = zlib.decompress(chunk_comp)
        except zlib.error as exc:
            raise SSF1Error(
                f"zlib decompression failed on chunk #{chunk_idx} (flag={flag}): {exc}"
            ) from exc

        if len(chunk_raw) != chunk_raw_len:
            raise SSF1Error(
                f"Chunk #{chunk_idx} decompressed length mismatch: header says {chunk_raw_len}, "
                f"actual {len(chunk_raw)}."
            )

        raw_chunks.append(chunk_raw)
        chunk_idx += 1

    if not raw_chunks:
        raise SSF1Error("SSF1 payload contains no compressed chunks.")

    raw_bytes = b"".join(raw_chunks)
    if len(raw_bytes) != raw_len_64:
        raise SSF1Error(
            f"Total decompressed JSON length mismatch: header says {raw_len_64}, "
            f"actual {len(raw_bytes)} across {len(raw_chunks)} chunk(s)."
        )

    try:
        json_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SSF1Error(f"UTF-8 decoding failed: {exc}") from exc

    detected_chunk_size = len(raw_chunks[0]) if len(raw_chunks) > 1 else DEFAULT_CHUNK_SIZE
    meta = SSF1Meta(
        flag=flag,
        raw_size=len(raw_bytes),
        compressed_size=total_comp_size,
        md5_hex=actual_md5,
        chunk_count=len(raw_chunks),
        chunk_size=detected_chunk_size,
    )
    return json_text, meta


def unpack_ssf1(data: bytes) -> tuple[dict[str, Any], SSF1Meta]:
    """Unpack SSF1 binary into a parsed JSON dict and SSF1Meta."""
    json_text, meta = unpack_ssf1_raw(data)
    try:
        parsed = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise SSF1Error(f"Invalid JSON inside CompleteSave: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SSF1Error("Root JSON element must be an object.")
    return parsed, meta


def pack_ssf1_bytes(
    raw_bytes: bytes,
    flag: int = 3,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> bytes:
    """Compress raw UTF-8 JSON bytes into 1+ zlib chunks and wrap in a valid SSF1 container."""
    effective_chunk_size = chunk_size if chunk_size > 0 else DEFAULT_CHUNK_SIZE
    body_parts: list[bytes] = []

    if not raw_bytes:
        comp = zlib.compress(b"")
        body_parts.append(struct.pack("<II", 0, len(comp)) + comp)
    else:
        for offset in range(0, len(raw_bytes), effective_chunk_size):
            part = raw_bytes[offset : offset + effective_chunk_size]
            comp = zlib.compress(part)
            body_parts.append(struct.pack("<II", len(part), len(comp)) + comp)

    body = b"".join(body_parts)
    md5_ascii = hashlib.md5(body).hexdigest().lower().encode("ascii")

    header = (
        SSF1_MAGIC
        + struct.pack("<QQ", len(body), len(raw_bytes))
        + md5_ascii
        + bytes([flag & 0xFF])
    )
    return header + body


def pack_ssf1_raw(
    json_text: str,
    flag: int = 3,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> bytes:
    """Validate UTF-8 JSON text and pack it into an SSF1 binary container."""
    try:
        parsed = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise SSF1Error(f"Invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise SSF1Error("Root JSON element must be an object.")

    compact_text = json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))
    return pack_ssf1_bytes(compact_text.encode("utf-8"), flag=flag, chunk_size=chunk_size)


def pack_ssf1(
    obj: dict[str, Any],
    flag: int = 3,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> bytes:
    """Serialize a Python dict into an SSF1 binary container."""
    compact_text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return pack_ssf1_raw(compact_text, flag=flag, chunk_size=chunk_size)


def load_save_file(path: Path) -> tuple[dict[str, Any], SSF1Meta]:
    """Load and unpack a CompleteSave file from disk."""
    data = path.read_bytes()
    return unpack_ssf1(data)


def write_atomic(path: Path, data: bytes) -> None:
    """Atomically write bytes to target path using a temporary file in the same directory."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".CompleteSave_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(tmp_path), str(path))
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def get_default_storage_root() -> Path:
    """Return %LOCALAPPDATA%\\Saber\\RoadCraftGame\\storage (covers Steam, Epic, etc.)."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "Saber" / "RoadCraftGame" / "storage"
    return Path.home() / "AppData" / "Local" / "Saber" / "RoadCraftGame" / "storage"


def get_default_steam_root() -> Path:
    return get_default_storage_root() / "steam" / "user"


def _build_slot_info(save_file: Path, platform: str, user_id: str, slot_name: str) -> SaveSlotInfo:
    stat = save_file.stat()
    info = SaveSlotInfo(
        path=save_file,
        steam_id=user_id,
        slot_name=slot_name,
        size_bytes=stat.st_size,
        mtime=datetime.fromtimestamp(stat.st_mtime),
        platform=platform,
    )
    try:
        parsed, _ = load_save_file(save_file)
        sv = parsed.get("SslValue", {})
        if isinstance(sv, dict):
            info.company_name = str(sv.get("companyName") or "")
            money = sv.get("money")
            xp = sv.get("xp")
            info.money = int(money) if isinstance(money, (int, float)) else None
            info.xp = int(xp) if isinstance(xp, (int, float)) else None
            info.last_level = str(sv.get("lastLoadedLevel") or "")
    except Exception as exc:
        info.error = str(exc)
    return info


def _scan_user_dir_root(user_root: Path, platform: str, seen: set[Path], slots: list[SaveSlotInfo]) -> None:
    if not user_root.is_dir():
        return
    for user_dir in sorted(user_root.iterdir()):
        if not user_dir.is_dir():
            continue
        save_dir = user_dir / "Main" / "save"
        if not save_dir.is_dir():
            continue
        for slot_dir in sorted(save_dir.iterdir()):
            if not slot_dir.is_dir():
                continue
            save_file = slot_dir / "CompleteSave"
            if not save_file.is_file():
                continue
            resolved = save_file.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            slots.append(_build_slot_info(save_file, platform=platform, user_id=user_dir.name, slot_name=slot_dir.name))


def find_steam_save_slots(steam_root: Path | None = None) -> list[SaveSlotInfo]:
    """Discover RoadCraft CompleteSave slots across Steam, Epic Games, and other storage subfolders.

    If `steam_root` is provided:
      - If it contains `<user_id>/Main/save/SLOT_*/CompleteSave`, scans it directly (backwards compatible).
      - Otherwise scans `<steam_root>/<platform>/user/<user_id>/Main/save/SLOT_*/CompleteSave`.
    If `steam_root` is None, scans `%LOCALAPPDATA%\\Saber\\RoadCraftGame\\storage\\*`.
    """
    slots: list[SaveSlotInfo] = []
    seen: set[Path] = set()

    if steam_root is not None:
        if not steam_root.exists():
            return slots
        # Direct user-folder layout (e.g. .../steam/user)
        _scan_user_dir_root(steam_root, platform="steam", seen=seen, slots=slots)
        if slots:
            return slots
        storage_root = steam_root
    else:
        storage_root = get_default_storage_root()
        if not storage_root.exists():
            return slots

    for platform_dir in sorted(storage_root.iterdir()):
        if not platform_dir.is_dir():
            continue
        platform_name = platform_dir.name.lower()
        user_root = platform_dir / "user"
        if user_root.is_dir():
            _scan_user_dir_root(user_root, platform=platform_name, seen=seen, slots=slots)
        else:
            _scan_user_dir_root(platform_dir, platform=platform_name, seen=seen, slots=slots)

    return slots


def _backup_subdir_for(save_path: Path, backup_root: Path) -> Path:
    """Build a stable backup folder outside the game's SLOT directory (safe for Steam/Epic Cloud)."""
    slot_name = save_path.parent.name or "custom"
    parts = list(save_path.parts)
    user_id = "manual"
    for idx, part in enumerate(parts):
        if part.lower() == "user" and idx + 1 < len(parts):
            user_id = parts[idx + 1]
            break
    safe_user = re.sub(r"[^a-zA-Z0-9_-]", "_", user_id)
    safe_slot = re.sub(r"[^a-zA-Z0-9_-]", "_", slot_name)
    return backup_root / safe_user / safe_slot


def create_backup(save_path: Path, backup_root: Path) -> Path:
    """Create a timestamped backup copy of CompleteSave outside the game's save directory."""
    if not save_path.is_file():
        raise FileNotFoundError(f"Save file not found: {save_path}")
    dest_dir = _backup_subdir_for(save_path, backup_root)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
    backup_path = dest_dir / f"CompleteSave_{stamp}.bak"
    shutil.copy2(save_path, backup_path)
    return backup_path


def list_backups(save_path: Path, backup_root: Path) -> list[Path]:
    """Return existing backups for the given save file, newest first."""
    dest_dir = _backup_subdir_for(save_path, backup_root)
    if not dest_dir.is_dir():
        return []
    return sorted(dest_dir.glob("CompleteSave_*.bak"), reverse=True)


def restore_backup(backup_path: Path, target_save_path: Path) -> None:
    """Validate that backup is a valid SSF1 file and atomically restore it."""
    data = backup_path.read_bytes()
    unpack_ssf1(data)
    write_atomic(target_save_path, data)


def is_game_running(exe_name: str = DEFAULT_EXE_NAME) -> bool:
    """Check whether the RoadCraft Windows process is currently running."""
    if os.name != "nt":
        return False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        result = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {exe_name}", "/NH"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=creationflags,
        )
        return exe_name.lower() in (result.stdout or "").lower()
    except Exception:
        return False


def load_labels(labels_path: Path) -> dict[str, Any]:
    """Load optional human-readable map and resource labels from labels.json."""
    default: dict[str, Any] = {
        "maps": {},
        "resources": {},
        "primary_resource_indices": [4, 5, 6, 7, 8],
    }
    if not labels_path.is_file():
        return default
    try:
        data = json.loads(labels_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "maps": data.get("maps", {}) if isinstance(data.get("maps"), dict) else {},
                "resources": data.get("resources", {}) if isinstance(data.get("resources"), dict) else {},
                "primary_resource_indices": (
                    data.get("primary_resource_indices", [4, 5, 6, 7, 8])
                    if isinstance(data.get("primary_resource_indices"), list)
                    else [4, 5, 6, 7, 8]
                ),
            }
    except Exception:
        pass
    return default


def _resolve_localized_entry(entry: Any, lang: str) -> str | None:
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        val = entry.get(lang) or entry.get("en") or entry.get("ru")
        if isinstance(val, str):
            return val
    return None


def format_map_label(map_id: str, labels: dict[str, Any], lang: str = "en") -> str:
    """Return a friendly map name using labels.json, with automatic fallback for any DLC/future maps."""
    maps_dict = labels.get("maps", {})
    if map_id in maps_dict:
        resolved = _resolve_localized_entry(maps_dict[map_id], lang)
        if resolved:
            return f"{resolved} ({map_id})"
    match = re.match(r"^rb_map_(\d+)_(.+)$", map_id)
    if match:
        num, slug = match.groups()
        pretty = slug.replace("_", " ").title()
        prefix = "Map" if lang == "en" else "Карта"
        return f"{prefix} {num}: {pretty} ({map_id})"
    # Generic pretty fallback for non-rb_map_* DLC IDs
    pretty_generic = re.sub(r"[_-]+", " ", map_id).strip().title()
    if pretty_generic and pretty_generic.lower() != map_id.lower():
        return f"{pretty_generic} ({map_id})"
    return map_id


def format_resource_label(index: int, labels: dict[str, Any], lang: str = "en") -> str:
    """Return a friendly resource slot label for a fobsResources array index."""
    res_dict = labels.get("resources", {})
    key = str(index)
    if key in res_dict:
        resolved = _resolve_localized_entry(res_dict[key], lang)
        if resolved:
            return f"[{index}] {resolved}"
    fallback = "Resource" if lang == "en" else "Ресурс"
    return f"[{index}] {fallback} #{index}"


def get_all_known_map_ids(save_obj: dict[str, Any]) -> list[str]:
    """Collect a stable, dynamically discovered list of all map IDs present in the save."""
    sv = save_obj.get("SslValue", {})
    if not isinstance(sv, dict):
        return []

    seen: set[str] = set()
    ordered: list[str] = []

    def add_key(k: Any) -> None:
        if isinstance(k, str) and k and k not in seen:
            seen.add(k)
            ordered.append(k)

    for section in (
        "recoveryCoins",
        "fobsResources",
        "levelsProgress",
        "levelsPurposes",
        "trucks",
        "buildings",
        "isMultiplayerSave",
    ):
        sec_val = sv.get(section)
        if isinstance(sec_val, dict):
            for k in sec_val.keys():
                add_key(k)

    for list_section in ("unlockedLevels", "completedLevels"):
        sec_val = sv.get(list_section)
        if isinstance(sec_val, list):
            for k in sec_val:
                add_key(k)

    last_loaded = sv.get("lastLoadedLevel")
    if isinstance(last_loaded, str) and last_loaded:
        add_key(last_loaded)

    def sort_key(map_id: str) -> tuple[int, str]:
        m = re.match(r"^rb_map_(\d+)_", map_id)
        return (int(m.group(1)), map_id) if m else (9999, map_id)

    return sorted(ordered, key=sort_key)
