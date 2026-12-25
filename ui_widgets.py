"""Studio Deck custom widgets for Voice Memo (PyQt6)."""

from __future__ import annotations

import ctypes
import math
import os
import sys
import time

if sys.platform == "win32":
    from ctypes import wintypes

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QVariantAnimation,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QConicalGradient,
    QCursor,
    QFont,
    QFontMetrics,
    QIcon,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from win_helpers import capture_blurred_desktop_pixmap, format_qt_key_event

# Studio Deck palette
BG = QColor("#0C0D10")
LEFT_BG = QColor("#0A0B0D")
CARD = QColor("#12141A")
SURFACE_2 = QColor("#191C24")
BORDER = QColor("#23262E")
TEXT = QColor("#F2F4F8")
MUTED = QColor("#7E8594")
ACCENT = QColor("#FF5A36")
ACCENT_HOVER = QColor("#FF7050")
ACCENT_SOFT = QColor(255, 90, 54, 42)
GREEN = QColor("#22C55E")
WARN = QColor("#F59E0B")
RED = QColor("#EF4444")
VIDEO_ACCENT = QColor("#0EA5E9")
VIDEO_ACCENT_HOVER = QColor("#38BDF8")
VIDEO_ACCENT_SOFT = QColor(14, 165, 233, 46)

if sys.platform == "win32":
    _win32_user32 = ctypes.WinDLL("user32", use_last_error=True)

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    _MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )
    _win32_user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        _MONITORENUMPROC,
        wintypes.LPARAM,
    ]
    _win32_user32.EnumDisplayMonitors.restype = wintypes.BOOL
    _win32_user32.GetMonitorInfoW.argtypes = [
        wintypes.HMONITOR,
        ctypes.POINTER(_MONITORINFOEXW),
    ]
    _win32_user32.GetMonitorInfoW.restype = wintypes.BOOL
    _win32_user32.GetForegroundWindow.argtypes = []
    _win32_user32.GetForegroundWindow.restype = wintypes.HWND
    _win32_user32.IsWindow.argtypes = [wintypes.HWND]
    _win32_user32.IsWindow.restype = wintypes.BOOL
    _win32_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _win32_user32.SetForegroundWindow.restype = wintypes.BOOL
else:
    _win32_user32 = None


def make_line_icon(kind: str, color: str = "#9EA5B5", size: int = 18) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.65)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    s = float(size)

    if kind == "folder":
        path = QPainterPath()
        path.moveTo(s * 0.14, s * 0.30)
        path.lineTo(s * 0.40, s * 0.30)
        path.lineTo(s * 0.48, s * 0.40)
        path.lineTo(s * 0.86, s * 0.40)
        path.lineTo(s * 0.86, s * 0.76)
        path.lineTo(s * 0.14, s * 0.76)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "gear":
        cx, cy = s * 0.5, s * 0.5
        p.drawEllipse(QPointF(cx, cy), s * 0.15, s * 0.15)
        p.drawEllipse(QPointF(cx, cy), s * 0.28, s * 0.28)
        for i in range(8):
            a = i * math.pi / 4.0
            p.drawLine(
                QPointF(cx + math.cos(a) * s * 0.28, cy + math.sin(a) * s * 0.28),
                QPointF(cx + math.cos(a) * s * 0.40, cy + math.sin(a) * s * 0.40),
            )
    elif kind == "minus":
        p.drawLine(QPointF(s * 0.24, s * 0.52), QPointF(s * 0.76, s * 0.52))
    elif kind == "close":
        p.drawLine(QPointF(s * 0.27, s * 0.27), QPointF(s * 0.73, s * 0.73))
        p.drawLine(QPointF(s * 0.73, s * 0.27), QPointF(s * 0.27, s * 0.73))
    elif kind == "refresh":
        p.drawArc(QRectF(s * 0.20, s * 0.20, s * 0.60, s * 0.60), 40 * 16, 285 * 16)
        p.drawLine(QPointF(s * 0.68, s * 0.20), QPointF(s * 0.78, s * 0.34))
        p.drawLine(QPointF(s * 0.62, s * 0.36), QPointF(s * 0.78, s * 0.34))
    elif kind == "play":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        tri = QPainterPath()
        tri.moveTo(s * 0.30, s * 0.19)
        tri.lineTo(s * 0.80, s * 0.50)
        tri.lineTo(s * 0.30, s * 0.81)
        tri.closeSubpath()
        p.drawPath(tri)
    elif kind == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(s * 0.25, s * 0.25, s * 0.50, s * 0.50), 2.0, 2.0)
    elif kind == "pause":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.20, s * 0.18, s * 0.60), 1.5, 1.5)
        p.drawRoundedRect(QRectF(s * 0.56, s * 0.20, s * 0.18, s * 0.60), 1.5, 1.5)
    elif kind == "rec_dot":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.26, s * 0.26)
    elif kind == "search":
        p.drawEllipse(QPointF(s * 0.43, s * 0.43), s * 0.24, s * 0.24)
        p.drawLine(QPointF(s * 0.61, s * 0.61), QPointF(s * 0.80, s * 0.80))
    elif kind == "video":
        p.drawRoundedRect(
            QRectF(s * 0.12, s * 0.28, s * 0.50, s * 0.44),
            s * 0.10,
            s * 0.10,
        )
        lens = QPainterPath()
        lens.moveTo(s * 0.62, s * 0.43)
        lens.lineTo(s * 0.88, s * 0.29)
        lens.lineTo(s * 0.88, s * 0.71)
        lens.lineTo(s * 0.62, s * 0.57)
        lens.closeSubpath()
        p.drawPath(lens)
    elif kind == "crop":
        a, b, c = s * 0.16, s * 0.36, s * 0.64
        d = s * 0.84
        for pts in (
            ((a, b), (a, a), (b, a)),
            ((c, a), (d, a), (d, b)),
            ((d, c), (d, d), (c, d)),
            ((b, d), (a, d), (a, c)),
        ):
            corner = QPainterPath()
            corner.moveTo(pts[0][0], pts[0][1])
            corner.lineTo(pts[1][0], pts[1][1])
            corner.lineTo(pts[2][0], pts[2][1])
            p.drawPath(corner)
    elif kind == "monitor":
        p.drawRoundedRect(
            QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.48),
            s * 0.08,
            s * 0.08,
        )
        p.drawLine(QPointF(s * 0.50, s * 0.66), QPointF(s * 0.50, s * 0.82))
        p.drawLine(QPointF(s * 0.31, s * 0.82), QPointF(s * 0.69, s * 0.82))
    elif kind == "open_ext":
        box = QPainterPath()
        box.moveTo(s * 0.52, s * 0.22)
        box.lineTo(s * 0.20, s * 0.22)
        box.lineTo(s * 0.20, s * 0.80)
        box.lineTo(s * 0.78, s * 0.80)
        box.lineTo(s * 0.78, s * 0.48)
        p.drawPath(box)
        p.drawLine(QPointF(s * 0.46, s * 0.54), QPointF(s * 0.82, s * 0.18))
        head = QPainterPath()
        head.moveTo(s * 0.62, s * 0.18)
        head.lineTo(s * 0.82, s * 0.18)
        head.lineTo(s * 0.82, s * 0.38)
        p.drawPath(head)
    p.end()
    return QIcon(pix)


def make_app_icon(state: str = "idle", size: int = 64) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    m = size * 0.06
    rect = QRectF(m, m, size - 2 * m, size - 2 * m)
    p.setBrush(QColor("#0F1116"))
    if state == "video_recording":
        bcol = VIDEO_ACCENT
    elif state == "recording":
        bcol = ACCENT
    elif state == "paused":
        bcol = WARN
    else:
        bcol = QColor("#2D323E")
    p.setPen(QPen(bcol, max(2.0, size * 0.045)))
    p.drawRoundedRect(rect, size * 0.24, size * 0.24)

    if state == "video_recording":
        p.setBrush(QColor(14, 165, 233, 58))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(size * 0.18, size * 0.19, size * 0.64, size * 0.62))

        p.setBrush(VIDEO_ACCENT)
        p.drawRoundedRect(
            QRectF(size * 0.22, size * 0.33, size * 0.38, size * 0.34),
            size * 0.08,
            size * 0.08,
        )
        lens = QPainterPath()
        lens.moveTo(size * 0.62, size * 0.44)
        lens.lineTo(size * 0.78, size * 0.34)
        lens.lineTo(size * 0.78, size * 0.66)
        lens.lineTo(size * 0.62, size * 0.56)
        lens.closeSubpath()
        p.drawPath(lens)

        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(size * 0.39, size * 0.50), size * 0.065, size * 0.065)
        p.end()
        return QIcon(pix)

    if state == "recording":
        p.setBrush(QColor(255, 90, 54, 58))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(size * 0.20, size * 0.19, size * 0.60, size * 0.60))

    p.setBrush(WARN if state == "paused" else ACCENT)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(size * 0.40, size * 0.23, size * 0.20, size * 0.34), size * 0.10, size * 0.10)

    pen = QPen(TEXT, max(2.0, size * 0.055))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawArc(QRectF(size * 0.30, size * 0.32, size * 0.40, size * 0.34), 180 * 16, 180 * 16)
    p.drawLine(QPointF(size * 0.50, size * 0.66), QPointF(size * 0.50, size * 0.77))
    p.drawLine(QPointF(size * 0.39, size * 0.77), QPointF(size * 0.61, size * 0.77))
    p.end()
    return QIcon(pix)


class ToggleSwitch(QWidget):
    toggled = pyqtSignal(bool)

    def __init__(self, checked: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = bool(checked)
        self.setFixedSize(36, 20)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def isChecked(self) -> bool:  # noqa: N802
        return self._checked

    def setChecked(self, val: bool) -> None:  # noqa: N802
        b = bool(val)
        if b != self._checked:
            self._checked = b
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self._checked = not self._checked
            self.update()
            self.toggled.emit(self._checked)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = ACCENT if self._checked else QColor("#272B36")
        p.setBrush(track)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 10.0, 10.0)
        knob_x = 19.0 if self._checked else 3.0
        p.setBrush(QColor("#FFFFFF") if self._checked else QColor("#9AA1B2"))
        p.drawEllipse(QRectF(knob_x, 3.0, 14.0, 14.0))
        p.end()


class KeyCaptureButton(QPushButton):
    """Click to capture any keyboard hotkey directly; Esc cancels, Backspace clears."""

    key_captured = pyqtSignal(str)

    def __init__(self, spec: str = "Pause", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self._capturing = False
        self.setObjectName("keycapBtn")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(112)
        self.setFixedHeight(30)
        self._refresh_label()
        self.clicked.connect(self._start_capture)

    def set_spec(self, spec: str) -> None:
        self.spec = spec
        self._capturing = False
        self.setProperty("capturing", False)
        self.style().unpolish(self)
        self.style().polish(self)
        self._refresh_label()

    def _refresh_label(self) -> None:
        if self._capturing:
            self.setText("Нажми клавишу…")
        else:
            self.setText(self.spec if self.spec else "Выключено")

    def _start_capture(self) -> None:
        self._capturing = True
        self.setProperty("capturing", True)
        self.style().unpolish(self)
        self.style().polish(self)
        self._refresh_label()
        self.setFocus()

    def focusOutEvent(self, event) -> None:  # noqa: N802
        if self._capturing:
            self._capturing = False
            self.setProperty("capturing", False)
            self.style().unpolish(self)
            self.style().polish(self)
            self._refresh_label()
        super().focusOutEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if not self._capturing:
            super().keyPressEvent(event)
            return
        k = int(event.key())
        if k == int(Qt.Key.Key_Escape):
            self._capturing = False
            self.setProperty("capturing", False)
            self.style().unpolish(self)
            self.style().polish(self)
            self._refresh_label()
            return
        if k in (int(Qt.Key.Key_Backspace), int(Qt.Key.Key_Delete)):
            self.set_spec("")
            self.key_captured.emit("")
            return
        spec = format_qt_key_event(event)
        if spec:
            self.set_spec(spec)
            self.key_captured.emit(spec)


class ElidingLabel(QLabel):
    """QLabel that cleanly elides text on resize and exposes full text as a tooltip."""

    def __init__(
        self,
        text: str = "",
        elide_mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._full_text = str(text or "")
        self._elide_mode = elide_mode
        self._custom_tooltip = ""
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._apply_elide()

    def fullText(self) -> str:  # noqa: N802
        return self._full_text

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = str(text or "")
        self._apply_elide()

    def setToolTip(self, tip: str) -> None:  # noqa: N802
        self._custom_tooltip = str(tip or "")
        if self._custom_tooltip:
            super().setToolTip(self._custom_tooltip)
        else:
            self._apply_elide()

    def _apply_elide(self) -> None:
        avail = self.contentsRect().width()
        if avail <= 0:
            super().setText(self._full_text)
            is_elided = False
        else:
            elided = self.fontMetrics().elidedText(self._full_text, self._elide_mode, avail)
            super().setText(elided)
            is_elided = elided != self._full_text
        if not self._custom_tooltip:
            super().setToolTip(self._full_text if is_elided else "")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_elide()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.StyleChange,
            QEvent.Type.ContentsRectChange,
        ):
            self._apply_elide()


class LiveWaveWidget(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.levels: list[float] = [0.0] * 48
        self.state = "idle"
        self.record_mode = "audio"
        self.setFixedHeight(64)

    def set_data(self, levels: list[float], state: str, record_mode: str = "audio") -> None:
        self.levels = levels[-48:] if levels else [0.0] * 48
        self.state = state
        self.record_mode = "video" if record_mode == "video" else "audio"
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        n = 48
        gap = 3.5
        bar_w = max(2.0, (w - gap * (n - 1)) / n)
        mid_y = h / 2.0
        pad = n - len(self.levels)
        padded = [0.0] * max(0, pad) + self.levels

        for i, val in enumerate(padded):
            v = max(0.0, min(1.0, float(val)))
            if self.state in ("recording", "paused"):
                bh = max(4.0, (h - 6.0) * max(0.08, v))
            else:
                bh = 4.0
            x = i * (bar_w + gap)
            y = mid_y - bh / 2.0
            if self.state == "recording":
                if self.record_mode == "video":
                    col = (
                        VIDEO_ACCENT_HOVER
                        if v > 0.80
                        else (VIDEO_ACCENT if v > 0.05 else QColor("#242834"))
                    )
                else:
                    col = QColor("#FF9378") if v > 0.80 else (ACCENT if v > 0.05 else QColor("#242834"))
            elif self.state == "paused":
                col = WARN if v > 0.05 else QColor("#242834")
            else:
                col = QColor("#242834")
            p.setBrush(col)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(x, y, bar_w, bh), bar_w / 2.0, bar_w / 2.0)
        p.end()


class VuMeterWidget(QWidget):
    """28-segment LED VU meter (green / amber / red)."""

    def __init__(self, segments: int = 28, height: int = 9, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._segs = segments
        self._level = 0.0
        self.setFixedHeight(height)

    def set_level(self, norm: float) -> None:
        v = max(0.0, min(1.0, float(norm)))
        if abs(v - self._level) > 0.01 or (v == 0.0 and self._level != 0.0):
            self._level = v
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        gap = 3.0
        sw = max(2.0, (w - gap * (self._segs - 1)) / self._segs)
        lit = int(round(self._level * self._segs))
        for i in range(self._segs):
            if i < lit:
                frac = i / max(1, self._segs)
                col = GREEN if frac < 0.65 else (WARN if frac < 0.85 else RED)
            else:
                col = QColor("#1D2028")
            p.setBrush(col)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(i * (sw + gap), 0, sw, h), 2.0, 2.0)
        p.end()


class SeekWaveformWidget(QWidget):
    """Interactive clickable/draggable waveform scrub bar backed by REAL audio peaks."""

    seek_requested = pyqtSignal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._peaks: list[float] = [0.22] * 36
        self._ratio = 0.0
        self._dragging = False
        self.setFixedHeight(26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_peaks(self, peaks: list[float]) -> None:
        self._peaks = peaks if peaks else [0.16] * 36
        self.update()

    def set_ratio(self, ratio: float) -> None:
        r = max(0.0, min(1.0, float(ratio)))
        if abs(r - self._ratio) > 0.002:
            self._ratio = r
            self.update()

    def _emit_at(self, x: float) -> None:
        r = max(0.0, min(1.0, x / max(1.0, float(self.width()))))
        self._ratio = r
        self.update()
        self.seek_requested.emit(r)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._emit_at(event.position().x())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            self._emit_at(event.position().x())

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            self._dragging = False
            self._emit_at(event.position().x())

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        peaks = self._peaks
        n = len(peaks)
        gap = 2.6
        bw = max(2.0, (w - gap * (n - 1)) / n)
        mid_y = h / 2.0
        played = int(round(self._ratio * n))

        for i, v in enumerate(peaks):
            bh = max(4.0, (h - 2.0) * max(0.12, min(1.0, float(v))))
            x = i * (bw + gap)
            y = mid_y - bh / 2.0
            col = ACCENT if i < played else QColor("#292E3C")
            p.setBrush(col)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(x, y, bw, bh), bw / 2.0, bw / 2.0)
        p.end()


class MiniWaveWidget(QWidget):
    def __init__(self, peaks: list[float], active: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._peaks = peaks[:24] if peaks else [0.16] * 22
        self._active = active
        self.setFixedHeight(11)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        n = len(self._peaks)
        gap = 2.0
        bw = max(1.5, (w - gap * (n - 1)) / n)
        mid_y = h / 2.0
        col = QColor(255, 90, 54, 200) if self._active else QColor("#2D3240")
        p.setBrush(col)
        p.setPen(Qt.PenStyle.NoPen)
        for i, v in enumerate(self._peaks):
            bh = max(2.5, h * max(0.14, min(1.0, float(v))))
            p.drawRoundedRect(QRectF(i * (bw + gap), mid_y - bh / 2.0, bw, bh), 1.2, 1.2)
        p.end()


class DeckItemRow(QFrame):
    clicked = pyqtSignal(dict)

    def __init__(
        self,
        rec: dict,
        selected: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.rec = rec
        self.setObjectName("deckItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("selected", selected)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(9, 7, 9, 7)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        title = rec.get("note") or rec["created_label"]
        lbl_t = ElidingLabel(title)
        lbl_t.setObjectName("deckItemTitle")
        top.addWidget(lbl_t, 1)

        lbl_d = QLabel(rec["duration_label"])
        lbl_d.setObjectName("deckItemDurActive" if selected else "deckItemDur")
        lbl_d.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        top.addWidget(lbl_d)
        lay.addLayout(top)

        lay.addWidget(MiniWaveWidget(rec.get("peaks", []), active=selected))

        fmt = "OPUS" if rec["ext"] == "ogg" else rec["ext"].upper()
        meta = f"{rec['size_label']} · {fmt}"
        if rec.get("note"):
            meta = f"{rec['created_label']} · {meta}"
        if rec.get("copied"):
            meta += " · ✓"
        lbl_m = ElidingLabel(meta)
        lbl_m.setObjectName("deckItemMeta")
        lay.addWidget(lbl_m)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.rec)


class _VideoThumbBadge(QWidget):
    """Compact 44×28 rounded thumbnail preview for VideoItemRow."""

    def __init__(self, thumb_path: str = "", active: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._active = active
        self._pixmap: QPixmap | None = None
        if thumb_path and os.path.isfile(thumb_path):
            pix = QPixmap(thumb_path)
            if not pix.isNull():
                self._pixmap = pix
        self.setFixedSize(44, 28)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 5.0, 5.0)
        p.setClipPath(clip)

        is_portrait = self._pixmap is not None and self._pixmap.height() > self._pixmap.width()
        p.fillRect(rect, QColor("#090B0F") if is_portrait else QColor("#181C26"))
        if self._pixmap is not None:
            dpr = max(1.0, float(self.devicePixelRatioF()))
            target = QSize(max(1, int(round(w * dpr))), max(1, int(round(h * dpr))))
            aspect_mode = (
                Qt.AspectRatioMode.KeepAspectRatio
                if is_portrait
                else Qt.AspectRatioMode.KeepAspectRatioByExpanding
            )
            scaled = self._pixmap.scaled(
                target,
                aspect_mode,
                Qt.TransformationMode.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(dpr)
            sw = scaled.width() / dpr
            sh = scaled.height() / dpr
            p.drawPixmap(QPointF((w - sw) / 2.0, (h - sh) / 2.0), scaled)
        else:
            icon_pix = make_line_icon(
                "video",
                "#38BDF8" if self._active else "#0EA5E9",
                18,
            ).pixmap(18, 18)
            p.setOpacity(0.92 if self._active else 0.58)
            p.drawPixmap(QPointF((w - 18.0) / 2.0, (h - 18.0) / 2.0), icon_pix)
            p.setOpacity(1.0)

        p.setClipping(False)
        bcol = QColor(14, 165, 233, 160) if self._active else QColor("#262B38")
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(bcol, 1.0))
        p.drawRoundedRect(rect, 5.0, 5.0)
        p.end()


class VideoItemRow(QFrame):
    clicked = pyqtSignal(dict)

    def __init__(
        self,
        rec: dict,
        selected: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.rec = rec
        self.setObjectName("deckItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("selected", selected)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(9, 7, 9, 7)
        lay.setSpacing(8)

        thumb = _VideoThumbBadge(str(rec.get("thumb_path") or ""), active=selected, parent=self)
        lay.addWidget(thumb, 0, Qt.AlignmentFlag.AlignVCenter)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(3)

        top = QHBoxLayout()
        top.setSpacing(6)
        title = rec.get("note") or rec.get("created_label", "")
        lbl_t = ElidingLabel(title)
        lbl_t.setObjectName("deckItemTitle")
        top.addWidget(lbl_t, 1)

        lbl_d = QLabel(rec.get("duration_label", ""))
        lbl_d.setObjectName("deckItemDurActiveVideo" if selected else "deckItemDur")
        lbl_d.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        top.addWidget(lbl_d)
        right.addLayout(top)

        parts: list[str] = []
        width = rec.get("width")
        height = rec.get("height")
        fps = rec.get("fps")
        if width and height:
            short_side = min(int(width), int(height))
            parts.append(f"{short_side}p")
            if fps:
                parts.append(f"{float(fps):g}fps")
        else:
            fmt = (str(rec.get("ext") or "mp4")).upper()
            parts.append(fmt)
            if fps:
                parts.append(f"{float(fps):g}fps")
        size_label = rec.get("size_label")
        if size_label:
            parts.append(str(size_label))
        meta = " · ".join(parts)
        if rec.get("copied"):
            meta += " · ✓"

        lbl_m = ElidingLabel(meta)
        lbl_m.setObjectName("deckItemMeta")
        right.addWidget(lbl_m)
        lay.addLayout(right, 1)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit(self.rec)


class VideoPreviewWidget(QWidget):
    """Clickable 94px rounded preview card with metadata badge and hover play overlay."""

    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._thumb_path = ""
        self._meta_badge = ""
        self._pixmap: QPixmap | None = None
        self._hovered = False
        self.setFixedHeight(94)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_video(self, thumb_path: str, meta_badge: str = "") -> None:
        self._thumb_path = str(thumb_path or "")
        self._meta_badge = str(meta_badge or "")
        self._pixmap = None
        if self._thumb_path and os.path.isfile(self._thumb_path):
            pix = QPixmap(self._thumb_path)
            if not pix.isNull():
                self._pixmap = pix
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        rect = QRectF(0.75, 0.75, w - 1.5, h - 1.5)

        clip = QPainterPath()
        clip.addRoundedRect(rect, 9.0, 9.0)
        p.setClipPath(clip)
        p.fillRect(rect, QColor("#090B0F"))

        if self._pixmap is not None:
            dpr = max(1.0, float(self.devicePixelRatioF()))
            avail_w = max(1, int(round((w - 4.0) * dpr)))
            avail_h = max(1, int(round((h - 4.0) * dpr)))
            scaled = self._pixmap.scaled(
                QSize(avail_w, avail_h),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(dpr)
            sw = scaled.width() / dpr
            sh = scaled.height() / dpr
            p.drawPixmap(QPointF((w - sw) / 2.0, (h - sh) / 2.0), scaled)
            if self._hovered:
                p.fillRect(rect, QColor(6, 8, 12, 84))
        else:
            icon_col = "#38BDF8" if self._hovered else "#5E6B80"
            icon_pix = make_line_icon("video", icon_col, 24).pixmap(24, 24)
            p.drawPixmap(QPointF((w - 24.0) / 2.0, h / 2.0 - 20.0), icon_pix)
            f = QFont("Segoe UI", 8)
            p.setFont(f)
            p.setPen(TEXT if self._hovered else QColor("#6E7789"))
            label = "Открыть плеер" if self._hovered else "Превью появится после записи"
            p.drawText(
                QRectF(10.0, h / 2.0 + 7.0, w - 20.0, 20.0),
                Qt.AlignmentFlag.AlignCenter,
                label,
            )

        if self._hovered:
            cy = h / 2.0 if self._pixmap is not None else h / 2.0 - 8.0
            if self._pixmap is not None:
                pr = QRectF(w / 2.0 - 17.0, cy - 17.0, 34.0, 34.0)
                p.setBrush(QColor(15, 17, 22, 198))
                p.setPen(QPen(VIDEO_ACCENT, 1.4))
                p.drawEllipse(pr)
                p.setBrush(QColor("#FFFFFF"))
                p.setPen(Qt.PenStyle.NoPen)
                tri = QPainterPath()
                tri.moveTo(w / 2.0 - 4.0, cy - 6.5)
                tri.lineTo(w / 2.0 + 7.0, cy)
                tri.lineTo(w / 2.0 - 4.0, cy + 6.5)
                tri.closeSubpath()
                p.drawPath(tri)

        if self._meta_badge:
            bf = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
            p.setFont(bf)
            fm = QFontMetrics(bf)
            bw = min(w - 14.0, float(fm.horizontalAdvance(self._meta_badge)) + 14.0)
            bh = 19.0
            bx = w - bw - 6.0
            by = h - bh - 6.0
            brect = QRectF(bx, by, bw, bh)
            p.setBrush(QColor(9, 11, 15, 204))
            p.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
            p.drawRoundedRect(brect, bh / 2.0, bh / 2.0)
            p.setPen(QColor("#E2E8F0"))
            elided = fm.elidedText(self._meta_badge, Qt.TextElideMode.ElideRight, int(max(10.0, bw - 10.0)))
            p.drawText(brect, Qt.AlignmentFlag.AlignCenter, elided)

        p.setClipping(False)
        bcol = QColor(14, 165, 233, 175) if self._hovered else QColor("#242936")
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(bcol, 1.3 if self._hovered else 1.1))
        p.drawRoundedRect(rect, 9.0, 9.0)
        p.end()


class RegionSelectorOverlay(QWidget):
    """Fullscreen multi-monitor region selector with even-dimension output."""

    region_selected = pyqtSignal(int, int, int, int)
    cancelled = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)

        self._virtual_rect = self._compute_virtual_rect()
        self._win_monitors: list[dict] = self._enumerate_win32_monitors()
        self._dragging = False
        self._press_global: QPoint | None = None
        self._current_global: QPoint | None = None
        self._hover_global: QPoint = QCursor.pos()
        self._finished = True
        self._keyboard_grabbed = False
        self._prev_hwnd: int = 0
        self.setGeometry(self._virtual_rect)

    @property
    def prev_hwnd(self) -> int:
        return int(self._prev_hwnd)

    def _own_hwnd(self) -> int:
        try:
            if self.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
                return int(self.winId())
        except Exception:
            pass
        return 0

    @staticmethod
    def _capture_foreground_hwnd() -> int:
        if _win32_user32 is None:
            return 0
        try:
            hwnd = _win32_user32.GetForegroundWindow()
            return int(hwnd) if hwnd else 0
        except Exception:
            return 0

    def restore_previous_focus(self) -> None:
        hwnd = int(self._prev_hwnd or 0)
        if not hwnd or _win32_user32 is None:
            return
        try:
            if hwnd == self._own_hwnd():
                return
            if _win32_user32.IsWindow(wintypes.HWND(hwnd)):
                _win32_user32.SetForegroundWindow(wintypes.HWND(hwnd))
        except Exception:
            pass

    @staticmethod
    def _enumerate_win32_monitors() -> list[dict]:
        if _win32_user32 is None:
            return []
        monitors: list[dict] = []

        def _callback(hmon, _hdc, _lprect, _lparam):
            info = _MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
            if _win32_user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                rc = info.rcMonitor
                monitors.append(
                    {
                        "device": str(info.szDevice).rstrip("\x00 ").strip(),
                        "is_primary": bool(info.dwFlags & 0x00000001),
                        "phys_rect": QRect(
                            int(rc.left),
                            int(rc.top),
                            int(rc.right - rc.left),
                            int(rc.bottom - rc.top),
                        ),
                    }
                )
            return True

        try:
            cb = _MONITORENUMPROC(_callback)
            _win32_user32.EnumDisplayMonitors(None, None, cb, 0)
        except Exception:
            return []
        return monitors

    @staticmethod
    def _compute_virtual_rect() -> QRect:
        screens = QApplication.screens()
        if not screens:
            primary = QApplication.primaryScreen()
            return primary.geometry() if primary else QRect(0, 0, 1920, 1080)
        union = QRect(screens[0].geometry())
        for scr in screens[1:]:
            union = union.united(scr.geometry())
        return union

    @staticmethod
    def _normalize_even_rect(rect: QRect, bounds: QRect) -> tuple[int, int, int, int]:
        r = rect.normalized().intersected(bounds)
        if r.isEmpty():
            r = QRect(bounds)

        max_w = max(2, bounds.width() & ~1)
        max_h = max(2, bounds.height() & ~1)
        target_min_w = min(32, max_w)
        target_min_h = min(32, max_h)

        w = max(target_min_w, r.width() & ~1)
        h = max(target_min_h, r.height() & ~1)
        w = min(w, max_w)
        h = min(h, max_h)

        x = max(bounds.left(), min(r.left(), bounds.left() + bounds.width() - w))
        y = max(bounds.top(), min(r.top(), bounds.top() + bounds.height() - h))
        return (int(x), int(y), int(w), int(h))

    @staticmethod
    def _screen_at_point(pt: QPoint, screens: list):
        if not screens:
            return None
        for scr in screens:
            if scr.geometry().contains(pt):
                return scr
        best_scr = screens[0]
        best_dist = None
        for scr in screens:
            g = scr.geometry()
            cx = max(g.left(), min(pt.x(), g.right()))
            cy = max(g.top(), min(pt.y(), g.bottom()))
            dx = pt.x() - cx
            dy = pt.y() - cy
            d2 = dx * dx + dy * dy
            if best_dist is None or d2 < best_dist:
                best_dist = d2
                best_scr = scr
        return best_scr

    @classmethod
    def _build_screen_phys_map(cls, screens: list, win_monitors: list[dict]) -> list[QRect | None]:
        matched: list[QRect | None] = [None] * len(screens)
        if not win_monitors or not screens:
            return matched

        used_mon: set[int] = set()

        def _ratio_ok(scr, pr: QRect) -> bool:
            lg = scr.geometry()
            if lg.width() <= 0 or lg.height() <= 0:
                return False
            dpr = max(1.0, float(scr.devicePixelRatio()))
            sx = float(pr.width()) / float(lg.width())
            sy = float(pr.height()) / float(lg.height())
            return abs(sx - dpr) <= 0.1 and abs(sy - dpr) <= 0.1

        # Pass 1: exact device name match (handles \\.\DISPLAY* and DPI-unaware mode).
        for si, scr in enumerate(screens):
            scr_name = str(scr.name() or "").strip().lower() if hasattr(scr, "name") else ""
            if not scr_name:
                continue
            for mi, mon in enumerate(win_monitors):
                if mi in used_mon:
                    continue
                if str(mon.get("device") or "").strip().lower() == scr_name:
                    matched[si] = QRect(mon["phys_rect"])
                    used_mon.add(mi)
                    break

        # Pass 2: primary screen <-> primary Win32 monitor (when DPR ratio matches).
        primary = QApplication.primaryScreen()
        if primary is not None:
            for si, scr in enumerate(screens):
                if matched[si] is not None or scr is not primary:
                    continue
                for mi, mon in enumerate(win_monitors):
                    if mi in used_mon or not mon.get("is_primary"):
                        continue
                    pr = QRect(mon["phys_rect"])
                    if _ratio_ok(scr, pr):
                        matched[si] = pr
                        used_mon.add(mi)
                    break

        # Pass 3: match remaining screens in (x, y) order against compatible Win32 monitors.
        rem_scr = sorted(
            (si for si in range(len(screens)) if matched[si] is None),
            key=lambda i: (screens[i].geometry().x(), screens[i].geometry().y()),
        )
        rem_mon = sorted(
            (mi for mi in range(len(win_monitors)) if mi not in used_mon),
            key=lambda i: (win_monitors[i]["phys_rect"].x(), win_monitors[i]["phys_rect"].y()),
        )
        for si in rem_scr:
            scr = screens[si]
            for mi in rem_mon:
                if mi in used_mon:
                    continue
                pr = QRect(win_monitors[mi]["phys_rect"])
                if _ratio_ok(scr, pr):
                    matched[si] = pr
                    used_mon.add(mi)
                    break

        return matched

    @classmethod
    def _match_monitor_physical_rect(cls, screen, screens: list, win_monitors: list[dict]) -> QRect | None:
        if not win_monitors or not screens:
            return None
        try:
            idx = screens.index(screen)
        except ValueError:
            return None
        return cls._build_screen_phys_map(screens, win_monitors)[idx]

    @classmethod
    def _screen_physical_rect(
        cls,
        screen,
        matched_rect: QRect | None = None,
    ) -> QRect:
        if matched_rect is not None and not matched_rect.isEmpty():
            return QRect(matched_rect)
        lg = screen.geometry()
        dpr = max(1.0, float(screen.devicePixelRatio()))
        return QRect(
            int(round(lg.left() * dpr)),
            int(round(lg.top() * dpr)),
            max(2, int(round(lg.width() * dpr))),
            max(2, int(round(lg.height() * dpr))),
        )

    @staticmethod
    def _map_logical_point_to_physical(pt: QPoint, screen, phys_rect: QRect) -> tuple[int, int]:
        lg = screen.geometry()
        if lg.width() > 0 and lg.height() > 0:
            sx = float(phys_rect.width()) / float(lg.width())
            sy = float(phys_rect.height()) / float(lg.height())
            px = phys_rect.left() + int(round((pt.x() - lg.left()) * sx))
            py = phys_rect.top() + int(round((pt.y() - lg.top()) * sy))
            return (px, py)
        dpr = max(1.0, float(screen.devicePixelRatio()))
        return (
            phys_rect.left() + int(round((pt.x() - lg.left()) * dpr)),
            phys_rect.top() + int(round((pt.y() - lg.top()) * dpr)),
        )

    @classmethod
    def _logical_to_physical_rect(
        cls,
        raw_logical: QRect,
        *,
        screens: list | None = None,
        win_monitors: list[dict] | None = None,
        full_screen_point: QPoint | None = None,
    ) -> tuple[int, int, int, int]:
        scr_list = list(screens) if screens is not None else list(QApplication.screens())
        mon_list = list(win_monitors) if win_monitors is not None else cls._enumerate_win32_monitors()
        if not scr_list:
            raw = raw_logical.normalized()
            return cls._normalize_even_rect(raw, raw)

        matched_rects = cls._build_screen_phys_map(scr_list, mon_list)
        phys_rects = [
            cls._screen_physical_rect(s, matched_rects[i]) for i, s in enumerate(scr_list)
        ]
        phys_union = QRect(phys_rects[0])
        for pr in phys_rects[1:]:
            phys_union = phys_union.united(pr)

        if full_screen_point is not None:
            scr = cls._screen_at_point(full_screen_point, scr_list)
            idx = scr_list.index(scr)
            phys = phys_rects[idx]
            return cls._normalize_even_rect(phys, phys)

        raw = raw_logical.normalized()
        tl_in = raw.topLeft()
        br_in = raw.bottomRight()
        scr_start = cls._screen_at_point(tl_in, scr_list)
        scr_end = cls._screen_at_point(br_in, scr_list)
        idx_start = scr_list.index(scr_start)
        idx_end = scr_list.index(scr_end)
        phys_start = phys_rects[idx_start]
        phys_end = phys_rects[idx_end]

        px1, py1 = cls._map_logical_point_to_physical(tl_in, scr_start, phys_start)
        br_excl = QPoint(raw.left() + raw.width(), raw.top() + raw.height())
        px2, py2 = cls._map_logical_point_to_physical(br_excl, scr_end, phys_end)

        left = min(px1, px2)
        top = min(py1, py2)
        width = max(1, abs(px2 - px1))
        height = max(1, abs(py2 - py1))
        phys_raw = QRect(left, top, width, height)
        bounds = phys_start if idx_start == idx_end else phys_union
        return cls._normalize_even_rect(phys_raw, bounds)

    @staticmethod
    def _compute_badge_rect(sr: QRectF, mon_local: QRectF, bw: float, bh: float) -> QRectF:
        min_x = mon_local.left() + 6.0
        max_x = max(min_x, mon_local.right() - bw - 6.0)
        bx = max(min_x, min(sr.left(), max_x))
        if sr.top() - mon_local.top() >= bh + 12.0:
            by = sr.top() - bh - 8.0
        else:
            by = sr.top() + 8.0
        min_y = mon_local.top() + 6.0
        max_y = max(min_y, mon_local.bottom() - bh - 6.0)
        by = max(min_y, min(by, max_y))
        return QRectF(bx, by, bw, bh)

    def _to_local_rect(self, global_rect: QRect) -> QRect:
        return global_rect.translated(-self._virtual_rect.topLeft())

    def _release_focus(self) -> None:
        if self._keyboard_grabbed:
            self._keyboard_grabbed = False
            try:
                self.releaseKeyboard()
            except Exception:
                pass

    def _cancel(self) -> None:
        if self._finished:
            return
        self._finished = True
        self._dragging = False
        self._press_global = None
        self._current_global = None
        self._release_focus()
        self.hide()
        self.close()
        self.restore_previous_focus()
        self.cancelled.emit()

    def start_selection(self) -> None:
        fg = self._capture_foreground_hwnd()
        if fg and fg != self._own_hwnd():
            self._prev_hwnd = fg
        else:
            self._prev_hwnd = 0
        self._virtual_rect = self._compute_virtual_rect()
        self._win_monitors = self._enumerate_win32_monitors()
        self._dragging = False
        self._press_global = None
        self._current_global = None
        self._hover_global = QCursor.pos()
        self._finished = False

        self.setGeometry(self._virtual_rect)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        if not self._keyboard_grabbed:
            try:
                self.grabKeyboard()
                self._keyboard_grabbed = True
            except Exception:
                self._keyboard_grabbed = False
        self.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            pt = event.globalPosition().toPoint()
            self._dragging = True
            self._press_global = pt
            self._current_global = pt
            self._hover_global = pt
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        pt = event.globalPosition().toPoint()
        self._hover_global = pt
        if self._dragging:
            self._current_global = pt
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() != Qt.MouseButton.LeftButton or not self._dragging:
            return
        press_pt = self._press_global or event.globalPosition().toPoint()
        release_pt = event.globalPosition().toPoint()
        self._dragging = False
        self._press_global = None
        self._current_global = None

        if self._finished:
            return

        raw = QRect(press_pt, release_pt).normalized().intersected(self._virtual_rect)
        if raw.width() >= 16 or raw.height() >= 16:
            chosen = self._logical_to_physical_rect(raw, win_monitors=self._win_monitors)
        else:
            chosen = self._logical_to_physical_rect(
                raw,
                win_monitors=self._win_monitors,
                full_screen_point=release_pt,
            )

        self._finished = True
        self._release_focus()
        self.hide()
        self.close()
        self.region_selected.emit(*chosen)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._release_focus()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._release_focus()
        if not self._finished:
            self._finished = True
            self._dragging = False
            self._press_global = None
            self._current_global = None
            self.restore_previous_focus()
            self.cancelled.emit()
        super().closeEvent(event)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        dim_path = QPainterPath()
        dim_path.setFillRule(Qt.FillRule.OddEvenFill)
        dim_path.addRect(QRectF(self.rect()))

        sel_local: QRect | None = None
        sel_raw_global: QRect | None = None
        sel_even_size: tuple[int, int] | None = None
        if self._dragging and self._press_global is not None and self._current_global is not None:
            raw = QRect(self._press_global, self._current_global).normalized().intersected(self._virtual_rect)
            if raw.width() >= 4 or raw.height() >= 4:
                sel_raw_global = raw
                sel_local = self._to_local_rect(raw)
                dim_path.addRect(QRectF(sel_local))
                if raw.width() >= 16 or raw.height() >= 16:
                    _px, _py, pw, ph = self._logical_to_physical_rect(
                        raw, win_monitors=self._win_monitors
                    )
                    sel_even_size = (pw, ph)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(6, 8, 12, 118))
        p.drawPath(dim_path)

        if sel_local is not None:
            sr = QRectF(sel_local).adjusted(1.0, 1.0, -1.0, -1.0)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(VIDEO_ACCENT, 2.0))
            p.drawRect(sr)

            # Corner ticks
            tick = max(4.0, min(14.0, min(sr.width(), sr.height()) * 0.35))
            tpen = QPen(VIDEO_ACCENT_HOVER, 3.0)
            tpen.setCapStyle(Qt.PenCapStyle.SquareCap)
            p.setPen(tpen)
            x1, y1, x2, y2 = sr.left(), sr.top(), sr.right(), sr.bottom()
            for p0, p1 in (
                (QPointF(x1, y1 + tick), QPointF(x1, y1)),
                (QPointF(x1, y1), QPointF(x1 + tick, y1)),
                (QPointF(x2 - tick, y1), QPointF(x2, y1)),
                (QPointF(x2, y1), QPointF(x2, y1 + tick)),
                (QPointF(x2, y2 - tick), QPointF(x2, y2)),
                (QPointF(x2, y2), QPointF(x2 - tick, y2)),
                (QPointF(x1 + tick, y2), QPointF(x1, y2)),
                (QPointF(x1, y2), QPointF(x1, y2 - tick)),
            ):
                p.drawLine(p0, p1)

            if sel_even_size is not None and sel_raw_global is not None:
                ew, eh = sel_even_size
                badge_text = f"{ew} × {eh}"
                bf = QFont("Cascadia Mono", 9, QFont.Weight.Bold)
                bf.setStyleHint(QFont.StyleHint.Monospace)
                p.setFont(bf)
                fm = QFontMetrics(bf)
                bw = float(fm.horizontalAdvance(badge_text)) + 16.0
                bh = 24.0
                anchor = QPoint(sel_raw_global.left(), sel_raw_global.top())
                mon = (
                    QApplication.screenAt(anchor)
                    or self._screen_at_point(anchor, QApplication.screens())
                    or QApplication.primaryScreen()
                )
                mon_local = QRectF(self._to_local_rect(mon.geometry())) if mon is not None else QRectF(self.rect())
                brect = self._compute_badge_rect(sr, mon_local, bw, bh)
                p.setBrush(QColor(15, 17, 22, 228))
                p.setPen(QPen(VIDEO_ACCENT, 1.1))
                p.drawRoundedRect(brect, 6.0, 6.0)
                p.setPen(TEXT)
                p.drawText(brect, Qt.AlignmentFlag.AlignCenter, badge_text)
        else:
            scr = QApplication.screenAt(self._hover_global) or QApplication.primaryScreen()
            if scr is not None:
                srect = QRectF(self._to_local_rect(scr.geometry())).adjusted(2.0, 2.0, -2.0, -2.0)
                dash = QPen(QColor(14, 165, 233, 120), 2.0, Qt.PenStyle.DashLine)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(dash)
                p.drawRect(srect)

            primary = QApplication.primaryScreen()
            plocal = QRectF(self._to_local_rect(primary.geometry())) if primary else QRectF(self.rect())
            hint = "Выдели область · Клик — весь экран · Esc — отмена"
            hf = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
            p.setFont(hf)
            fm = QFontMetrics(hf)
            hw = float(fm.horizontalAdvance(hint)) + 28.0
            hh = 34.0
            hx = plocal.center().x() - hw / 2.0
            hy = plocal.top() + 26.0
            hrect = QRectF(hx, hy, hw, hh)
            p.setBrush(QColor(15, 17, 22, 228))
            p.setPen(QPen(QColor(14, 165, 233, 145), 1.2))
            p.drawRoundedRect(hrect, hh / 2.0, hh / 2.0)
            p.setPen(TEXT)
            p.drawText(hrect, Qt.AlignmentFlag.AlignCenter, hint)

        p.end()


def render_bubble_island(
    p: QPainter,
    pill_rect: QRectF,
    *,
    state: str,
    record_mode: str = "audio",
    behavior: str = "on_record",
    elapsed_sec: float = 0.0,
    levels: list[float] | None = None,
    phase: float = 0.0,
    flash_text: str = "",
    flash_ok: bool = True,
    hover_zone: str = "",
    video_tag: str = "1080p",
    bg_pixmap: QPixmap | None = None,
    zones: dict[str, QRectF] | None = None,
) -> None:
    """Shared painter for Liquid Glass Bubble Dynamic Island (used live and in visual sheets)."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    w, h = pill_rect.width(), pill_rect.height()
    radius = h / 2.0
    is_video = record_mode == "video"
    lvls = list(levels or [0.0] * 12)
    cur_lvl = max(lvls[-3:]) if lvls else 0.0

    # Iridescent bubble palettes (slowly swirling rim + ambient glow)
    if state == "recording" and is_video:
        c_main = QColor(14, 165, 233)      # arctic cyan
        c_alt = QColor(56, 224, 212)       # aqua turquoise
        c_pearl = QColor(142, 168, 255)    # ice indigo
    elif state == "recording":
        c_main = QColor(255, 90, 54)       # warm coral
        c_alt = QColor(255, 138, 178)      # rose petal
        c_pearl = QColor(255, 196, 128)    # peach gold
    elif state == "paused":
        c_main = QColor(245, 158, 11)      # amber
        c_alt = QColor(251, 191, 36)       # warm gold
        c_pearl = QColor(255, 216, 152)    # honey cream
    elif state == "saving":
        c_main = QColor(52, 211, 153)      # mint
        c_alt = QColor(56, 189, 248)       # sky
        c_pearl = QColor(196, 224, 255)    # frosted white-blue
    elif state == "flash":
        if flash_ok:
            c_main = QColor(34, 197, 94)
            c_alt = QColor(56, 224, 180)
            c_pearl = QColor(175, 250, 222)
        else:
            c_main = QColor(239, 68, 68)
            c_alt = QColor(255, 118, 128)
            c_pearl = QColor(255, 196, 190)
    else:
        c_main = QColor(148, 197, 255)     # cool soap-bubble blue
        c_alt = QColor(204, 168, 255)      # subtle violet sheen
        c_pearl = QColor(255, 210, 195)    # whisper warm pearl

    # 1. Soft multi-layer shadow + gentle reactive outer aura
    aura_boost = 0.0
    if state == "recording":
        aura_boost = 0.55 + 0.45 * math.sin(phase * 3.6) + cur_lvl * 0.45
    elif state == "paused":
        aura_boost = 0.25 + 0.20 * math.sin(phase * 2.2)
    elif state in ("saving", "flash"):
        aura_boost = 0.35

    for spread, alpha in (
        (10.8, 2),
        (9.5, 3),
        (8.2, 4),
        (7.0, 5),
        (5.9, 6),
        (4.8, 8),
        (3.8, 9),
        (2.9, 11),
        (2.1, 12),
        (1.4, 13),
        (0.8, 13),
        (0.3, 12),
    ):
        dy = 1.1 + 0.14 * spread
        srect = pill_rect.adjusted(-spread, -spread + dy, spread, spread + dy)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, alpha))
        p.drawRoundedRect(srect, srect.height() / 2.0, srect.height() / 2.0)

    if aura_boost > 0.01:
        for spread, base_a in (
            (9.6, 4),
            (7.8, 6),
            (6.2, 8),
            (4.7, 10),
            (3.4, 13),
            (2.2, 16),
            (1.1, 18),
        ):
            arect = pill_rect.adjusted(-spread, -spread + 0.7, spread, spread + 0.7)
            col = QColor(c_main)
            col.setAlpha(int(min(46, base_a * aura_boost)))
            p.setBrush(col)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(arect, arect.height() / 2.0, arect.height() / 2.0)

    # 2. Clipped glass bubble body
    clip = QPainterPath()
    clip.addRoundedRect(pill_rect, radius, radius)
    p.save()
    p.setClipPath(clip)

    if bg_pixmap is not None and not bg_pixmap.isNull():
        p.drawPixmap(pill_rect, bg_pixmap, QRectF(0.0, 0.0, float(bg_pixmap.width()), float(bg_pixmap.height())))
        # Smoked translucent liquid-glass tint so text stays razor sharp over white OR black apps
        tint_a = 112 if state == "idle" else 132
        base_grad = QLinearGradient(pill_rect.left(), pill_rect.top(), pill_rect.left(), pill_rect.bottom())
        base_grad.setColorAt(0.0, QColor(20, 24, 34, tint_a - 14))
        base_grad.setColorAt(0.55, QColor(11, 13, 20, tint_a + 12))
        base_grad.setColorAt(1.0, QColor(8, 10, 16, tint_a + 24))
        p.fillRect(pill_rect, base_grad)
    else:
        # Clean smoked glass fallback (offscreen tests / no grab)
        base_grad = QLinearGradient(pill_rect.left(), pill_rect.top(), pill_rect.left(), pill_rect.bottom())
        base_grad.setColorAt(0.0, QColor(32, 37, 50, 212))
        base_grad.setColorAt(0.5, QColor(14, 16, 24, 224))
        base_grad.setColorAt(1.0, QColor(9, 11, 17, 232))
        p.fillRect(pill_rect, base_grad)

    # 3. Drifting soap-bubble internal iridescence (soft, glassy, never loud)
    cx = pill_rect.left() + w * (0.30 + 0.22 * math.sin(phase * 0.9))
    cy = pill_rect.top() + h * (0.45 + 0.20 * math.cos(phase * 0.7))
    r1 = QRadialGradient(QPointF(cx, cy), w * 0.52)
    g1_a = int(52 + 24 * cur_lvl) if state == "recording" else (46 if state == "flash" else 28)
    g1 = QColor(c_main)
    g1.setAlpha(g1_a)
    g1_end = QColor(c_main)
    g1_end.setAlpha(0)
    r1.setColorAt(0.0, g1)
    r1.setColorAt(1.0, g1_end)
    p.fillRect(pill_rect, r1)

    cx2 = pill_rect.left() + w * (0.72 + 0.18 * math.cos(phase * 0.8 + 1.1))
    cy2 = pill_rect.top() + h * (0.68 + 0.18 * math.sin(phase * 1.0))
    r2 = QRadialGradient(QPointF(cx2, cy2), w * 0.44)
    g2_a = 44 if state in ("recording", "saving", "flash") else 22
    g2 = QColor(c_alt)
    g2.setAlpha(g2_a)
    g2_end = QColor(c_alt)
    g2_end.setAlpha(0)
    r2.setColorAt(0.0, g2)
    r2.setColorAt(1.0, g2_end)
    p.fillRect(pill_rect, r2)

    # 4. Saving specular shimmer sweep
    if state == "saving":
        t = (phase * 0.55) % 1.0
        sx = pill_rect.left() - w * 0.25 + t * (w * 1.5)
        shim = QLinearGradient(sx - 38.0, pill_rect.top(), sx + 38.0, pill_rect.bottom())
        shim.setColorAt(0.0, QColor(255, 255, 255, 0))
        shim.setColorAt(0.5, QColor(210, 245, 255, 62))
        shim.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillRect(pill_rect, shim)

    # 5. Curved liquid-glass top specular reflection + bottom caustic bounce
    top_band = QRectF(pill_rect.left() + 4.0, pill_rect.top() + 1.2, w - 8.0, h * 0.44)
    top_spec = QLinearGradient(top_band.left(), top_band.top(), top_band.left(), top_band.bottom())
    top_spec.setColorAt(0.0, QColor(255, 255, 255, 76))
    top_spec.setColorAt(0.38, QColor(255, 255, 255, 22))
    top_spec.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setBrush(top_spec)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(top_band, top_band.height() * 0.52, top_band.height() * 0.52)

    # Tiny glossy bubble droplet gleam on upper-left shoulder
    gleam_rect = QRectF(pill_rect.left() + radius * 0.44, pill_rect.top() + h * 0.14, min(20.0, w * 0.16), max(3.5, h * 0.13))
    gleam_g = QLinearGradient(gleam_rect.left(), gleam_rect.top(), gleam_rect.right(), gleam_rect.bottom())
    gleam_g.setColorAt(0.0, QColor(255, 255, 255, 118))
    gleam_g.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.setBrush(gleam_g)
    p.drawEllipse(gleam_rect)

    # Bottom internal caustic reflection
    bot_band = QRectF(pill_rect.left() + 10.0, pill_rect.bottom() - h * 0.24, w - 20.0, h * 0.20)
    bot_g = QLinearGradient(bot_band.left(), bot_band.top(), bot_band.left(), bot_band.bottom())
    c_bot = QColor(c_alt)
    c_bot.setAlpha(0)
    c_bot2 = QColor(c_alt)
    c_bot2.setAlpha(58 if state in ("recording", "paused", "saving", "flash") else 32)
    bot_g.setColorAt(0.0, c_bot)
    bot_g.setColorAt(1.0, c_bot2)
    p.setBrush(bot_g)
    p.drawRoundedRect(bot_band, bot_band.height() / 2.0, bot_band.height() / 2.0)

    # Subtle inner meniscus shadow for 3D bubble thickness
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(255, 255, 255, 24), 1.0))
    p.drawRoundedRect(pill_rect.adjusted(1.5, 1.5, -1.5, -1.5), max(2.0, radius - 1.5), max(2.0, radius - 1.5))

    p.restore()

    # 6. Swirling iridescent soap-bubble outer rim (1.5px conical shimmer)
    angle_deg = (phase * 28.0) % 360.0
    rim = QConicalGradient(pill_rect.center(), angle_deg)
    white_hi = QColor(255, 255, 255, 195 if state != "idle" else 140)
    rim_a = QColor(c_main)
    rim_a.setAlpha(205 if state in ("recording", "paused", "flash") else 120)
    rim_b = QColor(c_alt)
    rim_b.setAlpha(185 if state in ("recording", "paused", "saving", "flash") else 108)
    rim_c = QColor(c_pearl)
    rim_c.setAlpha(170 if state != "idle" else 105)
    rim_soft = QColor(255, 255, 255, 42)
    rim.setColorAt(0.00, white_hi)
    rim.setColorAt(0.18, rim_a)
    rim.setColorAt(0.36, rim_soft)
    rim.setColorAt(0.54, rim_b)
    rim.setColorAt(0.72, rim_c)
    rim.setColorAt(0.88, rim_soft)
    rim.setColorAt(1.00, white_hi)

    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(rim, 1.45))
    p.drawRoundedRect(pill_rect.adjusted(0.6, 0.6, -0.6, -0.6), radius - 0.6, radius - 0.6)

    # 7. Crisp inner content
    px, py = pill_rect.left(), pill_rect.top()
    cy = pill_rect.center().y()
    z = zones or {}

    if state == "idle":
        if behavior == "notch":
            # Minimal breathing liquid-glass notch bar with tiny coral & cyan pearls
            dot_pulse = 0.72 + 0.28 * math.sin(phase * 2.1)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 90, 54, int(190 * dot_pulse)))
            p.drawEllipse(QPointF(px + 20.0, cy), 3.3, 3.3)
            p.setBrush(QColor(255, 255, 255, 92))
            p.drawRoundedRect(QRectF(pill_rect.center().x() - 16.0, cy - 1.2, 32.0, 2.4), 1.2, 1.2)
            p.setBrush(QColor(56, 189, 248, int(190 * (0.72 + 0.28 * math.cos(phase * 2.1)))))
            p.drawEllipse(QPointF(pill_rect.right() - 20.0, cy), 3.3, 3.3)
            return

        # "always" interactive frosted bubble capsule
        rr = z.get("record", QRectF(px + 7, py + 5, 32, 32))
        if hover_zone == "record":
            p.setBrush(QColor(255, 90, 54, 64))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(rr.adjusted(-2.5, -2.5, 2.5, 2.5))
        rg = QRadialGradient(rr.center() + QPointF(-3, -3), rr.width() * 0.65)
        rg.setColorAt(0.0, QColor("#FF8466") if hover_zone == "record" else QColor("#FF7352"))
        rg.setColorAt(1.0, QColor("#E64428"))
        p.setBrush(rg)
        p.setPen(QPen(QColor(255, 255, 255, 110), 0.9))
        p.drawEllipse(rr.adjusted(2, 2, -2, -2))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(rr.center(), 4.4, 4.4)

        vr = z.get("video", QRectF(px + 44, py + 5, 32, 32))
        vhov = hover_zone == "video"
        if vhov:
            p.setBrush(QColor(56, 189, 248, 56))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(vr.adjusted(-2.5, -2.5, 2.5, 2.5))
        p.setBrush(QColor(20, 52, 74, 190) if vhov else QColor(255, 255, 255, 26))
        p.setPen(QPen(QColor(56, 189, 248, 220 if vhov else 145), 1.15))
        p.drawEllipse(vr.adjusted(2, 2, -2, -2))
        vc = vr.center()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#67E8F9") if vhov else QColor("#38BDF8"))
        p.drawRoundedRect(QRectF(vc.x() - 6.0, vc.y() - 3.8, 8.0, 7.6), 1.7, 1.7)
        lens = QPainterPath()
        lens.moveTo(vc.x() + 2.4, vc.y() - 1.5)
        lens.lineTo(vc.x() + 6.0, vc.y() - 3.6)
        lens.lineTo(vc.x() + 6.0, vc.y() + 3.6)
        lens.lineTo(vc.x() + 2.4, vc.y() + 1.5)
        lens.closeSubpath()
        p.drawPath(lens)

        # Hairline glass divider
        p.setPen(QPen(QColor(255, 255, 255, 42), 1.0))
        p.drawLine(QPointF(px + 84, py + 11), QPointF(px + 84, py + h - 11))

        er = z.get("expand", QRectF(px + 90, py + 6, 28, 30))
        if hover_zone == "expand":
            p.setBrush(QColor(255, 255, 255, 28))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(er)
        pen = QPen(QColor(248, 250, 252) if hover_zone == "expand" else QColor(203, 213, 225, 210), 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        ecx, ecy = er.center().x(), er.center().y()
        for dy in (-4.4, 0.0, 4.4):
            p.drawLine(QPointF(ecx - 5.2, ecy + dy), QPointF(ecx + 5.2, ecy + dy))

        gr = z.get("grip", QRectF(px + 120, py + 6, 18, 30))
        p.setBrush(QColor(255, 255, 255, 78))
        p.setPen(Qt.PenStyle.NoPen)
        gx, gy = gr.center().x(), gr.center().y()
        for dy in (-5.0, 0.0, 5.0):
            p.drawEllipse(QPointF(gx - 2.0, gy + dy), 1.25, 1.25)
            p.drawEllipse(QPointF(gx + 2.0, gy + dy), 1.25, 1.25)
        return

    if state in ("recording", "paused"):
        rr = z.get("record", QRectF(px + 8, py + (h - 30) / 2.0, 30, 30))
        pulse = 0.5 + 0.5 * math.sin(phase * 4.2)
        if state == "recording":
            hc = QColor(c_main)
            hc.setAlpha(int(48 + 42 * pulse))
            p.setBrush(hc)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(rr.adjusted(-3.5, -3.5, 3.5, 3.5))
        sg = QRadialGradient(rr.center() + QPointF(-3, -3), rr.width() * 0.7)
        sg.setColorAt(0.0, c_alt.lighter(115))
        sg.setColorAt(1.0, c_main.darker(112))
        p.setBrush(sg)
        p.setPen(QPen(QColor(255, 255, 255, 128), 1.0))
        p.drawEllipse(rr)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawRoundedRect(QRectF(rr.center().x() - 4.8, rr.center().y() - 4.8, 9.6, 9.6), 2.3, 2.3)

        bar_x = rr.right() + 10.0
        if is_video and state == "recording":
            tag_f = QFont("Cascadia Mono", 7, QFont.Weight.Bold)
            tag_f.setStyleHint(QFont.StyleHint.Monospace)
            p.setFont(tag_f)
            tw_tag = float(QFontMetrics(tag_f).horizontalAdvance(video_tag)) + 12.0
            trect = QRectF(bar_x, cy - 9.0, tw_tag, 18.0)
            p.setBrush(QColor(14, 165, 233, 46))
            p.setPen(QPen(QColor(125, 211, 252, 130), 0.9))
            p.drawRoundedRect(trect, 9.0, 9.0)
            p.setPen(QColor("#E0F2FE"))
            p.drawText(trect, Qt.AlignmentFlag.AlignCenter, video_tag)
            bar_x = trect.right() + 8.0
            n_bars = 10
        else:
            n_bars = 12

        # Fluid mirrored bubble-tinted waveform bars
        wave_step = 4.9
        sample_src = lvls[-n_bars:] if len(lvls) >= n_bars else ([0.0] * (n_bars - len(lvls)) + lvls)
        for i, raw_v in enumerate(sample_src):
            if state == "paused":
                v = 0.14
            else:
                v = max(0.14, min(1.0, float(raw_v) * (0.85 + 0.15 * math.sin(phase * 5.0 + i * 0.7))))
            bh = max(3.6, 22.0 * v)
            t = i / max(1, n_bars - 1)
            br = int(c_main.red() + (c_alt.red() - c_main.red()) * t)
            bg_c = int(c_main.green() + (c_alt.green() - c_main.green()) * t)
            bb = int(c_main.blue() + (c_alt.blue() - c_main.blue()) * t)
            p.setBrush(QColor(br, bg_c, bb, 235 if state == "recording" else 170))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(bar_x + i * wave_step, cy - bh / 2.0, 2.8, bh), 1.4, 1.4)

        timer_x = bar_x + n_bars * wave_step + 9.0
        tf = QFont("Cascadia Mono", 10, QFont.Weight.DemiBold)
        tf.setStyleHint(QFont.StyleHint.Monospace)
        p.setFont(tf)
        p.setPen(QColor("#FDE68A") if state == "paused" else QColor("#F8FAFC"))
        mins, secs = divmod(int(max(0.0, elapsed_sec)), 60)
        p.drawText(QRectF(timer_x, py, 50.0, h), Qt.AlignmentFlag.AlignCenter, f"{mins:02d}:{secs:02d}")

        pr = z.get("pause", QRectF(pill_rect.right() - 68, py + (h - 28) / 2.0, 28, 28))
        p.setBrush(QColor(255, 255, 255, 42 if hover_zone == "pause" else 20))
        p.setPen(QPen(QColor(255, 255, 255, 76 if hover_zone == "pause" else 34), 0.9))
        p.drawEllipse(pr)
        p.setBrush(QColor("#F8FAFC"))
        p.setPen(Qt.PenStyle.NoPen)
        pc = pr.center()
        if state == "paused":
            tri = QPainterPath()
            tri.moveTo(pc.x() - 3.2, pc.y() - 5.2)
            tri.lineTo(pc.x() + 5.2, pc.y())
            tri.lineTo(pc.x() - 3.2, pc.y() + 5.2)
            tri.closeSubpath()
            p.drawPath(tri)
        else:
            p.drawRoundedRect(QRectF(pc.x() - 4.0, pc.y() - 5.0, 2.8, 10.0), 1.0, 1.0)
            p.drawRoundedRect(QRectF(pc.x() + 1.2, pc.y() - 5.0, 2.8, 10.0), 1.0, 1.0)

        cr = z.get("cancel", QRectF(pill_rect.right() - 36, py + (h - 28) / 2.0, 28, 28))
        p.setBrush(QColor(255, 255, 255, 42 if hover_zone == "cancel" else 20))
        p.setPen(QPen(QColor(c_main.red(), c_main.green(), c_main.blue(), 160) if hover_zone == "cancel" else QColor(255, 255, 255, 34), 0.9))
        p.drawEllipse(cr)
        cpen = QPen(c_alt if hover_zone == "cancel" else QColor(226, 232, 240, 215), 1.8)
        cpen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(cpen)
        cc = cr.center()
        p.drawLine(QPointF(cc.x() - 4.2, cc.y() - 4.2), QPointF(cc.x() + 4.2, cc.y() + 4.2))
        p.drawLine(QPointF(cc.x() + 4.2, cc.y() - 4.2), QPointF(cc.x() - 4.2, cc.y() + 4.2))
        return

    if state == "saving":
        # Smooth rotating glass spinner + text
        sc = QPointF(px + 24.0, cy)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 42), 2.1))
        p.drawEllipse(sc, 7.2, 7.2)
        spen = QPen(c_main, 2.2)
        spen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(spen)
        p.drawArc(QRectF(sc.x() - 7.2, sc.y() - 7.2, 14.4, 14.4), int((-phase * 280.0) % 360) * 16, 110 * 16)
        p.setPen(QColor("#F1F5F9"))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        txt = "Собираю MP4…" if is_video else "Сохраняю…"
        p.drawText(QRectF(px + 40.0, py, w - 50.0, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, txt)
        return

    if state == "flash":
        bc = QPointF(px + 23.0, cy)
        bg_c = QColor(c_main)
        bg_c.setAlpha(60)
        p.setBrush(bg_c)
        p.setPen(QPen(QColor(c_main.red(), c_main.green(), c_main.blue(), 195), 1.1))
        p.drawEllipse(bc, 9.5, 9.5)
        ipen = QPen(QColor("#ECFDF5") if flash_ok else QColor("#FEF2F2"), 2.0)
        ipen.setCapStyle(Qt.PenCapStyle.RoundCap)
        ipen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(ipen)
        if flash_ok:
            path = QPainterPath()
            path.moveTo(bc.x() - 4.0, bc.y() + 0.2)
            path.lineTo(bc.x() - 1.1, bc.y() + 3.2)
            path.lineTo(bc.x() + 4.4, bc.y() - 2.9)
            p.drawPath(path)
        else:
            p.drawLine(QPointF(bc.x() - 3.6, bc.y() - 3.6), QPointF(bc.x() + 3.6, bc.y() + 3.6))
            p.drawLine(QPointF(bc.x() + 3.6, bc.y() - 3.6), QPointF(bc.x() - 3.6, bc.y() + 3.6))

        p.setPen(QColor("#F8FAFC"))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
        clean_txt = flash_text.lstrip("✓").strip()
        p.drawText(QRectF(px + 41.0, py, w - 52.0, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, clean_txt)


class FloatingPill(QWidget):
    """Liquid Glass Bubble Dynamic Island — translucent desktop-blurred, iridescent, spring-animated."""

    record_clicked = pyqtSignal()
    video_clicked = pyqtSignal()
    region_clicked = pyqtSignal()
    pause_clicked = pyqtSignal()
    cancel_clicked = pyqtSignal()
    expand_clicked = pyqtSignal()
    position_changed = pyqtSignal(int, int)

    SHADOW_PAD = 12

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)

        self.state = "idle"
        self.record_mode = "audio"
        self.behavior = "on_record"  # on_record | notch | always
        self.position_mode = "top_center"  # top_center | bottom_right | custom
        self.video_tag = "1080p"
        self.elapsed_sec = 0.0
        self.levels: list[float] = [0.0] * 12
        self.flash_text = ""
        self.flash_ok = True
        self._phase = 0.0
        self._press_global: QPoint | None = None
        self._origin_pos: QPoint | None = None
        self._dragging = False
        self._hover_zone = ""
        self._bg_pixmap: QPixmap | None = None
        self._last_bg_ts = 0.0
        self._custom_pos: tuple[int, int] | None = None

        self._cur_cw = 112.0
        self._cur_ch = 28.0
        self._start_cw = 112.0
        self._start_ch = 28.0
        self._target_cw = 112.0
        self._target_ch = 28.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self._anim.valueChanged.connect(self._on_anim_step)

        self._hide_after_anim = False
        self._anim.finished.connect(self._on_anim_done)

        cw, ch = self._target_size()
        self._cur_cw, self._cur_ch = float(cw), float(ch)
        self._target_cw, self._target_ch = float(cw), float(ch)
        self._apply_geometry(cw, ch, capture_bg=False)
        self.setToolTip(
            "Voice Memo — стеклянный островок\n"
            "Клик — запись · Правый клик по камере — область экрана"
        )

    def _target_size(self) -> tuple[int, int]:
        if self.state == "recording":
            return (314, 46) if self.record_mode == "video" else (276, 46)
        if self.state == "paused":
            return (274, 46)
        if self.state == "saving":
            return (182, 42) if self.record_mode == "video" else (158, 42)
        if self.state == "flash":
            clean_txt = self.flash_text.lstrip("✓").strip()
            fm = QFontMetrics(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
            tw = int(max(168, min(304, 41 + fm.horizontalAdvance(clean_txt) + 22)))
            return (tw, 44)
        if self.behavior == "notch":
            return (112, 28)
        return (148, 42)

    def configure(
        self,
        *,
        behavior: str = "on_record",
        position_mode: str = "top_center",
        custom_pos: tuple[int, int] | None = None,
        video_tag: str = "1080p",
    ) -> None:
        self.behavior = behavior if behavior in ("on_record", "notch", "always") else "on_record"
        self.position_mode = position_mode if position_mode in ("top_center", "bottom_right", "custom") else "top_center"
        self._custom_pos = custom_pos
        if video_tag:
            self.video_tag = video_tag
        cw, ch = self._target_size()
        self._cur_cw = self._target_cw = float(cw)
        self._cur_ch = self._target_ch = float(ch)
        self._apply_geometry(cw, ch, capture_bg=self.isVisible())
        self.update()

    def _anchor_origin(self, win_w: int, win_h: int) -> tuple[int, int]:
        pad = self.SHADOW_PAD
        if self.position_mode == "custom" and self._custom_pos is not None:
            cx, cy = self._custom_pos
            for scr in QApplication.screens():
                if scr.availableGeometry().contains(QPoint(cx + 24, cy + 24)):
                    return cx, cy
        scr = QApplication.primaryScreen()
        if scr is None:
            return (400, 10)
        geo = scr.availableGeometry()
        if self.position_mode == "bottom_right":
            return geo.right() - win_w - 18 + pad, geo.bottom() - win_h - 46 + pad
        # Default: Apple Dynamic Island top-center
        return geo.center().x() - win_w // 2, geo.top() + 10 - pad

    def _apply_geometry(self, cw: int, ch: int, *, capture_bg: bool = False) -> None:
        win_w = int(round(cw)) + 2 * self.SHADOW_PAD
        win_h = int(round(ch)) + 2 * self.SHADOW_PAD
        x, y = self._anchor_origin(win_w, win_h)
        changed = (self.width() != win_w or self.height() != win_h or self.x() != x or self.y() != y)
        self.setFixedSize(win_w, win_h)
        self.move(x, y)
        if capture_bg and (changed or self._bg_pixmap is None):
            self.refresh_backdrop(force=True)

    def _on_anim_step(self, val) -> None:
        t = float(val)
        cw = self._start_cw + (self._target_cw - self._start_cw) * t
        ch = self._start_ch + (self._target_ch - self._start_ch) * t
        cw = max(84.0, cw)
        ch = max(18.0, ch)
        self._cur_cw = cw
        self._cur_ch = ch
        self._apply_geometry(int(round(cw)), int(round(ch)), capture_bg=False)
        self.update()

    def _on_anim_done(self) -> None:
        self._cur_cw = self._target_cw
        self._cur_ch = self._target_ch
        if self._hide_after_anim:
            self._hide_after_anim = False
            self.hide()
            self._bg_pixmap = None
        else:
            self._apply_geometry(int(round(self._target_cw)), int(round(self._target_ch)), capture_bg=self.isVisible())
            self.update()

    def refresh_backdrop(self, force: bool = False) -> None:
        if not self.isVisible() or sys.platform != "win32":
            return
        now = time.monotonic()
        if not force and (now - self._last_bg_ts) < 0.24:
            return
        self._last_bg_ts = now
        pad = self.SHADOW_PAD
        pr = self._pill_rect()
        lx = int(round(self.x() + pr.left()))
        ly = int(round(self.y() + pr.top()))
        lw = max(8, int(round(pr.width())))
        lh = max(8, int(round(pr.height())))
        hwnd = int(self.winId()) if self.testAttribute(Qt.WidgetAttribute.WA_WState_Created) else 0
        pix = capture_blurred_desktop_pixmap(
            lx,
            ly,
            lw,
            lh,
            blur_sigma=7.0,
            saturation=1.36,
            brightness=1.05,
            exclude_hwnd=hwnd,
            keep_excluded=False,
        )
        if pix is not None:
            self._bg_pixmap = pix

    def _animate_to(self, tw: int, th: int, *, expand: bool = True, hide_after: bool = False) -> None:
        self._hide_after_anim = hide_after
        if (
            abs(self._target_cw - tw) < 1.0
            and abs(self._target_ch - th) < 1.0
            and not hide_after
            and not self._anim.state()
        ):
            return
        self._anim.stop()
        self._start_cw = self._cur_cw
        self._start_ch = self._cur_ch
        self._target_cw = float(tw)
        self._target_ch = float(th)
        self._anim.setDuration(290 if expand else 210)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack if expand else QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()

    def set_visual_state(
        self,
        state: str,
        elapsed_sec: float = 0.0,
        levels: list[float] | None = None,
        phase: float = 0.0,
        flash_text: str = "",
        flash_ok: bool = True,
        record_mode: str = "audio",
        enabled: bool = True,
    ) -> None:
        prev_state = self.state
        self.state = state
        self.record_mode = "video" if record_mode == "video" else "audio"
        self.elapsed_sec = elapsed_sec
        if levels is not None:
            self.levels = levels[-12:]
        self._phase = phase
        if flash_text:
            self.flash_text = flash_text
            self.flash_ok = flash_ok

        should_show = enabled and (state != "idle" or self.behavior in ("notch", "always"))
        tw, th = self._target_size()
        if not should_show:
            if self.isVisible() and not self._hide_after_anim:
                self._animate_to(92, 20, expand=False, hide_after=True)
            elif not enabled:
                self._anim.stop()
                self._hide_after_anim = False
                self.hide()
            return

        if not self.isVisible():
            self._hide_after_anim = False
            self._cur_cw = max(92.0, tw * 0.52)
            self._cur_ch = max(20.0, th * 0.62)
            self._apply_geometry(tw, th, capture_bg=False)
            self.show()
            self.refresh_backdrop(force=True)
            self._animate_to(tw, th, expand=True, hide_after=False)
            return

        if state != prev_state or abs(self._target_cw - tw) > 1.0 or abs(self._target_ch - th) > 1.0:
            expanding = (tw * th) >= (self._cur_cw * self._cur_ch)
            self._hide_after_anim = False
            self._animate_to(tw, th, expand=expanding, hide_after=False)
            self.refresh_backdrop(force=True)
        elif state in ("recording", "paused", "saving"):
            self.refresh_backdrop(force=False)
        self.update()

    def _pill_rect(self) -> QRectF:
        pad = float(self.SHADOW_PAD)
        return QRectF(pad, pad, max(10.0, self.width() - 2 * pad), max(10.0, self.height() - 2 * pad))

    def _zones(self) -> dict[str, QRectF]:
        pr = self._pill_rect()
        px, py, h = pr.left(), pr.top(), pr.height()
        if self.state in ("recording", "paused"):
            return {
                "record": QRectF(px + 8, py + (h - 30) / 2.0, 30, 30),
                "cancel": QRectF(pr.right() - 36, py + (h - 28) / 2.0, 28, 28),
                "pause": QRectF(pr.right() - 68, py + (h - 28) / 2.0, 28, 28),
            }
        if self.state == "idle":
            if self.behavior == "notch":
                return {"expand": pr}
            return {
                "record": QRectF(px + 7, py + 5, 32, 32),
                "video": QRectF(px + 44, py + 5, 32, 32),
                "expand": QRectF(px + 90, py + 6, 28, 30),
                "grip": QRectF(px + 120, py + 6, 18, 30),
            }
        if self.state == "flash":
            return {"expand": pr}
        return {}

    def _hit_zone(self, pos: QPoint) -> str:
        pf = QPointF(pos)
        for name, rect in self._zones().items():
            if rect.contains(pf):
                return name
        return ""

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_global = event.globalPosition().toPoint()
            self._origin_pos = self.pos()
            self._dragging = False
        elif event.button() == Qt.MouseButton.RightButton:
            if self.state == "idle" and self._hit_zone(event.pos()) == "video":
                self.region_clicked.emit()
            else:
                self.expand_clicked.emit()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_global is not None and self._origin_pos is not None:
            delta = event.globalPosition().toPoint() - self._press_global
            if not self._dragging and delta.manhattanLength() >= 6:
                self._dragging = True
            if self._dragging:
                self.move(self._origin_pos + delta)
                self.refresh_backdrop(force=False)
                self.update()
                return
        z = self._hit_zone(event.pos())
        if z != self._hover_zone:
            self._hover_zone = z
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if z in ("record", "video", "pause", "cancel", "expand")
                else Qt.CursorShape.SizeAllCursor
            )
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        was_drag = self._dragging
        self._press_global = None
        self._origin_pos = None
        self._dragging = False
        if was_drag:
            self.position_mode = "custom"
            self._custom_pos = (self.x(), self.y())
            self.refresh_backdrop(force=True)
            self.position_changed.emit(self.x(), self.y())
            return
        zone = self._hit_zone(event.pos())
        if zone == "record":
            self.record_clicked.emit()
        elif zone == "video":
            self.video_clicked.emit()
        elif zone == "pause":
            self.pause_clicked.emit()
        elif zone == "cancel":
            self.cancel_clicked.emit()
        elif zone == "expand":
            self.expand_clicked.emit()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        render_bubble_island(
            p,
            self._pill_rect(),
            state=self.state,
            record_mode=self.record_mode,
            behavior=self.behavior,
            elapsed_sec=self.elapsed_sec,
            levels=self.levels,
            phase=self._phase,
            flash_text=self.flash_text,
            flash_ok=self.flash_ok,
            hover_zone=self._hover_zone,
            video_tag=self.video_tag,
            bg_pixmap=self._bg_pixmap,
            zones=self._zones(),
        )
        p.end()
