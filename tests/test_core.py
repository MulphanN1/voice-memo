"""Unit tests for Voice Memo core helpers (hardware-independent)."""

from datetime import datetime, timedelta
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import store
from audio_engine import compute_peaks_from_samples, dbfs_to_norm
from updater import _parse_expected_sha, is_newer, parse_version
from win_helpers import parse_hotkey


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
