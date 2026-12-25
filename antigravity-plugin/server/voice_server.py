#!/usr/bin/env python3
"""Minimal read-only MCP helper to list recent raw voice memos in VoiceInbox."""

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
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FFPROBE_PATH = shutil.which("ffprobe")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="VoiceInbox MCP helper")
    parser.add_argument("--data-dir", default="", help="App data dir (for reading settings)")
    parser.add_argument("--recordings-dir", default="", help="Override recordings folder")
    return parser.parse_args()


ARGS = parse_args()
APP_SETTINGS_PATH = Path.home() / "AppData" / "Local" / "VoiceMemo" / "settings.json"


def _recordings_dir() -> Path:
    if ARGS.recordings_dir:
        return Path(ARGS.recordings_dir).expanduser().resolve()
    try:
        if APP_SETTINGS_PATH.exists():
            data = json.loads(APP_SETTINGS_PATH.read_text(encoding="utf-8"))
            if data.get("recordings_dir"):
                return Path(data["recordings_dir"]).expanduser().resolve()
    except Exception:
        pass
    return (Path.home() / "VoiceInbox").resolve()


def _format_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0 or math.isnan(seconds):
        return "0:00"
    total = int(round(seconds))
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
                return float(res.stdout.strip())
        except Exception:
            pass
    return None


def _load_meta(rec_dir: Path) -> dict[str, Any]:
    meta_file = Path.home() / "AppData" / "Local" / "VoiceMemo" / "meta.json"
    try:
        if meta_file.exists():
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


mcp = FastMCP("voice-memo", instructions="Lists recent raw voice memos in VoiceInbox.")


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
    rec_dir = _recordings_dir()
    if not rec_dir.exists():
        return f"Папка {rec_dir} ещё не создана (записей нет)."
    files = [
        p for p in rec_dir.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS
    ]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    files = files[: max(1, min(int(limit), 30))]
    if not files:
        return f"В папке {rec_dir} пока нет аудиофайлов."

    meta = _load_meta(rec_dir)
    lines = [f"Свежие голосовые в {rec_dir}:"]
    for i, path in enumerate(files, 1):
        st = path.stat()
        entry = meta.get(path.name, {}) if isinstance(meta.get(path.name), dict) else {}
        dur = entry.get("duration_sec")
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


if __name__ == "__main__":
    mcp.run(transport="stdio")
