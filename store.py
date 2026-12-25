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
import tempfile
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
THUMBS_DIR = APP_DATA_DIR / "thumbs"
THUMBS_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_RECORDINGS_DIR = (Path.home() / "VoiceInbox").resolve()
DEFAULT_VIDEO_DIR = (DEFAULT_RECORDINGS_DIR / "Video").resolve()
AUDIO_EXTS = {".ogg", ".opus", ".wav", ".m4a", ".mp3", ".aac", ".flac"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov"}
VALID_FORMATS = ("ogg", "m4a", "wav")
VALID_SPEEDS = (1.0, 1.5, 2.0)
VALID_VIDEO_PROFILES = ("ai_ui", "ai_fast", "ai_game")
VALID_VIDEO_BACKENDS = ("auto", "gfxcapture", "ddagrab", "gdigrab")
VALID_VIDEO_ENCODERS = ("auto", "h264_nvenc", "h264_qsv", "h264_amf", "libx264")
VALID_PILL_BEHAVIORS = ("on_record", "notch", "always")
VALID_PILL_POSITIONS = ("top_center", "bottom_right", "custom")
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FFMPEG_PATH = _find_tool("ffmpeg")
FFPROBE_PATH = _find_tool("ffprobe")

DEFAULT_PROMPT_TEMPLATE = (
    "Послушай это голосовое (сырое аудио) через read_file и ответь: {path}"
)
SHORT_PROMPT_TEMPLATE = "чекни последние ГС"
DEFAULT_VIDEO_PROMPT_TEMPLATE = (
    "Посмотри это видео (экран + звук) через read_file и ответь: {path}"
)
SHORT_VIDEO_PROMPT_TEMPLATE = "чекни последнее видео"

DEFAULT_SETTINGS: dict[str, Any] = {
    "device_name": "",
    "format": "ogg",
    "recordings_dir": str(DEFAULT_RECORDINGS_DIR),
    "prompt_template": DEFAULT_PROMPT_TEMPLATE,
    "hotkey": "Pause",
    "hotkey_mode": "toggle",  # toggle | hold
    "show_pill": True,
    "pill_behavior": "on_record",  # on_record | notch | always
    "pill_position": "top_center",  # top_center | bottom_right | custom
    "pill_pos": None,
    "auto_copy": True,
    "auto_paste": True,
    "auto_enter": False,
    "beep": True,
    "autostart": False,
    "auto_clean_days": 0,  # 0 = off
    "playback_speed": 1.0,
    "video_dir": "",  # empty -> <recordings_dir>/Video
    "video_hotkey": "F10",
    "video_region_hotkey": "Shift+F10",
    "video_profile": "ai_ui",  # ai_ui | ai_fast | ai_game
    "video_source": "cursor",  # cursor | monitor:<hmonitor> | region
    "video_backend": "auto",  # auto | gfxcapture | ddagrab | gdigrab
    "video_encoder": "auto",  # auto | h264_nvenc | h264_qsv | h264_amf | libx264
    "video_record_mic": True,
    "video_cursor": True,
    "video_prompt_template": DEFAULT_VIDEO_PROMPT_TEMPLATE,
}


def _safe_float(value: Any, default: float | None = None) -> float | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return v if math.isfinite(v) else default


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        if isinstance(value, float) and not math.isfinite(value):
            return default
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def format_duration(seconds: float | None) -> str:
    val = _safe_float(seconds)
    if val is None or val < 0:
        return "0:00"
    total = int(round(val))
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


_JSON_WRITE_LOCK = threading.Lock()


def _save_json(path: Path, data: Any) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    tmp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=str(path.parent),
            prefix=path.name + ".",
            suffix=".tmp",
            delete=False,
            mode="w",
            encoding="utf-8",
        ) as f:
            tmp_name = f.name
            f.write(payload)
            f.flush()
        with _JSON_WRITE_LOCK:
            last_err: OSError | None = None
            for attempt in range(8):
                try:
                    os.replace(tmp_name, path)
                    tmp_name = None
                    last_err = None
                    break
                except PermissionError as exc:
                    last_err = exc
                    time.sleep(0.005 * (attempt + 1))
                except OSError as exc:
                    if getattr(exc, "winerror", None) in (5, 32):
                        last_err = exc
                        time.sleep(0.005 * (attempt + 1))
                    else:
                        raise
            if last_err is not None:
                raise last_err
    except Exception:
        if tmp_name:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
        raise


def _normalize_settings(settings: dict[str, Any]) -> None:
    if settings.get("format") not in VALID_FORMATS:
        settings["format"] = "ogg"
    if settings["format"] in ("ogg", "m4a") and not FFMPEG_PATH:
        settings["format"] = "wav"
    if settings.get("hotkey_mode") not in ("toggle", "hold"):
        settings["hotkey_mode"] = "toggle"
    spd = settings.get("playback_speed")
    spd_val = _safe_float(spd)
    if spd_val is None or spd_val not in VALID_SPEEDS:
        settings["playback_speed"] = 1.0
    else:
        settings["playback_speed"] = spd_val
    settings["auto_clean_days"] = max(0, _safe_int(settings.get("auto_clean_days", 0), 0))
    if settings.get("video_profile") not in VALID_VIDEO_PROFILES:
        settings["video_profile"] = "ai_ui"
    if settings.get("video_backend") not in VALID_VIDEO_BACKENDS:
        settings["video_backend"] = "auto"
    if settings.get("video_encoder") not in VALID_VIDEO_ENCODERS:
        settings["video_encoder"] = "auto"
    if settings.get("pill_behavior") not in VALID_PILL_BEHAVIORS:
        settings["pill_behavior"] = "on_record"
    if settings.get("pill_position") not in VALID_PILL_POSITIONS:
        settings["pill_position"] = "top_center"


def _is_safe_filename(filename: str) -> bool:
    if not filename or filename in (".", ".."):
        return False
    if any(ch in filename for ch in ("/", "\\", ":", "\0")):
        return False
    return Path(filename).name == filename


class VoiceStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._removed_keys: dict[str, int] = {}
        raw = _load_json(SETTINGS_PATH, {})
        self.settings = dict(DEFAULT_SETTINGS)
        if isinstance(raw, dict):
            self.settings.update(raw)
        _normalize_settings(self.settings)
        meta = _load_json(META_PATH, {})
        self.meta: dict[str, dict[str, Any]] = meta if isinstance(meta, dict) else {}
        try:
            self.ensure_recordings_dir()
        except OSError:
            pass
        try:
            self.ensure_video_dir()
        except OSError:
            pass

    def ensure_recordings_dir(self) -> Path:
        raw = str(self.get("recordings_dir") or "").strip()
        p = Path(raw if raw else str(DEFAULT_RECORDINGS_DIR)).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    def ensure_video_dir(self) -> Path:
        raw = str(self.get("video_dir") or "").strip()
        if raw:
            p = Path(raw).expanduser().resolve()
        else:
            p = (self.ensure_recordings_dir() / "Video").resolve()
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
            _normalize_settings(self.settings)
            _save_json(SETTINGS_PATH, self.settings)
            return dict(self.settings)

    def format_prompt(self, path: str) -> str:
        tpl = str(self.get("prompt_template") or DEFAULT_PROMPT_TEMPLATE).strip()
        if not tpl:
            return DEFAULT_PROMPT_TEMPLATE.format(path=path)
        return tpl.replace("{path}", path)

    def format_video_prompt(self, path: str) -> str:
        tpl = str(self.get("video_prompt_template") or DEFAULT_VIDEO_PROMPT_TEMPLATE).strip()
        if not tpl:
            return DEFAULT_VIDEO_PROMPT_TEMPLATE.format(path=path)
        return tpl.replace("{path}", path)

    def upsert_meta(self, filename: str, **fields: Any) -> None:
        with self._lock:
            entry = dict(self.meta.get(filename, {}))
            entry.update(fields)
            self.meta[filename] = entry
            _save_json(META_PATH, self.meta)

    def remove_meta(self, filename: str) -> None:
        with self._lock:
            self._removed_keys[filename] = self._removed_keys.get(filename, 0) + 1
            if filename in self.meta:
                self.meta.pop(filename, None)
                _save_json(META_PATH, self.meta)

    def resolve_safe(self, filename: str) -> Path:
        if not _is_safe_filename(filename):
            raise ValueError("Некорректное имя файла")
        rec_dir = self.ensure_recordings_dir()
        target = (rec_dir / filename).resolve()
        if target.parent != rec_dir or not target.is_file():
            raise FileNotFoundError(filename)
        if target.suffix.lower() not in AUDIO_EXTS:
            raise ValueError("Неподдерживаемый формат")
        return target

    def resolve_safe_video(self, filename: str) -> Path:
        if not _is_safe_filename(filename):
            raise ValueError("Некорректное имя файла")
        vid_dir = self.ensure_video_dir()
        target = (vid_dir / filename).resolve()
        if target.parent != vid_dir or not target.is_file():
            raise FileNotFoundError(filename)
        if target.suffix.lower() not in VIDEO_EXTS:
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
                    val = _safe_float(res.stdout.strip())
                    if val is not None and val >= 0:
                        return val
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

    def video_folder_stats(self) -> tuple[int, int]:
        vid_dir = self.ensure_video_dir()
        count = 0
        total = 0
        for p in vid_dir.iterdir():
            if p.is_file() and p.suffix.lower() in VIDEO_EXTS:
                count += 1
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
        return count, total

    def _remove_thumb(self, thumb_raw: str) -> None:
        if not thumb_raw:
            return
        try:
            thumb_p = Path(thumb_raw).resolve()
            if thumb_p.parent == THUMBS_DIR.resolve() and thumb_p.is_file():
                thumb_p.unlink()
        except OSError:
            pass

    def cleanup_old(self, days: int | None = None) -> int:
        raw_days = self.get("auto_clean_days", 0) if days is None else days
        keep_days = _safe_int(raw_days, 0)
        if keep_days <= 0:
            return 0
        rec_dir = self.ensure_recordings_dir()
        vid_dir = self.ensure_video_dir()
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
        for p in list(vid_dir.iterdir()):
            if not (p.is_file() and p.suffix.lower() in VIDEO_EXTS):
                continue
            try:
                if p.stat().st_mtime < cutoff:
                    meta_key = f"video:{p.name}"
                    with self._lock:
                        entry = dict(self.meta.get(meta_key, {}))
                    p.unlink()
                    self._remove_thumb(str(entry.get("thumb_path", "") or ""))
                    self.remove_meta(meta_key)
                    removed += 1
            except OSError:
                pass
        return removed

    def _collect_sorted_files(self, folder: Path, exts: set[str], limit: int) -> list[tuple[Path, os.stat_result]]:
        safe_limit = max(0, _safe_int(limit, 80))
        if safe_limit == 0:
            return []
        entries: list[tuple[float, str, Path, os.stat_result]] = []
        for p in folder.iterdir():
            if not (p.is_file() and p.suffix.lower() in exts):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            entries.append((st.st_mtime, p.name, p, st))
        entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return [(item[2], item[3]) for item in entries[:safe_limit]]

    def _flush_dirty_durations(
        self,
        dirty_durations: dict[str, tuple[float, Path]],
        removed_snapshot: dict[str, int],
    ) -> None:
        if not dirty_durations:
            return
        with self._lock:
            wrote_any = False
            for k, (dur_val, file_path) in dirty_durations.items():
                if self._removed_keys.get(k, 0) != removed_snapshot.get(k, 0):
                    continue
                if not file_path.is_file():
                    continue
                cur = dict(self.meta.get(k, {}))
                if cur.get("duration_sec") is None:
                    cur["duration_sec"] = dur_val
                    self.meta[k] = cur
                    wrote_any = True
            if wrote_any:
                _save_json(META_PATH, self.meta)

    def list_recordings(self, limit: int = 80) -> list[dict[str, Any]]:
        safe_limit = max(0, _safe_int(limit, 80))
        if safe_limit == 0:
            return []
        rec_dir = self.ensure_recordings_dir()
        files = self._collect_sorted_files(rec_dir, AUDIO_EXTS, safe_limit)

        with self._lock:
            meta_copy = dict(self.meta)
            removed_snapshot = dict(self._removed_keys)
        items: list[dict[str, Any]] = []
        dirty_durations: dict[str, tuple[float, Path]] = {}
        for path, st in files:
            entry = meta_copy.get(path.name, {})
            if not isinstance(entry, dict):
                entry = {}
            dur = _safe_float(entry.get("duration_sec"))
            if dur is not None and dur < 0:
                dur = None
            if dur is None:
                probed = self._probe_duration(path)
                if probed is not None and math.isfinite(probed) and probed >= 0:
                    dur = probed
                    dirty_durations[path.name] = (round(dur, 2), path)
            peaks = entry.get("peaks")
            if not isinstance(peaks, list):
                peaks = []
            dt = datetime.fromtimestamp(st.st_mtime)
            items.append(
                {
                    "kind": "audio",
                    "filename": path.name,
                    "path": str(path),
                    "ext": path.suffix.lower().lstrip("."),
                    "size_bytes": st.st_size,
                    "size_label": format_size(st.st_size),
                    "duration_sec": round(dur, 2) if dur is not None else None,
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
        self._flush_dirty_durations(dirty_durations, removed_snapshot)
        return items

    def list_videos(self, limit: int = 80) -> list[dict[str, Any]]:
        safe_limit = max(0, _safe_int(limit, 80))
        if safe_limit == 0:
            return []
        vid_dir = self.ensure_video_dir()
        files = self._collect_sorted_files(vid_dir, VIDEO_EXTS, safe_limit)

        with self._lock:
            meta_copy = dict(self.meta)
            removed_snapshot = dict(self._removed_keys)
        items: list[dict[str, Any]] = []
        dirty_durations: dict[str, tuple[float, Path]] = {}
        for path, st in files:
            meta_key = f"video:{path.name}"
            entry = meta_copy.get(meta_key, {})
            if not isinstance(entry, dict):
                entry = {}
            dur = _safe_float(entry.get("duration_sec"))
            if dur is not None and dur < 0:
                dur = None
            if dur is None:
                probed = self._probe_duration(path)
                if probed is not None and math.isfinite(probed) and probed >= 0:
                    dur = probed
                    dirty_durations[meta_key] = (round(dur, 2), path)
            thumb_path = str(entry.get("thumb_path", "") or "")
            if thumb_path and not Path(thumb_path).is_file():
                thumb_path = ""
            dt = datetime.fromtimestamp(st.st_mtime)
            fps_raw = entry.get("fps")
            fps_val: int | float = 0
            if isinstance(fps_raw, int) and not isinstance(fps_raw, bool):
                fps_val = fps_raw
            elif isinstance(fps_raw, float) and math.isfinite(fps_raw):
                fps_val = fps_raw
            items.append(
                {
                    "kind": "video",
                    "filename": path.name,
                    "path": str(path),
                    "ext": path.suffix.lower().lstrip("."),
                    "size_bytes": st.st_size,
                    "size_label": format_size(st.st_size),
                    "duration_sec": round(dur, 2) if dur is not None else None,
                    "duration_label": format_duration(dur),
                    "created_ts": st.st_mtime,
                    "created_label": human_date_label(dt),
                    "date_short": dt.strftime("%d.%m"),
                    "time_label": dt.strftime("%H:%M"),
                    "note": str(entry.get("note", "")),
                    "copied": bool(entry.get("copied", False)),
                    "device": str(entry.get("device", "")),
                    "width": _safe_int(entry.get("width"), 0),
                    "height": _safe_int(entry.get("height"), 0),
                    "fps": fps_val,
                    "encoder": str(entry.get("encoder", "")),
                    "backend": str(entry.get("backend", "")),
                    "has_audio": bool(entry.get("has_audio", False)),
                    "thumb_path": thumb_path,
                }
            )
        self._flush_dirty_durations(dirty_durations, removed_snapshot)
        return items
