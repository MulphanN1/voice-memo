#!/usr/bin/env python3
"""Voice Memo — Studio Deck (2-column pro desktop voice recorder for VoiceInbox)."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import threading
import time
from typing import Any

APP_VERSION = "2.0.0"
IS_FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
APP_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent
ASSETS_DIR = BUNDLE_DIR / "assets"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from PyQt6.QtCore import QPoint, QSize, QTimer, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from audio_engine import (
    AudioPlayer,
    AudioRecorder,
    MicMonitor,
    compute_peaks_file,
    list_input_devices,
    play_tone,
)
from store import (
    DEFAULT_PROMPT_TEMPLATE,
    FFMPEG_PATH,
    SHORT_PROMPT_TEMPLATE,
    VALID_SPEEDS,
    VoiceStore,
    format_duration,
    format_size,
    format_timer,
)
from ui_widgets import (
    DeckItemRow,
    FloatingPill,
    KeyCaptureButton,
    LiveWaveWidget,
    SeekWaveformWidget,
    ToggleSwitch,
    VuMeterWidget,
    make_app_icon,
    make_line_icon,
)
import updater
from win_helpers import (
    HOTKEY_QUICK_PRESETS,
    GlobalHotkeyManager,
    WakeListener,
    acquire_single_instance_or_wake,
    enable_dark_rounded_window,
    is_vk_down,
    modifiers_down,
    send_ctrl_v,
    set_autostart,
)

CHEVRON_SVG_URL = (ASSETS_DIR / "chevron.svg").as_posix()

DECK_QSS = """
QWidget {
    background-color: #0C0D10;
    color: #F2F4F8;
    font-family: "Segoe UI", system-ui, sans-serif;
    font-size: 12px;
}
#rootFrame {
    background-color: #0C0D10;
    border: 1px solid #23262E;
    border-radius: 15px;
}
#topBar {
    background-color: #101216;
    border-bottom: 1px solid #1F222A;
    border-top-left-radius: 15px;
    border-top-right-radius: 15px;
}
#brandDot {
    background-color: #FF5A36;
    border-radius: 3px;
}
#brandTitle {
    font-size: 13px;
    font-weight: 700;
    color: #F2F4F8;
    background: transparent;
}
#topMeta {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 10.5px;
    color: #7D8596;
    background: transparent;
}
#headerBtn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    color: #9097A8;
}
#headerBtn:hover {
    background: #1B1E27;
    border-color: #2B303D;
    color: #FFFFFF;
}
#headerBtn[active="true"] {
    background: rgba(255, 90, 54, 0.16);
    border-color: rgba(255, 90, 54, 0.55);
}
#leftRail, #settingsNav {
    background-color: #0A0B0D;
    border-right: 1px solid #1F222A;
}
#leftRail { border-bottom-left-radius: 15px; }
#settingsNav { border-bottom-left-radius: 15px; }
#rightStage {
    background-color: #0D0E12;
    border-bottom-right-radius: 15px;
}
#deckCard {
    background-color: #12141A;
    border: 1px solid #222630;
    border-radius: 12px;
}
#statusBadge {
    background-color: rgba(255, 90, 54, 0.14);
    border: 1px solid rgba(255, 90, 54, 0.42);
    border-radius: 9px;
    color: #FF8266;
    font-size: 10px;
    font-weight: 700;
    padding: 2px 9px;
}
#statusBadge[mode="idle"] {
    background-color: #171A21;
    border-color: #282C38;
    color: #8F96A6;
}
#statusBadge[mode="paused"] {
    background-color: rgba(245, 158, 11, 0.15);
    border-color: rgba(245, 158, 11, 0.45);
    color: #FBBF24;
}
#statusBadge[mode="saving"] {
    background-color: rgba(34, 197, 94, 0.15);
    border-color: rgba(34, 197, 94, 0.45);
    color: #4ADE80;
}
#timerLabel {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 29px;
    font-weight: 700;
    color: #FFFFFF;
    background: transparent;
}
#peakTitle {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 10.5px;
    color: #8F96A6;
    background: transparent;
}
#peakHint {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 10px;
    color: #22C55E;
    background: transparent;
}
#errorBanner {
    background-color: rgba(239, 68, 68, 0.14);
    border: 1px solid rgba(239, 68, 68, 0.48);
    border-radius: 9px;
    padding: 6px 10px;
    color: #FECACA;
    font-size: 11px;
}
#chipBtn {
    background-color: #14161D;
    border: 1px solid #222630;
    border-radius: 6px;
    color: #858C9C;
    font-size: 10px;
    font-weight: 600;
    padding: 3px 8px;
}
#chipBtn[active="true"] {
    background-color: rgba(255, 90, 54, 0.16);
    border-color: rgba(255, 90, 54, 0.52);
    color: #FF8D73;
}
#deckItem {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 9px;
}
#deckItem:hover {
    background-color: #111319;
    border-color: #20242E;
}
#deckItem[selected="true"] {
    background-color: #14171F;
    border-color: #2F3545;
}
#deckItemTitle {
    font-size: 11.5px;
    font-weight: 600;
    color: #E9ECF2;
    background: transparent;
}
#deckItemDur {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 10.5px;
    color: #8B92A1;
    background: transparent;
}
#deckItemDurActive {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 10.5px;
    font-weight: 700;
    color: #FF8C73;
    background: transparent;
}
#deckItemMeta {
    font-size: 10px;
    color: #6B7280;
    background: transparent;
}
#railFooter {
    font-size: 10px;
    color: #626977;
    background: transparent;
}
#keycapBadge {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 10.5px;
    font-weight: 600;
    color: #E8EBF2;
    background-color: #181B22;
    border: 1px solid #2F3542;
    border-bottom: 2px solid #3A4152;
    border-radius: 6px;
    padding: 3px 9px;
}
QPushButton#keycapBtn {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    font-weight: 600;
    color: #F2F4F8;
    background-color: #181B22;
    border: 1px solid #323746;
    border-bottom: 2px solid #40475A;
    border-radius: 7px;
    padding: 4px 12px;
}
QPushButton#keycapBtn[capturing="true"] {
    background-color: rgba(255, 90, 54, 0.18);
    border-color: #FF5A36;
    border-bottom-color: #FF5A36;
    color: #FF9C85;
}
QPushButton#primaryBtn {
    background-color: #FF5A36;
    border: 1px solid #FF5A36;
    border-radius: 8px;
    color: #FFFFFF;
    font-size: 11.5px;
    font-weight: 700;
    padding: 7px 14px;
}
QPushButton#primaryBtn:hover { background-color: #FF7050; border-color: #FF7050; }
QPushButton#ghostBtn {
    background-color: #191C24;
    border: 1px solid #2B303D;
    border-radius: 8px;
    color: #D7DCE6;
    font-size: 11.5px;
    font-weight: 600;
    padding: 6px 11px;
}
QPushButton#ghostBtn:hover { border-color: #495166; color: #FFFFFF; }
QPushButton#dangerBtn {
    background-color: #191C24;
    border: 1px solid #2B303D;
    border-radius: 8px;
    color: #F87171;
    font-size: 11.5px;
    font-weight: 600;
    padding: 6px 11px;
}
QPushButton#dangerBtn:hover { border-color: #EF4444; background-color: rgba(239, 68, 68, 0.12); }
QPushButton#dangerBtn[confirm="true"] {
    background-color: #EF4444;
    border-color: #EF4444;
    color: #FFFFFF;
}
QPushButton#playRound {
    background-color: #FF5A36;
    border: none;
    border-radius: 14px;
}
QPushButton#playRound:hover { background-color: #FF7050; }
QPushButton#segBtn {
    background-color: #0D0F14;
    border: 1px solid #242833;
    border-radius: 7px;
    color: #848B9B;
    font-size: 11px;
    font-weight: 600;
    padding: 5px 10px;
}
QPushButton#segBtn[selected="true"] {
    background-color: #FF5A36;
    border-color: #FF5A36;
    color: #FFFFFF;
}
QPushButton#navBtn {
    background: transparent;
    border: none;
    border-left: 2px solid transparent;
    border-radius: 0px;
    color: #858C9B;
    font-size: 11.5px;
    font-weight: 500;
    text-align: left;
    padding: 8px 12px;
}
QPushButton#navBtn:hover { background-color: #12151C; color: #D7DCE6; }
QPushButton#navBtn[active="true"] {
    background-color: #181B24;
    border-left: 2px solid #FF5A36;
    border-top-right-radius: 7px;
    border-bottom-right-radius: 7px;
    color: #FFFFFF;
    font-weight: 600;
}
QLineEdit, QComboBox {
    background-color: #0B0C10;
    color: #F2F4F8;
    border: 1px solid #252A36;
    border-radius: 8px;
    padding: 6px 9px;
    font-size: 11.5px;
}
QLineEdit:focus, QComboBox:focus { border-color: #FF5A36; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow { image: url("__CHEVRON_SVG__"); width: 12px; height: 12px; }
QComboBox QAbstractItemView {
    background-color: #12141A;
    color: #F2F4F8;
    border: 1px solid #2C3140;
    selection-background-color: #FF5A36;
}
QLabel#editorFile {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11.5px;
    font-weight: 700;
    color: #FFFFFF;
    background: transparent;
}
QLabel#subText { font-size: 10.5px; color: #788092; background: transparent; }
QLabel#setTitle { font-size: 14px; font-weight: 700; color: #FFFFFF; background: transparent; }
QLabel#setRowTitle { font-size: 12px; font-weight: 600; color: #EAECEF; background: transparent; }
QLabel#setRowHint { font-size: 10.5px; color: #6F7788; background: transparent; }
QLabel#monoOk {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 10px;
    color: #22C55E;
    background: transparent;
}
QScrollArea { background: transparent; border: none; }
#listInner { background: transparent; }
#transparentWrap { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 5px; margin: 0; }
QScrollBar::handle:vertical { background: #262B36; border-radius: 2px; min-height: 22px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


def _ru_files(n: int) -> str:
    n_abs = abs(n)
    if 11 <= n_abs % 100 <= 14:
        return f"{n} файлов"
    if n_abs % 10 == 1:
        return f"{n} файл"
    if 2 <= n_abs % 10 <= 4:
        return f"{n} файла"
    return f"{n} файлов"


def _divider() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setStyleSheet("background-color: #1E222B; border: none;")
    return line


def _setting_row(title: str, hint: str, right_widget: QWidget) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(12)
    col = QVBoxLayout()
    col.setSpacing(1)
    lt = QLabel(title)
    lt.setObjectName("setRowTitle")
    lh = QLabel(hint)
    lh.setObjectName("setRowHint")
    lh.setWordWrap(True)
    col.addWidget(lt)
    col.addWidget(lh)
    row.addLayout(col, 1)
    row.addWidget(right_widget, 0, Qt.AlignmentFlag.AlignVCenter)
    return row


class VoiceMemoApp(QWidget):
    save_finished = pyqtSignal(object, str, bool)
    peaks_ready = pyqtSignal(str, list)
    update_checked = pyqtSignal(dict)
    update_progress = pyqtSignal(int)
    update_download_done = pyqtSignal(str, str)  # (new_exe_path, error)

    def __init__(self, start_minimized: bool = False) -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(704, 496)
        self.setWindowTitle("Voice Memo")

        self.store = VoiceStore()
        self.store.cleanup_old()
        self.recorder = AudioRecorder(self.store)
        self.player = AudioPlayer()
        self.mic_monitor = MicMonitor()
        self.icon_path = ASSETS_DIR / "voice_memo.ico"

        self._devices = list_input_devices()
        self._recordings: list[dict[str, Any]] = []
        self._selected: dict[str, Any] | None = None
        self._filter = "all"  # all | new | noted
        self._search_text = ""
        self._confirm_delete = ""
        self._confirm_timer = QTimer(self)
        self._confirm_timer.setSingleShot(True)
        self._confirm_timer.timeout.connect(self._clear_confirm_delete)

        self._flash_timer = QTimer(self)
        self._flash_timer.setSingleShot(True)
        self._flash_timer.timeout.connect(self._clear_flash)
        self._flash_active = False

        self._ptt_timer = QTimer(self)
        self._ptt_timer.setInterval(25)
        self._ptt_timer.timeout.connect(self._check_ptt_release)

        self._phase = 0.0
        self._drag_press: QPoint | None = None
        self._drag_origin: QPoint | None = None
        self._last_trigger_external = False
        self._peaks_pending: set[str] = set()
        self._update_info: dict[str, Any] | None = None
        self._update_busy = False
        self._quitting = False

        # Draft settings values while Settings page is open
        self._draft_fmt = str(self.store.get("format", "ogg"))
        self._draft_hk = str(self.store.get("hotkey", "Pause"))
        self._draft_hk_mode = str(self.store.get("hotkey_mode", "toggle"))
        self._draft_clean_days = int(self.store.get("auto_clean_days", 0))

        self.save_finished.connect(self._on_save_finished)
        self.peaks_ready.connect(self._on_peaks_ready)
        self.update_checked.connect(self._on_update_checked)
        self.update_progress.connect(self._on_update_progress)
        self.update_download_done.connect(self._on_update_download_done)
        self.recorder.on_auto_stop = lambda rec, err: self.save_finished.emit(rec, err, True)

        self._build_ui()
        self._build_pill()
        self._build_tray()
        self._setup_hotkeys()
        self._setup_wake_listener()
        self._setup_timers()

        self.refresh_recordings()
        if not self._selected and self._recordings:
            self._selected = self._recordings[0]
        self._load_settings_draft()
        self._sync_ui()

        if self.store.get("show_pill", True):
            self._position_pill()
            self.pill.show()

        if not start_minimized:
            self._center_on_primary()
            self.show()

        enable_dark_rounded_window(int(self.winId()))
        # Non-blocking background update check via public GitHub Releases (no token needed)
        QTimer.singleShot(1800, lambda: self._start_update_check(manual=False))

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        root = QFrame()
        root.setObjectName("rootFrame")
        outer.addWidget(root)
        root_lay = QVBoxLayout(root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # Custom draggable top bar
        top = QFrame()
        top.setObjectName("topBar")
        top.setFixedHeight(46)
        top.mousePressEvent = self._tb_press  # type: ignore[method-assign]
        top.mouseMoveEvent = self._tb_move  # type: ignore[method-assign]
        top.mouseReleaseEvent = self._tb_release  # type: ignore[method-assign]
        tl = QHBoxLayout(top)
        tl.setContentsMargins(14, 0, 10, 0)
        tl.setSpacing(8)

        self.brand_dot = QFrame()
        self.brand_dot.setObjectName("brandDot")
        self.brand_dot.setFixedSize(9, 9)
        tl.addWidget(self.brand_dot)

        self.brand_lbl = QLabel("Voice Memo")
        self.brand_lbl.setObjectName("brandTitle")
        tl.addWidget(self.brand_lbl)
        tl.addStretch(1)

        self.top_meta = QLabel("")
        self.top_meta.setObjectName("topMeta")
        tl.addWidget(self.top_meta)

        self.btn_update_badge = QPushButton("")
        self.btn_update_badge.setObjectName("primaryBtn")
        self.btn_update_badge.setStyleSheet("padding: 3px 9px; font-size: 10px; border-radius: 7px;")
        self.btn_update_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update_badge.clicked.connect(self._on_update_badge_click)
        self.btn_update_badge.hide()
        tl.addWidget(self.btn_update_badge)

        self.btn_folder = QPushButton("")
        self.btn_folder.setIcon(make_line_icon("folder", "#9EA5B5", 17))
        self.btn_folder.setIconSize(QSize(16, 16))
        self.btn_folder.setObjectName("headerBtn")
        self.btn_folder.setFixedSize(28, 28)
        self.btn_folder.setToolTip("Открыть папку VoiceInbox")
        self.btn_folder.clicked.connect(self._open_folder)
        tl.addWidget(self.btn_folder)

        self.btn_settings = QPushButton("")
        self.btn_settings.setIcon(make_line_icon("gear", "#9EA5B5", 17))
        self.btn_settings.setIconSize(QSize(16, 16))
        self.btn_settings.setObjectName("headerBtn")
        self.btn_settings.setFixedSize(28, 28)
        self.btn_settings.setToolTip("Настройки")
        self.btn_settings.clicked.connect(self._toggle_settings)
        tl.addWidget(self.btn_settings)

        self.btn_hide = QPushButton("")
        self.btn_hide.setIcon(make_line_icon("minus", "#9EA5B5", 17))
        self.btn_hide.setIconSize(QSize(16, 16))
        self.btn_hide.setObjectName("headerBtn")
        self.btn_hide.setFixedSize(28, 28)
        self.btn_hide.setToolTip("Свернуть в трей")
        self.btn_hide.clicked.connect(self.hide)
        tl.addWidget(self.btn_hide)

        root_lay.addWidget(top)

        self.main_stack = QStackedWidget()
        root_lay.addWidget(self.main_stack, 1)

        self._build_deck_page()
        self._build_settings_page()

        QShortcut(QKeySequence("Space"), self, activated=self._on_space_shortcut)
        QShortcut(QKeySequence("P"), self, activated=self._on_pause_shortcut)
        QShortcut(QKeySequence("Escape"), self, activated=self._on_esc_shortcut)

        self.setStyleSheet(DECK_QSS.replace("__CHEVRON_SVG__", CHEVRON_SVG_URL))

    def _build_deck_page(self) -> None:
        page = QWidget()
        split = QHBoxLayout(page)
        split.setContentsMargins(0, 0, 0, 0)
        split.setSpacing(0)

        # Left library rail
        left = QFrame()
        left.setObjectName("leftRail")
        left.setFixedWidth(252)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(10, 10, 10, 9)
        ll.setSpacing(7)

        self.inp_search = QLineEdit()
        self.inp_search.setPlaceholderText("Поиск по дате / файлу…")
        self.inp_search.setClearButtonEnabled(True)
        self.inp_search.textChanged.connect(self._on_search_changed)
        ll.addWidget(self.inp_search)

        chip_row = QHBoxLayout()
        chip_row.setSpacing(5)
        self.chip_btns: dict[str, QPushButton] = {}
        for key, lbl in (("all", "Все"), ("new", "Новые"), ("noted", "С пометкой")):
            b = QPushButton(lbl)
            b.setObjectName("chipBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_filter(k))
            self.chip_btns[key] = b
            chip_row.addWidget(b)
        chip_row.addStretch(1)
        ll.addLayout(chip_row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_inner = QWidget()
        self.list_inner.setObjectName("listInner")
        self.list_lay = QVBoxLayout(self.list_inner)
        self.list_lay.setContentsMargins(0, 0, 2, 0)
        self.list_lay.setSpacing(4)
        self.list_lay.addStretch(1)
        scroll.setWidget(self.list_inner)
        ll.addWidget(scroll, 1)

        foot = QHBoxLayout()
        foot.setSpacing(4)
        self.rail_footer = QLabel("VoiceInbox · 0")
        self.rail_footer.setObjectName("railFooter")
        foot.addWidget(self.rail_footer, 1)
        btn_ref = QPushButton("")
        btn_ref.setIcon(make_line_icon("refresh", "#7C8394", 15))
        btn_ref.setIconSize(QSize(13, 13))
        btn_ref.setObjectName("headerBtn")
        btn_ref.setFixedSize(22, 22)
        btn_ref.setToolTip("Обновить список")
        btn_ref.clicked.connect(self.refresh_recordings)
        foot.addWidget(btn_ref)
        ll.addLayout(foot)

        split.addWidget(left)

        # Right studio stage
        right = QFrame()
        right.setObjectName("rightStage")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(16, 14, 16, 14)
        rl.setSpacing(11)

        self.error_lbl = QLabel("")
        self.error_lbl.setObjectName("errorBanner")
        self.error_lbl.setWordWrap(True)
        self.error_lbl.hide()
        rl.addWidget(self.error_lbl)

        # Live Recorder Card
        rec_card = QFrame()
        rec_card.setObjectName("deckCard")
        rcl = QVBoxLayout(rec_card)
        rcl.setContentsMargins(14, 12, 14, 12)
        rcl.setSpacing(9)

        head_r = QHBoxLayout()
        hl = QVBoxLayout()
        hl.setSpacing(4)
        self.status_badge = QLabel("● ГОТОВО")
        self.status_badge.setObjectName("statusBadge")
        self.status_badge.setProperty("mode", "idle")
        self.status_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        hl.addWidget(self.status_badge)
        self.timer_lbl = QLabel("00:00.0")
        self.timer_lbl.setObjectName("timerLabel")
        hl.addWidget(self.timer_lbl)
        head_r.addLayout(hl, 1)

        hr = QVBoxLayout()
        hr.setSpacing(2)
        hr.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.peak_lbl = QLabel("ПИК —")
        self.peak_lbl.setObjectName("peakTitle")
        self.peak_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.peak_hint = QLabel("WASAPI · сырой звук")
        self.peak_hint.setObjectName("peakHint")
        self.peak_hint.setStyleSheet("color: #7D8596;")
        self.peak_hint.setAlignment(Qt.AlignmentFlag.AlignRight)
        hr.addWidget(self.peak_lbl)
        hr.addWidget(self.peak_hint)
        head_r.addLayout(hr)
        rcl.addLayout(head_r)

        self.live_wave = LiveWaveWidget()
        rcl.addWidget(self.live_wave)

        self.vu_meter = VuMeterWidget(segments=28, height=9)
        rcl.addWidget(self.vu_meter)

        deck_row = QHBoxLayout()
        deck_row.setSpacing(7)
        self.btn_main_rec = QPushButton("Начать запись")
        self.btn_main_rec.setObjectName("primaryBtn")
        self.btn_main_rec.setIcon(make_line_icon("rec_dot", "#FFFFFF", 13))
        self.btn_main_rec.setIconSize(QSize(11, 11))
        self.btn_main_rec.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_main_rec.clicked.connect(lambda: self.toggle_recording(external=False))
        deck_row.addWidget(self.btn_main_rec)

        self.btn_pause = QPushButton("Пауза")
        self.btn_pause.setObjectName("ghostBtn")
        self.btn_pause.setIcon(make_line_icon("pause", "#D7DCE6", 13))
        self.btn_pause.setIconSize(QSize(11, 11))
        self.btn_pause.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_pause.hide()
        deck_row.addWidget(self.btn_pause)

        self.btn_cancel = QPushButton("Сброс")
        self.btn_cancel.setObjectName("dangerBtn")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.cancel_recording)
        self.btn_cancel.hide()
        deck_row.addWidget(self.btn_cancel)

        deck_row.addStretch(1)
        self.key_badge = QLabel("Pause")
        self.key_badge.setObjectName("keycapBadge")
        deck_row.addWidget(self.key_badge)
        rcl.addLayout(deck_row)
        rl.addWidget(rec_card)

        # Clip Editor Card
        self.editor_card = QFrame()
        self.editor_card.setObjectName("deckCard")
        el = QVBoxLayout(self.editor_card)
        el.setContentsMargins(13, 11, 13, 11)
        el.setSpacing(8)

        self.editor_empty = QLabel("Выбери запись слева или нажми Pause, чтобы записать первую.")
        self.editor_empty.setObjectName("subText")
        self.editor_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.editor_empty.setMinimumHeight(112)
        el.addWidget(self.editor_empty)

        self.editor_body = QWidget()
        self.editor_body.setObjectName("transparentWrap")
        ebl = QVBoxLayout(self.editor_body)
        ebl.setContentsMargins(0, 0, 0, 0)
        ebl.setSpacing(8)

        eh = QHBoxLayout()
        ec = QVBoxLayout()
        ec.setSpacing(1)
        self.ed_file = QLabel("")
        self.ed_file.setObjectName("editorFile")
        self.ed_meta = QLabel("")
        self.ed_meta.setObjectName("subText")
        ec.addWidget(self.ed_file)
        ec.addWidget(self.ed_meta)
        eh.addLayout(ec, 1)

        self.btn_speed = QPushButton("1×")
        self.btn_speed.setObjectName("ghostBtn")
        self.btn_speed.setFixedSize(46, 26)
        self.btn_speed.setStyleSheet("padding: 0; font-size: 10.5px;")
        self.btn_speed.setToolTip("Скорость прослушивания (1× / 1.5× / 2×)")
        self.btn_speed.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_speed.clicked.connect(self._cycle_speed)
        eh.addWidget(self.btn_speed)

        btn_reveal = QPushButton("Папка")
        btn_reveal.setObjectName("ghostBtn")
        btn_reveal.setFixedHeight(26)
        btn_reveal.setStyleSheet("padding: 0 9px; font-size: 10.5px;")
        btn_reveal.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reveal.clicked.connect(self._reveal_selected)
        eh.addWidget(btn_reveal)
        ebl.addLayout(eh)

        pl_row = QHBoxLayout()
        pl_row.setSpacing(9)
        self.btn_ed_play = QPushButton("")
        self.btn_ed_play.setObjectName("playRound")
        self.btn_ed_play.setIcon(make_line_icon("play", "#FFFFFF", 14))
        self.btn_ed_play.setIconSize(QSize(11, 11))
        self.btn_ed_play.setFixedSize(28, 28)
        self.btn_ed_play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ed_play.clicked.connect(self._play_selected)
        pl_row.addWidget(self.btn_ed_play)

        self.seek_wave = SeekWaveformWidget()
        self.seek_wave.seek_requested.connect(self._on_seek)
        pl_row.addWidget(self.seek_wave, 1)

        self.ed_time = QLabel("0:00")
        self.ed_time.setObjectName("peakTitle")
        self.ed_time.setMinimumWidth(68)
        self.ed_time.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pl_row.addWidget(self.ed_time)
        ebl.addLayout(pl_row)

        self.inp_note = QLineEdit()
        self.inp_note.setPlaceholderText("Пометка вручную (Enter — сохранить)…")
        self.inp_note.setMaxLength(120)
        self.inp_note.editingFinished.connect(self._save_note)
        ebl.addWidget(self.inp_note)

        ea = QHBoxLayout()
        ea.setSpacing(6)
        btn_copy = QPushButton("Скопировать в чат")
        btn_copy.setObjectName("primaryBtn")
        btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy.clicked.connect(lambda: self._selected and self._copy_record(self._selected, silent=False))
        ea.addWidget(btn_copy, 1)

        btn_short = QPushButton("«чекни ГС»")
        btn_short.setObjectName("ghostBtn")
        btn_short.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_short.clicked.connect(self._copy_short_trigger)
        ea.addWidget(btn_short)

        self.btn_ed_del = QPushButton("Удалить")
        self.btn_ed_del.setObjectName("dangerBtn")
        self.btn_ed_del.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ed_del.clicked.connect(lambda: self._selected and self._delete_record(self._selected))
        ea.addWidget(self.btn_ed_del)
        ebl.addLayout(ea)

        el.addWidget(self.editor_body)
        rl.addWidget(self.editor_card, 1)

        split.addWidget(right, 1)
        self.main_stack.addWidget(page)

    def _build_settings_page(self) -> None:
        page = QWidget()
        split = QHBoxLayout(page)
        split.setContentsMargins(0, 0, 0, 0)
        split.setSpacing(0)

        nav = QFrame()
        nav.setObjectName("settingsNav")
        nav.setFixedWidth(168)
        nl = QVBoxLayout(nav)
        nl.setContentsMargins(0, 12, 8, 12)
        nl.setSpacing(3)

        self.nav_btns: list[QPushButton] = []
        nav_items = [
            "Звук и микрофон",
            "Клавиша записи",
            "Вставка и шаблон",
            "Плавающая кнопка",
            "Папка и очистка",
            "Система",
        ]
        for idx, title in enumerate(nav_items):
            b = QPushButton(title)
            b.setObjectName("navBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, i=idx: self._switch_settings_tab(i))
            self.nav_btns.append(b)
            nl.addWidget(b)
        nl.addStretch(1)

        btn_back_nav = QPushButton("← Назад")
        btn_back_nav.setObjectName("ghostBtn")
        btn_back_nav.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_back_nav.clicked.connect(self._toggle_settings)
        nl_pad = QHBoxLayout()
        nl_pad.setContentsMargins(10, 0, 2, 0)
        nl_pad.addWidget(btn_back_nav)
        nl.addLayout(nl_pad)
        split.addWidget(nav)

        right = QFrame()
        right.setObjectName("rightStage")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(20, 14, 20, 14)
        rl.setSpacing(12)

        self.set_stack = QStackedWidget()
        rl.addWidget(self.set_stack, 1)

        # Tab 0: Audio & Mic
        t0, l0 = self._make_tab("Звук и микрофон")
        c0a = QFrame()
        c0a.setObjectName("deckCard")
        c0al = QVBoxLayout(c0a)
        c0al.setContentsMargins(13, 11, 13, 11)
        c0al.setSpacing(10)
        self.cmb_dev = QComboBox()
        self.cmb_dev.setMinimumWidth(215)
        self.cmb_dev.setMinimumHeight(30)
        self.cmb_dev.currentIndexChanged.connect(self._restart_mic_monitor_if_open)
        c0al.addLayout(_setting_row("Устройство ввода", "WASAPI · сырой сигнал без шумодава", self.cmb_dev))
        c0al.addWidget(_divider())

        mon_box = QWidget()
        mon_box.setObjectName("transparentWrap")
        mbl = QVBoxLayout(mon_box)
        mbl.setContentsMargins(0, 0, 0, 0)
        mbl.setSpacing(4)
        self.test_vu = VuMeterWidget(segments=22, height=8)
        self.test_vu.setFixedWidth(186)
        self.test_db = QLabel("— дБ · тихо")
        self.test_db.setObjectName("monoOk")
        self.test_db.setAlignment(Qt.AlignmentFlag.AlignRight)
        mbl.addWidget(self.test_vu)
        mbl.addWidget(self.test_db)
        c0al.addLayout(_setting_row("Тест сигнала", "Скажи пару слов — видно громкость и перегруз", mon_box))
        l0.addWidget(c0a)

        c0b = QFrame()
        c0b.setObjectName("deckCard")
        c0bl = QVBoxLayout(c0b)
        c0bl.setContentsMargins(13, 11, 13, 11)
        c0bl.setSpacing(9)
        fmt_wrap = QWidget()
        fmt_wrap.setObjectName("transparentWrap")
        fl = QHBoxLayout(fmt_wrap)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(4)
        self.fmt_btns: dict[str, QPushButton] = {}
        for k, txt in (("ogg", "OPUS"), ("m4a", "M4A"), ("wav", "WAV")):
            b = QPushButton(txt)
            b.setObjectName("segBtn")
            b.setEnabled(k == "wav" or bool(FFMPEG_PATH))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, key=k: self._pick_fmt(key))
            self.fmt_btns[k] = b
            fl.addWidget(b)
        fmt_hint = (
            "Opus 64k · ~480 КБ/мин без потери речи"
            if FFMPEG_PATH
            else "Без ffmpeg доступен WAV (для OPUS: winget install Gyan.FFmpeg)"
        )
        c0bl.addLayout(_setting_row("Формат файла", fmt_hint, fmt_wrap))
        sr_lbl = QLabel("48 kHz · Mono")
        sr_lbl.setObjectName("keycapBadge")
        c0bl.addLayout(_setting_row("Дискретизация", "Родная частота микрофона", sr_lbl))
        self.sw_beep = ToggleSwitch(True)
        c0bl.addLayout(_setting_row("Тихий сигнал старта / стопа", "Короткий мягкий бип при переключении", self.sw_beep))
        l0.addWidget(c0b)
        l0.addStretch(1)
        self.set_stack.addWidget(t0)

        # Tab 1: Hotkey
        t1, l1 = self._make_tab("Клавиша записи")
        c1 = QFrame()
        c1.setObjectName("deckCard")
        c1l = QVBoxLayout(c1)
        c1l.setContentsMargins(13, 12, 13, 12)
        c1l.setSpacing(11)
        self.key_cap = KeyCaptureButton(self._draft_hk)
        self.key_cap.key_captured.connect(self._on_key_captured)
        c1l.addLayout(_setting_row("Глобальная клавиша", "Кликни и нажми любую (Esc — отмена, Backspace — выкл)", self.key_cap))
        c1l.addWidget(_divider())

        mode_wrap = QWidget()
        mode_wrap.setObjectName("transparentWrap")
        ml = QHBoxLayout(mode_wrap)
        ml.setContentsMargins(0, 0, 0, 0)
        ml.setSpacing(4)
        self.mode_btns: dict[str, QPushButton] = {}
        for k, txt in (("toggle", "Тоггл"), ("hold", "Зажим")):
            b = QPushButton(txt)
            b.setObjectName("segBtn")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, key=k: self._pick_mode(key))
            self.mode_btns[k] = b
            ml.addWidget(b)
        c1l.addLayout(_setting_row("Режим работы", "Тоггл: нажал-стоп · Зажим: держишь и говоришь", mode_wrap))
        self.hk_status = QLabel("")
        self.hk_status.setObjectName("monoOk")
        c1l.addWidget(self.hk_status)
        l1.addWidget(c1)

        presets_card = QFrame()
        presets_card.setObjectName("deckCard")
        pl = QVBoxLayout(presets_card)
        pl.setContentsMargins(13, 11, 13, 11)
        pl.setSpacing(7)
        pt = QLabel("Быстрые варианты")
        pt.setObjectName("setRowHint")
        pl.addWidget(pt)
        prow = QHBoxLayout()
        prow.setSpacing(6)
        for spec in HOTKEY_QUICK_PRESETS:
            b = QPushButton(spec)
            b.setObjectName("ghostBtn")
            b.setStyleSheet("padding: 4px 9px; font-size: 10.5px;")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, s=spec: self._apply_preset_key(s))
            prow.addWidget(b)
        prow.addStretch(1)
        pl.addLayout(prow)
        l1.addWidget(presets_card)
        l1.addStretch(1)
        self.set_stack.addWidget(t1)

        # Tab 2: Paste & Template
        t2, l2 = self._make_tab("Вставка и шаблон")
        c2 = QFrame()
        c2.setObjectName("deckCard")
        c2l = QVBoxLayout(c2)
        c2l.setContentsMargins(13, 11, 13, 11)
        c2l.setSpacing(10)
        self.sw_copy = ToggleSwitch(True)
        self.sw_paste = ToggleSwitch(True)
        self.sw_enter = ToggleSwitch(False)
        c2l.addLayout(_setting_row("Авто-копировать в буфер", "Сразу после остановки записи", self.sw_copy))
        c2l.addLayout(_setting_row("Авто-вставка (Ctrl+V)", "Вставляет текст туда, где стоит курсор", self.sw_paste))
        c2l.addLayout(_setting_row("Нажимать Enter после вставки", "Отправляет сообщение сразу (осторожнее в чатах)", self.sw_enter))
        l2.addWidget(c2)

        c2b = QFrame()
        c2b.setObjectName("deckCard")
        c2bl = QVBoxLayout(c2b)
        c2bl.setContentsMargins(13, 11, 13, 11)
        c2bl.setSpacing(8)
        tl_h = QLabel("Шаблон текста ({path} — путь к аудиофайлу)")
        tl_h.setObjectName("setRowTitle")
        c2bl.addWidget(tl_h)
        self.inp_tpl = QLineEdit()
        self.inp_tpl.setMinimumHeight(31)
        c2bl.addWidget(self.inp_tpl)
        tr = QHBoxLayout()
        tr.setSpacing(6)
        b_full = QPushButton("С путём к файлу")
        b_full.setObjectName("ghostBtn")
        b_full.clicked.connect(lambda: self.inp_tpl.setText(DEFAULT_PROMPT_TEMPLATE))
        b_short = QPushButton("«чекни последние ГС»")
        b_short.setObjectName("ghostBtn")
        b_short.clicked.connect(lambda: self.inp_tpl.setText(SHORT_PROMPT_TEMPLATE))
        b_min = QPushButton("ГС: {path}")
        b_min.setObjectName("ghostBtn")
        b_min.clicked.connect(lambda: self.inp_tpl.setText("ГС: {path}"))
        tr.addWidget(b_full)
        tr.addWidget(b_short)
        tr.addWidget(b_min)
        tr.addStretch(1)
        c2bl.addLayout(tr)
        l2.addWidget(c2b)
        l2.addStretch(1)
        self.set_stack.addWidget(t2)

        # Tab 3: Floating pill
        t3, l3 = self._make_tab("Плавающая кнопка")
        c3 = QFrame()
        c3.setObjectName("deckCard")
        c3l = QVBoxLayout(c3)
        c3l.setContentsMargins(13, 12, 13, 12)
        c3l.setSpacing(12)
        self.sw_pill = ToggleSwitch(True)
        c3l.addLayout(_setting_row("Показывать поверх окон", "Не ворует фокус у Antigravity, можно таскать мышкой", self.sw_pill))
        c3l.addWidget(_divider())
        btn_reset_pill = QPushButton("Вернуть в правый нижний угол")
        btn_reset_pill.setObjectName("ghostBtn")
        btn_reset_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reset_pill.clicked.connect(self._reset_pill_pos)
        c3l.addLayout(_setting_row("Позиция капсулы", "Если вдруг утащил на другой монитор", btn_reset_pill))
        l3.addWidget(c3)
        l3.addStretch(1)
        self.set_stack.addWidget(t3)

        # Tab 4: Folder & Cleanup
        t4, l4 = self._make_tab("Папка и очистка")
        c4 = QFrame()
        c4.setObjectName("deckCard")
        c4l = QVBoxLayout(c4)
        c4l.setContentsMargins(13, 12, 13, 12)
        c4l.setSpacing(9)
        dir_title = QLabel("Папка записей (общая с плагином Antigravity)")
        dir_title.setObjectName("setRowTitle")
        c4l.addWidget(dir_title)
        dr = QHBoxLayout()
        dr.setSpacing(6)
        self.inp_dir = QLineEdit()
        self.inp_dir.setMinimumHeight(31)
        dr.addWidget(self.inp_dir, 1)
        btn_pick = QPushButton("Выбрать")
        btn_pick.setObjectName("ghostBtn")
        btn_pick.clicked.connect(self._browse_dir)
        dr.addWidget(btn_pick)
        c4l.addLayout(dr)
        self.folder_info = QLabel("")
        self.folder_info.setObjectName("setRowHint")
        c4l.addWidget(self.folder_info)
        l4.addWidget(c4)

        c4b = QFrame()
        c4b.setObjectName("deckCard")
        c4bl = QVBoxLayout(c4b)
        c4bl.setContentsMargins(13, 12, 13, 12)
        c4bl.setSpacing(10)
        cl_wrap = QWidget()
        cl_wrap.setObjectName("transparentWrap")
        cll = QHBoxLayout(cl_wrap)
        cll.setContentsMargins(0, 0, 0, 0)
        cll.setSpacing(4)
        self.clean_btns: dict[int, QPushButton] = {}
        for days, label in ((0, "Выкл"), (7, "7 дн"), (14, "14 дн"), (30, "30 дн"), (90, "90 дн")):
            b = QPushButton(label)
            b.setObjectName("segBtn")
            b.setStyleSheet("padding: 4px 8px; font-size: 10.5px;")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, d=days: self._pick_clean_days(d))
            self.clean_btns[days] = b
            cll.addWidget(b)
        c4bl.addLayout(_setting_row("Автоочистка при запуске", "Удаляет аудио старше выбранного срока", cl_wrap))
        l4.addWidget(c4b)
        l4.addStretch(1)
        self.set_stack.addWidget(t4)

        # Tab 5: System
        t5, l5 = self._make_tab("Система")
        c5 = QFrame()
        c5.setObjectName("deckCard")
        c5l = QVBoxLayout(c5)
        c5l.setContentsMargins(13, 12, 13, 12)
        c5l.setSpacing(12)
        self.sw_auto = ToggleSwitch(False)
        c5l.addLayout(_setting_row("Запускать вместе с Windows", "Сразу тихо в трей и плавающую кнопку", self.sw_auto))
        c5l.addWidget(_divider())
        info_lbl = QLabel(f"v{APP_VERSION} · Studio Deck")
        info_lbl.setObjectName("keycapBadge")
        c5l.addLayout(_setting_row("Повторный клик по ярлыку", "Поднимает окно из трея вместо дубля процесса", info_lbl))
        l5.addWidget(c5)

        c5_upd = QFrame()
        c5_upd.setObjectName("deckCard")
        c5ul = QVBoxLayout(c5_upd)
        c5ul.setContentsMargins(13, 12, 13, 12)
        c5ul.setSpacing(8)
        self.upd_status_lbl = QLabel(f"Текущая версия: v{APP_VERSION}")
        self.upd_status_lbl.setObjectName("setRowHint")
        self.upd_status_lbl.setWordWrap(True)
        upd_btns = QWidget()
        upd_btns.setObjectName("transparentWrap")
        ubl = QHBoxLayout(upd_btns)
        ubl.setContentsMargins(0, 0, 0, 0)
        ubl.setSpacing(6)
        self.btn_check_upd = QPushButton("Проверить")
        self.btn_check_upd.setObjectName("ghostBtn")
        self.btn_check_upd.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_upd.clicked.connect(lambda: self._start_update_check(manual=True))
        ubl.addWidget(self.btn_check_upd)
        self.btn_install_upd = QPushButton("Обновить")
        self.btn_install_upd.setObjectName("primaryBtn")
        self.btn_install_upd.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_install_upd.clicked.connect(self._start_update_install)
        self.btn_install_upd.hide()
        ubl.addWidget(self.btn_install_upd)
        c5ul.addLayout(_setting_row("Автообновление (GitHub Releases)", "Проверка SHA-256 · перезапуск на ту же папку", upd_btns))
        c5ul.addWidget(self.upd_status_lbl)
        l5.addWidget(c5_upd)

        btn_quit = QPushButton("Выйти из Voice Memo")
        btn_quit.setObjectName("dangerBtn")
        btn_quit.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_quit.clicked.connect(self.quit_app)
        l5.addStretch(1)
        l5.addWidget(btn_quit, 0, Qt.AlignmentFlag.AlignLeft)
        self.set_stack.addWidget(t5)

        # Bottom Save / Cancel bar
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addStretch(1)
        btn_cancel = QPushButton("Отмена")
        btn_cancel.setObjectName("ghostBtn")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self._toggle_settings)
        btn_save = QPushButton("Сохранить")
        btn_save.setObjectName("primaryBtn")
        btn_save.setMinimumWidth(116)
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._save_settings)
        bar.addWidget(btn_cancel)
        bar.addWidget(btn_save)
        rl.addLayout(bar)

        split.addWidget(right, 1)
        self.main_stack.addWidget(page)
        self._switch_settings_tab(0)

    def _make_tab(self, title: str) -> tuple[QWidget, QVBoxLayout]:
        w = QWidget()
        w.setObjectName("transparentWrap")
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(10)
        h = QLabel(title)
        h.setObjectName("setTitle")
        l.addWidget(h)
        return w, l

    def _switch_settings_tab(self, idx: int) -> None:
        self.set_stack.setCurrentIndex(idx)
        for i, b in enumerate(self.nav_btns):
            b.setProperty("active", i == idx)
            b.style().unpolish(b)
            b.style().polish(b)
        self._restart_mic_monitor_if_open()

    def _build_pill(self) -> None:
        self.pill = FloatingPill()
        self.pill.record_clicked.connect(lambda: self.toggle_recording(external=True))
        self.pill.pause_clicked.connect(self.toggle_pause)
        self.pill.cancel_clicked.connect(self.cancel_recording)
        self.pill.expand_clicked.connect(self._toggle_main_window)
        self.pill.position_changed.connect(lambda x, y: self.store.update(pill_pos=[x, y]))

    def _build_tray(self) -> None:
        self.tray = QSystemTrayIcon(make_app_icon("idle"), self)
        self.tray.setToolTip("Voice Memo — Studio Deck")
        menu = QMenu()
        menu.setStyleSheet(
            "QMenu { background:#12141A; color:#F2F4F8; border:1px solid #2A2E3A; padding:4px; }"
            "QMenu::item { padding:6px 14px; border-radius:5px; }"
            "QMenu::item:selected { background:#FF5A36; }"
        )
        self.act_rec = QAction("Начать запись", self)
        self.act_rec.triggered.connect(lambda: self.toggle_recording(external=True))
        menu.addAction(self.act_rec)
        act_open = QAction("Открыть Studio Deck", self)
        act_open.triggered.connect(self._show_main_window)
        menu.addAction(act_open)
        self.act_pill = QAction("Плавающая кнопка", self)
        self.act_pill.setCheckable(True)
        self.act_pill.setChecked(bool(self.store.get("show_pill", True)))
        self.act_pill.triggered.connect(self._toggle_pill_from_tray)
        menu.addAction(self.act_pill)
        act_dir = QAction("Открыть VoiceInbox", self)
        act_dir.triggered.connect(self._open_folder)
        menu.addAction(act_dir)
        menu.addSeparator()
        act_quit = QAction("Выход", self)
        act_quit.triggered.connect(self.quit_app)
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _setup_hotkeys(self) -> None:
        self.hotkeys = GlobalHotkeyManager(QApplication.instance())
        self.hotkeys.triggered.connect(self._on_global_hotkey)
        ok, err = self.hotkeys.register(str(self.store.get("hotkey", "Pause")))
        self._update_hk_status(ok, err)

    def _setup_wake_listener(self) -> None:
        self.wake = WakeListener()
        self.wake.wake_requested.connect(self._show_main_window)

    def _setup_timers(self) -> None:
        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(40)
        self._ui_timer.timeout.connect(self._tick)

    def _ensure_timer(self) -> None:
        need = (
            self.recorder.state in ("recording", "paused", "saving")
            or bool(self.player.playing_file)
            or self.mic_monitor.active
        )
        if need and not self._ui_timer.isActive():
            self._ui_timer.start()
        elif not need and self._ui_timer.isActive():
            self._ui_timer.stop()

    def _center_on_primary(self) -> None:
        scr = QApplication.primaryScreen()
        if scr:
            geo = scr.availableGeometry()
            self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)

    def _position_pill(self) -> None:
        saved = self.store.get("pill_pos")
        if isinstance(saved, (list, tuple)) and len(saved) == 2:
            x, y = int(saved[0]), int(saved[1])
            for scr in QApplication.screens():
                if scr.availableGeometry().contains(QPoint(x + 20, y + 20)):
                    self.pill.move(x, y)
                    return
        scr = QApplication.primaryScreen()
        if scr:
            geo = scr.availableGeometry()
            self.pill.move(geo.right() - self.pill.width() - 28, geo.bottom() - self.pill.height() - 56)

    def _reset_pill_pos(self) -> None:
        self.store.update(pill_pos=None)
        self._position_pill()
        if self.store.get("show_pill", True):
            self.pill.show()
            self._flash_pill("Позиция сброшена", ok=True)

    # Window dragging
    def _tb_press(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_press = event.globalPosition().toPoint()
            self._drag_origin = self.pos()

    def _tb_move(self, event) -> None:
        if self._drag_press is not None and self._drag_origin is not None:
            self.move(self._drag_origin + (event.globalPosition().toPoint() - self._drag_press))

    def _tb_release(self, event) -> None:
        self._drag_press = None
        self._drag_origin = None

    def _show_error(self, msg: str) -> None:
        if msg:
            self.error_lbl.setText(msg)
            self.error_lbl.show()
        else:
            self.error_lbl.hide()

    def _flash_pill(self, text: str, ok: bool = True) -> None:
        self._flash_active = True
        self.pill.set_visual_state("flash", flash_text=text, flash_ok=ok)
        self._flash_timer.start(2400)

    def _clear_flash(self) -> None:
        self._flash_active = False
        self._sync_ui()

    def _on_global_hotkey(self) -> None:
        # Ignore while user is capturing a new hotkey inside Settings
        if self.main_stack.currentIndex() == 1 and getattr(self.key_cap, "_capturing", False):
            return
        mode = str(self.store.get("hotkey_mode", "toggle"))
        if mode == "hold":
            if self.recorder.state == "idle":
                self.toggle_recording(external=True)
                self._ptt_timer.start()
        else:
            self.toggle_recording(external=True)

    def _check_ptt_release(self) -> None:
        if self.recorder.state not in ("recording", "paused"):
            self._ptt_timer.stop()
            return
        vk = self.hotkeys.current_vk
        if vk and not is_vk_down(vk):
            self._ptt_timer.stop()
            self.toggle_recording(external=True)

    def _on_space_shortcut(self) -> None:
        if self.main_stack.currentIndex() == 0 and not isinstance(self.focusWidget(), QLineEdit):
            self.toggle_recording(external=False)

    def _on_pause_shortcut(self) -> None:
        if self.main_stack.currentIndex() == 0 and not isinstance(self.focusWidget(), QLineEdit):
            if self.recorder.state in ("recording", "paused"):
                self.toggle_pause()

    def _on_esc_shortcut(self) -> None:
        if self.main_stack.currentIndex() == 1:
            if not getattr(self.key_cap, "_capturing", False):
                self._toggle_settings()
        elif self.recorder.state in ("recording", "paused"):
            self.cancel_recording()

    def toggle_recording(self, external: bool = False) -> None:
        st = self.recorder.state
        if st == "saving":
            return
        self._show_error("")
        if st == "idle":
            self.mic_monitor.stop()
            self._last_trigger_external = external
            try:
                if self.store.get("beep", True):
                    play_tone("start")
                    time.sleep(0.055)
                self.recorder.start()
                self._flash_active = False
                self._flash_timer.stop()
                self.player.stop()
                self._ensure_timer()
                self._sync_ui()
            except Exception as exc:
                self._show_error(str(exc))
                if self.store.get("show_pill", True):
                    self._flash_pill("Ошибка микрофона", ok=False)
            return

        if self.store.get("beep", True):
            play_tone("stop")
        ext_flag = self._last_trigger_external or external
        try:
            pending = self.recorder.begin_stop()
        except Exception as exc:
            self._show_error(str(exc))
            self._sync_ui()
            self._ensure_timer()
            return
        self._sync_ui()

        def _worker() -> None:
            try:
                rec = self.recorder.finish_stop(pending)
                self.save_finished.emit(rec, "", ext_flag)
            except Exception as exc:
                self.save_finished.emit(None, str(exc), ext_flag)

        threading.Thread(target=_worker, daemon=True).start()

    def _schedule_paste(self, press_enter: bool, attempt: int = 0) -> None:
        if modifiers_down() and attempt < 8:
            QTimer.singleShot(60, lambda: self._schedule_paste(press_enter, attempt + 1))
            return
        send_ctrl_v(press_enter=press_enter)

    def _on_save_finished(self, rec: dict[str, Any] | None, err: str, external: bool) -> None:
        if err or not rec:
            self._show_error(err or "Не удалось сохранить запись")
            if self.store.get("show_pill", True):
                self._flash_pill("Слишком коротко", ok=False)
            self._sync_ui()
            self._ensure_timer()
            return

        pasted = False
        copied = False
        if self.store.get("auto_copy", True):
            self._copy_record(rec, silent=True)
            copied = True
            if external and self.store.get("auto_paste", True):
                self._schedule_paste(bool(self.store.get("auto_enter", False)))
                pasted = True

        self._selected = rec
        self.refresh_recordings()
        if self.store.get("show_pill", True):
            if pasted:
                self._flash_pill(f"✓ {rec['duration_label']} · вставлено", ok=True)
            elif copied:
                self._flash_pill(f"✓ {rec['duration_label']} · в буфере", ok=True)
            else:
                self._flash_pill(f"✓ {rec['duration_label']} · сохранено", ok=True)
        self._sync_ui()
        self._ensure_timer()

    def toggle_pause(self) -> None:
        if self.recorder.state in ("recording", "paused"):
            self.recorder.pause_toggle()
            self._sync_ui()

    def cancel_recording(self) -> None:
        if self.recorder.state in ("recording", "paused"):
            self._ptt_timer.stop()
            if self.store.get("beep", True):
                play_tone("cancel")
            self.recorder.cancel()
            if self.store.get("show_pill", True):
                self._flash_pill("Отменено", ok=False)
            self._sync_ui()
            self._ensure_timer()

    def _tick(self) -> None:
        self._phase += 0.04
        st = self.recorder.status()
        if st["error"]:
            self._show_error(st["error"])

        if st["state"] in ("recording", "paused", "saving"):
            self.live_wave.set_data(st["levels"], st["state"])
            self.vu_meter.set_level(st["level"])
            self.timer_lbl.setText(format_timer(st["elapsed_sec"]))
            if st["peak_db"] > -90:
                self.peak_lbl.setText(f"ПИК {st['peak_db']:.1f} dBFS")
                if st["peak_db"] > -1.0:
                    self.peak_hint.setText("Перегруз!")
                    self.peak_hint.setStyleSheet("color: #EF4444;")
                elif st["peak_db"] < -36.0:
                    self.peak_hint.setText("Тиховато")
                    self.peak_hint.setStyleSheet("color: #F59E0B;")
                else:
                    self.peak_hint.setText("Уровень отличный")
                    self.peak_hint.setStyleSheet("color: #22C55E;")
            if not self._flash_active:
                self.pill.set_visual_state(
                    st["state"], elapsed_sec=st["elapsed_sec"], levels=st["levels"][-10:], phase=self._phase
                )

        # Settings live mic test
        if self.mic_monitor.active and self.main_stack.currentIndex() == 1:
            lvl, db = self.mic_monitor.read()
            self.test_vu.set_level(lvl)
            if db <= -80:
                self.test_db.setText("— дБ · тихо")
                self.test_db.setStyleSheet("color: #7D8596;")
            elif db > -1.0:
                self.test_db.setText(f"{db:.0f} dB · клиппинг!")
                self.test_db.setStyleSheet("color: #EF4444;")
            else:
                self.test_db.setText(f"{db:.0f} dB · OK")
                self.test_db.setStyleSheet("color: #22C55E;")

        # Playback scrub update
        playing_path, cur, tot, ratio = self.player.progress()
        if self._selected and playing_path == self._selected["path"] and tot > 0:
            self.seek_wave.set_ratio(ratio)
            self.ed_time.setText(f"{format_duration(cur)} / {format_duration(tot)}")
            self.btn_ed_play.setIcon(make_line_icon("stop", "#FFFFFF", 13))
        elif self._selected:
            self.btn_ed_play.setIcon(make_line_icon("play", "#FFFFFF", 14))
            if not playing_path:
                self.seek_wave.set_ratio(0.0)
                self.ed_time.setText(self._selected["duration_label"])
        self._ensure_timer()

    def _active_device_short(self) -> str:
        st = self.recorder.status()
        name = st["device"] if st["state"] in ("recording", "paused") and st["device"] else ""
        if not name:
            want = str(self.store.get("device_name", "")).strip()
            if want:
                name = want
            else:
                d = next((x for x in self._devices if x["is_default"]), None) or (
                    self._devices[0] if self._devices else None
                )
                name = d["name"] if d else "Нет микрофона"
        # Shorten "Microphone (fifine Microphone)" -> "fifine" for clean top bar
        low = name.lower()
        if "fifine" in low:
            return "fifine"
        if "anker" in low:
            return "Anker C200"
        return name[:22]

    def _sync_ui(self) -> None:
        st = self.recorder.status()
        rs = st["state"]
        is_active = rs in ("recording", "paused")
        fmt = "OPUS" if self.store.get("format") == "ogg" else str(self.store.get("format", "wav")).upper()
        self.top_meta.setText(f"{self._active_device_short()} · 48 kHz · {fmt}")

        badge_text = {
            "idle": "● ГОТОВО",
            "recording": "● REC · LIVE",
            "paused": "● ПАУЗА",
            "saving": "● СОХРАНЯЮ",
        }
        self.status_badge.setText(badge_text.get(rs, "● ГОТОВО"))
        self.status_badge.setProperty("mode", rs)
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)

        if rs == "idle":
            self.btn_main_rec.setText("Начать запись")
            self.btn_main_rec.setIcon(make_line_icon("rec_dot", "#FFFFFF", 13))
            self.btn_main_rec.setEnabled(True)
            self.peak_lbl.setText("ПИК —")
            self.peak_hint.setText("WASAPI · сырой звук")
            self.peak_hint.setStyleSheet("color: #7D8596;")
            self.vu_meter.set_level(0.0)
        elif rs == "saving":
            self.btn_main_rec.setText("Сохраняю…")
            self.btn_main_rec.setEnabled(False)
        else:
            self.btn_main_rec.setText("Стоп и в чат")
            self.btn_main_rec.setIcon(make_line_icon("stop", "#FFFFFF", 12))
            self.btn_main_rec.setEnabled(True)

        self.btn_pause.setVisible(is_active)
        self.btn_cancel.setVisible(is_active)
        self.btn_pause.setText("Продолжить" if rs == "paused" else "Пауза")
        self.btn_pause.setIcon(make_line_icon("play" if rs == "paused" else "pause", "#D7DCE6", 12))

        hk = str(self.store.get("hotkey", ""))
        mode_tag = " [зажим]" if self.store.get("hotkey_mode") == "hold" and hk else ""
        self.key_badge.setText(f"{hk}{mode_tag}" if hk else "Без клавиши")
        self.live_wave.set_data(st["levels"], rs)
        self.timer_lbl.setText(format_timer(st["elapsed_sec"]))

        ico = make_app_icon("recording" if rs == "recording" else ("paused" if rs == "paused" else "idle"))
        self.tray.setIcon(ico)
        self.setWindowIcon(ico)
        self.act_rec.setText("Остановить запись" if is_active else "Начать запись")

        if not self._flash_active:
            self.pill.set_visual_state(rs, st["elapsed_sec"], st["levels"][-10:], self._phase)
        self._update_editor()

    def _update_editor(self) -> None:
        rec = self._selected
        if not rec:
            self.editor_empty.show()
            self.editor_body.hide()
            return
        self.editor_empty.hide()
        self.editor_body.show()
        self.ed_file.setText(rec["filename"])
        fmt = "OPUS" if rec["ext"] == "ogg" else rec["ext"].upper()
        copied = " · ✓ вставлено" if rec.get("copied") else ""
        self.ed_meta.setText(f"{rec['created_label']} · {rec['duration_label']} · {rec['size_label']} · {fmt}{copied}")
        self.seek_wave.set_peaks(rec.get("peaks", []))
        if not self.inp_note.hasFocus():
            self.inp_note.setText(rec.get("note", ""))

        spd = float(self.store.get("playback_speed", 1.0))
        self.btn_speed.setText(f"{int(spd)}×" if spd.is_integer() else f"{spd:.1f}×")

        confirming = self._confirm_delete == rec["filename"]
        self.btn_ed_del.setText("Точно?" if confirming else "Удалить")
        self.btn_ed_del.setProperty("confirm", confirming)
        self.btn_ed_del.style().unpolish(self.btn_ed_del)
        self.btn_ed_del.style().polish(self.btn_ed_del)

        playing_path, cur, tot, ratio = self.player.progress()
        if playing_path == rec["path"] and tot > 0:
            self.btn_ed_play.setIcon(make_line_icon("stop", "#FFFFFF", 13))
            self.seek_wave.set_ratio(ratio)
            self.ed_time.setText(f"{format_duration(cur)} / {format_duration(tot)}")
        else:
            self.btn_ed_play.setIcon(make_line_icon("play", "#FFFFFF", 14))
            self.seek_wave.set_ratio(0.0)
            self.ed_time.setText(rec["duration_label"])

    def _filtered_recordings(self) -> list[dict[str, Any]]:
        q = self._search_text.strip().lower()
        out = []
        for r in self._recordings:
            if self._filter == "new" and r.get("copied"):
                continue
            if self._filter == "noted" and not r.get("note"):
                continue
            if q:
                hay = f"{r['filename']} {r['created_label']} {r.get('note', '')} {r['ext']}".lower()
                if q not in hay:
                    continue
            out.append(r)
        return out

    def refresh_recordings(self) -> None:
        self._recordings = self.store.list_recordings(limit=80)
        if self._selected:
            self._selected = next(
                (r for r in self._recordings if r["filename"] == self._selected["filename"]),
                self._recordings[0] if self._recordings else None,
            )
        elif self._recordings:
            self._selected = self._recordings[0]

        count, total_bytes = self.store.folder_stats()
        self.rail_footer.setText(
            f"VoiceInbox · {_ru_files(count)} · {format_size(total_bytes)}" if count else "VoiceInbox · пусто"
        )
        self._update_chips()
        self._render_list()
        self._update_editor()
        # Lazily compute real peaks for any pre-existing files without cached waveform
        missing = [r for r in self._recordings if not r.get("peaks") and r["filename"] not in self._peaks_pending]
        if missing:
            for r in missing[:12]:
                self._peaks_pending.add(r["filename"])
            threading.Thread(target=self._compute_missing_peaks, args=(missing[:12],), daemon=True).start()

    def _compute_missing_peaks(self, items: list[dict[str, Any]]) -> None:
        for r in items:
            peaks = compute_peaks_file(Path(r["path"]))
            if peaks:
                self.store.upsert_meta(r["filename"], peaks=peaks)
                self.peaks_ready.emit(r["filename"], peaks)

    def _on_peaks_ready(self, filename: str, peaks: list[float]) -> None:
        self._peaks_pending.discard(filename)
        for r in self._recordings:
            if r["filename"] == filename:
                r["peaks"] = peaks
        if self._selected and self._selected["filename"] == filename:
            self._selected["peaks"] = peaks
            self.seek_wave.set_peaks(peaks)
        self._render_list()

    def _update_chips(self) -> None:
        for k, b in self.chip_btns.items():
            b.setProperty("active", k == self._filter)
            b.style().unpolish(b)
            b.style().polish(b)

    def _set_filter(self, key: str) -> None:
        self._filter = key
        self._update_chips()
        self._render_list()

    def _on_search_changed(self, text: str) -> None:
        self._search_text = text
        self._render_list()

    def _render_list(self) -> None:
        while self.list_lay.count() > 1:
            item = self.list_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        rows = self._filtered_recordings()
        if not rows:
            msg = "Нет совпадений" if self._recordings else "Пока пусто.\nНажми Pause или запись."
            empty = QLabel(msg)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #626977; padding: 24px 8px; border: 1px dashed #222630; border-radius: 9px;")
            self.list_lay.insertWidget(0, empty)
            return

        sel = self._selected["filename"] if self._selected else ""
        for i, rec in enumerate(rows):
            row = DeckItemRow(rec, selected=(rec["filename"] == sel))
            row.clicked.connect(self._select_rec)
            self.list_lay.insertWidget(i, row)

    def _select_rec(self, rec: dict[str, Any]) -> None:
        if self._selected and self._selected["filename"] != rec["filename"]:
            self.player.stop()
        self._selected = rec
        self._confirm_delete = ""
        self._update_editor()
        self._render_list()

    def _play_selected(self) -> None:
        if not self._selected:
            return
        try:
            spd = float(self.store.get("playback_speed", 1.0))
            started = self.player.toggle(Path(self._selected["path"]), speed=spd)
            self._update_editor()
            if started:
                self._ensure_timer()
        except Exception as exc:
            self._show_error(str(exc))

    def _on_seek(self, ratio: float) -> None:
        if not self._selected:
            return
        if self.player.playing_file == self._selected["path"]:
            self.player.seek(ratio)
        else:
            try:
                spd = float(self.store.get("playback_speed", 1.0))
                self.player.toggle(Path(self._selected["path"]), speed=spd, start_ratio=ratio)
                self._ensure_timer()
            except Exception as exc:
                self._show_error(str(exc))

    def _cycle_speed(self) -> None:
        cur = float(self.store.get("playback_speed", 1.0))
        speeds = list(VALID_SPEEDS)
        idx = speeds.index(cur) if cur in speeds else 0
        nxt = speeds[(idx + 1) % len(speeds)]
        self.store.update(playback_speed=nxt)
        self.btn_speed.setText(f"{int(nxt)}×" if nxt.is_integer() else f"{nxt:.1f}×")
        if self.player.playing_file:
            try:
                self.player.set_speed(nxt)
            except Exception as exc:
                self._show_error(str(exc))

    def _save_note(self) -> None:
        if not self._selected:
            return
        note = self.inp_note.text().strip()
        if note == self._selected.get("note", ""):
            return
        self.store.upsert_meta(self._selected["filename"], note=note)
        self._selected["note"] = note
        self._render_list()

    def _copy_record(self, rec: dict[str, Any], silent: bool = False) -> None:
        text = self.store.format_prompt(rec["path"])
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self.store.upsert_meta(rec["filename"], copied=True)
        rec["copied"] = True
        if self._selected and self._selected["filename"] == rec["filename"]:
            self._selected["copied"] = True
        self._update_editor()
        self._render_list()
        if not silent and self.store.get("show_pill", True):
            self._flash_pill("✓ Скопировано", ok=True)

    def _copy_short_trigger(self) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(SHORT_PROMPT_TEMPLATE)
        if self.store.get("show_pill", True):
            self._flash_pill("✓ «чекни последние ГС»", ok=True)

    def _delete_record(self, rec: dict[str, Any]) -> None:
        name = rec["filename"]
        if self._confirm_delete != name:
            self._confirm_delete = name
            self._confirm_timer.start(3000)
            self._update_editor()
            return
        self._confirm_delete = ""
        self._confirm_timer.stop()
        try:
            if self.player.playing_file == rec["path"]:
                self.player.stop()
            p = self.store.resolve_safe(name)
            p.unlink()
            self.store.remove_meta(name)
            self._selected = None
            self.refresh_recordings()
        except Exception as exc:
            self._show_error(str(exc))

    def _clear_confirm_delete(self) -> None:
        self._confirm_delete = ""
        self._update_editor()

    # Settings handlers
    def _toggle_settings(self) -> None:
        if self.main_stack.currentIndex() == 0:
            self._devices = list_input_devices()
            self._load_settings_draft()
            self.main_stack.setCurrentIndex(1)
            self.btn_settings.setProperty("active", True)
            self._restart_mic_monitor_if_open()
        else:
            self.mic_monitor.stop()
            self.main_stack.setCurrentIndex(0)
            self.btn_settings.setProperty("active", False)
            self._ensure_timer()
        self.btn_settings.style().unpolish(self.btn_settings)
        self.btn_settings.style().polish(self.btn_settings)

    def _restart_mic_monitor_if_open(self) -> None:
        if (
            self.main_stack.currentIndex() == 1
            and self.set_stack.currentIndex() == 0
            and self.recorder.state == "idle"
        ):
            dev = str(self.cmb_dev.currentData() or "")
            self.mic_monitor.start(dev)
            self._ensure_timer()
        else:
            self.mic_monitor.stop()

    def _load_settings_draft(self) -> None:
        self.cmb_dev.blockSignals(True)
        self.cmb_dev.clear()
        def_dev = next((d for d in self._devices if d["is_default"]), None)
        self.cmb_dev.addItem(
            f"Системный ({def_dev['name']})" if def_dev else "Системный", ""
        )
        for d in self._devices:
            api = "WASAPI" if d["hostapi"] == "Windows WASAPI" else d["hostapi"]
            self.cmb_dev.addItem(f"{d['name']} [{api}]", d["name"])
        idx = self.cmb_dev.findData(str(self.store.get("device_name", "")))
        self.cmb_dev.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_dev.blockSignals(False)

        self._pick_fmt(str(self.store.get("format", "ogg")))
        self._draft_hk = str(self.store.get("hotkey", "Pause"))
        self.key_cap.set_spec(self._draft_hk)
        self._pick_mode(str(self.store.get("hotkey_mode", "toggle")))
        self._pick_clean_days(int(self.store.get("auto_clean_days", 0)))

        self.inp_dir.setText(str(self.store.get("recordings_dir", "")))
        self.inp_dir.setCursorPosition(0)
        self.inp_tpl.setText(str(self.store.get("prompt_template", DEFAULT_PROMPT_TEMPLATE)))
        self.inp_tpl.setCursorPosition(0)

        self.sw_beep.setChecked(bool(self.store.get("beep", True)))
        self.sw_copy.setChecked(bool(self.store.get("auto_copy", True)))
        self.sw_paste.setChecked(bool(self.store.get("auto_paste", True)))
        self.sw_enter.setChecked(bool(self.store.get("auto_enter", False)))
        self.sw_pill.setChecked(bool(self.store.get("show_pill", True)))
        self.sw_auto.setChecked(bool(self.store.get("autostart", False)))

        cnt, sz = self.store.folder_stats()
        self.folder_info.setText(f"Сейчас в папке: {_ru_files(cnt)} · {format_size(sz)}")

    def _pick_fmt(self, key: str) -> None:
        self._draft_fmt = key
        for k, b in self.fmt_btns.items():
            b.setProperty("selected", k == key)
            b.style().unpolish(b)
            b.style().polish(b)

    def _pick_mode(self, key: str) -> None:
        self._draft_hk_mode = key
        for k, b in self.mode_btns.items():
            b.setProperty("selected", k == key)
            b.style().unpolish(b)
            b.style().polish(b)

    def _pick_clean_days(self, days: int) -> None:
        self._draft_clean_days = days
        for d, b in self.clean_btns.items():
            b.setProperty("selected", d == days)
            b.style().unpolish(b)
            b.style().polish(b)

    def _on_key_captured(self, spec: str) -> None:
        self._draft_hk = spec
        self.hk_status.setText(f"Будет назначено: {spec or 'выключено'} (нажми Сохранить)")
        self.hk_status.setStyleSheet("color: #FF9C85;")

    def _apply_preset_key(self, spec: str) -> None:
        self.key_cap.set_spec(spec)
        self._on_key_captured(spec)

    def _update_hk_status(self, ok: bool, err: str) -> None:
        spec = str(self.store.get("hotkey", ""))
        if not spec:
            self.hk_status.setText("Клавиша выключена")
            self.hk_status.setStyleSheet("color: #7D8596;")
        elif ok:
            self.hk_status.setText(f"✓ {spec} активна поверх всех окон")
            self.hk_status.setStyleSheet("color: #22C55E;")
        else:
            self.hk_status.setText(f"⚠ {err}")
            self.hk_status.setStyleSheet("color: #EF4444;")

    def _browse_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Выбери папку VoiceInbox", self.inp_dir.text())
        if folder:
            self.inp_dir.setText(folder)

    def _save_settings(self) -> None:
        new_dir = self.inp_dir.text().strip() or str(self.store.ensure_recordings_dir())
        Path(new_dir).mkdir(parents=True, exist_ok=True)
        new_auto = self.sw_auto.isChecked()
        new_pill = self.sw_pill.isChecked()

        self.store.update(
            device_name=str(self.cmb_dev.currentData() or ""),
            format=self._draft_fmt,
            hotkey=self._draft_hk,
            hotkey_mode=self._draft_hk_mode,
            recordings_dir=new_dir,
            prompt_template=self.inp_tpl.text().strip() or DEFAULT_PROMPT_TEMPLATE,
            beep=self.sw_beep.isChecked(),
            auto_copy=self.sw_copy.isChecked(),
            auto_paste=self.sw_paste.isChecked(),
            auto_enter=self.sw_enter.isChecked(),
            show_pill=new_pill,
            autostart=new_auto,
            auto_clean_days=self._draft_clean_days,
        )
        ok, err = self.hotkeys.register(self._draft_hk)
        self._update_hk_status(ok, err)
        try:
            set_autostart(new_auto, APP_DIR, self.icon_path)
        except Exception as exc:
            self._show_error(f"Автозапуск: {exc}")

        if self._draft_clean_days > 0:
            self.store.cleanup_old(self._draft_clean_days)

        self.act_pill.setChecked(new_pill)
        if new_pill:
            self._position_pill()
            self.pill.show()
        else:
            self.pill.hide()

        self.mic_monitor.stop()
        self.refresh_recordings()
        self._toggle_settings()
        self._sync_ui()

    def _start_update_check(self, manual: bool = False) -> None:
        if self._update_busy:
            return
        if manual:
            self.upd_status_lbl.setText("Проверяю GitHub Releases…")
            self.upd_status_lbl.setStyleSheet("color: #8F96A6;")
            self.btn_check_upd.setEnabled(False)

        def _worker() -> None:
            info = updater.check_latest_release(APP_VERSION)
            info["_manual"] = manual
            self.update_checked.emit(info)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_checked(self, info: dict[str, Any]) -> None:
        self.btn_check_upd.setEnabled(True)
        manual = bool(info.get("_manual", False))
        if not info.get("ok"):
            if manual:
                self.upd_status_lbl.setText(str(info.get("error") or "Не удалось проверить"))
                self.upd_status_lbl.setStyleSheet("color: #EF4444;")
            return
        self._update_info = info
        if info.get("has_update"):
            tag = str(info.get("tag") or "")
            self.btn_update_badge.setText(f"Обновить {tag}")
            self.btn_update_badge.show()
            self.btn_install_upd.setText(f"Обновить до {tag}")
            self.btn_install_upd.show()
            if IS_FROZEN and info.get("exe_url"):
                self.upd_status_lbl.setText(f"Доступна новая версия {tag} (сейчас v{APP_VERSION}).")
            else:
                self.upd_status_lbl.setText(
                    f"Доступна {tag}. Ты запущен из исходников — откроется страница релиза."
                )
            self.upd_status_lbl.setStyleSheet("color: #FF9C85;")
        else:
            self.btn_update_badge.hide()
            self.btn_install_upd.hide()
            if manual:
                self.upd_status_lbl.setText(f"У тебя последняя версия (v{APP_VERSION}).")
                self.upd_status_lbl.setStyleSheet("color: #22C55E;")

    def _on_update_badge_click(self) -> None:
        if self.main_stack.currentIndex() == 0:
            self._toggle_settings()
        self._switch_settings_tab(5)

    def _start_update_install(self) -> None:
        info = self._update_info
        if not info or self._update_busy:
            return
        if not IS_FROZEN or not info.get("exe_url"):
            import webbrowser
            webbrowser.open(str(info.get("html_url") or updater.RELEASES_WEB_URL))
            return
        self._update_busy = True
        self.btn_install_upd.setEnabled(False)
        self.btn_check_upd.setEnabled(False)
        self.btn_update_badge.setEnabled(False)
        self.upd_status_lbl.setText("Скачиваю обновление… 0%")
        self.upd_status_lbl.setStyleSheet("color: #8F96A6;")

        def _worker() -> None:
            try:
                exe_path = updater.download_and_verify(
                    info, APP_VERSION, on_progress=self.update_progress.emit
                )
                self.update_download_done.emit(str(exe_path), "")
            except Exception as exc:
                self.update_download_done.emit("", str(exc))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_progress(self, pct: int) -> None:
        self.upd_status_lbl.setText(f"Скачиваю обновление… {pct}%")

    def _on_update_download_done(self, exe_path_str: str, err: str) -> None:
        self._update_busy = False
        self.btn_install_upd.setEnabled(True)
        self.btn_check_upd.setEnabled(True)
        self.btn_update_badge.setEnabled(True)
        if err or not exe_path_str:
            self.upd_status_lbl.setText(f"Ошибка обновления: {err}")
            self.upd_status_lbl.setStyleSheet("color: #EF4444;")
            return
        try:
            self.upd_status_lbl.setText("SHA-256 ок! Перезапускаю новую версию…")
            self.upd_status_lbl.setStyleSheet("color: #22C55E;")
            updater.launch_self_replace_and_exit(Path(exe_path_str))
            QTimer.singleShot(150, self.quit_app)
        except Exception as exc:
            self.upd_status_lbl.setText(f"Не удалось перезапустить: {exc}")
            self.upd_status_lbl.setStyleSheet("color: #EF4444;")

    def _open_folder(self) -> None:
        try:
            os.startfile(str(self.store.ensure_recordings_dir()))  # type: ignore[attr-defined]
        except Exception as exc:
            self._show_error(str(exc))

    def _reveal_selected(self) -> None:
        if not self._selected:
            self._open_folder()
            return
        try:
            import subprocess
            subprocess.Popen(["explorer", "/select,", self._selected["path"]])
        except Exception:
            self._open_folder()

    def _toggle_pill_from_tray(self, checked: bool) -> None:
        self.store.update(show_pill=checked)
        if checked:
            self._position_pill()
            self.pill.show()
        else:
            self.pill.hide()

    def _toggle_main_window(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self._show_main_window()

    def _show_main_window(self) -> None:
        self.refresh_recordings()
        self._sync_ui()
        self.show()
        self.raise_()
        self.activateWindow()
        enable_dark_rounded_window(int(self.winId()))

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._toggle_main_window()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._quitting:
            event.accept()
            return
        event.ignore()
        self.hide()

    def quit_app(self) -> None:
        self._quitting = True
        self._ui_timer.stop()
        self._ptt_timer.stop()
        self.mic_monitor.stop()
        self.player.stop()
        if self.recorder.state in ("recording", "paused"):
            self.recorder.cancel()
        self.hotkeys.close()
        self.wake.close()
        self.pill.close()
        self.tray.hide()
        QApplication.quit()


def main() -> int:
    if not acquire_single_instance_or_wake():
        return 0
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Voice Memo")
    win = VoiceMemoApp(start_minimized=("--minimized" in sys.argv))
    app._voice_memo_win = win  # type: ignore[attr-defined]
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
