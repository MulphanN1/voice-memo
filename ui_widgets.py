"""Studio Deck custom widgets for Voice Memo (PyQt6)."""

from __future__ import annotations

import math

from PyQt6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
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

from win_helpers import format_qt_key_event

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
    bcol = ACCENT if state == "recording" else (WARN if state == "paused" else QColor("#2D323E"))
    p.setPen(QPen(bcol, max(2.0, size * 0.045)))
    p.drawRoundedRect(rect, size * 0.24, size * 0.24)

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


class LiveWaveWidget(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.levels: list[float] = [0.0] * 48
        self.state = "idle"
        self.setFixedHeight(64)

    def set_data(self, levels: list[float], state: str) -> None:
        self.levels = levels[-48:] if levels else [0.0] * 48
        self.state = state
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
        lbl_t = QLabel(title)
        lbl_t.setObjectName("deckItemTitle")
        lbl_t.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        top.addWidget(lbl_t, 1)

        lbl_d = QLabel(rec["duration_label"])
        lbl_d.setObjectName("deckItemDurActive" if selected else "deckItemDur")
        top.addWidget(lbl_d)
        lay.addLayout(top)

        lay.addWidget(MiniWaveWidget(rec.get("peaks", []), active=selected))

        fmt = "OPUS" if rec["ext"] == "ogg" else rec["ext"].upper()
        meta = f"{rec['size_label']} · {fmt}"
        if rec.get("note"):
            meta = f"{rec['created_label']} · {meta}"
        if rec.get("copied"):
            meta += " · ✓ вставлено"
        lbl_m = QLabel(meta)
        lbl_m.setObjectName("deckItemMeta")
        lay.addWidget(lbl_m)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.rec)


class FloatingPill(QWidget):
    """Draggable non-focus-stealing always-on-top capsule matched to Studio Deck coral."""

    record_clicked = pyqtSignal()
    pause_clicked = pyqtSignal()
    cancel_clicked = pyqtSignal()
    expand_clicked = pyqtSignal()
    position_changed = pyqtSignal(int, int)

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
        self.elapsed_sec = 0.0
        self.levels: list[float] = [0.0] * 10
        self.flash_text = ""
        self.flash_ok = True
        self._phase = 0.0
        self._press_global: QPoint | None = None
        self._origin_pos: QPoint | None = None
        self._dragging = False
        self._hover_zone = ""

        self.setFixedSize(98, 44)
        self.setToolTip("Voice Memo — клик для записи, тащи куда удобно")

    def _target_size(self) -> tuple[int, int]:
        if self.state in ("recording", "paused"):
            return (242, 46)
        if self.state == "saving":
            return (148, 44)
        if self.state == "flash":
            return (198, 44)
        return (98, 44)

    def set_visual_state(
        self,
        state: str,
        elapsed_sec: float = 0.0,
        levels: list[float] | None = None,
        phase: float = 0.0,
        flash_text: str = "",
        flash_ok: bool = True,
    ) -> None:
        prev = (self.width(), self.height())
        self.state = state
        self.elapsed_sec = elapsed_sec
        if levels is not None:
            self.levels = levels[-10:]
        self._phase = phase
        if flash_text:
            self.flash_text = flash_text
            self.flash_ok = flash_ok

        tw, th = self._target_size()
        if (tw, th) != prev:
            right_edge = self.x() + self.width()
            scr = QApplication.screenAt(self.frameGeometry().center()) or QApplication.primaryScreen()
            new_x = right_edge - tw
            if scr:
                geo = scr.availableGeometry()
                new_x = max(geo.left() + 4, min(new_x, geo.right() - tw - 4))
            self.setFixedSize(tw, th)
            self.move(new_x, self.y())
        self.update()

    def _zones(self) -> dict[str, QRectF]:
        w, h = self.width(), self.height()
        if self.state in ("recording", "paused"):
            return {
                "record": QRectF(8, 7, 32, 32),
                "cancel": QRectF(w - 38, 9, 28, 28),
                "pause": QRectF(w - 70, 9, 28, 28),
            }
        if self.state == "idle":
            return {
                "record": QRectF(8, 6, 32, 32),
                "expand": QRectF(45, 7, 30, 30),
                "grip": QRectF(75, 7, 18, 30),
            }
        if self.state == "flash":
            return {"expand": QRectF(0, 0, w, h)}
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
            self.expand_clicked.emit()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_global is not None and self._origin_pos is not None:
            delta = event.globalPosition().toPoint() - self._press_global
            if not self._dragging and delta.manhattanLength() >= 6:
                self._dragging = True
            if self._dragging:
                self.move(self._origin_pos + delta)
                return
        z = self._hit_zone(event.pos())
        if z != self._hover_zone:
            self._hover_zone = z
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if z in ("record", "pause", "cancel", "expand")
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
            self.position_changed.emit(self.x(), self.y())
            return
        zone = self._hit_zone(event.pos())
        if zone == "record":
            self.record_clicked.emit()
        elif zone == "pause":
            self.pause_clicked.emit()
        elif zone == "cancel":
            self.cancel_clicked.emit()
        elif zone == "expand":
            self.expand_clicked.emit()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)

        border_col = BORDER
        if self.state == "recording":
            border_col = QColor(255, 90, 54, 155)
        elif self.state == "paused":
            border_col = QColor(245, 158, 11, 155)
        elif self.state == "flash":
            border_col = QColor(34, 197, 94, 170) if self.flash_ok else QColor(239, 68, 68, 170)

        p.setBrush(QColor("#0F1116"))
        p.setPen(QPen(border_col, 1.4))
        p.drawRoundedRect(rect, h / 2.0, h / 2.0)

        zones = self._zones()
        if self.state == "idle":
            rr = zones["record"]
            if self._hover_zone == "record":
                p.setBrush(ACCENT_SOFT)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(rr.adjusted(-2, -2, 2, 2))
            p.setBrush(ACCENT_HOVER if self._hover_zone == "record" else ACCENT)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(rr.adjusted(2, 2, -2, -2))
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(rr.center(), 4.5, 4.5)

            er = zones["expand"]
            if self._hover_zone == "expand":
                p.setBrush(SURFACE_2)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(er)
            pen = QPen(TEXT if self._hover_zone == "expand" else MUTED, 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            cx, cy = er.center().x(), er.center().y()
            for dy in (-4.5, 0.0, 4.5):
                p.drawLine(QPointF(cx - 5.5, cy + dy), QPointF(cx + 5.5, cy + dy))

            p.setBrush(QColor("#3E4352"))
            p.setPen(Qt.PenStyle.NoPen)
            gx, gy = zones["grip"].center().x(), zones["grip"].center().y()
            for dy in (-5.0, 0.0, 5.0):
                p.drawEllipse(QPointF(gx - 2.0, gy + dy), 1.3, 1.3)
                p.drawEllipse(QPointF(gx + 2.0, gy + dy), 1.3, 1.3)

        elif self.state in ("recording", "paused"):
            rr = zones["record"]
            if self.state == "recording":
                pulse = 0.5 + 0.5 * math.sin(self._phase * 4.5)
                p.setBrush(QColor(255, 90, 54, int(35 + 35 * pulse)))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(rr.adjusted(-3, -3, 3, 3))
            p.setBrush(ACCENT if self.state == "recording" else WARN)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(rr)
            p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(QRectF(rr.center().x() - 5.5, rr.center().y() - 5.5, 11, 11), 2.5, 2.5)

            bar_x = 48.0
            for i in range(10):
                v = float(self.levels[i]) if i < len(self.levels) else 0.0
                bh = max(4.0, 22.0 * max(0.14, v))
                p.setBrush((ACCENT if self.state == "recording" else WARN) if v > 0.05 else BORDER)
                p.drawRoundedRect(QRectF(bar_x + i * 5.2, h / 2.0 - bh / 2.0, 3.0, bh), 1.5, 1.5)

            p.setPen(TEXT if self.state == "recording" else WARN)
            f = QFont("Cascadia Mono", 10)
            f.setStyleHint(QFont.StyleHint.Monospace)
            f.setBold(True)
            p.setFont(f)
            mins, secs = divmod(int(max(0, self.elapsed_sec)), 60)
            p.drawText(QRectF(104, 0, 56, h), Qt.AlignmentFlag.AlignCenter, f"{mins:02d}:{secs:02d}")

            pr = zones["pause"]
            p.setBrush(SURFACE_2 if self._hover_zone == "pause" else Qt.BrushStyle.NoBrush)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(pr)
            p.setBrush(TEXT)
            pc = pr.center()
            if self.state == "paused":
                tri = QPainterPath()
                tri.moveTo(pc.x() - 3.5, pc.y() - 5.5)
                tri.lineTo(pc.x() + 5.5, pc.y())
                tri.lineTo(pc.x() - 3.5, pc.y() + 5.5)
                tri.closeSubpath()
                p.drawPath(tri)
            else:
                p.drawRoundedRect(QRectF(pc.x() - 4.5, pc.y() - 5.5, 3.0, 11.0), 1.0, 1.0)
                p.drawRoundedRect(QRectF(pc.x() + 1.5, pc.y() - 5.5, 3.0, 11.0), 1.0, 1.0)

            cr = zones["cancel"]
            p.setBrush(SURFACE_2 if self._hover_zone == "cancel" else Qt.BrushStyle.NoBrush)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(cr)
            pen = QPen(ACCENT if self._hover_zone == "cancel" else MUTED, 1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            cc = cr.center()
            p.drawLine(QPointF(cc.x() - 4.5, cc.y() - 4.5), QPointF(cc.x() + 4.5, cc.y() + 4.5))
            p.drawLine(QPointF(cc.x() + 4.5, cc.y() - 4.5), QPointF(cc.x() - 4.5, cc.y() + 4.5))

        elif self.state == "saving":
            p.setPen(GREEN)
            p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Сохраняю…")

        elif self.state == "flash":
            p.setPen(GREEN if self.flash_ok else RED)
            p.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold))
            p.drawText(rect.adjusted(10, 0, -10, 0), Qt.AlignmentFlag.AlignCenter, self.flash_text)

        p.end()
