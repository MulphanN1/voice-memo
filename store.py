"""Persistent settings, metadata, waveform cache, and VoiceInbox helpers for Studio Deck."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

import soundfile as sf

APP_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)


def _find_tool(name: str) -> str | None:
    local = APP_ROOT / f"{name}.exe"
    if local.is_file():
        return str(local)
    return shutil.which(name)


APP_DATA_DIR = (
    Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "VoiceMemo"
)
APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
SETTINGS_PATH = APP_DATA_DIR / "settings.json"
META_PATH = APP_DATA_DIR / "meta.json"
TMP_DIR = APP_DATA_DIR / "tmp"
TMP_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_RECORDINGS_DIR = (Path.home() / "VoiceInbox").resolve()
AUDIO_EXTS = {".ogg", ".opus", ".wav", ".m4a", ".mp3", ".aac", ".flac"}
VALID_FORMATS = ("ogg", "m4a", "wav")
VALID_SPEEDS = (1.0, 1.5, 2.0)
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FFMPEG_PATH = _find_tool("ffmpeg")
FFPROBE_PATH = _find_tool("ffprobe")

DEFAULT_PROMPT_TEMPLATE = (
    "Послушай это голосовое (сырое аудио) через read_file и ответь: {path}"
)
SHORT_PROMPT_TEMPLATE = "чекни последние ГС"

DEFAULT_SETTINGS: dict[str, Any] = {
    "device_name": "",
    "format": "ogg",
    "recordings_dir": str(DEFAULT_RECORDINGS_DIR),
    "prompt_template": DEFAULT_PROMPT_TEMPLATE,
    "hotkey": "Pause",
    "hotkey_mode": "toggle",  # toggle | hold
    "show_pill": True,
    "pill_pos": None,
    "auto_copy": True,
    "auto_paste": True,
    "auto_enter": False,
    "beep": True,
    "autostart": False,
    "auto_clean_days": 0,  # 0 = off
    "playback_speed": 1.0,
}


def format_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0 or math.isnan(seconds):
        return "0:00"
    total = int(round(seconds))
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins}:{secs:02d}"


def format_timer(seconds: float) -> str:
    safe = max(0.0, float(seconds))
    tenths = int(safe * 10) % 10
    total_sec = int(safe)
    mins, secs = divmod(total_sec, 60)
    return f"{mins:02d}:{secs:02d}.{tenths}"


def format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} Б"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.0f} КБ"
    return f"{num_bytes / (1024 * 1024):.1f} МБ"


def human_date_label(dt: datetime) -> str:
    now = datetime.now()
    today = now.date()
    d = dt.date()
    hm = dt.strftime("%H:%M")
    if d == today:
        return f"Сегодня {hm}"
    if d == today - timedelta(days=1):
        return f"Вчера {hm}"
    return f"{dt.strftime('%d.%m')} · {hm}"


def _load_json(path: Path, default: Any) -> Any:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return default


def _save_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class VoiceStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        raw = _load_json(SETTINGS_PATH, {})
        self.settings = dict(DEFAULT_SETTINGS)
        if isinstance(raw, dict):
            self.settings.update(raw)
        if self.settings.get("format") not in VALID_FORMATS:
            self.settings["format"] = "ogg"
        if self.settings["format"] in ("ogg", "m4a") and not FFMPEG_PATH:
            self.settings["format"] = "wav"
        if self.settings.get("hotkey_mode") not in ("toggle", "hold"):
            self.settings["hotkey_mode"] = "toggle"
        if self.settings.get("playback_speed") not in VALID_SPEEDS:
            self.settings["playback_speed"] = 1.0
        meta = _load_json(META_PATH, {})
        self.meta: dict[str, dict[str, Any]] = meta if isinstance(meta, dict) else {}
        self.ensure_recordings_dir()

    def ensure_recordings_dir(self) -> Path:
        p = (
            Path(self.settings.get("recordings_dir") or str(DEFAULT_RECORDINGS_DIR))
            .expanduser()
            .resolve()
        )
        p.mkdir(parents=True, exist_ok=True)
        return p

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self.settings.get(key, default)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.settings)

    def update(self, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            for k, v in kwargs.items():
                self.settings[k] = v
            if self.settings.get("format") in ("ogg", "m4a") and not FFMPEG_PATH:
                self.settings["format"] = "wav"
            _save_json(SETTINGS_PATH, self.settings)
            return dict(self.settings)

    def format_prompt(self, path: str) -> str:
        tpl = str(self.get("prompt_template") or DEFAULT_PROMPT_TEMPLATE).strip()
        if not tpl:
            return DEFAULT_PROMPT_TEMPLATE.format(path=path)
        return tpl.replace("{path}", path)

    def upsert_meta(self, filename: str, **fields: Any) -> None:
        with self._lock:
            entry = dict(self.meta.get(filename, {}))
            entry.update(fields)
            self.meta[filename] = entry
            _save_json(META_PATH, self.meta)

    def remove_meta(self, filename: str) -> None:
        with self._lock:
            if filename in self.meta:
                self.meta.pop(filename, None)
                _save_json(META_PATH, self.meta)

    def resolve_safe(self, filename: str) -> Path:
        if not filename or any(sep in filename for sep in ("/", "\\", "..")):
            raise ValueError("Некорректное имя файла")
        rec_dir = self.ensure_recordings_dir()
        target = (rec_dir / filename).resolve()
        if target.parent != rec_dir or not target.is_file():
            raise FileNotFoundError(filename)
        if target.suffix.lower() not in AUDIO_EXTS:
            raise ValueError("Неподдерживаемый формат")
        return target

    def _probe_duration(self, path: Path) -> float | None:
        if path.suffix.lower() == ".wav":
            try:
                info = sf.info(str(path))
                if info.samplerate > 0:
                    return float(info.frames) / float(info.samplerate)
            except Exception:
                pass
        if FFPROBE_PATH:
            try:
                res = subprocess.run(
                    [
                        FFPROBE_PATH,
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration",
                        "-of",
                        "default=noprint_wrappers=1:nokey=1",
                        str(path),
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=4,
                    creationflags=CREATE_NO_WINDOW,
                )
                if res.returncode == 0 and res.stdout.strip():
                    return float(res.stdout.strip())
            except Exception:
                pass
        return None

    def folder_stats(self) -> tuple[int, int]:
        rec_dir = self.ensure_recordings_dir()
        count = 0
        total = 0
        for p in rec_dir.iterdir():
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
                count += 1
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
        return count, total

    def cleanup_old(self, days: int | None = None) -> int:
        keep_days = int(self.get("auto_clean_days", 0) if days is None else days)
        if keep_days <= 0:
            return 0
        rec_dir = self.ensure_recordings_dir()
        cutoff = time.time() - keep_days * 86400
        removed = 0
        for p in list(rec_dir.iterdir()):
            if not (p.is_file() and p.suffix.lower() in AUDIO_EXTS):
                continue
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
                    self.remove_meta(p.name)
                    removed += 1
            except OSError:
                pass
        return removed

    def list_recordings(self, limit: int = 80) -> list[dict[str, Any]]:
        rec_dir = self.ensure_recordings_dir()
        files = [p for p in rec_dir.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        files = files[:limit]

        with self._lock:
            meta_copy = dict(self.meta)
        items: list[dict[str, Any]] = []
        dirty = False
        for path in files:
            st = path.stat()
            entry = dict(meta_copy.get(path.name, {}))
            dur = entry.get("duration_sec")
            if dur is None:
                dur = self._probe_duration(path)
                if dur is not None:
                    entry["duration_sec"] = round(dur, 2)
                    meta_copy[path.name] = entry
                    dirty = True
            peaks = entry.get("peaks")
            if not isinstance(peaks, list):
                peaks = []
            dt = datetime.fromtimestamp(st.st_mtime)
            items.append(
                {
                    "filename": path.name,
                    "path": str(path),
                    "ext": path.suffix.lower().lstrip("."),
                    "size_bytes": st.st_size,
                    "size_label": format_size(st.st_size),
                    "duration_sec": round(float(dur), 2) if dur is not None else None,
                    "duration_label": format_duration(dur),
                    "created_ts": st.st_mtime,
                    "created_label": human_date_label(dt),
                    "date_short": dt.strftime("%d.%m"),
                    "time_label": dt.strftime("%H:%M"),
                    "note": str(entry.get("note", "")),
                    "copied": bool(entry.get("copied", False)),
                    "device": str(entry.get("device", "")),
                    "peaks": peaks,
                }
            )
        if dirty:
            with self._lock:
                for k, v in meta_copy.items():
                    if k not in self.meta or "duration_sec" not in self.meta[k]:
                        self.meta[k] = v
                _save_json(META_PATH, self.meta)
        return items
