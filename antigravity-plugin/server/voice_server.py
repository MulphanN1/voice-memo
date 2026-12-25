#!/usr/bin/env python3
"""Minimal read-only MCP helper to list recent raw voice memos and screen recordings in VoiceInbox."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import shutil
import subprocess
from typing import Any

import soundfile as sf
from mcp.server.fastmcp import FastMCP

AUDIO_EXTS = {".ogg", ".opus", ".wav", ".m4a", ".mp3", ".aac", ".flac"}
VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov"}
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FFPROBE_PATH = shutil.which("ffprobe")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="VoiceInbox MCP helper")
    parser.add_argument("--data-dir", default="", help="App data dir (for reading settings)")
    parser.add_argument("--recordings-dir", default="", help="Override recordings folder")
    return parser.parse_args()


ARGS = parse_args()
_APP_DATA_DIR = (
    Path(ARGS.data_dir).expanduser().resolve()
    if ARGS.data_dir
    else Path.home() / "AppData" / "Local" / "VoiceMemo"
)
APP_SETTINGS_PATH = _APP_DATA_DIR / "settings.json"


def _load_settings() -> dict[str, Any]:
    try:
        if APP_SETTINGS_PATH.exists():
            data = json.loads(APP_SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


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


def _recordings_dir() -> Path:
    if ARGS.recordings_dir:
        return Path(ARGS.recordings_dir).expanduser().resolve()
    data = _load_settings()
    raw = str(data.get("recordings_dir") or "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / "VoiceInbox").resolve()


def _video_dir() -> Path:
    data = _load_settings()
    raw = str(data.get("video_dir") or "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (_recordings_dir() / "Video").resolve()


def _format_duration(seconds: float | None) -> str:
    val = _safe_float(seconds)
    if val is None or val < 0:
        return "0:00"
    total = int(round(val))
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    return f"{hours}:{mins:02d}:{secs:02d}" if hours else f"{mins}:{secs:02d}"


def _format_size(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} Б"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.0f} КБ"
    return f"{num_bytes / (1024 * 1024):.1f} МБ"


def _probe_duration(path: Path) -> float | None:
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


def _load_meta() -> dict[str, Any]:
    meta_file = _APP_DATA_DIR / "meta.json"
    try:
        if meta_file.exists():
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _collect_recent_files(folder: Path, exts: set[str], limit: int) -> list[tuple[Path, Any]]:
    entries: list[tuple[float, str, Path, Any]] = []
    for p in folder.iterdir():
        if not (p.is_file() and p.suffix.lower() in exts):
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        entries.append((st.st_mtime, p.name, p, st))
    entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [(item[2], item[3]) for item in entries[:limit]]


mcp = FastMCP(
    "voice-memo",
    instructions="Lists recent raw voice memos and screen recordings in VoiceInbox.",
)


@mcp.tool(
    name="voice_list_recent",
    title="Последние ГС",
    description=(
        "Возвращает список самых свежих голосовых сообщений из папки VoiceInbox "
        "(используй, когда пользователь пишет «чекни последние ГС» или просит послушать голосовое). "
        "После получения пути вызови read_file, чтобы услышать сырое аудио."
    ),
)
def voice_list_recent(limit: int = 5) -> str:
    safe_limit = max(0, min(_safe_int(limit, 5), 30))
    rec_dir = _recordings_dir()
    if safe_limit == 0:
        return f"Лимит 0 — список пуст ({rec_dir})."
    if not rec_dir.exists():
        return f"Папка {rec_dir} ещё не создана (записей нет)."
    files = _collect_recent_files(rec_dir, AUDIO_EXTS, safe_limit)
    if not files:
        return f"В папке {rec_dir} пока нет аудиофайлов."

    meta = _load_meta()
    lines = [f"Свежие голосовые в {rec_dir}:"]
    for i, (path, st) in enumerate(files, 1):
        entry = meta.get(path.name, {}) if isinstance(meta.get(path.name), dict) else {}
        dur = _safe_float(entry.get("duration_sec"))
        if dur is not None and dur < 0:
            dur = None
        if dur is None:
            dur = _probe_duration(path)
        dt = datetime.fromtimestamp(st.st_mtime).strftime("%d.%m %H:%M:%S")
        note = f" · «{entry['note']}»" if entry.get("note") else ""
        lines.append(
            f"{i}. {path.name} ({_format_duration(dur)}, {_format_size(st.st_size)}, {dt}){note}\n"
            f"   {path}"
        )
    lines.append("Вызови read_file по нужному абсолютному пути, чтобы прослушать сырое аудио.")
    return "\n".join(lines)


@mcp.tool(
    name="video_list_recent",
    title="Последние видео",
    description=(
        "Возвращает список самых свежих записей экрана из папки VoiceInbox\\Video "
        "(используй, когда пользователь пишет «чекни последнее видео» или просит посмотреть запись экрана). "
        "После получения пути вызови read_file, чтобы посмотреть видео (кадры + звук)."
    ),
)
def video_list_recent(limit: int = 5) -> str:
    safe_limit = max(0, min(_safe_int(limit, 5), 30))
    vid_dir = _video_dir()
    if safe_limit == 0:
        return f"Лимит 0 — список пуст ({vid_dir})."
    if not vid_dir.exists():
        return f"Папка {vid_dir} ещё не создана (видеозаписей нет)."
    files = _collect_recent_files(vid_dir, VIDEO_EXTS, safe_limit)
    if not files:
        return f"В папке {vid_dir} пока нет видеофайлов."

    meta = _load_meta()
    lines = [f"Свежие видео в {vid_dir}:"]
    for i, (path, st) in enumerate(files, 1):
        raw_entry = meta.get(f"video:{path.name}", {})
        entry = raw_entry if isinstance(raw_entry, dict) else {}
        dur = _safe_float(entry.get("duration_sec"))
        if dur is not None and dur < 0:
            dur = None
        if dur is None:
            dur = _probe_duration(path)
        parts = [_format_duration(dur)]
        w = _safe_int(entry.get("width"), 0)
        h = _safe_int(entry.get("height"), 0)
        if w > 0 and h > 0:
            parts.append(f"{w}x{h}")
        parts.append(_format_size(st.st_size))
        parts.append(datetime.fromtimestamp(st.st_mtime).strftime("%d.%m %H:%M:%S"))
        note = f" · «{entry['note']}»" if entry.get("note") else ""
        lines.append(f"{i}. {path.name} ({', '.join(parts)}){note}\n   {path}")
    lines.append(
        "Вызови read_file по нужному абсолютному пути, чтобы посмотреть видео (экран + звук)."
    )
    return "\n".join(lines)


if __name__ == "__main__":
    mcp.run(transport="stdio")
