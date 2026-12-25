"""Native Win32 helpers: global hotkey, wake-on-second-click IPC, PTT hold, paste, DWM dark frame."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, Qt, pyqtSignal

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
HOTKEY_ID_AUDIO = 0x564D
HOTKEY_ID_VIDEO = 0x564E
HOTKEY_ID_REGION = 0x564F
HOTKEY_ID = HOTKEY_ID_AUDIO
HOTKEY_SLOTS: dict[str, int] = {
    "audio": HOTKEY_ID_AUDIO,
    "video": HOTKEY_ID_VIDEO,
    "region": HOTKEY_ID_REGION,
}
_ID_TO_SLOT: dict[int, str] = {hid: slot for slot, hid in HOTKEY_SLOTS.items()}

WAIT_OBJECT_0 = 0x00000000
ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002
SYNCHRONIZE = 0x00100000

MUTEX_NAME = "Local\\MulphanVoiceMemoSingleInstance"
WAKE_EVENT_NAME = "Local\\MulphanVoiceMemoWakeEvent"

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
dwmapi = ctypes.windll.dwmapi

VK_MAP: dict[str, int] = {
    "SPACE": 0x20,
    "PAUSE": 0x13,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PGDN": 0x22,
    "SCROLL": 0x91,
    "NUMLOCK": 0x90,
    "CAPSLOCK": 0x14,
    "TILDE": 0xC0,
    "`": 0xC0,
    "MINUS": 0xBD,
    "EQUAL": 0xBB,
    "TAB": 0x09,
    "NUM0": 0x60,
    "NUM1": 0x61,
    "NUM2": 0x62,
    "NUM3": 0x63,
    "NUM4": 0x64,
    "NUM5": 0x65,
    "NUM6": 0x66,
    "NUM7": 0x67,
    "NUM8": 0x68,
    "NUM9": 0x69,
    "NUM*": 0x6A,
    "NUM+": 0x6B,
    "NUM-": 0x6D,
    "NUM.": 0x6E,
    "NUM/": 0x6F,
}
for i in range(1, 25):
    VK_MAP[f"F{i}"] = 0x6F + i
for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK_MAP[ch] = ord(ch)

QT_KEY_NAMES: dict[int, str] = {
    int(Qt.Key.Key_Pause): "Pause",
    int(Qt.Key.Key_ScrollLock): "Scroll",
    int(Qt.Key.Key_Insert): "Insert",
    int(Qt.Key.Key_Home): "Home",
    int(Qt.Key.Key_End): "End",
    int(Qt.Key.Key_PageUp): "PgUp",
    int(Qt.Key.Key_PageDown): "PgDn",
    int(Qt.Key.Key_Space): "Space",
    int(Qt.Key.Key_Tab): "Tab",
    int(Qt.Key.Key_QuoteLeft): "`",
    int(Qt.Key.Key_Minus): "Minus",
    int(Qt.Key.Key_Equal): "Equal",
    int(Qt.Key.Key_CapsLock): "CapsLock",
    int(Qt.Key.Key_NumLock): "NumLock",
}
for i in range(1, 25):
    QT_KEY_NAMES[int(getattr(Qt.Key, f"Key_F{i}"))] = f"F{i}"

HOTKEY_QUICK_PRESETS = ["Pause", "F9", "F8", "F10", "Ctrl+Alt+V", "Ctrl+Shift+Space"]
VIDEO_HOTKEY_QUICK_PRESETS = ["F10", "F8", "Ctrl+Shift+R", "Ctrl+Alt+S", "Scroll"]
REGION_HOTKEY_QUICK_PRESETS = ["Shift+F10", "Ctrl+Shift+A", "Alt+F10"]


_NUM_PLUS_SENTINEL = "\x00NUMPLUS\x00"


def format_qt_key_event(event) -> str | None:
    """Convert a PyQt QKeyEvent into a RegisterHotKey spec string, or None if invalid/modifier-only."""
    key = int(event.key())
    if key in (
        int(Qt.Key.Key_Control),
        int(Qt.Key.Key_Shift),
        int(Qt.Key.Key_Alt),
        int(Qt.Key.Key_AltGr),
        int(Qt.Key.Key_Meta),
        0,
        -1,
    ):
        return None
    mods = event.modifiers()
    if key == int(Qt.Key.Key_Plus) and (mods & Qt.KeyboardModifier.KeypadModifier):
        name = "Num+"
    else:
        name = QT_KEY_NAMES.get(key)
    if not name:
        if ord("A") <= key <= ord("Z") or ord("0") <= key <= ord("9"):
            name = chr(key)
        else:
            vk = int(event.nativeVirtualKey())
            if 0x60 <= vk <= 0x69:
                name = f"Num{vk - 0x60}"
            elif vk == 0x6B:
                name = "Num+"
            elif 0x70 <= vk <= 0x87:
                name = f"F{vk - 0x6F}"
            else:
                return None

    parts: list[str] = []
    if mods & Qt.KeyboardModifier.MetaModifier:
        parts.append("Win")
    if mods & Qt.KeyboardModifier.ControlModifier:
        parts.append("Ctrl")
    if mods & Qt.KeyboardModifier.AltModifier:
        parts.append("Alt")
    if mods & Qt.KeyboardModifier.ShiftModifier:
        parts.append("Shift")
    parts.append(name)
    spec = "+".join(parts)
    return spec if parse_hotkey(spec) else None


def parse_hotkey(spec: str) -> tuple[int, int] | None:
    if not spec or not spec.strip():
        return None
    normalized = spec.replace(" ", "").upper()
    normalized = normalized.replace("NUM+", _NUM_PLUS_SENTINEL)
    raw_parts = normalized.split("+")
    if any(not p for p in raw_parts):
        return None
    mods = MOD_NOREPEAT
    vk = 0
    for p in raw_parts:
        if p == _NUM_PLUS_SENTINEL:
            p = "NUM+"
        if p in ("CTRL", "CONTROL"):
            if mods & MOD_CONTROL:
                return None
            mods |= MOD_CONTROL
        elif p == "ALT":
            if mods & MOD_ALT:
                return None
            mods |= MOD_ALT
        elif p == "SHIFT":
            if mods & MOD_SHIFT:
                return None
            mods |= MOD_SHIFT
        elif p in ("WIN", "META", "SUPER"):
            if mods & MOD_WIN:
                return None
            mods |= MOD_WIN
        elif p in VK_MAP:
            if vk:
                return None
            vk = VK_MAP[p]
        else:
            return None
    return (mods, vk) if vk else None


def is_vk_down(vk: int) -> bool:
    return bool(vk and (user32.GetAsyncKeyState(vk) & 0x8000))


def modifiers_down() -> bool:
    for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            return True
    return False


def send_ctrl_v(press_enter: bool = False) -> None:
    VK_CONTROL = 0x11
    VK_V = 0x56
    VK_RETURN = 0x0D
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    if press_enter:
        time.sleep(0.03)
        user32.keybd_event(VK_RETURN, 0, 0, 0)
        user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)


def get_foreground_window() -> int:
    try:
        return int(user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def restore_foreground_window(hwnd: int) -> bool:
    if not hwnd:
        return False
    try:
        h = wintypes.HWND(int(hwnd))
        if not user32.IsWindow(h):
            return False
        return bool(user32.SetForegroundWindow(h))
    except Exception:
        return False


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, on_trigger) -> None:
        super().__init__()
        self._on_trigger = on_trigger

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam in _ID_TO_SLOT:
                    self._on_trigger(int(msg.wParam))
                    return True, 0
            except Exception:
                pass
        return False, 0


class GlobalHotkeyManager(QObject):
    triggered = pyqtSignal()
    slot_triggered = pyqtSignal(str)

    def __init__(self, app) -> None:
        super().__init__()
        self._app = app
        self._registered: dict[str, bool] = {slot: False for slot in HOTKEY_SLOTS}
        self._specs: dict[str, str] = {slot: "" for slot in HOTKEY_SLOTS}
        self._vks: dict[str, int] = {slot: 0 for slot in HOTKEY_SLOTS}
        self._parsed: dict[str, tuple[int, int] | None] = {slot: None for slot in HOTKEY_SLOTS}
        self._errors: dict[str, str] = {slot: "" for slot in HOTKEY_SLOTS}
        self._filter = GlobalHotkeyFilter(self._handle_hotkey_id)
        self._app.installNativeEventFilter(self._filter)

    @property
    def current_spec(self) -> str:
        return self._specs["audio"]

    @property
    def current_vk(self) -> int:
        return self._vks["audio"]

    def _handle_hotkey_id(self, hotkey_id: int) -> None:
        slot = _ID_TO_SLOT.get(hotkey_id)
        if not slot:
            return
        if slot == "audio":
            self.triggered.emit()
        self.slot_triggered.emit(slot)

    def get_slot_spec(self, slot: str) -> str:
        return self._specs.get(slot, "")

    def get_slot_vk(self, slot: str) -> int:
        return self._vks.get(slot, 0)

    def is_slot_registered(self, slot: str) -> bool:
        return bool(self._registered.get(slot, False))

    def get_slot_error(self, slot: str) -> str:
        return self._errors.get(slot, "")

    def register(self, spec: str) -> tuple[bool, str]:
        return self.register_slot("audio", spec)

    def unregister(self) -> None:
        self.unregister_slot("audio")

    def register_slot(self, slot: str, spec: str) -> tuple[bool, str]:
        if slot not in HOTKEY_SLOTS:
            return False, f"Неизвестный слот: {slot}"
        if not spec or not spec.strip():
            self.unregister_slot(slot)
            return True, ""
        parsed = parse_hotkey(spec)
        if not parsed:
            err = f"Неверная клавиша: {spec}"
            self._errors[slot] = err
            return False, err
        mods, vk = parsed
        for other_slot, other_parsed in self._parsed.items():
            if other_slot != slot and self._registered.get(other_slot) and other_parsed == (mods, vk):
                err = f"Клавиша {spec} уже назначена на другое действие"
                self._errors[slot] = err
                return False, err

        old_reg = self._registered.get(slot, False)
        old_spec = self._specs.get(slot, "")
        old_vk = self._vks.get(slot, 0)
        old_parsed = self._parsed.get(slot)
        if old_reg and old_parsed == (mods, vk):
            self._specs[slot] = spec
            self._errors[slot] = ""
            return True, ""

        if old_reg:
            try:
                user32.UnregisterHotKey(None, HOTKEY_SLOTS[slot])
            except Exception:
                pass
            self._registered[slot] = False

        ok = bool(user32.RegisterHotKey(None, HOTKEY_SLOTS[slot], mods, vk))
        if not ok:
            if old_reg and old_parsed is not None:
                try:
                    restored = bool(
                        user32.RegisterHotKey(None, HOTKEY_SLOTS[slot], old_parsed[0], old_parsed[1])
                    )
                except Exception:
                    restored = False
                if restored:
                    self._registered[slot] = True
                    self._specs[slot] = old_spec
                    self._vks[slot] = old_vk
                    self._parsed[slot] = old_parsed
                else:
                    self._registered[slot] = False
                    self._specs[slot] = ""
                    self._vks[slot] = 0
                    self._parsed[slot] = None
            err = f"Клавиша {spec} уже занята другой программой"
            self._errors[slot] = err
            return False, err
        self._registered[slot] = True
        self._specs[slot] = spec
        self._vks[slot] = vk
        self._parsed[slot] = (mods, vk)
        self._errors[slot] = ""
        return True, ""

    def unregister_slot(self, slot: str) -> None:
        if slot not in HOTKEY_SLOTS:
            return
        if self._registered.get(slot):
            try:
                user32.UnregisterHotKey(None, HOTKEY_SLOTS[slot])
            except Exception:
                pass
            self._registered[slot] = False
        self._specs[slot] = ""
        self._vks[slot] = 0
        self._parsed[slot] = None
        self._errors[slot] = ""

    def unregister_all(self) -> None:
        for slot in HOTKEY_SLOTS:
            self.unregister_slot(slot)

    def close(self) -> None:
        self.unregister_all()
        try:
            self._app.removeNativeEventFilter(self._filter)
        except Exception:
            pass


_mutex_handle = None
_wake_handle = None


def acquire_single_instance_or_wake() -> bool:
    """Acquire mutex; if another instance runs, signal it to show its window and return False."""
    global _mutex_handle
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return True
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        ev = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, WAKE_EVENT_NAME)
        if ev:
            kernel32.SetEvent(ev)
            kernel32.CloseHandle(ev)
        return False
    _mutex_handle = handle
    return True


class WakeListener(QObject):
    """Background Win32 event waiter so clicking the taskbar/desktop icon raises the tray window."""

    wake_requested = pyqtSignal()

    def __init__(self) -> None:
        super().__init__()
        global _wake_handle
        self._stop = False
        self._handle = kernel32.CreateEventW(None, False, False, WAKE_EVENT_NAME)
        _wake_handle = self._handle
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        if not self._handle:
            return
        while not self._stop:
            res = kernel32.WaitForSingleObject(self._handle, 400)
            if self._stop:
                break
            if res == WAIT_OBJECT_0:
                self.wake_requested.emit()

    def close(self) -> None:
        global _wake_handle
        self._stop = True
        h = self._handle
        if h:
            try:
                kernel32.SetEvent(h)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        if h:
            try:
                kernel32.CloseHandle(h)
            except Exception:
                pass
            self._handle = None
            if _wake_handle == h:
                _wake_handle = None


def enable_dark_rounded_window(hwnd: int) -> None:
    try:
        val = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(val), ctypes.sizeof(val))
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(corner), ctypes.sizeof(corner))
    except Exception:
        pass


_WDA_NONE = 0x00000000
_WDA_EXCLUDEFROMCAPTURE = 0x00000011


def set_exclude_from_capture(hwnd: int, excluded: bool) -> bool:
    """Exclude or restore a window from screen captures / desktop grabs (Win10 2004+)."""
    if not hwnd or sys.platform != "win32":
        return False
    try:
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        u32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        u32.SetWindowDisplayAffinity.restype = wintypes.BOOL
        aff = _WDA_EXCLUDEFROMCAPTURE if excluded else _WDA_NONE
        return bool(u32.SetWindowDisplayAffinity(wintypes.HWND(int(hwnd)), aff))
    except Exception:
        return False


def _gaussian_kernel_1d(sigma: float) -> "object":
    import numpy as np

    radius = max(1, min(18, int(round(sigma * 2.4))))
    xs = np.arange(-radius, radius + 1, dtype=np.float32)
    k = np.exp(-0.5 * (xs / max(0.5, sigma)) ** 2)
    k /= k.sum()
    return k


def _blur_and_enhance_rgb(arr_rgb, sigma: float = 5.5, saturation: float = 1.28, brightness: float = 1.0):
    """Fast pure-NumPy separable Gaussian blur + saturation vibrancy boost (zero Pillow dependency)."""
    import numpy as np

    x = arr_rgb.astype(np.float32, copy=False)
    k = _gaussian_kernel_1d(sigma)
    r = len(k) // 2

    # Horizontal separable pass
    pad_h = np.pad(x, ((0, 0), (r, r), (0, 0)), mode="edge")
    out_h = np.zeros_like(x)
    for i, w in enumerate(k):
        out_h += pad_h[:, i : i + x.shape[1], :] * w

    # Vertical separable pass
    pad_v = np.pad(out_h, ((r, r), (0, 0), (0, 0)), mode="edge")
    out_v = np.zeros_like(x)
    for i, w in enumerate(k):
        out_v += pad_v[i : i + x.shape[0], :, :] * w

    if abs(saturation - 1.0) > 1e-3:
        lum = (0.2126 * out_v[..., 0] + 0.7152 * out_v[..., 1] + 0.0722 * out_v[..., 2])[..., None]
        out_v = lum + (out_v - lum) * saturation
    if abs(brightness - 1.0) > 1e-3:
        out_v *= brightness
    return np.clip(out_v, 0.0, 255.0).astype(np.uint8)


def capture_blurred_desktop_pixmap(
    logical_x: int,
    logical_y: int,
    logical_w: int,
    logical_h: int,
    *,
    blur_sigma: float = 6.0,
    saturation: float = 1.32,
    brightness: float = 1.02,
    exclude_hwnd: int = 0,
    keep_excluded: bool = False,
):
    """Capture desktop behind a floating glass bubble and return a vibrantly blurred QPixmap."""
    if logical_w <= 4 or logical_h <= 4 or sys.platform != "win32":
        return None
    try:
        import numpy as np
        from PyQt6.QtCore import QPoint, QSize, Qt
        from PyQt6.QtGui import QImage, QPixmap
        from PyQt6.QtWidgets import QApplication
    except Exception:
        return None

    toggled = False
    if exclude_hwnd:
        toggled = set_exclude_from_capture(exclude_hwnd, True)
        if toggled:
            try:
                dwmapi.DwmFlush()
            except Exception:
                pass

    qimg = None
    try:
        scr = QApplication.screenAt(QPoint(logical_x + logical_w // 2, logical_y + logical_h // 2)) or QApplication.primaryScreen()
        if scr is not None:
            geo = scr.geometry()
            grabbed = scr.grabWindow(
                0,
                int(logical_x - geo.left()),
                int(logical_y - geo.top()),
                int(logical_w),
                int(logical_h),
            )
            if not grabbed.isNull():
                # Downscale ~2.5x before separable Gaussian blur for creamy look & <1ms CPU time.
                sw = max(12, grabbed.width() // 2)
                sh = max(8, grabbed.height() // 2)
                small = grabbed.scaled(
                    QSize(sw, sh),
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                qimg = small.toImage().convertToFormat(QImage.Format.Format_RGB888)
    except Exception:
        qimg = None
    finally:
        if exclude_hwnd and toggled and not keep_excluded:
            set_exclude_from_capture(exclude_hwnd, False)

    if qimg is None or qimg.isNull():
        return None

    try:
        w, h = qimg.width(), qimg.height()
        bpl = qimg.bytesPerLine()
        ptr = qimg.bits()
        ptr.setsize(h * bpl)
        buf = np.frombuffer(ptr, dtype=np.uint8).reshape((h, bpl))
        rgb = buf[:, : w * 3].reshape((h, w, 3))
        blurred = _blur_and_enhance_rgb(
            rgb,
            sigma=max(1.5, blur_sigma / 2.0),
            saturation=saturation,
            brightness=brightness,
        )
        out_img = QImage(
            blurred.data,
            w,
            h,
            w * 3,
            QImage.Format.Format_RGB888,
        ).copy()
        return QPixmap.fromImage(out_img)
    except Exception:
        return None


def startup_shortcut_path() -> Path:
    appdata = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    return appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Voice Memo.lnk"


def create_shortcut(
    lnk_path: Path, target_exe: str, arguments: str, work_dir: str, icon_path: str = ""
) -> None:
    lnk_path.parent.mkdir(parents=True, exist_ok=True)
    ps_script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:VM_LNK); "
        "$s.TargetPath = $env:VM_TGT; "
        "$s.Arguments = $env:VM_ARG; "
        "$s.WorkingDirectory = $env:VM_DIR; "
        "if ($env:VM_ICO) { $s.IconLocation = $env:VM_ICO }; "
        "$s.Description = 'Voice Memo — Studio Deck'; "
        "$s.Save()"
    )
    env = dict(os.environ)
    env["VM_LNK"] = str(lnk_path)
    env["VM_TGT"] = target_exe
    env["VM_ARG"] = arguments
    env["VM_DIR"] = work_dir
    env["VM_ICO"] = icon_path
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        env=env,
        check=True,
        timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def set_autostart(enabled: bool, app_dir: Path, icon_path: Path | None = None) -> None:
    lnk = startup_shortcut_path()
    if not enabled:
        lnk.unlink(missing_ok=True)
        return
    if getattr(sys, "frozen", False):
        exe = str(Path(sys.executable).resolve())
        create_shortcut(lnk, exe, "--minimized", str(Path(exe).parent), exe)
        return
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pythonw if pythonw.exists() else Path(sys.executable))
    create_shortcut(
        lnk,
        exe,
        f'"{app_dir / "app.py"}" --minimized',
        str(app_dir),
        str(icon_path) if icon_path and icon_path.exists() else "",
    )
