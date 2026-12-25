"""Native Win32 helpers: global hotkey, wake-on-second-click IPC, PTT hold, paste, DWM dark frame."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys
import threading

from PyQt6.QtCore import QAbstractNativeEventFilter, QObject, Qt, pyqtSignal

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
HOTKEY_ID = 0x564D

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
    name = QT_KEY_NAMES.get(key)
    if not name:
        if ord("A") <= key <= ord("Z") or ord("0") <= key <= ord("9"):
            name = chr(key)
        else:
            vk = int(event.nativeVirtualKey())
            if 0x60 <= vk <= 0x69:
                name = f"Num{vk - 0x60}"
            elif 0x70 <= vk <= 0x87:
                name = f"F{vk - 0x6F}"
            else:
                return None

    mods = event.modifiers()
    parts: list[str] = []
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
    parts = [p.strip().upper() for p in spec.replace(" ", "").split("+") if p.strip()]
    mods = MOD_NOREPEAT
    vk = 0
    for p in parts:
        if p in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif p == "ALT":
            mods |= MOD_ALT
        elif p == "SHIFT":
            mods |= MOD_SHIFT
        elif p in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN
        elif p in VK_MAP:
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
        user32.keybd_event(VK_RETURN, 0, 0, 0)
        user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, on_trigger) -> None:
        super().__init__()
        self._on_trigger = on_trigger

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self._on_trigger()
                    return True, 0
            except Exception:
                pass
        return False, 0


class GlobalHotkeyManager(QObject):
    triggered = pyqtSignal()

    def __init__(self, app) -> None:
        super().__init__()
        self._app = app
        self._registered = False
        self.current_spec = ""
        self.current_vk = 0
        self._filter = GlobalHotkeyFilter(self.triggered.emit)
        self._app.installNativeEventFilter(self._filter)

    def register(self, spec: str) -> tuple[bool, str]:
        self.unregister()
        if not spec or not spec.strip():
            self.current_spec = ""
            self.current_vk = 0
            return True, ""
        parsed = parse_hotkey(spec)
        if not parsed:
            return False, f"Неверная клавиша: {spec}"
        mods, vk = parsed
        ok = bool(user32.RegisterHotKey(None, HOTKEY_ID, mods, vk))
        if not ok:
            return False, f"Клавиша {spec} уже занята другой программой"
        self._registered = True
        self.current_spec = spec
        self.current_vk = vk
        return True, ""

    def unregister(self) -> None:
        if self._registered:
            try:
                user32.UnregisterHotKey(None, HOTKEY_ID)
            except Exception:
                pass
            self._registered = False
        self.current_vk = 0

    def close(self) -> None:
        self.unregister()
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
        self._stop = True
        if self._handle:
            try:
                kernel32.SetEvent(self._handle)
                kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


def enable_dark_rounded_window(hwnd: int) -> None:
    try:
        val = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(val), ctypes.sizeof(val))
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 33, ctypes.byref(corner), ctypes.sizeof(corner))
    except Exception:
        pass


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
