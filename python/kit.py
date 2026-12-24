import contextlib
import weakref

from PyQt6 import sip
from PyQt6.QtCore import (QCoreApplication, QEasingCurve, QEvent, QPropertyAnimation, QRectF, QSize, Qt,
                          QLocale, QVariantAnimation, pyqtProperty, pyqtSignal)
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter
from PyQt6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout,
                             QLabel, QLineEdit, QPushButton, QSizePolicy,
                             QToolButton, QWidget)

import living
from side_nav import line_icon

BG, PANEL, RAISED, HOVER = "#070c0d", "#0b1214", "#0e171a", "#131f23"
LINE, LINE2, LINE3 = "#16242a", "#1d2f36", "#2a4049"
INK, TEXT, INK2, DIM = "#e9efee", "#e6edf7", "#a9b6b5", "#8a9898"
_watchers = []
ACC, TEAL, RED, GREEN, AMBER = "#eecb88", "#5fd4c4", "#f08a7e", "#7fd6a4", "#fbbf24"


def ms(n):
    return n if living.ENABLED else 0


def font(px, weight=QFont.Weight.Normal, mono=False):
    f = QFont()
    if mono:
        f.setFamilies(["JetBrains Mono", "DejaVu Sans Mono", "Menlo", "Consolas", "monospace"])
        f.setStyleHint(QFont.StyleHint.Monospace)
    f.setPixelSize(px)
    f.setWeight(weight)
    return f


def label(text="", px=13, colour=TEXT, weight=400, wrap=False, name=""):
    lb = QLabel(text)
    lb.setTextFormat(Qt.TextFormat.PlainText)
    lb.setWordWrap(wrap)
    if name:
        lb.setObjectName(name)
    lb.setStyleSheet(f"QLabel {{ color:{colour}; font-size:{px}px; font-weight:{weight}; "
                     f"background:transparent; border:none; }}")
    return lb


_BUTTON = {
    "plain": (INK, "transparent", LINE3, "#ffffff", HOVER, "#3b5660"),
    "accent": ("#14100a", ACC, ACC, "#14100a", "#f6dba6", "#f6dba6"),
    "quiet": (INK2, "transparent", "transparent", INK, HOVER, "transparent"),
    "danger": (RED, "transparent", LINE3, "#ffd9d3", "#2a1614", "#7d3a33"),
}


def watch_app(obj):
    app = QCoreApplication.instance()
    if app is not None:
        app.installEventFilter(obj)
        _watchers.append(weakref.ref(obj))


@contextlib.contextmanager
def quiet():
    app = QCoreApplication.instance()
    there = [o for o in (r() for r in _watchers) if o is not None and not sip.isdeleted(o)]
    for o in there:
        app.removeEventFilter(o)
    try:
        yield
    finally:
        for o in there:
            if not sip.isdeleted(o):
                app.installEventFilter(o)


def main(b):
    b.setStyleSheet(
        f"QPushButton {{ color:#1a1508; background:{ACC}; border:1px solid {ACC}; border-radius:8px; "
        f"padding:6px 18px; font-weight:600; }} "
        f"QPushButton:hover {{ background:#f5d9a2; border-color:#f5d9a2; }} "
        f"QPushButton:disabled {{ color:#5d6d6d; background:transparent; border-color:{LINE2}; }}")
    b.setIcon(QIcon())
    return b


def calendar(cal):
    plain = cal.weekdayTextFormat(Qt.DayOfWeek.Monday)
    for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
        cal.setWeekdayTextFormat(day, plain)
    cal.setVerticalHeaderFormat(cal.VerticalHeaderFormat.NoVerticalHeader)
    cal.setFirstDayOfWeek(QLocale().firstDayOfWeek())
    for name, icon in (("qt_calendar_prevmonth", "back"), ("qt_calendar_nextmonth", "next")):
        b = cal.findChild(QToolButton, name)
        if b is not None:
            b.setIcon(line_icon(icon, INK, 16, 2.0))
    return cal


class Elided(QLabel):

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setFont(self.font())
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.contentsRect(), Qt.AlignmentFlag.AlignVCenter,
                   self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width()))


def button(text, kind="plain", icon="", tip="", slot=None, px=32, parent=None):
    ink, bg, bd, ink2, bg2, bd2 = _BUTTON[kind]
    b = QPushButton(" " + text if text and icon else text, parent)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFixedHeight(px)
    if icon:
        b.setIcon(line_icon(icon, ink, 16, 2.0))
        b.setIconSize(QSize(16, 16))
    if not text:
        b.setFixedWidth(px)
    pad = "0 14px" if text else "0"
    b.setStyleSheet(
        f"QPushButton {{ color:{ink}; background:{bg}; border:1px solid {bd}; "
        f"border-radius:8px; padding:{pad}; font-size:13px; font-weight:600; "
        f"min-height:{px - 2}px; max-height:{px - 2}px; }} "
        f"QPushButton:hover {{ color:{ink2}; background:{bg2}; border-color:{bd2}; }} "
        f"QPushButton:focus {{ border-color:{ACC}; }} "
        f"QPushButton:disabled {{ color:#5d6d6d; background:transparent; border-color:{LINE2}; }}")
    if tip:
        b.setToolTip(tip)
    if slot is not None:
        b.clicked.connect(lambda _=False: slot())
    return b


class SearchField(QLineEdit):
    down = pyqtSignal()
    left = pyqtSignal()

    def __init__(self, hint, parent=None):
        super().__init__(parent)
        self.setPlaceholderText(hint)
        self.setFixedHeight(36)
        self.setClearButtonEnabled(False)
        self.addAction(line_icon("search", INK2, 16, 2.0), QLineEdit.ActionPosition.LeadingPosition)
        self._x = self.addAction(line_icon("close", INK2, 14, 2.0),
                                 QLineEdit.ActionPosition.TrailingPosition)
        self._x.setVisible(False)
        self._x.triggered.connect(self.clear)
        self.textChanged.connect(lambda s: self._x.setVisible(bool(s)))
        self.setStyleSheet(
            f"QLineEdit {{ background:{RAISED}; color:{INK}; border:1px solid {LINE2}; "
            f"border-radius:9px; padding:0 6px; font-size:13px; "
            f"selection-background-color:#3a4d3f; }} "
            f"QLineEdit:hover {{ border-color:{LINE3}; }} QLineEdit:focus {{ border-color:{ACC}; }}")

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            if self.text():
                self.clear()
            else:
                self.left.emit()
            return
        if ev.key() in (Qt.Key.Key_Down, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.down.emit()
            return
        super().keyPressEvent(ev)


class Switch(QCheckBox):
    W, H = 38, 22

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self.W, self.H)
        self.setAttribute(Qt.WidgetAttribute.WA_LayoutUsesWidgetRect)
        self._at = 0.0
        self._run = QPropertyAnimation(self, b"at", self)
        self._run.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._go)

    def _get(self):
        return self._at

    def _set(self, v):
        self._at = v
        self.update()

    at = pyqtProperty(float, _get, _set)

    def _go(self, on):
        self._run.stop()
        if not self.isVisible() or not ms(1):
            self._set(1.0 if on else 0.0)
            return
        self._run.setDuration(150)
        self._run.setStartValue(self._at)
        self._run.setEndValue(1.0 if on else 0.0)
        self._run.start()

    def sizeHint(self):
        return QSize(self.W, self.H)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        k, on = self._at, self.isEnabled()
        off_c, on_c = QColor("#22343a"), QColor(ACC)
        c = QColor.fromRgbF(*(off_c.getRgbF()[i] + (on_c.getRgbF()[i] - off_c.getRgbF()[i]) * k
                              for i in range(3)))
        p.setOpacity(1.0 if on else 0.4)
        box = QRectF(1, 2, self.W - 2, self.H - 4)
        if self.hasFocus():
            p.setPen(QColor(ACC))
        else:
            p.setPen(QColor(LINE3) if k < 0.5 else Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
        d = box.height() - 6
        x = box.x() + 3 + (box.width() - d - 6) * k
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#c9d5d3") if k < 0.5 else QColor("#17130b"))
        p.drawEllipse(QRectF(x, box.y() + 3, d, d))
        p.end()


class Choice(QWidget):
    currentTextChanged = pyqtSignal(str)

    def __init__(self, values, names=None, parent=None):
        super().__init__(parent)
        self._values = list(values)
        self._names = dict(names or {})
        self._cur = ""
        self._over = -1
        self._x = None
        self._run = None
        self.setFixedHeight(30)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFont(font(12, QFont.Weight.DemiBold))

    def values(self):
        return list(self._values)

    def set_names(self, names):
        if names != self._names:
            self._names = dict(names)
            self.setFixedWidth(self.sizeHint().width())
            self.update()

    def drop(self, v):
        if v in self._values and v != self._cur:
            self._values.remove(v)
            self.setFixedWidth(self.sizeHint().width())
            self.update()

    def currentText(self):
        return self._cur

    def setCurrentText(self, v):
        v = str(v)
        if v and v not in self._values:
            self._values.append(v)
            self.updateGeometry()
        if v == self._cur:
            return
        was, self._cur = self._slot(self._cur), v
        now = self._slot(v)
        self.setFixedWidth(self.sizeHint().width())
        if was and now and self.isVisible() and ms(1):
            run = self._run = QVariantAnimation(self)
            run.setDuration(160)
            run.setEasingCurve(QEasingCurve.Type.OutCubic)
            run.setStartValue(was)
            run.setEndValue(now)
            run.valueChanged.connect(self._slide)
            run.finished.connect(lambda: self._slide(None))
            run.start()
        self.update()
        self.currentTextChanged.emit(v)

    def _slide(self, r):
        self._x = r
        self.update()

    def _name(self, v):
        return self._names.get(v, v)

    def _slots(self):
        fm, x, out = self.fontMetrics(), 2.0, []
        for v in self._values:
            w = fm.horizontalAdvance(self._name(v)) + 24
            out.append(QRectF(x, 2, w, self.height() - 4))
            x += w
        return out

    def _slot(self, v):
        return self._slots()[self._values.index(v)] if v in self._values else None

    def sizeHint(self):
        s = self._slots()
        return QSize(int(s[-1].right() + 2) if s else 20, 30)

    minimumSizeHint = sizeHint

    def mouseMoveEvent(self, ev):
        over = next((i for i, r in enumerate(self._slots())
                     if r.contains(ev.position())), -1)
        if over != self._over:
            self._over = over
            self.update()

    def leaveEvent(self, ev):
        self._over = -1
        self.update()

    def mousePressEvent(self, ev):
        for v, r in zip(list(self._values), self._slots()):
            if r.contains(ev.position()):
                self.setCurrentText(v)

    def keyPressEvent(self, ev):
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(ev.key())
        if step and self._values:
            i = self._values.index(self._cur) if self._cur in self._values else 0
            self.setCurrentText(self._values[max(0, min(len(self._values) - 1, i + step))])
            return
        super().keyPressEvent(ev)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(ACC) if self.hasFocus() else QColor(LINE2))
        p.setBrush(QColor(PANEL))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 8, 8)
        lit = self._x or self._slot(self._cur)
        if lit is not None:
            p.setPen(QColor(LINE3))
            p.setBrush(QColor("#22343a"))
            p.drawRoundedRect(lit.adjusted(0.5, 0.5, -0.5, -0.5), 6.5, 6.5)
        for i, (v, r) in enumerate(zip(self._values, self._slots())):
            p.setPen(QColor(INK if v == self._cur or i == self._over else INK2))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self._name(v))
        p.end()


class Notice(QFrame):
    gone = pyqtSignal()
    SECS = 7.0

    def __init__(self, host, undo=""):
        super().__init__(host)
        self._host = host
        self.setObjectName("notice")
        self.setStyleSheet(f"#notice {{ background:#17262b; border:1px solid {LINE3}; "
                           f"border-radius:11px; }}")
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 0, 7, 0)
        h.setSpacing(14)
        self.setFixedHeight(44)
        self.text = label("", 13, INK, 500)
        h.addWidget(self.text)
        self.undo = button(undo, "quiet", px=30)
        self.undo.setStyleSheet(self.undo.styleSheet()
                                + f"QPushButton {{ color:{ACC}; }} QPushButton:hover {{ color:#f6dba6; }}")
        self.undo.clicked.connect(self._undo)
        h.addWidget(self.undo)
        self._back = None
        self._left = 1.0
        self._clock = QVariantAnimation(self)
        self._clock.setStartValue(1.0)
        self._clock.setEndValue(0.0)
        self._clock.valueChanged.connect(self._tick)
        self._clock.finished.connect(self._over)
        self._move = QPropertyAnimation(self, b"pos", self)
        self._move.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._out = False
        self._move.finished.connect(lambda: self.hide() if self._out else None)
        host.installEventFilter(self)
        self.hide()

    def say(self, text, back=None, secs=None):
        self._back = back
        self.text.setText(text)
        self.undo.setVisible(back is not None)
        self.layout().setContentsMargins(16, 0, 7 if back is not None else 16, 0)
        self.adjustSize()
        shown = self.isVisible() and not self._out
        self._out = False
        self._place()
        if not shown:
            self._slide(from_below=True)
        self._clock.stop()
        self._clock.setDuration(int((secs or self.SECS) * 1000))
        self._clock.start()

    def _place(self):
        h = self._host
        self.setMaximumWidth(max(200, h.width() - 32))
        self.adjustSize()
        self._home = ((h.width() - self.width()) // 2, h.height() - self.height() - 22)
        if self._move.state() != QPropertyAnimation.State.Running:
            self.move(*self._home)

    def _slide(self, from_below):
        from PyQt6.QtCore import QPoint
        home, below = QPoint(*self._home), QPoint(self._home[0], self._host.height() + 4)
        self._move.stop()
        self._move.setDuration(ms(200))
        self._move.setStartValue(below if from_below else self.pos())
        self._move.setEndValue(home if from_below else below)
        self.show()
        self.raise_()
        self._move.start()

    def _tick(self, v):
        self._left = v
        self.update(0, self.height() - 4, self.width(), 4)

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if self._back is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACC))
        p.setOpacity(0.75)
        p.drawRoundedRect(QRectF(12, self.height() - 3, (self.width() - 24) * self._left, 1.6),
                          0.8, 0.8)
        p.end()

    def _leave(self):
        self._clock.stop()
        self._out = True
        self._slide(from_below=False)

    def _over(self):
        if self._out:
            return
        self._back = None
        self._leave()
        self.gone.emit()

    def _undo(self):
        back, self._back = self._back, None
        self._leave()
        if back is not None:
            back()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Resize and not sip.isdeleted(self) and self.isVisible():
            self._place()
        return False
