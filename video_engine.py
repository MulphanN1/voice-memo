"""Zero-drift Windows screen + WASAPI microphone recording engine for Voice Memo."""

from __future__ import annotations

from collections import deque
import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
from datetime import datetime
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from typing import Any, Callable

import numpy as np
import sounddevice as sd
import soundfile as sf

from audio_engine import LEVEL_BARS, _PA_LOCK, _com_init, dbfs_to_norm, resolve_device
from store import (
    CREATE_NO_WINDOW,
    FFMPEG_PATH,
    FFPROBE_PATH,
    THUMBS_DIR,
    TMP_DIR,
    VoiceStore,
    format_duration,
    format_size,
    human_date_label,
)

MAX_VIDEO_SEC = 15 * 60
DEFAULT_VIDEO_PROFILE = "ai_ui"
BACKEND_PRIORITY = ("ddagrab", "gdigrab", "gfxcapture")
ENCODER_PRIORITY = ("h264_nvenc", "h264_qsv", "h264_amf", "libx264")

VIDEO_PROFILES: dict[str, dict[str, Any]] = {
    "ai_ui": {
        "label": "ИИ: интерфейс и код",
        "long_edge": 1920,
        "short_edge": 1080,
        "fps": 12,
        "cq": 28,
        "audio_kbps": 96,
        "mono": True,
        "hint": "1080p · 12 fps · чёткий текст и звук",
    },
    "ai_fast": {
        "label": "ИИ: эконом",
        "long_edge": 1280,
        "short_edge": 720,
        "fps": 8,
        "cq": 30,
        "audio_kbps": 64,
        "mono": True,
        "hint": "720p · 8 fps · минимум веса",
    },
    "ai_game": {
        "label": "ИИ: игры / экшен",
        "long_edge": 1280,
        "short_edge": 720,
        "fps": 30,
        "cq": 26,
        "audio_kbps": 128,
        "mono": True,
        "hint": "720p · 30 fps · плавный геймплей",
    },
}

_MONITORINFOF_PRIMARY = 0x00000001
_ENUM_CURRENT_SETTINGS = 0xFFFFFFFF
_DMDO_TO_DEGREES = {0: 0, 1: 90, 2: 180, 3: 270}
_DISPLAY_NUM_RE = re.compile(r"(\d+)$")
_SHOWINFO_RE = re.compile(r"\bn:\s*(\d+)\b.*?\bpts_time:\s*([+-]?\d+(?:\.\d+)?)")
_FILTER_NAME_RE = re.compile(r"\b(gfxcapture|ddagrab)\b")
_DEVICE_NAME_RE = re.compile(r"\b(gdigrab)\b")
_ENCODER_NAME_RE = re.compile(r"\b(h264_nvenc|h264_qsv|h264_amf|libx264)\b")

_CAPS_LOCK = threading.Lock()
_CAPS_CACHE: dict[str, Any] | None = None


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


class _DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmPositionX", wintypes.LONG),
        ("dmPositionY", wintypes.LONG),
        ("dmDisplayOrientation", wintypes.DWORD),
        ("dmDisplayFixedOutput", wintypes.DWORD),
        ("dmColor", ctypes.c_short),
        ("dmDuplex", ctypes.c_short),
        ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short),
        ("dmCollate", ctypes.c_short),
        ("dmFormName", wintypes.WCHAR * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD),
        ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD),
        ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD),
        ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD),
        ("dmPanningHeight", wintypes.DWORD),
    ]


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _DXGI_OUTPUT_DESC(ctypes.Structure):
    _fields_ = [
        ("DeviceName", wintypes.WCHAR * 32),
        ("DesktopCoordinates", _RECT),
        ("AttachedToDesktop", wintypes.BOOL),
        ("Rotation", ctypes.c_int),
        ("Monitor", wintypes.HMONITOR),
    ]


_IID_IDXGIFactory1 = _GUID(
    0x770AAE78,
    0xF26F,
    0x4DBA,
    (ctypes.c_ubyte * 8)(0xA8, 0x29, 0x25, 0x3C, 0x83, 0xD1, 0xB3, 0x87),
)


class _POINT(ctypes.Structure):
    _fields_ = [
        ("x", wintypes.LONG),
        ("y", wintypes.LONG),
    ]


def _query_display_orientation(device: str) -> int:
    """Return display orientation in degrees (0, 90, 180, 270) via EnumDisplaySettingsW."""
    if sys.platform != "win32" or not device:
        return 0
    try:
        dm = _DEVMODEW()
        dm.dmSize = ctypes.sizeof(_DEVMODEW)
        ok = ctypes.windll.user32.EnumDisplaySettingsW(
            str(device),
            wintypes.DWORD(_ENUM_CURRENT_SETTINGS),
            ctypes.byref(dm),
        )
        if not ok:
            return 0
        return _DMDO_TO_DEGREES.get(int(dm.dmDisplayOrientation), 0)
    except Exception:
        return 0


def _even_floor(val: int, minimum: int = 2) -> int:
    return max(minimum, (int(val) // 2) * 2)


def _clamp_crop_margins(
    mon_w: int,
    mon_h: int,
    crop_l: int,
    crop_t: int,
    crop_r: int,
    crop_b: int,
) -> tuple[int, int, int, int]:
    """Clamp edge crop margins so cropped area stays inside monitor and >=16 even."""
    mw = max(16, (int(mon_w) // 2) * 2)
    mh = max(16, (int(mon_h) // 2) * 2)
    l = max(0, min(int(crop_l), mw - 16))
    t = max(0, min(int(crop_t), mh - 16))
    r = max(0, min(int(crop_r), mw - 16 - l))
    b = max(0, min(int(crop_b), mh - 16 - t))

    cw = max(16, ((int(mon_w) - l - r) // 2) * 2)
    ch = max(16, ((int(mon_h) - t - b) // 2) * 2)
    if l + cw > int(mon_w):
        l = max(0, int(mon_w) - cw)
    if t + ch > int(mon_h):
        t = max(0, int(mon_h) - ch)
    r = max(0, int(mon_w) - l - cw)
    b = max(0, int(mon_h) - t - ch)
    return l, t, r, b


def list_monitors() -> list[dict[str, Any]]:
    """Enumerate active Windows monitors via EnumDisplayMonitors."""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    found: list[dict[str, Any]] = []

    enum_proc_t = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(_RECT),
        wintypes.LPARAM,
    )

    def _cb(hmon: int, _hdc: int, _lprect: Any, _lparam: int) -> bool:
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if not user32.GetMonitorInfoW(wintypes.HMONITOR(hmon), ctypes.byref(info)):
            return True
        rc = info.rcMonitor
        left = int(rc.left)
        top = int(rc.top)
        width = int(rc.right - rc.left)
        height = int(rc.bottom - rc.top)
        if width <= 0 or height <= 0:
            return True
        device = str(info.szDevice or "").strip()
        primary = bool(info.dwFlags & _MONITORINFOF_PRIMARY)
        m = _DISPLAY_NUM_RE.search(device)
        idx = int(m.group(1)) if m else len(found) + 1
        found.append(
            {
                "hmonitor": int(hmon),
                "device": device,
                "primary": primary,
                "left": left,
                "top": top,
                "width": width,
                "height": height,
                "index": idx,
                "orientation": _query_display_orientation(device),
            }
        )
        return True

    cb = enum_proc_t(_cb)
    user32.EnumDisplayMonitors(0, None, cb, 0)

    found.sort(key=lambda d: (0 if d["primary"] else 1, d["index"], d["left"], d["top"]))
    for mon in found:
        suffix = " (осн.)" if mon["primary"] else ""
        mon["label"] = f"Монитор {mon['index']} · {mon['width']}×{mon['height']}{suffix}"
    return found


def monitor_under_cursor(monitors: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Return the monitor containing the mouse cursor, falling back to primary."""
    mons = list_monitors() if monitors is None else list(monitors)
    if not mons:
        raise RuntimeError("В системе не найден ни один монитор")
    if sys.platform == "win32":
        pt = _POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            cx, cy = int(pt.x), int(pt.y)
            for mon in mons:
                if (
                    mon["left"] <= cx < mon["left"] + mon["width"]
                    and mon["top"] <= cy < mon["top"] + mon["height"]
                ):
                    return mon
    for mon in mons:
        if mon.get("primary"):
            return mon
    return mons[0]


def choose_monitor_for_region(
    region: tuple[int, int, int, int],
    monitors: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any] | None, tuple[int, int, int, int] | None, bool]:
    """Pick best monitor for virtual-desktop region (x, y, w, h).

    Returns (monitor, local_crop_ltrb_clamped, spans_multiple), where
    local_crop_ltrb_clamped is (crop_left, crop_top, crop_right, crop_bottom)
    edge margins relative to the chosen monitor (clamped >= 0, even cropped
    width/height >= 16), matching gfxcapture crop_* options.
    """
    mons = list_monitors() if monitors is None else list(monitors)
    if not mons:
        return None, None, False
    rx0, ry0, rw, rh = (int(region[0]), int(region[1]), int(region[2]), int(region[3]))
    if rw <= 0 or rh <= 0:
        return None, None, False
    rx1 = rx0 + rw
    ry1 = ry0 + rh
    total_area = float(rw * rh)

    best_mon: dict[str, Any] | None = None
    best_overlap: tuple[int, int, int, int] | None = None
    best_area = 0.0
    overlapping_count = 0

    for mon in mons:
        ml = int(mon["left"])
        mt = int(mon["top"])
        mr = ml + int(mon["width"])
        mb = mt + int(mon["height"])
        ox0 = max(rx0, ml)
        oy0 = max(ry0, mt)
        ox1 = min(rx1, mr)
        oy1 = min(ry1, mb)
        if ox1 > ox0 and oy1 > oy0:
            overlapping_count += 1
            area = float((ox1 - ox0) * (oy1 - oy0))
            if area > best_area:
                best_area = area
                best_mon = mon
                best_overlap = (ox0, oy0, ox1, oy1)

    if best_mon is None or best_overlap is None:
        return None, None, False

    spans_multiple = overlapping_count >= 2

    ml = int(best_mon["left"])
    mt = int(best_mon["top"])
    mw = int(best_mon["width"])
    mh = int(best_mon["height"])
    ox0, oy0, ox1, oy1 = best_overlap
    crop_ltrb = _clamp_crop_margins(
        mw,
        mh,
        ox0 - ml,
        oy0 - mt,
        (ml + mw) - ox1,
        (mt + mh) - oy1,
    )
    return best_mon, crop_ltrb, spans_multiple


def compute_scaled_size(src_w: int, src_h: int, profile: dict[str, Any]) -> tuple[int, int]:
    """Scale preserving aspect ratio for both landscape and portrait, no upscale, even >=2."""
    sw = max(2, int(src_w))
    sh = max(2, int(src_h))
    long_edge = max(2, int(profile.get("long_edge", 1920)))
    short_edge = max(2, int(profile.get("short_edge", 1080)))
    if sw >= sh:
        max_w, max_h = long_edge, short_edge
    else:
        max_w, max_h = short_edge, long_edge

    scale = min(1.0, float(max_w) / float(sw), float(max_h) / float(sh))
    out_w = _even_floor(int(round(sw * scale)))
    out_h = _even_floor(int(round(sh * scale)))
    out_w = min(out_w, _even_floor(sw), _even_floor(max_w))
    out_h = min(out_h, _even_floor(sh), _even_floor(max_h))
    return max(2, out_w), max(2, out_h)


def _encoder_args(encoder: str, cq: int, gop: int) -> list[str]:
    q = max(0, min(51, int(cq)))
    g = max(1, int(gop))
    if encoder == "h264_nvenc":
        return [
            "-c:v", "h264_nvenc",
            "-preset", "p4",
            "-tune", "ll",
            "-rc", "constqp",
            "-qp", str(q),
            "-bf", "0",
            "-rc-lookahead", "0",
            "-g", str(g),
        ]
    if encoder == "h264_qsv":
        return [
            "-c:v", "h264_qsv",
            "-global_quality", str(q),
            "-bf", "0",
            "-look_ahead", "0",
            "-g", str(g),
        ]
    if encoder == "h264_amf":
        return [
            "-c:v", "h264_amf",
            "-rc", "cqp",
            "-qp_i", str(q),
            "-qp_p", str(q),
            "-bf", "0",
            "-g", str(g),
        ]
    return [
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-tune", "zerolatency",
        "-crf", str(q),
        "-bf", "0",
        "-g", str(g),
    ]


def _run_quick(cmd: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return None


def _probe_encoder(ffmpeg_path: str, encoder: str) -> bool:
    cmd = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=256x256:r=12",
        "-frames:v",
        "1",
        *_encoder_args(encoder, 28, 24),
        "-pix_fmt",
        "yuv420p",
        "-f",
        "null",
        "-",
    ]
    res = _run_quick(cmd, timeout=6.0)
    return bool(res is not None and res.returncode == 0)


def _clone_caps(caps: dict[str, Any]) -> dict[str, Any]:
    return {
        "ffmpeg": caps["ffmpeg"],
        "ffprobe": caps["ffprobe"],
        "backends": list(caps["backends"]),
        "encoders": list(caps["encoders"]),
        "preferred_backend": caps["preferred_backend"],
        "preferred_encoder": caps["preferred_encoder"],
    }


def detect_capabilities(force_refresh: bool = False) -> dict[str, Any]:
    """Probe available ffmpeg capture backends and working H.264 encoders (cached)."""
    global _CAPS_CACHE
    with _CAPS_LOCK:
        if _CAPS_CACHE is not None and not force_refresh:
            return _clone_caps(_CAPS_CACHE)

        ffmpeg_path = FFMPEG_PATH or shutil.which("ffmpeg")
        ffprobe_path = FFPROBE_PATH or shutil.which("ffprobe")
        backends: list[str] = []
        encoders: list[str] = []

        if ffmpeg_path:
            filters_res = _run_quick([ffmpeg_path, "-hide_banner", "-filters"], timeout=5.0)
            devices_res = _run_quick([ffmpeg_path, "-hide_banner", "-devices"], timeout=5.0)
            enc_list_res = _run_quick([ffmpeg_path, "-hide_banner", "-encoders"], timeout=5.0)

            found_filters = set(_FILTER_NAME_RE.findall(filters_res.stdout or "")) if filters_res else set()
            found_devices = set(_DEVICE_NAME_RE.findall(devices_res.stdout or "")) if devices_res else set()
            for name in BACKEND_PRIORITY:
                if name in found_filters or name in found_devices:
                    backends.append(name)

            listed_enc = set(_ENCODER_NAME_RE.findall(enc_list_res.stdout or "")) if enc_list_res else set()
            for enc in ENCODER_PRIORITY:
                if enc in listed_enc and _probe_encoder(ffmpeg_path, enc):
                    encoders.append(enc)

        caps = {
            "ffmpeg": ffmpeg_path,
            "ffprobe": ffprobe_path,
            "backends": backends,
            "encoders": encoders,
            "preferred_backend": backends[0] if backends else "",
            "preferred_encoder": encoders[0] if encoders else "",
        }
        _CAPS_CACHE = caps
        return _clone_caps(caps)


def resolve_backend(
    requested: str,
    caps: dict[str, Any] | None = None,
    spans_multiple: bool = False,
    monitor: dict[str, Any] | None = None,
) -> str:
    c = detect_capabilities() if caps is None else caps
    if not c.get("ffmpeg"):
        raise RuntimeError("ffmpeg не найден — установи winget install Gyan.FFmpeg")
    avail = list(c.get("backends") or [])
    if spans_multiple and "gdigrab" in avail:
        return "gdigrab"
    req = str(requested or "auto").strip().lower()
    if req != "auto" and req in avail:
        return req
    if (
        req == "auto"
        and monitor is not None
        and int(monitor.get("orientation", 0) or 0) != 0
        and "gdigrab" in avail
    ):
        return "gdigrab"
    for name in BACKEND_PRIORITY:
        if name in avail:
            return name
    if avail:
        return avail[0]
    raise RuntimeError("В ffmpeg нет доступного бэкенда захвата экрана (ddagrab/gdigrab/gfxcapture)")


def _adjust_encoder_for_size(
    encoder: str,
    out_w: int,
    out_h: int,
    caps: dict[str, Any],
) -> str:
    """Switch h264_nvenc to libx264 when output dimensions violate NVENC minimum (146x50)."""
    enc = str(encoder or "").strip().lower()
    if enc == "h264_nvenc" and (int(out_w) < 146 or int(out_h) < 50):
        avail = list(caps.get("encoders") or [])
        if "libx264" in avail:
            return "libx264"
        raise RuntimeError(
            f"NVENC не поддерживает размер {out_w}×{out_h} (минимум 146×50), а libx264 недоступен"
        )
    return enc


def resolve_encoder(requested: str, caps: dict[str, Any] | None = None) -> str:
    c = detect_capabilities() if caps is None else caps
    avail = list(c.get("encoders") or [])
    req = str(requested or "auto").strip().lower()
    if req in avail:
        return req
    if avail:
        pref = str(c.get("preferred_encoder") or avail[0])
        return pref if pref in avail else avail[0]
    raise RuntimeError("В ffmpeg нет рабочего H.264 энкодера")


def parse_showinfo_frame(line: str) -> tuple[int, float] | None:
    """Extract (frame_index, pts_time_sec) from an ffmpeg showinfo log line."""
    m = _SHOWINFO_RE.search(line)
    if not m:
        return None
    try:
        return int(m.group(1)), float(m.group(2))
    except ValueError:
        return None


def parse_showinfo_frame0(line: str) -> bool:
    """Return True when an ffmpeg showinfo log line reports frame 0."""
    parsed = parse_showinfo_frame(line)
    return bool(parsed is not None and parsed[0] == 0)


def align_audio_to_video(
    raw_wav: Path,
    out_wav: Path,
    audio_start_ts: float,
    video_frame0_ts: float,
    target_duration_sec: float,
    sr: int = 48000,
    audio_wall_end_ts: float | None = None,
    enable_drift_stretch: bool = False,
) -> dict[str, Any]:
    """Align raw mono mic WAV to frame 0 of video (drift stretch opt-in only)."""
    target_sr = max(8000, int(sr))
    target_samples = max(1, int(round(max(0.0, float(target_duration_sec)) * target_sr)))
    offset_sec = float(video_frame0_ts) - float(audio_start_ts)

    if Path(raw_wav).is_file():
        data, file_sr = sf.read(str(raw_wav), dtype="float32", always_2d=True)
        mono = data.mean(axis=1, dtype=np.float32) if data.size else np.zeros(0, dtype=np.float32)
        in_sr = int(file_sr or target_sr)
    else:
        mono = np.zeros(0, dtype=np.float32)
        in_sr = target_sr

    raw_samples = int(mono.size)
    if in_sr != target_sr and mono.size > 1:
        resampled: np.ndarray | None = None
        ff = FFMPEG_PATH or shutil.which("ffmpeg")
        if ff and Path(raw_wav).is_file():
            try:
                res = subprocess.run(
                    [
                        ff,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-i",
                        str(raw_wav),
                        "-af",
                        f"aresample={target_sr}",
                        "-ac",
                        "1",
                        "-ar",
                        str(target_sr),
                        "-f",
                        "f32le",
                        "-acodec",
                        "pcm_f32le",
                        "-",
                    ],
                    capture_output=True,
                    timeout=60.0,
                    creationflags=CREATE_NO_WINDOW,
                )
                if res.returncode == 0 and res.stdout:
                    resampled = np.frombuffer(res.stdout, dtype=np.float32).copy()
            except Exception:
                resampled = None
        if resampled is not None and resampled.size > 0:
            mono = resampled
        else:
            resampled_len = max(1, int(round(float(mono.size) * float(target_sr) / float(in_sr))))
            x_old = np.linspace(0.0, 1.0, mono.size, endpoint=False)
            x_new = np.linspace(0.0, 1.0, resampled_len, endpoint=False)
            mono = np.interp(x_new, x_old, mono).astype(np.float32)

    drift_ratio = 1.0
    drift_corrected = False
    if enable_drift_stretch and audio_wall_end_ts is not None and mono.size > 1:
        wall_span = float(audio_wall_end_ts) - float(audio_start_ts)
        if wall_span >= 8.0:
            measured_sr = float(mono.size) / wall_span
            rel_dev = abs(measured_sr - float(target_sr)) / float(target_sr)
            if 0.0005 < rel_dev <= 0.02:
                new_len = max(1, int(round(wall_span * float(target_sr))))
                x_old = np.linspace(0.0, 1.0, mono.size, endpoint=False)
                x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
                mono = np.interp(x_new, x_old, mono).astype(np.float32)
                drift_ratio = measured_sr / float(target_sr)
                drift_corrected = True

    offset_samples = int(round(offset_sec * float(target_sr)))
    if offset_samples > 0:
        if offset_samples >= mono.size:
            aligned = np.zeros(0, dtype=np.float32)
        else:
            aligned = mono[offset_samples:]
    elif offset_samples < 0:
        aligned = np.concatenate((np.zeros(-offset_samples, dtype=np.float32), mono))
    else:
        aligned = mono

    if aligned.size > target_samples:
        aligned = aligned[:target_samples]
    elif aligned.size < target_samples:
        aligned = np.concatenate(
            (aligned, np.zeros(target_samples - aligned.size, dtype=np.float32))
        )

    out_path = Path(out_wav)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), np.clip(aligned, -1.0, 1.0), target_sr, subtype="PCM_16")
    return {
        "offset_ms": round(offset_sec * 1000.0, 2),
        "offset_samples": offset_samples,
        "drift_ratio": round(drift_ratio, 6),
        "drift_corrected": drift_corrected,
        "raw_samples": raw_samples,
        "target_samples": target_samples,
        "out_duration_sec": round(float(target_samples) / float(target_sr), 4),
        "sr": target_sr,
    }


def _dxgi_output_idx_for_device(device_name: str) -> int | None:
    """Resolve DXGI output_idx on adapter 0 by matching DXGI_OUTPUT_DESC.DeviceName."""
    if sys.platform != "win32" or not device_name:
        return None
    target = str(device_name).strip().lower()

    def _vcall(obj: ctypes.c_void_p, index: int, restype: Any, *argtypes: Any) -> Any:
        vtbl = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn_type = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
        return fn_type(vtbl[index])

    def _release(obj: ctypes.c_void_p) -> None:
        if obj and obj.value:
            try:
                _vcall(obj, 2, ctypes.c_uint)(obj)
            except Exception:
                pass

    factory = ctypes.c_void_p()
    try:
        dxgi = ctypes.WinDLL("dxgi")
        dxgi.CreateDXGIFactory1.argtypes = [ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        dxgi.CreateDXGIFactory1.restype = ctypes.c_long
        if dxgi.CreateDXGIFactory1(ctypes.byref(_IID_IDXGIFactory1), ctypes.byref(factory)) != 0:
            return None
        if not factory.value:
            return None
        enum_adapters1 = _vcall(
            factory, 12, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)
        )
        ai = 0
        while True:
            adapter = ctypes.c_void_p()
            if enum_adapters1(factory, ai, ctypes.byref(adapter)) != 0 or not adapter.value:
                break
            try:
                enum_outputs = _vcall(
                    adapter, 7, ctypes.c_long, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)
                )
                oi = 0
                while True:
                    out = ctypes.c_void_p()
                    if enum_outputs(adapter, oi, ctypes.byref(out)) != 0 or not out.value:
                        break
                    try:
                        get_desc = _vcall(out, 7, ctypes.c_long, ctypes.POINTER(_DXGI_OUTPUT_DESC))
                        desc = _DXGI_OUTPUT_DESC()
                        if get_desc(out, ctypes.byref(desc)) == 0:
                            if str(desc.DeviceName or "").strip().lower() == target:
                                return oi if ai == 0 else None
                    finally:
                        _release(out)
                    oi += 1
            finally:
                _release(adapter)
            ai += 1
        return None
    except Exception:
        return None
    finally:
        _release(factory)


def _ddagrab_output_idx(monitor: dict[str, Any], monitors: list[dict[str, Any]] | None = None) -> int:
    dxgi_idx = _dxgi_output_idx_for_device(str(monitor.get("device", "") or ""))
    if dxgi_idx is not None:
        return dxgi_idx
    if monitor.get("primary"):
        return 0
    mons = list_monitors() if monitors is None else list(monitors)
    non_primary = [m for m in mons if not m.get("primary")]
    non_primary.sort(key=lambda d: (d["index"], d["left"], d["top"]))
    hm = monitor.get("hmonitor")
    for pos, m in enumerate(non_primary, start=1):
        if m.get("hmonitor") == hm:
            return pos
    return max(0, int(monitor.get("index", 1)) - 1)


def _ddagrab_orientation_transform(
    orientation: int,
    mw: int,
    mh: int,
    cl: int,
    ct: int,
    cr: int,
    cb: int,
) -> tuple[int, int, int, int, str]:
    """Map display-oriented crop margins into raw DXGI panel coords + ffmpeg filter.

    Verified live against gfxcapture on Windows:
      - DMDO_90  (90°):  panel rotated 90° CW  -> transpose=1
      - DMDO_180 (180°): panel rotated 180°    -> hflip,vflip
      - DMDO_270 (270°): panel rotated 90° CCW -> transpose=2
    """
    cw = max(16, int(mw) - int(cl) - int(cr))
    ch = max(16, int(mh) - int(ct) - int(cb))
    orient = int(orientation or 0) % 360
    if orient == 90:
        return int(ct), int(cr), ch, cw, "transpose=1"
    if orient == 180:
        return int(cr), int(cb), cw, ch, "hflip,vflip"
    if orient == 270:
        return int(cb), int(cl), ch, cw, "transpose=2"
    return int(cl), int(ct), cw, ch, ""


def build_video_capture_cmd(
    backend: str,
    encoder: str,
    profile: dict[str, Any],
    out_path: Path | str,
    monitor: dict[str, Any] | None = None,
    region: tuple[int, int, int, int] | None = None,
    draw_cursor: bool = True,
    ffmpeg_path: str | None = None,
    output_idx: int | None = None,
) -> list[str]:
    """Build an ffmpeg screen capture command with inline showinfo and zero-lookahead encode."""
    ff = ffmpeg_path or FFMPEG_PATH or shutil.which("ffmpeg") or "ffmpeg"
    be = str(backend).strip().lower()
    enc = str(encoder).strip().lower()
    fps = max(1, int(profile.get("fps", 12)))
    cq = int(profile.get("cq", 28))
    gop = fps * 2
    cursor_flag = 1 if draw_cursor else 0
    out_str = str(out_path)

    if be == "gfxcapture":
        mon = monitor if monitor is not None else monitor_under_cursor()
        hm = int(mon["hmonitor"])
        ml, mt = int(mon["left"]), int(mon["top"])
        mw, mh = int(mon["width"]), int(mon["height"])
        opts = [
            f"hmonitor={hm}",
            f"max_framerate={fps}",
            f"capture_cursor={cursor_flag}",
            "display_border=0",
        ]
        src_w, src_h = mw, mh
        if region is not None:
            rx0, ry0, rw, rh = (int(region[0]), int(region[1]), int(region[2]), int(region[3]))
            ox0 = max(rx0, ml)
            oy0 = max(ry0, mt)
            ox1 = min(rx0 + rw, ml + mw)
            oy1 = min(ry0 + rh, mt + mh)
            cl, ct, cr, cb = _clamp_crop_margins(
                mw, mh, ox0 - ml, oy0 - mt, (ml + mw) - ox1, (mt + mh) - oy1
            )
            if cl or ct or cr or cb:
                opts.extend(
                    [
                        f"crop_left={cl}",
                        f"crop_top={ct}",
                        f"crop_right={cr}",
                        f"crop_bottom={cb}",
                    ]
                )
            src_w = max(16, mw - cl - cr)
            src_h = max(16, mh - ct - cb)
        out_w, out_h = compute_scaled_size(src_w, src_h, profile)
        input_args = ["-f", "lavfi", "-i", "gfxcapture=" + ":".join(opts)]
        vf = f"hwdownload,format=bgra,showinfo,scale={out_w}:{out_h}:flags=lanczos,format=yuv420p"

    elif be == "ddagrab":
        mon = monitor if monitor is not None else monitor_under_cursor()
        ml, mt = int(mon["left"]), int(mon["top"])
        mw, mh = int(mon["width"]), int(mon["height"])
        orient = int(mon.get("orientation", 0) or 0) % 360
        idx = _ddagrab_output_idx(mon) if output_idx is None else max(0, int(output_idx))
        opts = [
            f"output_idx={idx}",
            f"framerate={fps}",
            f"draw_mouse={cursor_flag}",
        ]
        cl = ct = cr = cb = 0
        src_w, src_h = mw, mh
        if region is not None:
            rx0, ry0, rw, rh = (int(region[0]), int(region[1]), int(region[2]), int(region[3]))
            ox0 = max(rx0, ml)
            oy0 = max(ry0, mt)
            ox1 = min(rx0 + rw, ml + mw)
            oy1 = min(ry0 + rh, mt + mh)
            cl, ct, cr, cb = _clamp_crop_margins(
                mw, mh, ox0 - ml, oy0 - mt, (ml + mw) - ox1, (mt + mh) - oy1
            )
            src_w = max(16, mw - cl - cr)
            src_h = max(16, mh - ct - cb)
        raw_x, raw_y, raw_w, raw_h, rotate_filter = _ddagrab_orientation_transform(
            orient, mw, mh, cl, ct, cr, cb
        )
        if cl or ct or cr or cb:
            opts.extend(
                [
                    f"offset_x={raw_x}",
                    f"offset_y={raw_y}",
                    f"video_size={raw_w}x{raw_h}",
                ]
            )
        out_w, out_h = compute_scaled_size(src_w, src_h, profile)
        input_args = ["-f", "lavfi", "-i", "ddagrab=" + ":".join(opts)]
        rot_part = f"{rotate_filter}," if rotate_filter else ""
        vf = f"hwdownload,format=bgra,{rot_part}showinfo,scale={out_w}:{out_h}:flags=lanczos,format=yuv420p"

    elif be == "gdigrab":
        if region is not None:
            rx, ry, rw, rh = (int(region[0]), int(region[1]), int(region[2]), int(region[3]))
        elif monitor is not None:
            rx = int(monitor["left"])
            ry = int(monitor["top"])
            rw = int(monitor["width"])
            rh = int(monitor["height"])
        else:
            mon = monitor_under_cursor()
            rx, ry, rw, rh = int(mon["left"]), int(mon["top"]), int(mon["width"]), int(mon["height"])
        rw = max(16, (rw // 2) * 2)
        rh = max(16, (rh // 2) * 2)
        out_w, out_h = compute_scaled_size(rw, rh, profile)
        input_args = [
            "-fflags", "nobuffer",
            "-flags", "low_delay",
            "-probesize", "32",
            "-analyzeduration", "0",
            "-f", "gdigrab",
            "-framerate", str(fps),
            "-draw_mouse", str(cursor_flag),
            "-offset_x", str(rx),
            "-offset_y", str(ry),
            "-video_size", f"{rw}x{rh}",
            "-i", "desktop",
        ]
        vf = f"showinfo,scale={out_w}:{out_h}:flags=lanczos,format=yuv420p"
    else:
        raise ValueError(f"Неизвестный бэкенд захвата: {backend}")

    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "info",
        "-nostats",
        *input_args,
        "-vf",
        vf,
        "-fps_mode",
        "cfr",
        "-r",
        str(fps),
        *_encoder_args(enc, cq, gop),
        "-pix_fmt",
        "yuv420p",
        "-an",
    ]
    if out_str.lower().endswith((".mp4", ".mov", ".m4v")):
        cmd.extend(["-movflags", "+faststart"])
    cmd.append(out_str)
    return cmd


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str:
        return 0.0
    s = str(rate_str).strip()
    if "/" in s:
        num_s, den_s = s.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
            return num / den if den > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def probe_video_info(path: Path | str) -> dict[str, Any]:
    """Probe duration, dimensions, fps, codec, and audio presence via ffprobe."""
    empty = {
        "duration_sec": 0.0,
        "width": 0,
        "height": 0,
        "fps": 0.0,
        "video_codec": "",
        "has_audio": False,
    }
    ffprobe = FFPROBE_PATH or shutil.which("ffprobe")
    if not ffprobe or not Path(path).is_file():
        return empty
    res = _run_quick(
        [
            ffprobe,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        timeout=6.0,
    )
    if res is None or res.returncode != 0 or not res.stdout.strip():
        return empty
    try:
        data = json.loads(res.stdout)
    except Exception:
        return empty

    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    vstream: dict[str, Any] | None = None
    has_audio = False
    for st in streams:
        ctype = st.get("codec_type")
        if ctype == "video" and vstream is None:
            vstream = st
        elif ctype == "audio":
            has_audio = True

    dur = 0.0
    for cand in (
        fmt.get("duration"),
        vstream.get("duration") if vstream else None,
    ):
        if cand is not None:
            try:
                val = float(cand)
                if math.isfinite(val) and val > 0:
                    dur = val
                    break
            except (TypeError, ValueError):
                pass

    width = int(vstream.get("width") or 0) if vstream else 0
    height = int(vstream.get("height") or 0) if vstream else 0
    fps = 0.0
    if vstream:
        fps = _parse_fps(vstream.get("avg_frame_rate")) or _parse_fps(vstream.get("r_frame_rate"))
    codec = str(vstream.get("codec_name") or "") if vstream else ""

    return {
        "duration_sec": round(dur, 3),
        "width": width,
        "height": height,
        "fps": round(fps, 3),
        "video_codec": codec,
        "has_audio": has_audio,
    }


def extract_video_thumbnail(video_path: Path | str, out_png: Path | str, max_w: int = 320) -> bool:
    """Extract a single PNG thumbnail from video_path (prefers ~0.2s, falls back to frame 0)."""
    ff = FFMPEG_PATH or shutil.which("ffmpeg")
    vpath = Path(video_path)
    out = Path(out_png)
    if not ff or not vpath.is_file():
        return False
    out.parent.mkdir(parents=True, exist_ok=True)
    mw = max(32, int(max_w))
    vf = f"scale=min({mw}\\,iw):-2"
    for seek in (["-ss", "0.2"], []):
        out.unlink(missing_ok=True)
        cmd = [
            ff,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *seek,
            "-i",
            str(vpath),
            "-frames:v",
            "1",
            "-vf",
            vf,
            str(out),
        ]
        res = _run_quick(cmd, timeout=8.0)
        if res is not None and res.returncode == 0 and out.is_file() and out.stat().st_size > 0:
            return True
    out.unlink(missing_ok=True)
    return False


@dataclass
class _Segment:
    index: int
    video_path: Path
    raw_wav_path: Path | None
    audio_sr: int
    started_ts: float
    audio_frames: int = 0
    audio_start_ts: float | None = None
    audio_last_chunk_ts: float | None = None
    video_frame0_ts: float | None = None
    video_wall_end_ts: float | None = None
    frames_seen: int = 0
    stderr_tail: deque[str] = field(default_factory=lambda: deque(maxlen=25))
    frame0_event: threading.Event = field(default_factory=threading.Event)
    first_audio_event: threading.Event = field(default_factory=threading.Event)
    proc: subprocess.Popen[bytes] | None = None
    stderr_thread: threading.Thread | None = None
    stream: sd.InputStream | None = None
    wav: sf.SoundFile | None = None
    duration_wall: float = 0.0
    io_lock: threading.Lock = field(default_factory=threading.Lock)
    active_audio: bool = False
    backend: str = ""


class ScreenRecorder:
    """Pause/resume screen + WASAPI mic recorder with frame-0 A/V alignment."""

    def __init__(self, store: VoiceStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._op_lock = threading.Lock()

        self.state = "idle"  # idle | recording | paused | saving
        self.level = 0.0
        self.live_db = -96.0
        self.peak_db = -96.0
        self.levels: deque[float] = deque([0.0] * LEVEL_BARS, maxlen=LEVEL_BARS)
        self.last_error = ""
        self.last_warning = ""

        self.active_backend = ""
        self.active_encoder = ""
        self.active_profile = ""
        self.active_resolution = ""
        self.active_device = ""
        self.active_region: tuple[int, int, int, int] | None = None
        self.on_auto_stop: Callable[[dict[str, Any] | None, str], None] | None = None

        self._session_id = ""
        self._session_profile_key = DEFAULT_VIDEO_PROFILE
        self._session_profile: dict[str, Any] = dict(VIDEO_PROFILES[DEFAULT_VIDEO_PROFILE])
        self._session_monitor: dict[str, Any] | None = None
        self._session_region: tuple[int, int, int, int] | None = None
        self._session_draw_cursor = True
        self._session_record_mic = True
        self._session_device_info: dict[str, Any] | None = None
        self._session_output_idx: int | None = None
        self._session_fps = 12
        self._session_req_backend = "auto"
        self._session_req_encoder = "auto"
        self._session_caps: dict[str, Any] = {}
        self._segments: list[_Segment] = []
        self._current_seg: _Segment | None = None
        self._completed_elapsed = 0.0
        self._acc: list[float] = []
        self._auto_stop_fired = False
        self._temp_paths: list[Path] = []
        self._watchdog_stop = threading.Event()
        self._watchdog_thread: threading.Thread | None = None
        self._active_mux_proc: subprocess.Popen[bytes] | None = None
        self._abort_saving = False

    def _pick_monitor(self, monitor_hmonitor: int | None) -> dict[str, Any]:
        mons = list_monitors()
        if not mons:
            raise RuntimeError("В системе не найден ни один монитор")
        if monitor_hmonitor is not None:
            for mon in mons:
                if int(mon["hmonitor"]) == int(monitor_hmonitor):
                    return mon
            self.last_warning = (
                f"Монитор {monitor_hmonitor} недоступен — выбран монитор под курсором"
            )
            return monitor_under_cursor(mons)
        source = str(self._store.get("video_source", "") or "").strip()
        if source.lower().startswith("monitor:"):
            raw_hm = source.split(":", 1)[1].strip()
            try:
                want_hm = int(raw_hm)
                for mon in mons:
                    if int(mon["hmonitor"]) == want_hm:
                        return mon
                self.last_warning = (
                    f"Сохранённый монитор {want_hm} недоступен — выбран монитор под курсором"
                )
            except ValueError:
                pass
        return monitor_under_cursor(mons)

    def _compute_target_size(
        self,
        monitor: dict[str, Any] | None,
        region: tuple[int, int, int, int] | None,
        profile: dict[str, Any],
    ) -> tuple[int, int]:
        if region is not None:
            rw, rh = max(16, (int(region[2]) // 2) * 2), max(16, (int(region[3]) // 2) * 2)
            return compute_scaled_size(rw, rh, profile)
        if monitor is not None:
            return compute_scaled_size(int(monitor["width"]), int(monitor["height"]), profile)
        return (0, 0)

    def _compute_resolution_str(
        self,
        monitor: dict[str, Any] | None,
        region: tuple[int, int, int, int] | None,
        profile: dict[str, Any],
    ) -> str:
        out_w, out_h = self._compute_target_size(monitor, region, profile)
        if out_w <= 0 or out_h <= 0:
            return ""
        return f"{out_w}×{out_h}"

    def _audio_callback(
        self,
        seg: _Segment,
        indata: np.ndarray,
        frames: int,
        _time_info: Any,
        _status: Any,
    ) -> None:
        now = time.perf_counter()
        try:
            if indata.ndim == 2 and indata.shape[1] > 1:
                mono = indata.mean(axis=1, dtype=np.float32)
            else:
                mono = np.asarray(indata, dtype=np.float32).reshape(-1)
            rms = float(np.sqrt(np.mean(np.square(mono)))) if mono.size else 0.0
            peak = float(np.max(np.abs(mono))) if mono.size else 0.0
            norm = dbfs_to_norm(rms)
            db = 20.0 * math.log10(peak) if peak > 1e-6 else -96.0

            with seg.io_lock:
                if not seg.active_audio or seg.wav is None:
                    return
                if seg.audio_start_ts is None:
                    seg.audio_start_ts = now - (float(frames) / float(max(1, seg.audio_sr)))
                    seg.first_audio_event.set()
                seg.audio_last_chunk_ts = now
                seg.wav.write(np.clip(mono, -1.0, 1.0))
                seg.audio_frames += int(frames)

            with self._lock:
                if self.state == "recording" and self._current_seg is seg:
                    self.level = norm
                    self.live_db = db
                    self.peak_db = max(self.peak_db, db)
                    self._acc.append(norm)
                    if len(self._acc) >= 2:
                        self.levels.append(max(self._acc))
                        self._acc.clear()
        except Exception as exc:
            with self._lock:
                self.last_error = f"Ошибка записи аудио: {exc}"

    def _stderr_reader(self, proc: subprocess.Popen[bytes], seg: _Segment) -> None:
        stream = proc.stderr
        if stream is None:
            return
        buf = b""
        try:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                buf += chunk
                while True:
                    idx_r = buf.find(b"\r")
                    idx_n = buf.find(b"\n")
                    if idx_r == -1 and idx_n == -1:
                        break
                    if idx_r == -1:
                        cut = idx_n
                    elif idx_n == -1:
                        cut = idx_r
                    else:
                        cut = min(idx_r, idx_n)
                    raw_line = buf[:cut]
                    buf = buf[cut + 1 :]
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    self._handle_ffmpeg_line(seg, line)
                if len(buf) > 8192:
                    buf = buf[-8192:]
            if buf:
                tail = buf.decode("utf-8", errors="replace").strip()
                if tail:
                    self._handle_ffmpeg_line(seg, tail)
        except Exception:
            pass

    def _handle_ffmpeg_line(self, seg: _Segment, line: str) -> None:
        parsed = parse_showinfo_frame(line)
        if parsed is not None:
            frame_idx, _pts_time = parsed
            now = time.perf_counter()
            if frame_idx == 0 and seg.video_frame0_ts is None:
                seg.video_frame0_ts = now
                seg.frame0_event.set()
            if frame_idx + 1 > seg.frames_seen:
                seg.frames_seen = frame_idx + 1
            self._check_auto_stop(seg, now)
            return
        if "Parsed_showinfo" not in line:
            seg.stderr_tail.append(line)

    def _check_auto_stop(self, seg: _Segment, now: float) -> None:
        should_stop = False
        session_id = ""
        with self._lock:
            if self.state != "recording" or self._current_seg is not seg or self._auto_stop_fired:
                return
            base = seg.video_frame0_ts if seg.video_frame0_ts is not None else seg.started_ts
            total = self._completed_elapsed + max(0.0, now - base)
            if total >= MAX_VIDEO_SEC:
                self._auto_stop_fired = True
                session_id = self._session_id
                should_stop = True
        if should_stop:
            threading.Thread(target=self._do_auto_stop, args=(session_id,), daemon=True).start()

    def _start_watchdog(self, session_id: str) -> None:
        self._watchdog_stop.set()
        stop_evt = threading.Event()
        self._watchdog_stop = stop_evt
        t = threading.Thread(
            target=self._watchdog_loop, args=(session_id, stop_evt), daemon=True
        )
        self._watchdog_thread = t
        t.start()

    def _watchdog_loop(self, session_id: str, stop_evt: threading.Event) -> None:
        while not stop_evt.wait(0.25):
            should_stop = False
            with self._lock:
                if self._session_id != session_id or self.state in ("idle", "saving"):
                    return
                seg = self._current_seg
                if self.state == "recording" and seg is not None and not self._auto_stop_fired:
                    base = seg.video_frame0_ts if seg.video_frame0_ts is not None else seg.started_ts
                    total = self._completed_elapsed + max(0.0, time.perf_counter() - base)
                    if total >= MAX_VIDEO_SEC:
                        self._auto_stop_fired = True
                        should_stop = True
            if should_stop:
                threading.Thread(target=self._do_auto_stop, args=(session_id,), daemon=True).start()
                return

    def _do_auto_stop(self, session_id: str | None = None) -> None:
        try:
            with self._op_lock:
                with self._lock:
                    if session_id is not None and self._session_id != session_id:
                        return
                    if self.state not in ("recording", "paused"):
                        return
                pending = self._begin_stop_unlocked()
            rec = self.finish_stop(pending)
            if self.on_auto_stop:
                self.on_auto_stop(rec, "")
        except RuntimeError as exc:
            if "не идёт" in str(exc):
                return
            if self.on_auto_stop:
                self.on_auto_stop(None, str(exc))
        except Exception as exc:
            if self.on_auto_stop:
                self.on_auto_stop(None, str(exc))

    def _close_audio(self, seg: _Segment) -> None:
        with seg.io_lock:
            seg.active_audio = False
            stream = seg.stream
            wav = seg.wav
            seg.stream = None
            seg.wav = None
        if stream is not None:
            with _PA_LOCK:
                try:
                    stream.stop()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
        if wav is not None:
            try:
                wav.close()
            except Exception:
                pass

    def _open_audio(self, seg: _Segment, dev: dict[str, Any]) -> None:
        if seg.raw_wav_path is None:
            return
        sr = int(dev.get("samplerate") or 48000)
        seg.audio_sr = sr
        max_ch = max(1, min(2, int(dev.get("channels") or 1)))
        blocksize = max(512, int(sr * 0.04))
        wav = sf.SoundFile(str(seg.raw_wav_path), mode="w", samplerate=sr, channels=1, subtype="PCM_16")
        stream: sd.InputStream | None = None
        last_err: Exception | None = None

        def _cb(indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
            self._audio_callback(seg, indata, frames, time_info, status)

        with seg.io_lock:
            seg.wav = wav
            seg.active_audio = True

        for ch_try in ([1, max_ch] if max_ch > 1 else [1]):
            try:
                with _com_init(), _PA_LOCK:
                    stream = sd.InputStream(
                        device=dev["index"],
                        samplerate=sr,
                        channels=ch_try,
                        dtype="float32",
                        blocksize=blocksize,
                        callback=_cb,
                    )
                    stream.start()
                break
            except Exception as exc:
                last_err = exc
                if stream is not None:
                    with _PA_LOCK:
                        try:
                            stream.close()
                        except Exception:
                            pass
                    stream = None

        if stream is None:
            self._close_audio(seg)
            seg.raw_wav_path.unlink(missing_ok=True)
            raise RuntimeError(f"Не удалось открыть микрофон «{dev['name']}»: {last_err}")

        with seg.io_lock:
            seg.stream = stream
        seg.first_audio_event.wait(timeout=0.45)

    def _start_segment_attempt(self, index: int, backend: str, encoder: str) -> _Segment:
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        suffix = uuid.uuid4().hex[:6]
        video_path = TMP_DIR / f"vseg_{self._session_id}_{index}_{suffix}.mkv"
        raw_wav_path = (
            TMP_DIR / f"vseg_{self._session_id}_{index}_{suffix}.wav"
            if self._session_record_mic
            else None
        )
        attempt_paths = [video_path] + ([raw_wav_path] if raw_wav_path is not None else [])

        dev = self._session_device_info
        sr = int(dev.get("samplerate") or 48000) if dev else 48000
        seg = _Segment(
            index=index,
            video_path=video_path,
            raw_wav_path=raw_wav_path,
            audio_sr=sr,
            started_ts=time.perf_counter(),
            backend=backend,
        )

        try:
            if self._session_record_mic and dev is not None:
                self._open_audio(seg, dev)

            out_idx = (
                self._session_output_idx
                if backend == "ddagrab"
                else None
            )
            cmd = build_video_capture_cmd(
                backend=backend,
                encoder=encoder,
                profile=self._session_profile,
                out_path=video_path,
                monitor=self._session_monitor,
                region=self._session_region,
                draw_cursor=self._session_draw_cursor,
                ffmpeg_path=FFMPEG_PATH,
                output_idx=out_idx,
            )

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    bufsize=0,
                    creationflags=CREATE_NO_WINDOW,
                )
            except Exception as exc:
                raise RuntimeError(f"Не удалось запустить ffmpeg: {exc}") from exc

            seg.proc = proc
            seg.started_ts = time.perf_counter()
            t = threading.Thread(target=self._stderr_reader, args=(proc, seg), daemon=True)
            seg.stderr_thread = t
            t.start()

            deadline = time.perf_counter() + 3.0
            got_frame0 = False
            while time.perf_counter() < deadline:
                if seg.frame0_event.wait(timeout=0.05):
                    got_frame0 = True
                    break
                if proc.poll() is not None:
                    t.join(timeout=1.0)
                    tail = " | ".join(list(seg.stderr_tail)[-5:])
                    raise RuntimeError(
                        f"Захват экрана завершился сразу ({backend}/{encoder})"
                        + (f": {tail}" if tail else "")
                    )

            if got_frame0:
                try:
                    rc = proc.wait(timeout=0.18)
                except subprocess.TimeoutExpired:
                    rc = None
                if rc is not None:
                    t.join(timeout=1.0)
                    tail = " | ".join(list(seg.stderr_tail)[-5:])
                    raise RuntimeError(
                        f"Захват экрана завершился сразу ({backend}/{encoder}, код {rc})"
                        + (f": {tail}" if tail else "")
                    )
            elif proc.poll() is not None:
                t.join(timeout=1.0)
                tail = " | ".join(list(seg.stderr_tail)[-5:])
                raise RuntimeError(
                    f"Захват экрана завершился с ошибкой ({proc.returncode})"
                    + (f": {tail}" if tail else "")
                )

            self._temp_paths.extend(attempt_paths)
            return seg
        except Exception:
            self._stop_segment_capture(seg, kill=True)
            self._cleanup_temp_paths(attempt_paths)
            raise

    def _start_segment(self, index: int) -> _Segment:
        avail_backends = list(self._session_caps.get("backends") or [])
        avail_encoders = list(self._session_caps.get("encoders") or [])
        be0 = self.active_backend
        enc0 = self.active_encoder

        candidates: list[tuple[str, str]] = [(be0, enc0)]
        can_enc_fb = (
            self._session_req_encoder == "auto"
            and enc0 in ("h264_nvenc", "h264_qsv", "h264_amf")
            and "libx264" in avail_encoders
        )
        can_be_fb = (
            self._session_req_backend == "auto"
            and be0 == "ddagrab"
            and "gdigrab" in avail_backends
        )
        if can_enc_fb:
            candidates.append((be0, "libx264"))
        if can_be_fb:
            candidates.append(("gdigrab", enc0))
        if can_be_fb and can_enc_fb:
            candidates.append(("gdigrab", "libx264"))

        last_exc: Exception | None = None
        for be, enc in candidates:
            try:
                seg = self._start_segment_attempt(index, be, enc)
                with self._lock:
                    self.active_backend = be
                    self.active_encoder = enc
                return seg
            except Exception as exc:
                last_exc = exc
        assert last_exc is not None
        raise last_exc

    def _stop_segment_capture(self, seg: _Segment, kill: bool = False) -> None:
        proc = seg.proc
        if proc is not None and proc.poll() is None:
            if not kill:
                try:
                    if proc.stdin:
                        proc.stdin.write(b"q\n")
                        proc.stdin.flush()
                        proc.stdin.close()
                except Exception:
                    pass
                q_timeout = 2.5 if seg.backend == "gfxcapture" else 6.0
                try:
                    proc.wait(timeout=q_timeout)
                except subprocess.TimeoutExpired:
                    kill = True
            if kill and proc.poll() is None:
                try:
                    if proc.stdin:
                        proc.stdin.close()
                except Exception:
                    pass
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                        proc.wait(timeout=2.0)
                    except Exception:
                        pass
        seg.video_wall_end_ts = time.perf_counter()
        if seg.stderr_thread is not None:
            seg.stderr_thread.join(timeout=1.5)
        self._close_audio(seg)
        base = seg.video_frame0_ts if seg.video_frame0_ts is not None else seg.started_ts
        seg.duration_wall = max(0.0, seg.video_wall_end_ts - base)

    def start(
        self,
        region: tuple[int, int, int, int] | None = None,
        monitor_hmonitor: int | None = None,
    ) -> None:
        """Start screen (+ optional mic) recording."""
        with self._op_lock:
            with self._lock:
                if self.state != "idle":
                    return
                self.last_error = ""
                self.last_warning = ""

            caps = detect_capabilities()
            profile_key = str(self._store.get("video_profile", DEFAULT_VIDEO_PROFILE) or DEFAULT_VIDEO_PROFILE)
            if profile_key not in VIDEO_PROFILES:
                profile_key = DEFAULT_VIDEO_PROFILE
            profile = dict(VIDEO_PROFILES[profile_key])

            record_mic = bool(self._store.get("video_record_mic", True))
            draw_cursor = bool(self._store.get("video_cursor", True))
            req_backend = str(self._store.get("video_backend", "auto") or "auto").strip().lower()
            req_encoder = str(self._store.get("video_encoder", "auto") or "auto").strip().lower()
            req_device = str(self._store.get("device_name", "") or "")

            spans_multiple = False
            selected_region: tuple[int, int, int, int] | None = None
            selected_monitor: dict[str, Any] | None = None
            if region is not None:
                rx, ry, rw, rh = (int(region[0]), int(region[1]), int(region[2]), int(region[3]))
                if rw < 16 or rh < 16:
                    raise ValueError("Слишком маленькая область записи (< 16 px)")
                selected_region = (rx, ry, rw, rh)
                mons = list_monitors()
                best_mon, _crop, spans_multiple = choose_monitor_for_region(selected_region, mons)
                if best_mon is None:
                    raise RuntimeError("Выбранная область находится вне всех мониторов")
                selected_monitor = best_mon
            else:
                selected_monitor = self._pick_monitor(monitor_hmonitor)

            backend = resolve_backend(
                req_backend,
                caps=caps,
                spans_multiple=spans_multiple,
                monitor=selected_monitor,
            )
            encoder = resolve_encoder(req_encoder, caps=caps)
            out_w, out_h = self._compute_target_size(selected_monitor, selected_region, profile)
            if out_w > 0 and out_h > 0:
                encoder = _adjust_encoder_for_size(encoder, out_w, out_h, caps)

            dev_info: dict[str, Any] | None = None
            if record_mic:
                dev_info = resolve_device(req_device)

            self._session_id = uuid.uuid4().hex[:10]
            self._session_profile_key = profile_key
            self._session_profile = profile
            self._session_monitor = selected_monitor
            self._session_region = selected_region
            self._session_draw_cursor = draw_cursor
            self._session_record_mic = record_mic
            self._session_device_info = dev_info
            self._session_req_backend = req_backend
            self._session_req_encoder = req_encoder
            self._session_caps = caps
            self._session_output_idx = (
                _ddagrab_output_idx(selected_monitor)
                if (selected_monitor is not None and (backend == "ddagrab" or req_backend == "ddagrab"))
                else None
            )
            self._session_fps = int(profile.get("fps", 12))
            self._segments = []
            self._current_seg = None
            self._completed_elapsed = 0.0
            self._auto_stop_fired = False
            self._abort_saving = False
            self._temp_paths = []

            with self._lock:
                self.active_backend = backend
                self.active_encoder = encoder
                self.active_profile = profile_key
                self.active_resolution = f"{out_w}×{out_h}" if (out_w > 0 and out_h > 0) else ""
                self.active_device = dev_info["name"] if dev_info else ""
                self.active_region = selected_region
                self.level = 0.0
                self.live_db = -96.0
                self.peak_db = -96.0
                self.levels = deque([0.0] * LEVEL_BARS, maxlen=LEVEL_BARS)
                self._acc.clear()

            try:
                seg = self._start_segment(0)
            except Exception as exc:
                self._cleanup_temp_paths(self._temp_paths)
                with self._lock:
                    self._temp_paths = []
                    self.state = "idle"
                    self.active_backend = ""
                    self.active_encoder = ""
                    self.last_error = str(exc)
                raise

            with self._lock:
                self._current_seg = seg
                self.state = "recording"
                session_id = self._session_id
            self._start_watchdog(session_id)

    def pause_toggle(self) -> str:
        """Pause by finalizing current segment, or resume by starting the next segment."""
        with self._op_lock:
            with self._lock:
                cur_state = self.state
                cur_seg = self._current_seg
                next_idx = len(self._segments)
            if cur_state == "recording" and cur_seg is not None:
                self._stop_segment_capture(cur_seg, kill=False)
                with self._lock:
                    self._segments.append(cur_seg)
                    self._completed_elapsed += cur_seg.duration_wall
                    self._current_seg = None
                    self.state = "paused"
                    self.level = 0.0
                    self.live_db = -96.0
                return "paused"
            if cur_state == "paused":
                try:
                    seg = self._start_segment(next_idx)
                except Exception as exc:
                    with self._lock:
                        self.last_error = str(exc)
                        self.state = "paused"
                    raise
                with self._lock:
                    self._current_seg = seg
                    self.state = "recording"
                    self.last_error = ""
                return "recording"
            return cur_state

    def cancel(self) -> None:
        """Abort recording, kill active ffmpeg, close mic, and remove temp files."""
        with self._op_lock:
            with self._lock:
                if self.state not in ("recording", "paused"):
                    return
                cur_seg = self._current_seg
                temp_paths = list(self._temp_paths)
                self._current_seg = None
                self._segments = []
                self._temp_paths = []
                self.state = "idle"
                self._session_id = ""
                self._completed_elapsed = 0.0
                self._auto_stop_fired = False
                self.active_backend = ""
                self.active_encoder = ""
                self.active_profile = ""
                self.active_resolution = ""
                self.active_device = ""
                self.active_region = None
                self.level = 0.0
                self.live_db = -96.0
                self.peak_db = -96.0
                self.levels = deque([0.0] * LEVEL_BARS, maxlen=LEVEL_BARS)
                self._acc.clear()
            self._watchdog_stop.set()
            if cur_seg is not None:
                self._stop_segment_capture(cur_seg, kill=True)
            self._cleanup_temp_paths(temp_paths)

    def abort_saving(self) -> None:
        """Terminate an in-progress final mux/concat ffmpeg process (used during app quit)."""
        with self._lock:
            self._abort_saving = True
            proc = self._active_mux_proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                except Exception:
                    pass

    def _run_tracked(self, cmd: list[str], timeout: float = 180.0) -> tuple[int, str]:
        with self._lock:
            if self._abort_saving:
                raise RuntimeError("Сохранение прервано")
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        with self._lock:
            self._active_mux_proc = proc
            already_aborted = self._abort_saving
        if already_aborted:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            _, stderr_bytes = proc.communicate(timeout=timeout)
            rc = int(proc.returncode or 0)
            err = (stderr_bytes or b"").decode("utf-8", errors="replace").strip()
            return rc, err
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
                proc.communicate(timeout=2.0)
            except Exception:
                pass
            return -1, "ffmpeg timeout"
        finally:
            with self._lock:
                if self._active_mux_proc is proc:
                    self._active_mux_proc = None

    def _begin_stop_unlocked(self) -> dict[str, Any]:
        with self._lock:
            if self.state not in ("recording", "paused"):
                raise RuntimeError("Запись экрана не идёт")
            self.state = "saving"
            self._abort_saving = False
            cur_seg = self._current_seg
            self._current_seg = None
            segs = list(self._segments)
            self._segments = []
            pending = {
                "segments": segs,
                "current_seg": cur_seg,
                "session_id": self._session_id,
                "profile_key": self._session_profile_key,
                "profile": dict(self._session_profile),
                "backend": self.active_backend,
                "encoder": self.active_encoder,
                "device": self.active_device,
                "record_mic": self._session_record_mic,
                "temp_paths": list(self._temp_paths),
            }
            self._temp_paths = []
        self._watchdog_stop.set()
        if cur_seg is not None:
            self._stop_segment_capture(cur_seg, kill=False)
            segs.append(cur_seg)
        return pending

    def begin_stop(self) -> dict[str, Any]:
        """Atomically transition recording/paused -> saving and detach active capture."""
        with self._op_lock:
            return self._begin_stop_unlocked()

    def _prepare_segment_parts(
        self,
        seg: _Segment,
        session_id: str,
        include_audio: bool,
        temp_paths: list[Path],
        target_sr: int = 48000,
    ) -> tuple[Path | None, Path | None, float | None]:
        """Return (video_only_path, aligned_pcm_wav_path_or_None, offset_ms_or_None)."""
        if not seg.video_path.is_file() or seg.video_path.stat().st_size == 0:
            return None, None, None
        info = probe_video_info(seg.video_path)
        target_dur = info["duration_sec"] if info["duration_sec"] > 0.0 else seg.duration_wall
        if target_dur <= 0.05:
            return None, None, None

        if not include_audio:
            return seg.video_path, None, None

        aligned_wav = TMP_DIR / f"valign_{session_id}_{seg.index}.wav"
        temp_paths.append(aligned_wav)
        has_mic_data = (
            seg.raw_wav_path is not None
            and seg.raw_wav_path.is_file()
            and seg.audio_frames > 0
        )
        if has_mic_data and seg.raw_wav_path is not None:
            audio_start = seg.audio_start_ts if seg.audio_start_ts is not None else seg.started_ts
            video_f0 = seg.video_frame0_ts if seg.video_frame0_ts is not None else seg.started_ts
            diag = align_audio_to_video(
                raw_wav=seg.raw_wav_path,
                out_wav=aligned_wav,
                audio_start_ts=audio_start,
                video_frame0_ts=video_f0,
                target_duration_sec=target_dur,
                sr=target_sr,
                audio_wall_end_ts=seg.audio_last_chunk_ts,
                enable_drift_stretch=False,
            )
            return seg.video_path, aligned_wav, float(diag["offset_ms"])

        # Pad silence matching exact segment video duration if another segment had audio.
        silence_samples = max(1, int(round(float(target_dur) * float(target_sr))))
        aligned_wav.parent.mkdir(parents=True, exist_ok=True)
        sf.write(
            str(aligned_wav),
            np.zeros(silence_samples, dtype=np.int16),
            target_sr,
            subtype="PCM_16",
        )
        return seg.video_path, aligned_wav, None

    def _mux_segment(
        self,
        seg: _Segment,
        session_id: str,
        profile: dict[str, Any],
        record_mic: bool,
        ffmpeg_path: str,
        temp_paths: list[Path],
    ) -> tuple[Path | None, float | None]:
        if not seg.video_path.is_file() or seg.video_path.stat().st_size == 0:
            return None, None
        info = probe_video_info(seg.video_path)
        target_dur = info["duration_sec"] if info["duration_sec"] > 0.0 else seg.duration_wall
        if target_dur <= 0.05:
            return None, None

        seg_mp4 = TMP_DIR / f"vmux_{session_id}_{seg.index}.mp4"
        temp_paths.append(seg_mp4)
        offset_ms: float | None = None

        has_mic_data = (
            record_mic
            and seg.raw_wav_path is not None
            and seg.raw_wav_path.is_file()
            and seg.audio_frames > 0
        )
        if has_mic_data and seg.raw_wav_path is not None:
            aligned_wav = TMP_DIR / f"valign_{session_id}_{seg.index}.wav"
            temp_paths.append(aligned_wav)
            audio_start = seg.audio_start_ts if seg.audio_start_ts is not None else seg.started_ts
            video_f0 = seg.video_frame0_ts if seg.video_frame0_ts is not None else seg.started_ts
            diag = align_audio_to_video(
                raw_wav=seg.raw_wav_path,
                out_wav=aligned_wav,
                audio_start_ts=audio_start,
                video_frame0_ts=video_f0,
                target_duration_sec=target_dur,
                sr=seg.audio_sr,
                audio_wall_end_ts=seg.audio_last_chunk_ts,
            )
            offset_ms = float(diag["offset_ms"])
            audio_kbps = int(profile.get("audio_kbps", 96))
            ac = "1" if profile.get("mono", True) else "2"
            cmd = [
                ffmpeg_path,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(seg.video_path),
                "-i",
                str(aligned_wav),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                f"{audio_kbps}k",
                "-ac",
                ac,
                "-ar",
                "48000",
                "-movflags",
                "+faststart",
                str(seg_mp4),
            ]
        else:
            cmd = [
                ffmpeg_path,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(seg.video_path),
                "-c:v",
                "copy",
                "-an",
                "-movflags",
                "+faststart",
                str(seg_mp4),
            ]

        res = _run_quick(cmd, timeout=180.0)
        if res is None or res.returncode != 0 or not seg_mp4.is_file() or seg_mp4.stat().st_size == 0:
            err = (res.stderr or "").strip() if res is not None else "ffmpeg timeout"
            raise RuntimeError(f"Ошибка сборки видео-сегмента: {err[:240]}")
        return seg_mp4, offset_ms

    def _cleanup_temp_paths(self, paths: list[Path]) -> None:
        for p in paths:
            try:
                p.unlink(missing_ok=True)
            except Exception:
                pass

    def finish_stop(self, pending: dict[str, Any]) -> dict[str, Any]:
        """Align PCM audio, concat video/PCM cleanly, encode AAC once, extract thumbnail."""
        segs: list[_Segment] = pending["segments"]
        session_id: str = pending["session_id"]
        profile_key: str = pending["profile_key"]
        profile: dict[str, Any] = pending["profile"]
        backend: str = pending["backend"]
        encoder: str = pending["encoder"]
        dev_name: str = pending["device"]
        record_mic: bool = pending["record_mic"]
        temp_paths: list[Path] = list(pending["temp_paths"])

        ffmpeg_path = FFMPEG_PATH or shutil.which("ffmpeg")
        try:
            if not ffmpeg_path:
                raise RuntimeError("Для сохранения видео нужен ffmpeg")

            target_sr = 48000
            has_any_mic = bool(
                record_mic
                and any(
                    seg.video_path.is_file()
                    and seg.video_path.stat().st_size > 0
                    and seg.raw_wav_path is not None
                    and seg.raw_wav_path.is_file()
                    and seg.audio_frames > 0
                    for seg in segs
                )
            )

            video_parts: list[Path] = []
            audio_parts: list[Path] = []
            sync_offsets: list[float] = []
            for seg in segs:
                with self._lock:
                    if self._abort_saving:
                        raise RuntimeError("Сохранение прервано")
                vpart, apart, offset_ms = self._prepare_segment_parts(
                    seg, session_id, has_any_mic, temp_paths, target_sr=target_sr
                )
                if vpart is not None:
                    video_parts.append(vpart)
                if apart is not None:
                    audio_parts.append(apart)
                if offset_ms is not None:
                    sync_offsets.append(offset_ms)

            if not video_parts:
                tail = ""
                if segs and segs[-1].stderr_tail:
                    tail = ": " + " | ".join(list(segs[-1].stderr_tail)[-4:])
                raise RuntimeError(f"Видео не записалось (пустой сегмент){tail}")

            if hasattr(self._store, "ensure_video_dir"):
                out_dir = Path(self._store.ensure_video_dir())
            else:
                out_dir = Path(self._store.ensure_recordings_dir()) / "Video"
            out_dir.mkdir(parents=True, exist_ok=True)

            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            dest = out_dir / f"{stamp}.mp4"
            idx = 1
            while dest.exists():
                dest = out_dir / f"{stamp}_{idx}.mp4"
                idx += 1

            # Step 1: Assemble video-only stream (zero AAC priming shift across pauses)
            if len(video_parts) == 1:
                video_input = video_parts[0]
            else:
                list_file = TMP_DIR / f"vconcat_{session_id}.txt"
                vcat_mkv = TMP_DIR / f"vcat_{session_id}.mkv"
                temp_paths.extend([list_file, vcat_mkv])
                lines = []
                for p in video_parts:
                    escaped = p.resolve().as_posix().replace("'", r"'\''")
                    lines.append(f"file '{escaped}'")
                list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
                rc, err = self._run_tracked(
                    [
                        ffmpeg_path,
                        "-y",
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-f",
                        "concat",
                        "-safe",
                        "0",
                        "-i",
                        str(list_file),
                        "-c",
                        "copy",
                        str(vcat_mkv),
                    ],
                    timeout=180.0,
                )
                if rc != 0 or not vcat_mkv.is_file() or vcat_mkv.stat().st_size == 0:
                    raise RuntimeError(f"Ошибка склейки пауз: {err[:240]}")
                video_input = vcat_mkv

            # Step 2: Concat aligned PCM WAVs in Python (exact sample count, zero overlap)
            audio_input: Path | None = None
            if has_any_mic and audio_parts:
                if len(audio_parts) == 1:
                    audio_input = audio_parts[0]
                else:
                    acat_wav = TMP_DIR / f"vacat_{session_id}.wav"
                    temp_paths.append(acat_wav)
                    with sf.SoundFile(
                        str(acat_wav),
                        mode="w",
                        samplerate=target_sr,
                        channels=1,
                        subtype="PCM_16",
                    ) as out_sf:
                        for wp in audio_parts:
                            with sf.SoundFile(str(wp), mode="r") as in_sf:
                                while True:
                                    block = in_sf.read(65536, dtype="int16", always_2d=False)
                                    if len(block) == 0:
                                        break
                                    out_sf.write(block)
                    audio_input = acat_wav

            # Step 3: Final single-pass mux (encode AAC once into +faststart MP4)
            if audio_input is not None:
                audio_kbps = int(profile.get("audio_kbps", 96))
                ac = "1" if profile.get("mono", True) else "2"
                mux_cmd = [
                    ffmpeg_path,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(video_input),
                    "-i",
                    str(audio_input),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    f"{audio_kbps}k",
                    "-ac",
                    ac,
                    "-ar",
                    str(target_sr),
                    "-movflags",
                    "+faststart",
                    str(dest),
                ]
            else:
                mux_cmd = [
                    ffmpeg_path,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(video_input),
                    "-c:v",
                    "copy",
                    "-an",
                    "-movflags",
                    "+faststart",
                    str(dest),
                ]
            rc, err = self._run_tracked(mux_cmd, timeout=180.0)
            if rc != 0 or not dest.is_file() or dest.stat().st_size == 0:
                dest.unlink(missing_ok=True)
                with self._lock:
                    if self._abort_saving:
                        raise RuntimeError("Сохранение прервано")
                raise RuntimeError(f"Ошибка сборки видео: {err[:240]}")

            info = probe_video_info(dest)
            dur = float(info["duration_sec"])
            if dur < 0.25:
                dest.unlink(missing_ok=True)
                raise RuntimeError("Слишком короткая запись (< 0.25 с)")

            width = int(info["width"])
            height = int(info["height"])
            fps = float(info["fps"]) if info["fps"] > 0 else float(profile.get("fps", 12))
            has_audio = bool(info["has_audio"])

            THUMBS_DIR.mkdir(parents=True, exist_ok=True)
            thumb_file = THUMBS_DIR / f"{dest.stem}.png"
            thumb_path = str(thumb_file) if extract_video_thumbnail(dest, thumb_file) else ""

            st = dest.stat()
            dt = datetime.fromtimestamp(st.st_mtime)
            if hasattr(self._store, "upsert_meta"):
                meta_fields: dict[str, Any] = {
                    "duration_sec": round(dur, 2),
                    "width": width,
                    "height": height,
                    "fps": round(fps, 2),
                    "encoder": encoder,
                    "backend": backend,
                    "has_audio": has_audio,
                    "device": dev_name,
                    "profile": profile_key,
                    "copied": False,
                    "note": "",
                    "thumb_path": thumb_path,
                }
                if sync_offsets:
                    meta_fields["sync_offset_ms"] = sync_offsets[0]
                self._store.upsert_meta(f"video:{dest.name}", **meta_fields)

            return {
                "filename": dest.name,
                "path": str(dest),
                "ext": dest.suffix.lower().lstrip("."),
                "kind": "video",
                "size_bytes": st.st_size,
                "size_label": format_size(st.st_size),
                "duration_sec": round(dur, 2),
                "duration_label": format_duration(dur),
                "width": width,
                "height": height,
                "fps": round(fps, 2),
                "encoder": encoder,
                "backend": backend,
                "has_audio": has_audio,
                "created_ts": st.st_mtime,
                "created_label": human_date_label(dt),
                "date_short": dt.strftime("%d.%m"),
                "time_label": dt.strftime("%H:%M"),
                "note": "",
                "copied": False,
                "device": dev_name,
                "thumb_path": thumb_path,
            }
        finally:
            self._watchdog_stop.set()
            self._cleanup_temp_paths(temp_paths)
            with self._lock:
                self.state = "idle"
                self._session_id = ""
                self._current_seg = None
                self._segments = []
                self._completed_elapsed = 0.0
                self._auto_stop_fired = False
                self._abort_saving = False
                self.active_backend = ""
                self.active_encoder = ""
                self.active_profile = ""
                self.active_resolution = ""
                self.active_device = ""
                self.active_region = None
                self.level = 0.0
                self.live_db = -96.0
                self.peak_db = -96.0
                self.levels = deque([0.0] * LEVEL_BARS, maxlen=LEVEL_BARS)
                self._acc.clear()

    def stop(self) -> dict[str, Any]:
        return self.finish_stop(self.begin_stop())

    def status(self) -> dict[str, Any]:
        with self._lock:
            elapsed = self._completed_elapsed
            cur = self._current_seg
            if self.state == "recording" and cur is not None:
                base = cur.video_frame0_ts if cur.video_frame0_ts is not None else cur.started_ts
                elapsed += max(0.0, time.perf_counter() - base)
            return {
                "state": self.state,
                "elapsed_sec": elapsed,
                "level": self.level,
                "live_db": self.live_db,
                "peak_db": self.peak_db,
                "levels": list(self.levels),
                "device": self.active_device,
                "profile": self.active_profile,
                "backend": self.active_backend,
                "encoder": self.active_encoder,
                "resolution": self.active_resolution,
                "fps": self._session_fps if self.state != "idle" else 0,
                "record_mic": self._session_record_mic if self.state != "idle" else bool(
                    self._store.get("video_record_mic", True)
                ),
                "error": self.last_error,
                "warning": self.last_warning,
            }
