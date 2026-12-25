"""Unit tests for Voice Memo core helpers (hardware-independent)."""

from datetime import datetime, timedelta
from pathlib import Path
import sys

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import store
from audio_engine import compute_peaks_from_samples, dbfs_to_norm
from updater import _parse_expected_sha, is_newer, parse_version
from video_engine import (
    VIDEO_PROFILES,
    align_audio_to_video,
    choose_monitor_for_region,
    compute_scaled_size,
    parse_showinfo_frame,
    parse_showinfo_frame0,
)
from win_helpers import (
    HOTKEY_ID_AUDIO,
    HOTKEY_ID_REGION,
    HOTKEY_ID_VIDEO,
    REGION_HOTKEY_QUICK_PRESETS,
    VIDEO_HOTKEY_QUICK_PRESETS,
    parse_hotkey,
)


def test_format_duration_and_timer():
    assert store.format_duration(0) == "0:00"
    assert store.format_duration(65) == "1:05"
    assert store.format_duration(3661) == "1:01:01"
    assert store.format_timer(14.3) == "00:14.3"
    assert store.format_size(512) == "512 Б"
    assert store.format_size(2048) == "2 КБ"


def test_human_date_label():
    now = datetime.now()
    assert store.human_date_label(now).startswith("Сегодня ")
    assert store.human_date_label(now - timedelta(days=1)).startswith("Вчера ")
    old = datetime(2025, 3, 5, 19, 42)
    assert store.human_date_label(old) == "05.03 · 19:42"


def test_parse_hotkey():
    assert parse_hotkey("Pause") is not None
    assert parse_hotkey("F9") is not None
    assert parse_hotkey("Ctrl+Alt+V") is not None
    assert parse_hotkey("") is None
    assert parse_hotkey("NoSuchKey") is None


def test_peaks_and_dbfs():
    assert dbfs_to_norm(0.0) == 0.0
    assert 0.0 < dbfs_to_norm(0.1) < 1.0
    assert dbfs_to_norm(1.0) == 1.0

    t = np.linspace(0, 1, 4000, dtype=np.float32)
    wave = np.sin(2 * np.pi * 440 * t)
    peaks = compute_peaks_from_samples(wave, bars=36)
    assert len(peaks) == 36
    assert all(0.08 <= v <= 1.0 for v in peaks)
    silent = compute_peaks_from_samples(np.zeros(1000, dtype=np.float32), bars=12)
    assert len(silent) == 12
    assert all(v == 0.08 for v in silent)


def test_updater_version_and_sha():
    assert parse_version("v2.0.1") == (2, 0, 1)
    assert is_newer("v2.0.1", "2.0.0") is True
    assert is_newer("v2.0.0", "2.0.0") is False
    assert is_newer("v1.9.9", "2.0.0") is False
    assert is_newer("v2.1", "2.0.9") is True
    sha = "a" * 64
    sample = f"{sha}  VoiceMemo-v2.0.1-Windows-x64.exe\n"
    assert _parse_expected_sha(sample, "VoiceMemo-v2.0.1-Windows-x64.exe") == sha
    assert _parse_expected_sha(sample, "other.exe") == ""


def test_video_scaled_size_and_profiles():
    ui = VIDEO_PROFILES["ai_ui"]
    assert compute_scaled_size(2560, 1440, ui) == (1920, 1080)
    assert compute_scaled_size(1440, 2560, ui) == (1080, 1920)
    assert compute_scaled_size(800, 600, ui) == (800, 600)
    assert compute_scaled_size(1919, 1079, ui) == (1918, 1078)
    w, h = compute_scaled_size(1920, 500, VIDEO_PROFILES["ai_fast"])
    assert w == 1280 and h % 2 == 0 and w % 2 == 0


def test_showinfo_and_region_selection():
    line0 = "[Parsed_showinfo_3 @ 0x1] n:   0 pts:      0 pts_time:0       duration:0"
    line1 = "[Parsed_showinfo_3 @ 0x1] n:  12 pts: 1000000 pts_time:1.00025 duration:0"
    assert parse_showinfo_frame0(line0) is True
    assert parse_showinfo_frame0(line1) is False
    assert parse_showinfo_frame(line1) == (12, 1.00025)

    mons = [
        {"hmonitor": 1, "device": "D1", "primary": True, "left": 0, "top": 0, "width": 2560, "height": 1440},
        {"hmonitor": 2, "device": "D2", "primary": False, "left": 2560, "top": 0, "width": 1440, "height": 2560},
    ]
    m, crop, spans = choose_monitor_for_region((100, 200, 800, 600), mons)
    assert m is not None and m["hmonitor"] == 1 and spans is False
    assert crop == (100, 200, 1660, 640)
    _, _, spans2 = choose_monitor_for_region((2200, 100, 800, 600), mons)
    assert spans2 is True


def test_align_audio_to_video(tmp_path: Path):
    sr = 48000
    raw = tmp_path / "raw.wav"
    out = tmp_path / "aligned.wav"
    # Impulse at exactly t = 0.500s in raw audio
    buf = np.zeros(sr * 2, dtype=np.float32)
    buf[int(0.500 * sr)] = 0.9
    sf.write(str(raw), buf, sr, subtype="PCM_16")

    # Video frame 0 happened 200ms after audio started -> impulse should shift to t = 0.300s
    diag = align_audio_to_video(raw, out, audio_start_ts=100.0, video_frame0_ts=100.2, target_duration_sec=1.5, sr=sr)
    data, out_sr = sf.read(str(out), dtype="float32")
    assert out_sr == sr
    assert abs(diag["offset_ms"] - 200.0) < 1.0
    assert len(data) == int(1.5 * sr)
    peak_idx = int(np.argmax(np.abs(data)))
    assert abs(peak_idx - int(0.300 * sr)) <= 2

    # Negative offset: video started 100ms before audio -> impulse shifts to t = 0.600s
    align_audio_to_video(raw, out, audio_start_ts=100.1, video_frame0_ts=100.0, target_duration_sec=1.5, sr=sr)
    data2, _ = sf.read(str(out), dtype="float32")
    peak_idx2 = int(np.argmax(np.abs(data2)))
    assert abs(peak_idx2 - int(0.600 * sr)) <= 2


def test_hotkey_slots_and_presets():
    assert len({HOTKEY_ID_AUDIO, HOTKEY_ID_VIDEO, HOTKEY_ID_REGION}) == 3
    for spec in VIDEO_HOTKEY_QUICK_PRESETS:
        assert parse_hotkey(spec) is not None
    for spec in REGION_HOTKEY_QUICK_PRESETS:
        assert parse_hotkey(spec) is not None
    assert parse_hotkey("NUM+") is not None
    assert parse_hotkey("Shift+Num+") is not None
    assert parse_hotkey("A+B") is None
    assert parse_hotkey("Ctrl++A") is None


def test_store_and_updater_hardening(tmp_path: Path):
    import math
    from updater import download_and_verify, is_newer

    assert store.format_duration(math.inf) == "0:00"
    assert store.format_duration(-5) == "0:00"
    assert is_newer("v2.1.0-rc1", "2.1.0") is False
    assert is_newer("v2.1.0", "2.1.0-rc1") is True

    try:
        download_and_verify({"exe_url": "https://example.com/a.exe", "sums_url": ""}, "2.1.0")
        assert False, "Expected RuntimeError when sums_url is empty"
    except RuntimeError:
        pass

    vs = store.VoiceStore()
    vs.settings["recordings_dir"] = str(tmp_path / "rec")
    vs.settings["video_dir"] = str(tmp_path / "vid")
    rec_dir = vs.ensure_recordings_dir()
    vs.ensure_video_dir()
    (rec_dir / "a..b.ogg").write_bytes(b"ok")
    assert vs.resolve_safe("a..b.ogg").name == "a..b.ogg"
    for bad in ("a.ogg:stream.ogg", "..", ".", "sub/a.ogg", "C:a.ogg"):
        try:
            vs.resolve_safe(bad)
            assert False, f"Expected ValueError for {bad!r}"
        except ValueError:
            pass
    assert vs.list_recordings(limit=-1) == []
    assert vs.list_recordings(limit=0) == []

    # Cross-monitor 5% overlap must report spans_multiple=True
    mons = [
        {"hmonitor": 1, "device": "D1", "primary": True, "left": 0, "top": 0, "width": 2560, "height": 1440, "orientation": 0},
        {"hmonitor": 2, "device": "D2", "primary": False, "left": -1440, "top": 0, "width": 1440, "height": 2560, "orientation": 90},
    ]
    _, _, spans = choose_monitor_for_region((-50, 100, 1000, 500), mons)
    assert spans is True

    # Bubble island settings validation
    cfg = {"format": "ogg", "pill_behavior": "invalid", "pill_position": "moon"}
    store._normalize_settings(cfg)
    assert cfg["pill_behavior"] == "on_record"
    assert cfg["pill_position"] == "top_center"
