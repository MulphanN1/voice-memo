"""Raw WASAPI microphone engine, real waveform peaks, live input monitor, seekable player."""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
import ctypes
from datetime import datetime
import io
import math
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import uuid
import wave
from typing import Any, Callable

import numpy as np
import sounddevice as sd
import soundfile as sf

_PA_LOCK = threading.RLock()
_TONE_CACHE: dict[str, bytes] = {}


@contextmanager
def _com_init():
    """Ensure COM is initialized on Windows worker threads before PortAudio WASAPI calls."""
    if sys.platform != "win32":
        yield
        return
    hr = -1
    try:
        hr = int(ctypes.windll.ole32.CoInitializeEx(None, 0))
    except Exception:
        hr = -1
    try:
        yield
    finally:
        if hr in (0, 1):
            try:
                ctypes.windll.ole32.CoUninitialize()
            except Exception:
                pass

from store import (
    CREATE_NO_WINDOW,
    FFMPEG_PATH,
    TMP_DIR,
    VALID_FORMATS,
    VoiceStore,
    format_duration,
    format_size,
    human_date_label,
)

LEVEL_BARS = 48
PEAK_BARS = 36
MAX_RECORDING_SEC = 30 * 60


def dbfs_to_norm(rms: float) -> float:
    if rms <= 1e-6:
        return 0.0
    db = 20.0 * math.log10(rms)
    return max(0.0, min(1.0, (db + 54.0) / 48.0))


def compute_peaks_from_samples(samples: np.ndarray, bars: int = PEAK_BARS) -> list[float]:
    if samples.size == 0:
        return [0.08] * bars
    mono = np.abs(samples.reshape(-1))
    chunks = np.array_split(mono, bars)
    raw = [float(np.sqrt(np.mean(np.square(c)))) if c.size else 0.0 for c in chunks]
    peak = max(raw) if raw else 0.0
    if peak <= 1e-5:
        return [0.08] * bars
    return [round(max(0.08, min(1.0, (v / peak) ** 0.72)), 3) for v in raw]


def compute_peaks_file(path: Path, bars: int = PEAK_BARS) -> list[float]:
    """Decode audio file briefly to compute real normalized waveform bars."""
    try:
        if path.suffix.lower() == ".wav":
            data, _ = sf.read(str(path), dtype="float32", always_2d=True)
            mono = data.mean(axis=1)
            return compute_peaks_from_samples(mono, bars)
        if not FFMPEG_PATH:
            return []
        res = subprocess.run(
            [
                FFMPEG_PATH,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(path),
                "-f",
                "f32le",
                "-acodec",
                "pcm_f32le",
                "-ac",
                "1",
                "-ar",
                "8000",
                "-",
            ],
            capture_output=True,
            timeout=10,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode != 0 or not res.stdout:
            return []
        arr = np.frombuffer(res.stdout, dtype=np.float32)
        return compute_peaks_from_samples(arr, bars)
    except Exception:
        return []


def list_input_devices() -> list[dict[str, Any]]:
    """Return deduplicated input devices, preferring Windows WASAPI."""
    try:
        with _PA_LOCK:
            devices = sd.query_devices()
            hostapis = sd.query_hostapis()
    except Exception:
        return []

    wasapi_default_idx: int | None = None
    for h in hostapis:
        if h.get("name") == "Windows WASAPI":
            cand = int(h.get("default_input_device", -1))
            if cand >= 0:
                wasapi_default_idx = cand
            break

    default_in: int | None = wasapi_default_idx
    if default_in is None:
        try:
            d = sd.default.device
            default_in = d[0] if isinstance(d, (list, tuple)) else int(d)
        except Exception:
            default_in = None

    default_name = ""
    if default_in is not None and 0 <= default_in < len(devices):
        default_name = str(devices[default_in].get("name", "")).strip()
    default_prefix = default_name.lower()[:28] if default_name else ""

    skip = ("microsoft sound mapper", "primary sound capture driver", "stereo mix")
    api_prio = {"Windows WASAPI": 0, "MME": 1, "Windows DirectSound": 2, "Windows WDM-KS": 3}

    best: dict[str, dict[str, Any]] = {}
    for idx, dev in enumerate(devices):
        max_ch = int(dev.get("max_input_channels", 0) or 0)
        if max_ch <= 0:
            continue
        name = str(dev.get("name", "")).strip()
        lower = name.lower()
        if not name or any(s in lower for s in skip):
            continue
        host_name = str(hostapis[int(dev.get("hostapi", 0) or 0)].get("name", ""))
        prio = api_prio.get(host_name, 9)
        if prio >= 3:
            continue
        key = lower[:28]
        is_def = bool(
            (idx == default_in)
            or (
                default_prefix
                and (lower.startswith(default_prefix) or default_prefix.startswith(lower[:28]))
            )
        )
        cand = {
            "index": idx,
            "name": name,
            "hostapi": host_name,
            "channels": max_ch,
            "samplerate": int(dev.get("default_samplerate", 48000) or 48000),
            "is_default": is_def,
            "_prio": prio,
        }
        prev = best.get(key)
        if prev is None or prio < prev["_prio"]:
            best[key] = cand

    items = sorted(
        best.values(),
        key=lambda x: (0 if x["is_default"] else 1, x["_prio"], x["name"].lower()),
    )
    for x in items:
        x.pop("_prio", None)
    return items


def resolve_device(requested: str, devices: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    devs = devices if devices is not None else list_input_devices()
    if not devs:
        raise RuntimeError("В системе не найден микрофон")
    want = requested.strip().lower()
    if want:
        for d in devs:
            if d["name"].lower() == want:
                return d
        for d in devs:
            if want in d["name"].lower():
                return d
    for d in devs:
        if d["is_default"]:
            return d
    return devs[0]


def _build_tone_wav(kind: str) -> bytes:
    cached = _TONE_CACHE.get(kind)
    if cached is not None:
        return cached
    sr = 44100
    if kind == "start":
        freqs = [(580.0, 0.04), (820.0, 0.05)]
    elif kind == "stop":
        freqs = [(740.0, 0.04), (500.0, 0.055)]
    elif kind == "cancel":
        freqs = [(420.0, 0.065)]
    else:
        freqs = [(660.0, 0.04)]
    chunks: list[np.ndarray] = []
    for hz, dur in freqs:
        t = np.linspace(0.0, dur, int(sr * dur), endpoint=False, dtype=np.float32)
        env = np.sin(np.pi * t / dur) ** 0.7
        chunks.append(0.10 * env * np.sin(2.0 * np.pi * hz * t))
    pcm = (np.clip(np.concatenate(chunks), -1.0, 1.0) * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    data = buf.getvalue()
    _TONE_CACHE[kind] = data
    return data


def play_tone(kind: str) -> None:
    """Play soft UI beep via Windows winsound (never touches PortAudio / sounddevice)."""
    if sys.platform != "win32":
        return
    try:
        import winsound
        winsound.PlaySound(_build_tone_wav(kind), winsound.SND_MEMORY | winsound.SND_ASYNC)
    except Exception:
        pass


class MicMonitor:
    """Lightweight non-recording level monitor for Settings audio check."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._op_lock = threading.Lock()
        self._stream: sd.InputStream | None = None
        self.level = 0.0
        self.db = -96.0
        self.active = False

    def _cb(self, indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
        mono = indata.mean(axis=1, dtype=np.float32) if indata.ndim == 2 and indata.shape[1] > 1 else np.asarray(indata, dtype=np.float32).reshape(-1)
        rms = float(np.sqrt(np.mean(np.square(mono)))) if mono.size else 0.0
        peak = float(np.max(np.abs(mono))) if mono.size else 0.0
        db = 20.0 * math.log10(peak) if peak > 1e-6 else -96.0
        with self._lock:
            self.level = dbfs_to_norm(rms)
            self.db = max(db, self.db * 0.85 + db * 0.15) if db > -90 else -96.0

    def start(self, device_name: str = "") -> None:
        with self._op_lock:
            self._stop_unlocked()
            try:
                dev = resolve_device(device_name)
            except Exception:
                return
            sr = int(dev["samplerate"] or 48000)
            max_ch = max(1, min(2, int(dev["channels"] or 1)))
            for ch in ([1, max_ch] if max_ch > 1 else [1]):
                stream: sd.InputStream | None = None
                try:
                    with _com_init(), _PA_LOCK:
                        stream = sd.InputStream(
                            device=dev["index"],
                            samplerate=sr,
                            channels=ch,
                            dtype="float32",
                            blocksize=max(512, int(sr * 0.05)),
                            callback=self._cb,
                        )
                        stream.start()
                    with self._lock:
                        self._stream = stream
                        self.active = True
                        self.level = 0.0
                        self.db = -96.0
                    return
                except Exception:
                    if stream is not None:
                        with _PA_LOCK:
                            try:
                                stream.close()
                            except Exception:
                                pass

    def read(self) -> tuple[float, float]:
        with self._lock:
            return self.level, self.db

    def _stop_unlocked(self) -> None:
        with self._lock:
            stream = self._stream
            self._stream = None
            self.active = False
            self.level = 0.0
            self.db = -96.0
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

    def stop(self) -> None:
        with self._op_lock:
            self._stop_unlocked()


class AudioRecorder:
    def __init__(self, store: VoiceStore) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._op_lock = threading.Lock()
        self._io_lock = threading.Lock()
        self.state = "idle"  # idle | recording | paused | saving
        self._stream: sd.InputStream | None = None
        self._wav: sf.SoundFile | None = None
        self._active_audio = False
        self._tmp_wav: Path | None = None
        self._session_id = ""
        self._auto_stop_fired = False
        self.active_device = ""
        self.active_format = "ogg"
        self._sr = 48000
        self._frames = 0
        self._status_frames = 0
        self.level = 0.0
        self.live_db = -96.0
        self.peak_db = -96.0
        self.levels: deque[float] = deque([0.0] * LEVEL_BARS, maxlen=LEVEL_BARS)
        self._acc: list[float] = []
        self.last_error = ""
        self.on_auto_stop: Callable[[dict[str, Any] | None, str], None] | None = None

    def _callback(self, indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
        try:
            if indata.ndim == 2 and indata.shape[1] > 1:
                mono = indata.mean(axis=1, dtype=np.float32)
            else:
                mono = np.asarray(indata, dtype=np.float32).reshape(-1)
            rms = float(np.sqrt(np.mean(np.square(mono)))) if mono.size else 0.0
            peak = float(np.max(np.abs(mono))) if mono.size else 0.0
            norm = dbfs_to_norm(rms)
            db = 20.0 * math.log10(peak) if peak > 1e-6 else -96.0

            with self._lock:
                st = self.state
            if st == "paused":
                with self._lock:
                    if self.state == "paused":
                        self.level = norm * 0.2
                        self.live_db = -96.0
                return
            if st != "recording":
                return

            with self._io_lock:
                if not self._active_audio or self._wav is None:
                    return
                self._wav.write(np.clip(mono, -1.0, 1.0))
                self._frames += int(frames)
                cur_frames = self._frames
                cur_sr = self._sr

            auto_stop = False
            session_id = ""
            with self._lock:
                if self.state == "recording":
                    self._status_frames = cur_frames
                    self.level = norm
                    self.live_db = db
                    self.peak_db = max(self.peak_db, db)
                    self._acc.append(norm)
                    if len(self._acc) >= 2:
                        self.levels.append(max(self._acc))
                        self._acc.clear()
                    if not self._auto_stop_fired and cur_frames >= MAX_RECORDING_SEC * cur_sr:
                        self._auto_stop_fired = True
                        session_id = self._session_id
                        auto_stop = True
            if auto_stop:
                threading.Thread(
                    target=self._do_auto_stop, args=(session_id,), daemon=True
                ).start()
        except Exception as exc:
            with self._lock:
                self.last_error = f"Ошибка записи: {exc}"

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

    def start(self) -> None:
        with self._op_lock:
            with self._lock:
                if self.state != "idle":
                    return
                self.last_error = ""

            dev = resolve_device(str(self._store.get("device_name", "")))
            fmt = str(self._store.get("format", "ogg")).lower()
            if fmt not in VALID_FORMATS or (fmt in ("ogg", "m4a") and not FFMPEG_PATH):
                fmt = "wav"

            tmp_wav = TMP_DIR / f"rec_{uuid.uuid4().hex[:10]}.wav"
            sr = int(dev["samplerate"] or 48000)
            max_ch = max(1, min(2, int(dev["channels"] or 1)))
            blocksize = max(512, int(sr * 0.04))

            wav = sf.SoundFile(str(tmp_wav), mode="w", samplerate=sr, channels=1, subtype="PCM_16")
            with self._io_lock:
                self._wav = wav
                self._frames = 0
                self._active_audio = True
            with self._lock:
                self._session_id = uuid.uuid4().hex[:10]
                self._auto_stop_fired = False
                self._sr = sr
                self._status_frames = 0
                self._tmp_wav = tmp_wav
                self.active_device = dev["name"]
                self.active_format = fmt
                self.level = 0.0
                self.live_db = -96.0
                self.peak_db = -96.0
                self.levels = deque([0.0] * LEVEL_BARS, maxlen=LEVEL_BARS)
                self._acc.clear()
                self.state = "recording"

            stream: sd.InputStream | None = None
            last_err: Exception | None = None
            for ch_try in ([1, max_ch] if max_ch > 1 else [1]):
                try:
                    with _com_init(), _PA_LOCK:
                        stream = sd.InputStream(
                            device=dev["index"],
                            samplerate=sr,
                            channels=ch_try,
                            dtype="float32",
                            blocksize=blocksize,
                            callback=self._callback,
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
                with self._io_lock:
                    self._active_audio = False
                    self._wav = None
                    self._frames = 0
                with self._lock:
                    self.state = "idle"
                    self._session_id = ""
                    self._tmp_wav = None
                    self.active_device = ""
                wav.close()
                tmp_wav.unlink(missing_ok=True)
                raise RuntimeError(f"Не удалось открыть «{dev['name']}»: {last_err}")

            with self._lock:
                self._stream = stream

    def pause_toggle(self) -> str:
        with self._op_lock:
            with self._lock:
                cur_state = self.state
            if cur_state == "recording":
                with self._io_lock:
                    self._active_audio = False
                with self._lock:
                    self.state = "paused"
                    self.level = 0.0
                    self.live_db = -96.0
                return "paused"
            if cur_state == "paused":
                with self._io_lock:
                    self._active_audio = True
                with self._lock:
                    self.state = "recording"
                return "recording"
            return cur_state

    def _close_io(self, stream: sd.InputStream | None, wav: sf.SoundFile | None) -> None:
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

    def cancel(self) -> None:
        with self._op_lock:
            with self._lock:
                if self.state not in ("recording", "paused"):
                    return
                stream, tmp_wav = self._stream, self._tmp_wav
                self._stream = None
                self._tmp_wav = None
                self.state = "idle"
                self._session_id = ""
                self._auto_stop_fired = False
                self._status_frames = 0
                self.level = 0.0
                self.live_db = -96.0
                self.levels = deque([0.0] * LEVEL_BARS, maxlen=LEVEL_BARS)
                self._acc.clear()
            with self._io_lock:
                self._active_audio = False
                wav = self._wav
                self._wav = None
                self._frames = 0
            self._close_io(stream, wav)
            if tmp_wav:
                tmp_wav.unlink(missing_ok=True)

    def _encode(self, src_wav: Path, fmt: str, out_dir: Path) -> Path:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        ext = fmt if (fmt == "wav" or FFMPEG_PATH) else "wav"
        dest = out_dir / f"{stamp}.{ext}"
        idx = 1
        while dest.exists():
            dest = out_dir / f"{stamp}_{idx}.{ext}"
            idx += 1

        if ext == "wav":
            shutil.move(str(src_wav), str(dest))
            return dest

        if ext == "ogg":
            cmd = [
                FFMPEG_PATH or "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(src_wav),
                "-c:a", "libopus", "-b:a", "64k", "-vbr", "on", "-application", "audio",
                str(dest),
            ]
        else:
            cmd = [
                FFMPEG_PATH or "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(src_wav),
                "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart",
                str(dest),
            ]

        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            creationflags=CREATE_NO_WINDOW,
        )
        if res.returncode != 0 or not dest.exists() or dest.stat().st_size == 0:
            dest.unlink(missing_ok=True)
            wav_dest = out_dir / f"{stamp}.wav"
            widx = 1
            while wav_dest.exists():
                wav_dest = out_dir / f"{stamp}_{widx}.wav"
                widx += 1
            shutil.move(str(src_wav), str(wav_dest))
            return wav_dest

        src_wav.unlink(missing_ok=True)
        return dest

    def _begin_stop_unlocked(self) -> tuple[Path | None, str, str, int, int]:
        with self._lock:
            if self.state not in ("recording", "paused"):
                raise RuntimeError("Запись не идёт")
            self.state = "saving"
            stream, tmp_wav = self._stream, self._tmp_wav
            self._stream = None
            self._tmp_wav = None
            fmt = self.active_format
            dev_name = self.active_device
            sr = self._sr
        with self._io_lock:
            self._active_audio = False
            wav = self._wav
            self._wav = None
            frames = self._frames
        self._close_io(stream, wav)
        return tmp_wav, fmt, dev_name, frames, sr

    def begin_stop(self) -> tuple[Path | None, str, str, int, int]:
        """Atomically transition recording/paused -> saving and detach active stream."""
        with self._op_lock:
            return self._begin_stop_unlocked()

    def finish_stop(self, pending: tuple[Path | None, str, str, int, int]) -> dict[str, Any]:
        tmp_wav, fmt, dev_name, frames, sr = pending
        dur = float(frames) / float(sr) if sr > 0 else 0.0
        try:
            if not tmp_wav or not tmp_wav.exists() or dur < 0.25:
                if tmp_wav:
                    tmp_wav.unlink(missing_ok=True)
                raise RuntimeError("Слишком короткая запись (< 0.25 с)")
            # Compute real peaks from the raw temp WAV before deleting/encoding (instant!)
            peaks = compute_peaks_file(tmp_wav, bars=PEAK_BARS)
            out_dir = self._store.ensure_recordings_dir()
            dest = self._encode(tmp_wav, fmt, out_dir)
            st = dest.stat()
            dt = datetime.fromtimestamp(st.st_mtime)
            self._store.upsert_meta(
                dest.name,
                duration_sec=round(dur, 2),
                device=dev_name,
                copied=False,
                note="",
                peaks=peaks,
            )
            return {
                "filename": dest.name,
                "path": str(dest),
                "ext": dest.suffix.lower().lstrip("."),
                "size_bytes": st.st_size,
                "size_label": format_size(st.st_size),
                "duration_sec": round(dur, 2),
                "duration_label": format_duration(dur),
                "created_ts": st.st_mtime,
                "created_label": human_date_label(dt),
                "date_short": dt.strftime("%d.%m"),
                "time_label": dt.strftime("%H:%M"),
                "note": "",
                "copied": False,
                "device": dev_name,
                "peaks": peaks,
            }
        finally:
            with self._io_lock:
                self._frames = 0
            with self._lock:
                self.state = "idle"
                self._session_id = ""
                self._auto_stop_fired = False
                self._status_frames = 0
                self.level = 0.0
                self.live_db = -96.0
                self.peak_db = -96.0
                self.levels = deque([0.0] * LEVEL_BARS, maxlen=LEVEL_BARS)
                self._acc.clear()

    def stop(self) -> dict[str, Any]:
        return self.finish_stop(self.begin_stop())

    def status(self) -> dict[str, Any]:
        with self._lock:
            elapsed = float(self._status_frames) / float(self._sr) if self._sr > 0 else 0.0
            return {
                "state": self.state,
                "elapsed_sec": elapsed,
                "level": self.level,
                "live_db": self.live_db,
                "peak_db": self.peak_db,
                "levels": list(self.levels),
                "device": self.active_device,
                "format": self.active_format,
                "error": self.last_error,
            }


class AudioPlayer:
    """Seekable audio player with natural-pitch playback speed (1x / 1.5x / 2x) via ffmpeg atempo."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stream: sd.OutputStream | None = None
        self._samples: np.ndarray | None = None
        self._sr = 48000
        self._pos = 0
        self._speed = 1.0
        self._orig_duration = 0.0
        self._play_token = 0
        self.playing_file = ""

    def _decode(self, path: Path, speed: float = 1.0) -> tuple[np.ndarray, int]:
        if path.suffix.lower() == ".wav" and abs(speed - 1.0) < 0.05:
            data, sr = sf.read(str(path), dtype="float32", always_2d=True)
            return data, int(sr)
        if not FFMPEG_PATH:
            raise RuntimeError("Для прослушивания нужен ffmpeg")
        sr = 48000
        cmd = [FFMPEG_PATH, "-hide_banner", "-loglevel", "error", "-i", str(path)]
        if abs(speed - 1.0) >= 0.05:
            cmd += ["-filter:a", f"atempo={speed:.2f}"]
        cmd += ["-f", "f32le", "-acodec", "pcm_f32le", "-ac", "1", "-ar", str(sr), "-"]
        res = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=CREATE_NO_WINDOW)
        if res.returncode != 0 or not res.stdout:
            raise RuntimeError("Не удалось декодировать аудио")
        arr = np.frombuffer(res.stdout, dtype=np.float32).reshape(-1, 1).copy()
        return arr, sr

    def _start_stream_unlocked(
        self,
        key: str,
        samples: np.ndarray,
        sr: int,
        start_ratio: float,
        speed: float,
    ) -> None:
        """Prepare playback state and start OutputStream OUTSIDE self._lock."""
        with self._lock:
            self._play_token += 1
            token = self._play_token
            self._samples = samples
            self._sr = sr
            self._pos = int(max(0.0, min(0.99, start_ratio)) * samples.shape[0])
            self._speed = speed
            self._orig_duration = (float(samples.shape[0]) / float(sr)) * speed
            self.playing_file = key
            self._stream = None

        def _cb(outdata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
            with self._lock:
                if self._play_token != token or self._samples is None:
                    outdata.fill(0)
                    raise sd.CallbackStop()
                end = min(self._pos + frames, self._samples.shape[0])
                chunk = self._samples[self._pos : end]
                n = chunk.shape[0]
                if n > 0:
                    if chunk.shape[1] == outdata.shape[1]:
                        outdata[:n] = chunk
                    else:
                        outdata[:n, 0] = chunk[:, 0]
                        if outdata.shape[1] > 1:
                            outdata[:n, 1:] = chunk[:, :1]
                if n < frames:
                    outdata[n:] = 0
                    self._pos = self._samples.shape[0]
                    raise sd.CallbackStop()
                self._pos = end

        def _done() -> None:
            with self._lock:
                if self._play_token == token and self.playing_file == key:
                    self._stream = None
                    self._samples = None
                    self.playing_file = ""
                    self._pos = 0
                    self._orig_duration = 0.0

        stream: sd.OutputStream | None = None
        try:
            with _com_init(), _PA_LOCK:
                stream = sd.OutputStream(
                    samplerate=sr,
                    channels=samples.shape[1],
                    dtype="float32",
                    callback=_cb,
                    finished_callback=_done,
                )
                stream.start()
        except Exception:
            if stream is not None:
                with _PA_LOCK:
                    try:
                        stream.close()
                    except Exception:
                        pass
            with self._lock:
                if self._play_token == token:
                    self._stream = None
                    self._samples = None
                    self.playing_file = ""
                    self._pos = 0
                    self._orig_duration = 0.0
            raise

        superseded = False
        with self._lock:
            if self._play_token == token:
                self._stream = stream
            else:
                superseded = True
        if superseded:
            self._close_stream(stream)

    def _close_stream(self, stream: sd.OutputStream | None) -> None:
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

    def toggle(self, path: Path, speed: float = 1.0, start_ratio: float = 0.0) -> bool:
        key = str(path)
        old_stream: sd.OutputStream | None = None
        with self._lock:
            if self.playing_file == key and self._stream is not None and start_ratio <= 0.001:
                old_stream = self._detach_unlocked()
                stopped = True
            else:
                old_stream = self._detach_unlocked()
                stopped = False
        self._close_stream(old_stream)
        if stopped:
            return False

        samples, sr = self._decode(path, speed=speed)
        if samples.shape[0] == 0:
            raise RuntimeError("Пустой аудиофайл")
        self._start_stream_unlocked(key, samples, sr, start_ratio, speed)
        return True

    def seek(self, ratio: float) -> None:
        r = max(0.0, min(0.995, ratio))
        with self._lock:
            if self._samples is not None:
                self._pos = int(r * self._samples.shape[0])

    def set_speed(self, speed: float) -> None:
        with self._lock:
            if abs(self._speed - speed) < 0.01:
                return
            if not self.playing_file or self._samples is None:
                self._speed = speed
                return
            key = self.playing_file
            ratio = float(self._pos) / float(max(1, self._samples.shape[0]))
            cur_token = self._play_token

        # Decode BEFORE stopping/detaching current stream so errors keep playback alive.
        samples, sr = self._decode(Path(key), speed=speed)
        if samples.shape[0] == 0:
            return

        with self._lock:
            if self.playing_file != key or self._play_token != cur_token:
                return
            ratio = float(self._pos) / float(max(1, self._samples.shape[0]))
            old_stream = self._detach_unlocked()
        self._close_stream(old_stream)
        self._start_stream_unlocked(key, samples, sr, ratio, speed)

    def progress(self) -> tuple[str, float, float, float]:
        """Returns (path, cur_sec_orig, total_sec_orig, ratio)."""
        with self._lock:
            if not self.playing_file or self._samples is None or self._sr <= 0:
                return "", 0.0, 0.0, 0.0
            ratio = float(self._pos) / float(max(1, self._samples.shape[0]))
            tot = self._orig_duration
            return self.playing_file, ratio * tot, tot, ratio

    def stop(self) -> None:
        with self._lock:
            old_stream = self._detach_unlocked()
        self._close_stream(old_stream)

    def _detach_unlocked(self) -> sd.OutputStream | None:
        self._play_token += 1
        stream = self._stream
        self._stream = None
        self._samples = None
        self.playing_file = ""
        self._pos = 0
        self._orig_duration = 0.0
        return stream
