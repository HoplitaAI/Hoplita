from PyQt6.QtCore import Qt, QTimer, QRect, QRectF, pyqtSignal
from PyQt6.QtGui import (QPainter, QColor, QAction, QFont, QFontMetrics, QPen, QRegion, QGuiApplication)
from PyQt6.QtWidgets import QWidget, QMenu, QApplication
import math
import sys
import time

import every_desktop
from living import paint_eyes, AMBER, BLUE, GREEN, RED

_DRAG_THRESHOLD_PX = 6
_MARGIN = 24
_PANEL = 72
_ACT_S = 0.9
_WORDS = 380


def _is_wayland():
    try:
        return QGuiApplication.platformName().lower().startswith("wayland")
    except Exception:
        return False


class HoplitaHud(QWidget):
    stop_clicked = pyqtSignal()
    pause_requested = pyqtSignal(bool)
    back_requested = pyqtSignal()
    done_clicked = pyqtSignal()
    placed = pyqtSignal(list)

    def __init__(self, t=None, parent=None, overlay=None):
        super().__init__(parent)
        self._t = t or (lambda k, **kw: k)
        self._state = "working"
        self._action = ""
        self._why = ""
        self._acted = 0.0
        self._corner = "br"
        self._press_pos = None
        self._dragging = False
        self._free = False
        self._hot = False
        self._last_rect = None
        self._overlay = _is_wayland() if overlay is None else bool(overlay)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool
                            | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setWindowTitle(every_desktop.TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._font = QFont()
        self._font.setPixelSize(14)
        self._bold = QFont(self._font)
        self._bold.setWeight(QFont.Weight.DemiBold)
        self._fig = QRect(0, 0, 10, 10)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._lay_out()

    @property
    def state(self):
        return self._state

    @property
    def paused(self):
        return self._state in ("paused", "wheel")

    @property
    def overlay(self):
        return self._overlay

    @property
    def figure(self):
        return QRect(self._fig)

    def set_state(self, state):
        self._state = state if state in ("working", "paused", "error") else "working"
        self._lay_out()

    def set_action(self, text, acting=False):
        self._action = text or ""
        if acting:
            self._acted = time.monotonic()
        self._lay_out()

    def give_wheel(self, why):
        self._why = why
        self._state = "wheel"
        self._lay_out()

    @property
    def action(self):
        return self._action

    def caption_text(self):
        if self._state == "wheel":
            return self._why
        return self._action or self._t("hands.hud_idle")

    def button_text(self):
        return self._t({"wheel": "hands.hud_done", "paused": "hands.hud_menu_resume"}.get(
            self._state, "hands.hud_menu_stop"))

    def _measure(self):
        fm, fb = QFontMetrics(self._font), QFontMetrics(self._bold)
        text = self.caption_text()
        self._btn_w = fb.horizontalAdvance(self.button_text()) + 28
        if self._state == "wheel":
            r = fm.boundingRect(QRect(0, 0, _WORDS, 2000), int(Qt.TextFlag.TextWordWrap), text)
            self._head = self._t("hands.hud_your_turn")
            w = max(r.width() + 4, fb.horizontalAdvance(self._head))
            self._words = (w, fb.height() + 4 + r.height())
            return 16 + 58 + 14 + w + 18 + self._btn_w + 12, max(60, self._words[1] + 26)
        self._head = ""
        self._line = fm.elidedText(text, Qt.TextElideMode.ElideRight, _WORDS)
        w = fm.horizontalAdvance(self._line)
        self._words = (w, fm.height())
        return 14 + 40 + 12 + w + 16 + self._btn_w + 8, 44

    def _area(self):
        scr = QApplication.primaryScreen()
        if not scr:
            return QRect(0, 0, 1280, 800)
        return QRect(0, 0, scr.geometry().width(), scr.geometry().height()) if self._overlay \
            else scr.availableGeometry()

    def _spot(self, corner, w, h):
        a = self._area()
        edge = _PANEL if self._overlay else _MARGIN
        x = a.left() + _MARGIN if corner[1] == "l" else a.right() + 1 - w - _MARGIN
        y = a.top() + edge if corner[0] == "t" else a.bottom() + 1 - h - edge
        return QRect(x, y, w, h)

    def _rect(self):
        return QRect(self._fig) if self._overlay else QRect(self.geometry())

    def _lay_out(self):
        w, h = self._measure()
        if self._free:
            a, old = self._area(), self._rect()
            x = old.right() + 1 - w if old.center().x() > a.center().x() else old.left()
            r = QRect(max(a.left() + 4, min(x, a.right() - w - 4)),
                      max(a.top() + 4, min(old.top(), a.bottom() - h - 4)), w, h)
        else:
            r = self._spot(self._corner, w, h)
        self._put(r)

    def _put(self, r):
        if self._overlay:
            self._fig = r
            self._apply_mask()
        else:
            self._fig = QRect(0, 0, r.width(), r.height())
            self.setFixedSize(r.size())
            self.move(r.topLeft())
        self.update()
        now = [r.x(), r.y(), r.width(), r.height()]
        if self.isVisible() and now != self._last_rect:
            self._last_rect = now
            self.placed.emit(now)

    def show_in_corner(self):
        every_desktop.keep(self)
        self._free, self._corner, self._last_rect = False, self._corners()[0], None
        if self._overlay:
            scr = QApplication.primaryScreen()
            self.setGeometry(scr.geometry() if scr else QRect(0, 0, 1280, 800))
            self.showFullScreen()
        else:
            self.show()
            if sys.platform == "darwin":
                import mac_dialogs
                mac_dialogs.panel_in_front(self, take_keys=False)
        self._timer.start(50)
        self._lay_out()

    def _corners(self):
        return ("bl", "tl", "tr") if self._overlay else ("br", "bl", "tr", "tl")

    def aside(self, x, y):
        w, h = self._rect().width(), self._rect().height()
        self._corner = max(self._corners(),
                           key=lambda c: (self._spot(c, w, h).center() - self._pt(x, y)).manhattanLength())
        self._free, self._last_rect = False, None
        self._lay_out()

    @staticmethod
    def _pt(x, y):
        return QRect(int(x), int(y), 1, 1).topLeft()

    def _apply_mask(self):
        self._mask_region = QRegion(self._fig.adjusted(-1, -1, 1, 1))
        self.setMask(self._mask_region)

    def mask_region(self):
        return getattr(self, "_mask_region", QRegion())

    def _tick(self):
        self.update(self._eyes_rect())

    def _eyes_rect(self):
        big = self._state == "wheel"
        w = 58 if big else 40
        return QRect(self._fig.left() + (16 if big else 14), self._fig.top() + 2, w, self._fig.height() - 4)

    def _look(self):
        now = time.monotonic()
        breath = 0.5 + 0.5 * math.sin(now * 2.0)
        if self._state == "wheel":
            return AMBER, 0.95, 0.75 + 0.25 * breath
        if self._state == "paused":
            return BLUE, 0.12, 0.35
        if now - self._acted < _ACT_S:
            return GREEN, 1.0, 1.0
        return RED, 0.75, 0.60 + 0.30 * breath

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        f = QRectF(self._fig).adjusted(0.75, 0.75, -0.75, -0.75)
        wheel = self._state == "wheel"
        edge = QColor(245, 184, 0, 210) if wheel else QColor(239, 68, 68, 200) if self._state == "error" \
            else QColor(230, 237, 247, 46)
        p.setPen(QPen(edge, 1.5))
        p.setBrush(QColor(9, 13, 20, 246))
        radius = 18 if wheel else f.height() / 2
        p.drawRoundedRect(f, radius, radius)
        e = QRectF(self._eyes_rect())
        tint, open_, power = self._look()
        paint_eyes(p, e.center().x(), e.center().y(), e.width() - 4, open_, power, tint)
        x = int(e.right()) + (14 if wheel else 12)
        w, h = self._words
        y = int(f.center().y() - h / 2)
        ink = QColor("#e6edf7")
        if wheel:
            fb = QFontMetrics(self._bold)
            p.setFont(self._bold)
            p.setPen(QColor(255, 214, 102))
            p.drawText(QRect(x, y, w, fb.height()), int(Qt.AlignmentFlag.AlignLeft), self._head)
            p.setFont(self._font)
            p.setPen(ink)
            p.drawText(QRect(x, y + fb.height() + 4, w + 2, h), int(Qt.TextFlag.TextWordWrap), self._why)
        else:
            p.setFont(self._font)
            p.setPen(ink)
            p.drawText(QRect(x, y, w + 4, h), int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._line)
        b = self._button_rect()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(245, 184, 0) if wheel else QColor(230, 237, 247, 52 if self._hot else 26))
        p.drawRoundedRect(QRectF(b), b.height() / 2, b.height() / 2)
        p.setFont(self._bold)
        p.setPen(QColor(20, 16, 4) if wheel else ink)
        p.drawText(b, int(Qt.AlignmentFlag.AlignCenter), self.button_text())
        p.end()

    def _button_rect(self):
        h = 32 if self._state == "wheel" else 28
        right = self._fig.right() - (12 if self._state == "wheel" else 8)
        return QRect(right - self._btn_w + 1, self._fig.center().y() - h // 2 + 1, self._btn_w, h)

    def mousePressEvent(self, ev):
        at = ev.position().toPoint()
        if ev.button() == Qt.MouseButton.LeftButton and self._fig.contains(at):
            self._press_pos = ev.globalPosition().toPoint()
            self._press_at = at
            self._press_offset = self._press_pos - self._rect().topLeft()
            self._dragging = False
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        hot = self._button_rect().contains(ev.position().toPoint())
        if hot != self._hot:
            self._hot = hot
            self.update()
        if self._press_pos is not None and (ev.buttons() & Qt.MouseButton.LeftButton):
            here = ev.globalPosition().toPoint()
            if self._dragging or (here - self._press_pos).manhattanLength() > _DRAG_THRESHOLD_PX:
                self._dragging = self._free = True
                self._put(QRect(here - self._press_offset, self._rect().size()))
        super().mouseMoveEvent(ev)

    def leaveEvent(self, ev):
        self._hot = False
        self.update()
        super().leaveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self._press_pos is not None:
            was_drag, self._press_pos, self._dragging = self._dragging, None, False
            if not was_drag:
                self._pressed(self._button_rect().adjusted(-6, -10, 8, 10).contains(self._press_at))
        super().mouseReleaseEvent(ev)

    def _pressed(self, on_button):
        if self._state == "wheel":
            if on_button:
                self._state = "working"
                self._lay_out()
                self.done_clicked.emit()
        elif self._state == "paused" and on_button:
            self.pause_requested.emit(False)
        else:
            self.stop_clicked.emit()

    def contextMenuEvent(self, ev):
        if not self._fig.contains(ev.pos()):
            return
        menu = QMenu(self)
        for label, do in self.menu_actions():
            a = QAction(label, menu)
            a.triggered.connect(lambda _c=False, do=do: do())
            menu.addAction(a)
        menu.exec(ev.globalPos())

    def menu_actions(self):
        first = [] if self._state == "wheel" else [
            (self._t("hands.hud_menu_resume") if self.paused else self._t("hands.hud_menu_pause"),
             lambda: self.pause_requested.emit(not self.paused))]
        return first + [(self._t("hands.hud_menu_back"), self.back_requested.emit),
                        (self._t("hands.hud_menu_stop"), self.stop_clicked.emit)]

    def hideEvent(self, ev):
        self._timer.stop()
        super().hideEvent(ev)
