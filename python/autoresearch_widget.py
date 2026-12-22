
import datetime
import shlex
import time

from PyQt6.QtCore import QDate, QPointF, QRectF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QSyntaxHighlighter,
    QTextCharFormat,
)
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QFileDialog, QFormLayout,
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter,
    QStackedWidget, QStyle, QStyledItemDelegate, QTabWidget, QToolTip, QVBoxLayout, QWidget,
)

from hoplita_i18n import t

TICK_MS = 5000
TICK_RUNNING_MS = 2000
MEMBERS_EVERY = 4

_BG = "#0b1214"
_PANEL = "#070c0d"
_RAISED = "#0b1214"
_LINE = "#0e171a"
_LINE_STRONG = "#1d2f36"
_INK = "#e9efee"
_INK_STRONG = "#f8fafc"
_INK_SOFT = "#d3dcdb"
_OK = "#10b981"
_OK_SOFT = "#6ee7b7"
_WARN = "#f59e0b"
_BAD = "#f87171"
_DIM = "#8a9898"
_MONO = "'JetBrains Mono','DejaVu Sans Mono','Menlo','Consolas',monospace"

_CHIP = ("QPushButton { background:#0e171a; color:#e9efee; "
         "border:1px solid #1d2f36; border-radius:8px; padding:6px 14px; "
         "font-size:12px; font-weight:600; }"
         "QPushButton:hover { background:#1d2f36; color:#f8fafc; }"
         "QPushButton:disabled { background:#070c0d; color:#8a9898; }")
_CHIP_GO = ("QPushButton { background:#064e3b; color:#d1fae5; "
            "border:1px solid #047857; border-radius:8px; padding:6px 16px; "
            "font-size:12px; font-weight:700; }"
            "QPushButton:hover { background:#047857; color:#ecfdf5; }"
            "QPushButton:disabled { background:#070c0d; color:#8a9898; border-color:#0e171a; }")
_CHIP_DANGER = ("QPushButton { background:#3f1d1d; color:#fecaca; "
                "border:1px solid #7f1d1d; border-radius:8px; padding:6px 14px; "
                "font-size:12px; font-weight:600; }"
                "QPushButton:hover { background:#7f1d1d; color:#fee2e2; }"
                "QPushButton:disabled { background:#070c0d; color:#8a9898; }")
_LINK = ("QPushButton { background:transparent; color:#a9b6b5; border:none; "
         "padding:4px 2px; font-size:12px; font-weight:600; text-align:left; }"
         "QPushButton:hover { color:#f8fafc; }")
_TABS = ("QTabWidget::pane { border:none; background:transparent; top:0px; }"
         "QTabBar::tab { background:transparent; color:#a9b6b5; "
         "padding:10px 16px; font-weight:600; font-size:13px; "
         "border:none; border-bottom:2px solid transparent; }"
         "QTabBar::tab:selected { color:#f8fafc; border-bottom:2px solid #eecb88; }"
         "QTabBar::tab:hover { color:#f1f5f9; }")
_SUBTABS = ("QTabWidget::pane { border:1px solid #0e171a; border-radius:8px; "
            "background:#070c0d; top:-1px; }"
            "QTabBar::tab { background:transparent; color:#a9b6b5; padding:6px 12px; "
            "font-size:12px; font-weight:600; border:none; "
            "border-bottom:2px solid transparent; }"
            "QTabBar::tab:selected { color:#f8fafc; border-bottom:2px solid #eecb88; }"
            "QTabBar::tab:hover { color:#f1f5f9; }")
_SCROLL = ("QScrollBar:vertical { background:transparent; width:8px; margin:0; }"
           "QScrollBar::handle:vertical { background:#1d2f36; border-radius:4px; min-height:28px; }"
           "QScrollBar::handle:vertical:hover { background:#2a4049; }"
           "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; border:none; }"
           "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent; }"
           "QScrollBar:horizontal { background:transparent; height:8px; margin:0; }"
           "QScrollBar::handle:horizontal { background:#1d2f36; border-radius:4px; min-width:28px; }"
           "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width:0; border:none; }")
_LIST = ("QListWidget { background:#070c0d; border:1px solid #0e171a; border-radius:8px; "
         "outline:none; color:#e9efee; font-size:13px; }"
         "QListWidget::item { padding:7px 9px; border-bottom:1px solid #131f23; }"
         "QListWidget::item:selected { background:#1d2f36; color:#f8fafc; }"
         "QListWidget::item:hover:!selected { background:#0e171a; }" + _SCROLL)
_FIELD = ("QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QDateEdit { "
          "background:#070c0d; color:#f1f5f9; border:1px solid #1d2f36; "
          "border-radius:8px; padding:5px 8px; font-size:13px; }"
          "QLineEdit:focus, QPlainTextEdit:focus { border-color:#10b981; }"
          "QComboBox { combobox-popup:0; }"
          "QComboBox QAbstractItemView { background:#0e171a; color:#f1f5f9; "
          "border:1px solid #1d2f36; outline:none; "
          "selection-background-color:#1d2f36; selection-color:#f8fafc; padding:3px; }"
          "QComboBox QAbstractItemView::item { min-height:26px; padding:0 8px; }"
          "QCheckBox { color:#f1f5f9; font-size:13px; }"
          "QCheckBox::indicator { width:15px; height:15px; border:1px solid #2a4049; "
          "border-radius:4px; background:#070c0d; }"
          "QCheckBox::indicator:checked { background:#10b981; border-color:#10b981; }")
_CARD = ("QFrame#{name} {{ background:#070c0d; border:1px solid #0e171a; "
         "border-radius:8px; }}")


def _list():
    lst = QListWidget()
    lst.setStyleSheet(_LIST)
    lst.setWordWrap(True)
    lst.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return lst


class _Http(QThread):
    done = pyqtSignal(object)

    def __init__(self, method, url, data, timeout):
        super().__init__()
        self.method, self.url, self.data, self.timeout = method, url, data, timeout

    def run(self):
        try:
            import requests
            if self.method == "GET":
                r = requests.get(self.url, params=self.data or {}, timeout=self.timeout)
            else:
                r = requests.post(self.url, json=self.data or {}, timeout=self.timeout)
            try:
                out = r.json()
            except ValueError:
                out = {"error": f"HTTP {r.status_code}"}
            if r.status_code != 200 and isinstance(out, dict) and "error" not in out:
                out = {"error": str(out.get("detail") or f"HTTP {r.status_code}")}
            self.done.emit(out)
        except Exception as e:
            self.done.emit({"error": str(e)})


def _label(text="", size=12.5, bold=False, color=_INK, wrap=True):
    lb = QLabel(text)
    lb.setWordWrap(wrap)
    lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lb.setStyleSheet(f"QLabel {{ color:{color}; font-size:{size}px; "
                     f"font-weight:{'700' if bold else '400'}; background:transparent; }}")
    return lb


def _button(text, slot, css=_CHIP):
    b = QPushButton(text)
    b.setStyleSheet(css)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(slot)
    return b


def _section(text):
    return _label(text, 12, True, _INK_SOFT)


def _card(name):
    f = QFrame()
    f.setObjectName(name)
    f.setStyleSheet(_CARD.format(name=name))
    return f


def _when(ts):
    try:
        return datetime.datetime.fromtimestamp(float(ts)).strftime("%d/%m %H:%M")
    except Exception:
        return ""


def _stands(a):
    return (a.get("stands") or a.get("status") == "keep") and isinstance(a.get("value"), (int, float))


def _gain(v):
    try:
        return f"{float(v):+.2f}%"
    except Exception:
        return ""


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "—"
    a = abs(v)
    if a >= 1000:
        s = f"{v:,.0f}"
    elif a >= 100:
        s = f"{v:.0f}"
    elif a >= 10:
        s = f"{v:.1f}"
    elif a == 0:
        s = "0"
    else:
        s = f"{v:.3g}"
    if "." in s and "e" not in s:
        s = s.rstrip("0").rstrip(".")
    return s


def _dur(s):
    try:
        s = float(s)
    except (TypeError, ValueError):
        return ""
    if s < 1:
        return "<1 s"
    if s < 60:
        return f"{s:.0f} s"
    if s < 3600:
        return f"{int(s // 60)}:{int(s % 60):02d} min"
    return f"{int(s // 3600)} h {int(s % 3600 // 60):02d} min"


def _tokens(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def _metric(m):
    m = m or {}
    word = t("ar.dir_" + (m.get("direction") or "max"))
    unit = f" ({m['unit']})" if m.get("unit") else ""
    return f"{m.get('name') or '?'}{unit}, {word}"


def _status_word(s):
    word = t("ar.st_" + str(s).replace(" ", "_"))
    return str(s) if word.startswith("ar.st_") else word


_MARK = {"keep": "✓", "discard": "·", "refused": "⊘", "crash": "✕", "verify": "↻"}
_MARK_COLOR = {"keep": _OK, "discard": "#a9b6b5", "refused": _WARN, "crash": _BAD,
               "verify": "#93c5fd"}


def _scroll(inner):
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setFrameShape(QFrame.Shape.NoFrame)
    sc.setStyleSheet("QScrollArea { background:transparent; border:none; }" + _SCROLL)
    inner.setObjectName("arScrollInner")
    inner.setStyleSheet("QWidget#arScrollInner { background:transparent; }")
    sc.setWidget(inner)
    return sc


def _mono_box(height=None):
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    box.setStyleSheet(f"QPlainTextEdit {{ background:{_PANEL}; color:{_INK}; border:none; "
                      f"font-family:{_MONO}; font-size:12px; padding:8px; }}" + _SCROLL)
    if height:
        box.setMinimumHeight(height)
    return box


class _DiffColors(QSyntaxHighlighter):

    def __init__(self, doc):
        super().__init__(doc)
        self._f = {}
        for k, col in (("+", "#86efac"), ("-", "#fca5a5"), ("@", "#93c5fd"), ("h", _DIM)):
            f = QTextCharFormat()
            f.setForeground(QColor(col))
            self._f[k] = f

    def highlightBlock(self, text):
        if text.startswith(("diff ", "index ", "+++", "---", "new file", "deleted file")):
            k = "h"
        elif text.startswith("@@"):
            k = "@"
        elif text.startswith("+"):
            k = "+"
        elif text.startswith("-"):
            k = "-"
        else:
            return
        self.setFormat(0, len(text), self._f[k])


class _Curve(QWidget):
    picked = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(210)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._pts = []
        self._start = None
        self._dir = "max"
        self._unit = ""
        self._sel = None
        self._hit = []

    def set_data(self, attempts, start, direction, unit, selected=None):
        self._pts = [a for a in attempts if a.get("status") != "verify" or a.get("stands")]
        self._start = start
        self._dir = direction or "max"
        self._unit = unit or ""
        self._sel = selected
        self.update()

    def select(self, aid):
        self._sel = aid
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(_LINE), 1))
        p.setBrush(QColor(_PANEL))
        p.drawRoundedRect(r, 10, 10)
        self._hit = []
        vals = [a["value"] for a in self._pts if isinstance(a.get("value"), (int, float))]
        if self._start is not None:
            vals.append(self._start)
        small = QFont(self.font())
        small.setPointSizeF(max(7.5, small.pointSizeF() * 0.85))
        p.setFont(small)
        if not self._pts:
            p.setPen(QColor(_INK_SOFT))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, t("ar.curve_empty"))
            return
        left, right, top, bottom = r.left() + 52, r.right() - 16, r.top() + 16, r.bottom() - 30
        lo, hi = (min(vals), max(vals)) if vals else (0.0, 1.0)
        if hi == lo:
            pad = abs(hi) * 0.1 or 1.0
            lo, hi = lo - pad, hi + pad
        else:
            pad = (hi - lo) * 0.1
            lo, hi = lo - pad, hi + pad
        n = len(self._pts)

        def X(i):
            return left + (right - left) * (i / max(1, n - 1) if n > 1 else 0.5)

        def Y(v):
            return bottom - (bottom - top) * (v - lo) / (hi - lo)

        p.setPen(QPen(QColor("#131f23"), 1))
        for k in range(3):
            v = lo + (hi - lo) * (0.1 + 0.4 * k)
            y = Y(v)
            p.drawLine(QPointF(left, y), QPointF(right, y))
        p.setPen(QColor(_DIM))
        for k in range(3):
            v = lo + (hi - lo) * (0.1 + 0.4 * k)
            p.drawText(QRectF(r.left() + 4, Y(v) - 8, 44, 16),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, _num(v))
        p.drawText(QRectF(left, bottom + 8, right - left, 16), Qt.AlignmentFlag.AlignRight,
                   t("ar.curve_x", n=n))
        if self._start is not None:
            pen = QPen(QColor("#2a4049"), 1.2, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.drawLine(QPointF(left, Y(self._start)), QPointF(right, Y(self._start)))
            p.setPen(QColor(_DIM))
            p.drawText(QRectF(left + 4, Y(self._start) - 18, 200, 16),
                       Qt.AlignmentFlag.AlignLeft, t("ar.curve_start"))
        best = self._start
        path = QPainterPath()
        started = False
        for i, a in enumerate(self._pts):
            v = a.get("value")
            if _stands(a):
                best = v
            if best is None:
                continue
            if not started:
                path.moveTo(X(i), Y(best))
                started = True
            else:
                path.lineTo(X(i), path.currentPosition().y())
                path.lineTo(X(i), Y(best))
        if started:
            p.setPen(QPen(QColor(_OK), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        for i, a in enumerate(self._pts):
            v = a.get("value")
            st = a.get("status")
            x = X(i)
            if isinstance(v, (int, float)):
                y = Y(v)
                rad = 5.0 if _stands(a) else 3.2
                col = QColor(_OK if _stands(a) else "#8a9898")
                p.setPen(QPen(QColor(_PANEL), 1.5))
                p.setBrush(col)
                p.drawEllipse(QPointF(x, y), rad, rad)
            else:
                y = bottom + 2
                p.setPen(QPen(QColor(_BAD if st == "crash" else _WARN), 1.6))
                p.drawLine(QPointF(x, y - 5), QPointF(x, y + 1))
            if a.get("id") == self._sel:
                p.setPen(QPen(QColor(_INK_STRONG), 1.6))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QPointF(x, y), 8, 8)
            self._hit.append((x, y, a))

    def _near(self, pos):
        best, dist = None, 12.0 ** 2
        for x, y, a in self._hit:
            d = (x - pos.x()) ** 2 + (y - pos.y()) ** 2
            if d < dist:
                best, dist = a, d
        return best

    def mouseMoveEvent(self, e):
        a = self._near(e.position())
        if a:
            QToolTip.showText(e.globalPosition().toPoint(),
                              f"{t('ar.attempt_n', n=self._pts.index(a) + 1)} · "
                              f"{_status_word(a.get('status'))}"
                              + (f" · {_num(a.get('value'))} {self._unit}".rstrip()
                                 if a.get("value") is not None else "")
                              + (f"\n{a.get('description')}" if a.get("description") else ""),
                              self)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            QToolTip.hideText()
            self.unsetCursor()

    def mousePressEvent(self, e):
        a = self._near(e.position())
        if a and a.get("id") is not None:
            self.picked.emit(int(a["id"]))


class _Samples(QWidget):

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(96)
        self._s = []
        self._c = []

    def set_data(self, standard, candidate):
        self._s = [float(x) for x in standard or []]
        self._c = [float(x) for x in candidate or []]
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        if not (self._s and self._c):
            p.setPen(QColor(_INK_SOFT))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, t("ar.samples_none"))
            return
        allv = self._s + self._c
        lo, hi = min(allv), max(allv)
        if hi == lo:
            lo, hi = lo - (abs(lo) * 0.05 or 1), hi + (abs(hi) * 0.05 or 1)
        fm = p.fontMetrics()
        lab = max(fm.horizontalAdvance(t("ar.side_before")), fm.horizontalAdvance(t("ar.side_after"))) + 16
        left, right = r.left() + lab, r.right() - 60

        def X(v):
            return left + (right - left) * (v - lo) / (hi - lo)
        for row, (name, xs, col) in enumerate(((t("ar.side_before"), self._s, "#a9b6b5"),
                                               (t("ar.side_after"), self._c, _OK))):
            y = r.top() + 26 + row * 40
            p.setPen(QColor(_INK_SOFT))
            p.drawText(QRectF(r.left(), y - 9, lab - 10, 18),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, name)
            p.setPen(QPen(QColor("#0e171a"), 1))
            p.drawLine(QPointF(left, y), QPointF(right, y))
            p.setPen(Qt.PenStyle.NoPen)
            c = QColor(col)
            c.setAlpha(170)
            p.setBrush(c)
            for v in xs:
                p.drawEllipse(QPointF(X(v), y), 3.6, 3.6)
            m = sum(xs) / len(xs)
            p.setPen(QPen(QColor(_INK_STRONG), 2))
            p.drawLine(QPointF(X(m), y - 9), QPointF(X(m), y + 9))
            p.setPen(QColor(_INK))
            p.drawText(QRectF(right + 8, y - 9, 56, 18),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, _num(m))


_BLUE = "#60a5fa"
_DOOR_COLOR = {"mine": _OK, "network": _BLUE}


class _LoopArt(QWidget):

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._step)

    def showEvent(self, e):
        self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def _step(self):
        self._phase = (self._phase + 0.006) % 1.0
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        steps = [(t("ar.loop_1"), _BLUE), (t("ar.loop_2"), "#c084fc"), (t("ar.loop_3"), _OK)]
        bw, bh = min(230, (w - 80) / 3), 62
        gap = (w - 3 * bw) / 4
        y = 26
        boxes = [QRectF(gap + i * (bw + gap), y, bw, bh) for i in range(3)]
        path = QPainterPath()
        path.moveTo(boxes[0].right(), y + bh / 2)
        path.lineTo(boxes[1].left(), y + bh / 2)
        path.moveTo(boxes[1].right(), y + bh / 2)
        path.lineTo(boxes[2].left(), y + bh / 2)
        ring = QPainterPath()
        ring.moveTo(boxes[2].center().x(), y + bh)
        ring.cubicTo(boxes[2].center().x(), y + bh + 70, boxes[0].center().x(), y + bh + 70,
                     boxes[0].center().x(), y + bh)
        p.setPen(QPen(QColor(_LINE_STRONG), 2))
        p.drawPath(path)
        p.setPen(QPen(QColor(_LINE_STRONG), 2, Qt.PenStyle.DashLine))
        p.drawPath(ring)
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(QColor(_INK_SOFT))
        p.drawText(QRectF(0, y + bh + 60, w, 20), Qt.AlignmentFlag.AlignHCenter, t("ar.loop_again"))
        for (text, col), r in zip(steps, boxes):
            p.setPen(QPen(QColor(col), 1.5))
            p.setBrush(QColor(_RAISED))
            p.drawRoundedRect(r, 12, 12)
            f.setPixelSize(13)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(_INK_STRONG))
            p.drawText(r.adjusted(10, 4, -10, -4),
                       Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)
        ph = self._phase
        if ph < 0.6:
            x = boxes[0].center().x() + (boxes[2].center().x() - boxes[0].center().x()) * ph / 0.6
            pt = QPointF(x, y - 9)
            col = steps[min(2, int(ph / 0.2))][1]
        else:
            pt = ring.pointAtPercent((ph - 0.6) / 0.4)
            col = _INK_SOFT
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(col))
        p.drawEllipse(pt, 5, 5)
        p.end()


class _Door(QFrame):
    clicked = pyqtSignal()

    def __init__(self, door):
        super().__init__()
        self.setObjectName("arDoor")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        col = _DOOR_COLOR[door]
        self.setStyleSheet(f"QFrame#arDoor {{ background:{_PANEL}; border:1px solid {_LINE_STRONG}; "
                           f"border-radius:12px; }}"
                           f"QFrame#arDoor:hover {{ border-color:{col}; background:#0e171a; }}"
                           f"QFrame#arDoor:disabled {{ border-color:{_LINE}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 16, 20, 18)
        lay.setSpacing(6)
        self.title = _label(t("ar.door_" + door), 16, True, _INK_STRONG)
        self.note = _label(t("ar.door_" + door + "_text"), 12.5, color=_INK_SOFT)
        for lb in (self.title, self.note):
            lb.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
            lay.addWidget(lb)
        lay.addStretch(1)
        self.setMinimumHeight(112)

    def mouseReleaseEvent(self, e):
        if self.isEnabled() and e.button() == Qt.MouseButton.LeftButton \
                and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)

    def click(self):
        if self.isEnabled():
            self.clicked.emit()


class _StoryDelegate(QStyledItemDelegate):
    H = 84

    def sizeHint(self, option, index):
        return QSize(260, self.H)

    def paint(self, p, option, index):
        c = index.data(Qt.ItemDataRole.UserRole + 1) or {}
        r = QRectF(option.rect).adjusted(3, 3, -3, -3)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        door = "mine" if c.get("solo") else "network"
        p.setPen(QPen(QColor(_DOOR_COLOR[door] if sel else _LINE), 1.2))
        p.setBrush(QColor("#131f23" if sel else ("#0e171a" if hover else _PANEL)))
        p.drawRoundedRect(r, 10, 10)
        dot = QRectF(r.left() + 12, r.top() + 14, 30, 30)
        p.setPen(Qt.PenStyle.NoPen)
        col = QColor(_DOOR_COLOR[door])
        col.setAlpha(40)
        p.setBrush(col)
        p.drawEllipse(dot)
        f = QFont(option.font)
        f.setPixelSize(15)
        p.setFont(f)
        p.setPen(QColor(_INK_STRONG))
        p.drawText(dot, Qt.AlignmentFlag.AlignCenter, "🏠" if door == "mine" else "🌐")
        st = c.get("story") or {}
        right = 104
        f.setPixelSize(13)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(_INK_STRONG))
        tx = r.left() + 52
        tw = r.width() - 52 - right
        title = p.fontMetrics().elidedText(c.get("objective") or "", Qt.TextElideMode.ElideRight,
                                           int(tw))
        p.drawText(QRectF(tx, r.top() + 10, tw, 20), Qt.AlignmentFlag.AlignLeft, title)
        f.setBold(False)
        f.setPixelSize(11)
        p.setFont(f)
        running = c.get("loop") == "running"
        p.setPen(QColor(_OK_SOFT if running else _INK_SOFT))
        p.drawText(QRectF(tx, r.top() + 32, tw, 18), Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(_story_line(c), Qt.TextElideMode.ElideRight, int(tw)))
        p.setPen(QColor(_DIM))
        p.drawText(QRectF(tx, r.top() + 50, tw, 18), Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(_how_judged_short(c), Qt.TextElideMode.ElideRight,
                                              int(tw)))
        g = st.get("gain_pct")
        f.setPixelSize(17)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(_OK if g else _DIM))
        p.drawText(QRectF(r.right() - right, r.top() + 8, right - 12, 24),
                   Qt.AlignmentFlag.AlignRight, _gain_short(g) if g else "—")
        spark = [v for v in (st.get("spark") or []) if isinstance(v, (int, float))]
        if len(spark) > 1:
            box = QRectF(r.right() - right + 6, r.top() + 40, right - 18, 30)
            lo, hi = min(spark), max(spark)
            span = (hi - lo) or 1.0
            up = (c.get("metric") or {}).get("direction") != "min"
            path = QPainterPath()
            for n, v in enumerate(spark):
                x = box.left() + box.width() * n / (len(spark) - 1)
                fr = (v - lo) / span
                y = box.bottom() - box.height() * (fr if up else 1 - fr)
                if n == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            p.setPen(QPen(QColor(_OK if g else _DIM), 1.6))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.restore()


def _gain_short(g):
    try:
        return f"{float(g):+.1f} %".replace("+", "+ ")
    except (TypeError, ValueError):
        return ""


def _story_line(c):
    st = c.get("story") or {}
    n, k = _count(st.get("attempts", 0), "ar.n_tries_one", "ar.n_tries_many"), \
        _count(st.get("kept", 0), "ar.n_better_one", "ar.n_better_many")
    if c.get("finished"):
        return t("ar.story_finished", n=n, k=k)
    if c.get("loop") == "running":
        ph = c.get("phase") or "starting"
        word = t("ar.phase_" + ph)
        return "● " + t("ar.story_running", n=st.get("attempts", 0) + 1,
                        p=word if not word.startswith("ar.") else ph)
    if not st.get("attempts"):
        return t("ar.story_new")
    return t("ar.story_paused", n=n, k=k, w=_when(st.get("last_ts")))


def _count(n, one, many):
    n = int(n or 0)
    return t(one if n == 1 else many, n=n)


def _how_judged_short(c):
    m = c.get("metric") or {}
    if c.get("judged"):
        return t("ar.story_judged")
    return _metric(m)


def _alias(combo):
    return combo.currentData() or combo.currentText() or "base"


def _pick(combo, alias):
    i = combo.findData(alias) if alias else -1
    if i >= 0:
        combo.setCurrentIndex(i)


def _how_told(c):
    m = c.get("metric") or {}
    j = c.get("judge") or {}
    if j and j.get("use", "metric") == "metric":
        return t("ar.how_judged", m=j.get("model", ""), c=j.get("criteria", ""))
    line = t("ar.how_measured", m=_metric(m))
    if j:
        line += " " + t("ar.how_guarded", m=j.get("model", ""), c=j.get("criteria", ""))
    return line


class _Chat(QScrollArea):

    def __init__(self, min_h=220):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMinimumHeight(min_h)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea { background:transparent; border:none; }" + _SCROLL)
        inner = QWidget()
        inner.setObjectName("arChatInner")
        inner.setStyleSheet("QWidget#arChatInner { background:transparent; }")
        self._lay = QVBoxLayout(inner)
        self._lay.setContentsMargins(2, 4, 8, 4)
        self._lay.setSpacing(8)
        self._lay.addStretch(1)
        self.setWidget(inner)
        self._wait = None
        self.bubbles = []

    def add(self, role, text):
        lb = QLabel(text)
        lb.setWordWrap(True)
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lb.setMaximumWidth(620)
        want = lb.fontMetrics().horizontalAdvance(text.split("\n")[0] if text else "") + 34
        room = max(160, int(self.viewport().width() * 0.86))
        lb.setMinimumWidth(min(max(want, 60), 480, room))
        lb.setMaximumWidth(min(620, room))
        css = {"person": (f"background:#1d2f36; color:{_INK_STRONG}; border-radius:12px; "
                          "padding:9px 13px;"),
               "model": (f"background:{_RAISED}; color:{_INK_STRONG}; border:1px solid {_LINE}; "
                         "border-radius:12px; padding:9px 13px;"),
               "note": (f"background:transparent; color:{_INK_SOFT}; border:1px dashed "
                        f"{_LINE_STRONG}; border-radius:8px; padding:7px 11px;")}[role]
        lb.setStyleSheet(f"QLabel {{ {css} font-size:13px; }}")
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if role == "person":
            row.addStretch(1)
            row.addWidget(lb)
        elif role == "note":
            row.addWidget(lb, 1)
        else:
            row.addWidget(lb)
            row.addStretch(1)
        holder = QWidget()
        holder.setLayout(row)
        holder.setStyleSheet("background:transparent;")
        self._lay.insertWidget(self._lay.count() - 1, holder)
        self.bubbles.append((role, text, holder))
        QTimer.singleShot(30, lambda: self.verticalScrollBar().setValue(
            self.verticalScrollBar().maximum()))
        return lb

    def waiting(self, on, text=""):
        if self._wait is not None:
            self._wait.parent().deleteLater() if self._wait.parent() else None
            self.bubbles = [b for b in self.bubbles if b[0] != "wait"]
            self._wait = None
        if on:
            self._wait = self.add("model", text)
            self._wait.setStyleSheet(f"QLabel {{ background:transparent; color:{_INK_SOFT}; "
                                     f"border:1px solid {_LINE}; border-radius:12px; "
                                     "padding:9px 13px; font-size:13px; font-style:italic; }")
            self.bubbles[-1] = ("wait",) + self.bubbles[-1][1:]

    def clear(self):
        while self._lay.count() > 1:
            it = self._lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.bubbles = []
        self._wait = None

    def texts(self):
        return [(r, tx) for r, tx, _h in self.bubbles if r != "wait"]


class AutoresearchWidget(QWidget):

    def __init__(self, url_fn, models_fn=None):
        super().__init__()
        self._url_fn = url_fn
        self._models_fn = models_fn or (lambda: [])
        self._workers = []
        self._cards = []
        self._me = ""
        self._key = None
        self._detail = None
        self._att_id = None
        self._att_auto = True
        self._peek_key = None
        self._ticks = 0
        self._live = None
        self._talk = []
        self._door = "mine"
        self._tried_ok = False
        self._asked = {}
        self._where = ""
        self._where_models = []
        self._gen = 0
        self.setStyleSheet(_FIELD)
        self._build()
        self._auto = QTimer(self)
        self._auto.setInterval(TICK_MS)
        self._auto.timeout.connect(self._tick)
        self._auto.start()
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._paint_live)
        self._clock.start()
        QTimer.singleShot(0, self.refresh)


    def _base(self):
        base = self._url_fn().rstrip('/')
        return f"{base}/child/{self._where}" if self._where else base

    def _req(self, method, path, data, cb, timeout=60, here=False):
        base = self._url_fn().rstrip('/') if here else self._base()
        gen = self._gen
        w = _Http(method, f"{base}/ar/{path}", data,
                  timeout if here or not self._where else max(timeout, 120))
        w.done.connect(lambda d, cb=cb: cb(d) if gen == self._gen or here else None)
        w.done.connect(lambda *_: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()
        return w

    @staticmethod
    def _say(lb, text, kind="ok"):
        color = {"ok": _OK, "warn": _WARN, "bad": _BAD, "plain": _INK}[kind]
        lb.setStyleSheet(f"QLabel {{ color:{color}; font-size:13px; background:transparent; }}")
        lb.setText(text)

    def _tick(self):
        if not self.isVisible() or self._workers:
            return
        self._ticks += 1
        self.refresh(members=self._ticks % MEMBERS_EVERY == 0)

    def refresh(self, members=True):
        if members:
            self._req("GET", "children", None, self._got_children, timeout=30, here=True)
        self._req("GET", "cards", None, self._got_cards, timeout=30)
        if self._key:
            self._req("GET", "card", {"key": self._key, "last": 60}, self._got_detail, timeout=30)
            if members and self._is_mine(self._key):
                self._req("GET", "members", {"key": self._key}, self._got_members, timeout=30)

    def _is_mine(self, key):
        return any(c["key"] == key and c.get("mine") and not c.get("solo") for c in self._cards)


    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(6)
        head = QLabel(f"<span style='font-size:16px; font-weight:700; color:{_INK_STRONG}'>"
                      f"{t('ar.title')}</span>&nbsp;&nbsp;<span style='color:{_INK_SOFT}'>"
                      f"{t('ar.subtitle')}</span>")
        head.setWordWrap(True)
        head.setStyleSheet("QLabel { background:transparent; padding:2px 2px 4px 2px; "
                           "font-size:13px; }")
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(head, 1)
        self.where_label = _label(t("ar.where"), 12, color=_INK_SOFT, wrap=False)
        self.where = QComboBox()
        self.where.setMinimumWidth(200)
        self.where.setToolTip(t("ar.where_tip"))
        self.where.addItem(t("ar.where_here"), "")
        self.where.currentIndexChanged.connect(self._on_where)
        bar.addWidget(self.where_label)
        bar.addWidget(self.where)
        self.where_label.hide()
        self.where.hide()
        root.addLayout(bar)
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(_TABS)
        root.addWidget(self.tabs, 1)
        self.tabs.addTab(self._build_mine(), t("ar.tab_mine"))
        self.tabs.addTab(self._build_explore(), t("ar.tab_explore"))
        self.tabs.addTab(self._build_publish(), t("ar.tab_publish"))
        self.tabs.currentChanged.connect(self._on_page)

    def _on_page(self, i):
        if i == 1 and not self.ex_list.count():
            self._explore()
        if i == 2:
            self._fill_form_models()


    def _build_welcome(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 18, 0, 0)
        col = QWidget()
        col.setMaximumWidth(900)
        cl = QVBoxLayout(col)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(14)
        cl.addWidget(_label(t("ar.welcome_title"), 22, True, _INK_STRONG))
        cl.addWidget(_label(t("ar.welcome_text"), 13.5, color=_INK_SOFT))
        self.loop_art = _LoopArt()
        cl.addWidget(self.loop_art)
        doors = QHBoxLayout()
        doors.setSpacing(14)
        self.door_mine = self._door_button("mine")
        self.door_net = self._door_button("network")
        doors.addWidget(self.door_mine)
        doors.addWidget(self.door_net)
        cl.addLayout(doors)
        cl.addWidget(_label(t("ar.examples"), 12, True, _INK_SOFT))
        ex = QGridLayout()
        ex.setHorizontalSpacing(8)
        ex.setVerticalSpacing(8)
        self.example_buttons = []
        for n, k in enumerate(("ar.example_1", "ar.example_2", "ar.example_3", "ar.example_4")):
            b = _button(t(k), lambda _=False, k=k: self._start_new("mine", t(k)), _CHIP)
            self.example_buttons.append(b)
            ex.addWidget(b, n // 2, n % 2)
        cl.addLayout(ex)
        cl.addStretch(1)
        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(col, 8)
        h.addStretch(1)
        outer.addLayout(h)
        outer.addStretch(1)
        return _scroll(page)

    def _door_button(self, door):
        b = _Door(door)
        b.clicked.connect(lambda: self._start_new(door))
        return b

    def _start_new(self, door, text=""):
        self._set_door(door)
        self.tabs.setCurrentIndex(2)
        if text:
            self.n_goal.setPlainText(text)
        self.n_goal.setFocus()


    def _build_mine(self):
        self.mine_stack = QStackedWidget()
        self.mine_stack.addWidget(self._build_welcome())
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 10, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(10)
        lay.addWidget(split)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(8)
        self.b_new = _button("＋  " + t("ar.new"), lambda: self._start_new(self._door), _CHIP_GO)
        ll.addWidget(self.b_new)
        self.cards_list = QListWidget()
        self.cards_list.setStyleSheet("QListWidget { background:transparent; border:none; "
                                      "outline:none; }" + _SCROLL)
        self.cards_list.setItemDelegate(_StoryDelegate(self.cards_list))
        self.cards_list.setMouseTracking(True)
        self.cards_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.cards_list.setSpacing(2)
        self.cards_list.currentItemChanged.connect(self._on_card)
        ll.addWidget(self.cards_list, 1)
        self.cards_empty = _label(t("ar.mine_empty"), color=_INK_SOFT)
        ll.addWidget(self.cards_empty)
        split.addWidget(left)

        inner = QWidget()
        d = QVBoxLayout(inner)
        d.setContentsMargins(4, 0, 8, 8)
        d.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(10)
        tl = QVBoxLayout()
        tl.setSpacing(4)
        self.d_door = _label("", 12, True, _OK, wrap=False)
        self.d_title = _label("", 19, True, _INK_STRONG)
        self.d_how = _label("", 12.5, color=_INK_SOFT)
        self.d_meta = _label("", 11.5, color=_DIM)
        tl.addWidget(self.d_door)
        tl.addWidget(self.d_title)
        tl.addWidget(self.d_how)
        tl.addWidget(self.d_meta)
        top.addLayout(tl, 1)
        ctl = QVBoxLayout()
        ctl.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(_label(t("ar.model"), 12, color=_INK_SOFT, wrap=False))
        self.d_model = QComboBox()
        self.d_model.setMinimumWidth(170)
        self.d_model.setToolTip(t("ar.model_tip"))
        row.addWidget(self.d_model)
        self.b_go = _button("▶  " + t("ar.go"), self._go, _CHIP_GO)
        self.b_stop = _button("■  " + t("ar.stop"), self._stop)
        row.addWidget(self.b_go)
        row.addWidget(self.b_stop)
        ctl.addLayout(row)
        self.d_state = _label("", 12.5, True, wrap=False)
        self.d_state.setAlignment(Qt.AlignmentFlag.AlignRight)
        ctl.addWidget(self.d_state)
        top.addLayout(ctl)
        d.addLayout(top)
        self.d_warn = _label("", color=_WARN)
        d.addWidget(self.d_warn)
        self.d_live = _label("", 12.5, color=_OK_SOFT)
        self.d_live.setStyleSheet(f"QLabel {{ color:{_OK_SOFT}; font-size:13px; "
                                  f"background:#0c2a22; border:1px solid #065f46; "
                                  f"border-radius:8px; padding:7px 11px; }}")
        d.addWidget(self.d_live)

        hero = QHBoxLayout()
        hero.setSpacing(12)
        nums = _card("heroNums")
        nl = QVBoxLayout(nums)
        nl.setContentsMargins(18, 14, 18, 14)
        nl.setSpacing(4)
        nl.addWidget(_label(t("ar.hero_label"), 11.5, True, _INK_SOFT))
        self.h_value = QLabel("")
        self.h_value.setTextFormat(Qt.TextFormat.RichText)
        self.h_value.setStyleSheet("QLabel { background:transparent; }")
        nl.addWidget(self.h_value)
        self.h_unit = _label("", 12.5, color=_INK_SOFT)
        nl.addWidget(self.h_unit)
        self.h_gain = _label("", 14, True, _OK)
        nl.addWidget(self.h_gain)
        nl.addStretch(1)
        self.h_counts = _label("", 12, color=_INK_SOFT)
        nl.addWidget(self.h_counts)
        nums.setMinimumWidth(230)
        nums.setMaximumWidth(300)
        hero.addWidget(nums)
        self.curve = _Curve()
        self.curve.picked.connect(self._pick_attempt)
        hero.addWidget(self.curve, 1)
        d.addLayout(hero)

        mid = QHBoxLayout()
        mid.setSpacing(12)
        better = _card("betterCard")
        bl = QVBoxLayout(better)
        bl.setContentsMargins(16, 12, 16, 14)
        bl.setSpacing(8)
        bl.addWidget(_label(t("ar.better_title"), 14, True, _INK_STRONG))
        self.better_list = _list()
        self.better_list.setStyleSheet(_LIST.replace("border:1px solid #0e171a", "border:none"))
        bl.addWidget(self.better_list, 1)
        mid.addWidget(better, 1)
        askc = _card("askAbout")
        ql = QVBoxLayout(askc)
        ql.setContentsMargins(16, 12, 16, 14)
        ql.setSpacing(8)
        ql.addWidget(_label(t("ar.ask_about_title"), 14, True, _INK_STRONG))
        self.q_chat = _Chat(150)
        ql.addWidget(self.q_chat, 1)
        qr = QHBoxLayout()
        qr.setSpacing(8)
        self.q_input = QLineEdit()
        self.q_input.setPlaceholderText(t("ar.ask_about_ph"))
        self.q_input.returnPressed.connect(self._ask)
        qr.addWidget(self.q_input, 1)
        self.b_ask = _button(t("ar.send"), self._ask, _CHIP_GO)
        qr.addWidget(self.b_ask)
        ql.addLayout(qr)
        mid.addWidget(askc, 1)
        midw = QWidget()
        midw.setLayout(mid)
        midw.setMinimumHeight(260)
        d.addWidget(midw)

        acts = QHBoxLayout()
        acts.setSpacing(8)
        self.b_export = _button(t("ar.export"), self._export, _CHIP_GO)
        self.b_export.setToolTip(t("ar.export_tip"))
        self.b_dup = _button(t("ar.duplicate"), self._duplicate)
        self.b_dup.setToolTip(t("ar.duplicate_tip"))
        self.b_leave = _button(t("ar.leave"), self._leave, _CHIP_DANGER)
        acts.addWidget(self.b_export)
        acts.addWidget(self.b_dup)
        acts.addStretch(1)
        acts.addWidget(self.b_leave)
        d.addLayout(acts)
        self.d_say = _label("")
        d.addWidget(self.d_say)

        self.b_inside = _button("▸  " + t("ar.inside"), lambda: self._toggle_inside(), _LINK)
        self.b_inside.setToolTip(t("ar.inside_tip"))
        d.addWidget(self.b_inside)
        self.inside_box = QWidget()
        ib = QVBoxLayout(self.inside_box)
        ib.setContentsMargins(0, 0, 0, 0)
        ib.setSpacing(12)

        att = QSplitter(Qt.Orientation.Horizontal)
        att.setHandleWidth(10)
        al = QWidget()
        all_ = QVBoxLayout(al)
        all_.setContentsMargins(0, 0, 0, 0)
        all_.setSpacing(6)
        all_.addWidget(_section(t("ar.attempts")))
        self.att_list = _list()
        self.att_list.currentItemChanged.connect(self._on_attempt_row)
        all_.addWidget(self.att_list, 1)
        att.addWidget(al)
        ad = QWidget()
        adl = QVBoxLayout(ad)
        adl.setContentsMargins(0, 0, 0, 0)
        adl.setSpacing(6)
        self.a_head = _label("", 13.5, True, _INK_STRONG)
        self.a_desc = _label("", 13, color=_INK_STRONG)
        self.a_facts = _label("", 12, color=_INK_SOFT)
        self.a_why = _label("", 12.5)
        adl.addWidget(self.a_head)
        adl.addWidget(self.a_desc)
        adl.addWidget(self.a_facts)
        adl.addWidget(self.a_why)
        self.a_tabs = QTabWidget()
        self.a_tabs.setStyleSheet(_SUBTABS)
        self.a_diff = _mono_box(200)
        self._diff_colors = _DiffColors(self.a_diff.document())
        self.a_tabs.addTab(self.a_diff, t("ar.a_change"))
        mw = QWidget()
        ml = QVBoxLayout(mw)
        ml.setContentsMargins(10, 10, 10, 10)
        self.a_samples = _Samples()
        ml.addWidget(self.a_samples)
        self.a_rule = _label("", 12.5)
        ml.addWidget(self.a_rule)
        self.a_judged = _label("", 12.5)
        ml.addWidget(self.a_judged)
        ml.addStretch(1)
        self.a_tabs.addTab(mw, t("ar.a_measure"))
        self.a_log = _mono_box(200)
        self.a_tabs.addTab(self.a_log, t("ar.a_evaluator"))
        self.a_model = _mono_box(200)
        self.a_model.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.a_tabs.addTab(self.a_model, t("ar.a_model"))
        adl.addWidget(self.a_tabs, 1)
        self.a_hint = _label(t("ar.a_hint"), color=_INK_SOFT)
        adl.addWidget(self.a_hint)
        att.addWidget(ad)
        att.setStretchFactor(0, 2)
        att.setStretchFactor(1, 3)
        att.setSizes([380, 620])
        att.setMinimumHeight(380)
        ib.addWidget(att, 1)

        net = QHBoxLayout()
        net.setSpacing(8)
        self.b_verify = _button(t("ar.verify"), self._verify)
        self.b_verify.setToolTip(t("ar.verify_tip"))
        self.b_sync = _button(t("ar.sync"), self._sync)
        self.b_sync.setToolTip(t("ar.sync_tip"))
        net.addWidget(self.b_verify)
        net.addWidget(self.b_sync)
        net.addStretch(1)
        ib.addLayout(net)

        ib.addWidget(_section(t("ar.standards")))
        self.std_list = _list()
        ib.addWidget(self.std_list)
        self.claims_head = _section(t("ar.claims"))
        ib.addWidget(self.claims_head)
        self.claims_list = _list()
        ib.addWidget(self.claims_list)

        self.owner_box = QFrame()
        self.owner_box.setObjectName("ownerBox")
        self.owner_box.setStyleSheet("QFrame#ownerBox { background:#070c0d; border:1px solid #0e171a; "
                                     "border-radius:8px; }")
        ob = QVBoxLayout(self.owner_box)
        ob.setContentsMargins(14, 12, 14, 12)
        ob.setSpacing(8)
        ob.addWidget(_section(t("ar.owner_part")))
        self.owner_section = ob.itemAt(0).widget()
        self.members_list = _list()
        self.members_list.setMaximumHeight(110)
        ob.addWidget(self.members_list)
        mrow = QHBoxLayout()
        self.b_allow = _button(t("ar.allow"), lambda: self._decide(True), _CHIP_GO)
        self.b_deny = _button(t("ar.deny"), lambda: self._decide(False))
        mrow.addWidget(self.b_allow)
        mrow.addWidget(self.b_deny)
        mrow.addStretch(1)
        self.finish_note = QLineEdit()
        self.finish_note.setPlaceholderText(t("ar.finish_note"))
        mrow.addWidget(self.finish_note, 1)
        self.b_finish = _button(t("ar.finish"), self._finish, _CHIP_DANGER)
        mrow.addWidget(self.b_finish)
        ob.addLayout(mrow)
        ib.addWidget(self.owner_box)
        self.inside_box.hide()
        d.addWidget(self.inside_box)
        d.addStretch(1)

        self.detail_box = inner
        self.detail_stack = QStackedWidget()
        none = _label(t("ar.pick_card"), 13, color=_INK_SOFT)
        none.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_stack.addWidget(none)
        self.detail_stack.addWidget(_scroll(self.detail_box))
        split.addWidget(self.detail_stack)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        split.setSizes([360, 1000])
        self._show_detail(None)
        self.mine_stack.addWidget(page)
        return self.mine_stack

    def _toggle_inside(self, on=None):
        on = (not self.inside_box.isVisible()) if on is None else on
        self.inside_box.setVisible(on)
        self.b_inside.setText(("▾  " if on else "▸  ") + t("ar.inside"))

    def _got_cards(self, data):
        if not isinstance(data, dict) or data.get("error"):
            self.cards_empty.setText(t("ar.err", e=(data or {}).get("error", "?")))
            self.cards_empty.show()
            self.mine_stack.setCurrentIndex(1)
            return
        self._me = data.get("me") or ""
        self.pub_owner.setText(self._me or t("ar.no_identity"))
        self.door_net.setEnabled(bool(self._me))
        self.door_net.note.setText(t("ar.door_network_text") if self._me
                                   else t("ar.door_network_off"))
        self.n_door_net.setEnabled(bool(self._me))
        self.n_door_net.setToolTip("" if self._me else t("ar.door_network_off"))
        self._cards = data.get("cards") or []
        keys = [c["key"] for c in self._cards]
        self.mine_stack.setCurrentIndex(1 if self._cards else 0)
        self.cards_list.blockSignals(True)
        if [self.cards_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.cards_list.count())] != keys:
            self.cards_list.clear()
            for c in self._cards:
                it = QListWidgetItem()
                it.setData(Qt.ItemDataRole.UserRole, c["key"])
                self.cards_list.addItem(it)
        for i, c in enumerate(self._cards):
            it = self.cards_list.item(i)
            it.setData(Qt.ItemDataRole.UserRole + 1, c)
            it.setText(c.get("objective") or "")
            it.setToolTip(c["key"])
            if c["key"] == self._key:
                self.cards_list.setCurrentItem(it)
        self.cards_list.viewport().update()
        self.cards_list.blockSignals(False)
        self.cards_empty.hide()
        if self._key not in keys:
            self._key = None
            if self._cards:
                self.cards_list.setCurrentRow(0)
                if self._key is None:
                    self._on_card(self.cards_list.currentItem())
            else:
                self._show_detail(None)

    def _choose(self, key):
        self._key = key
        self._paint_asked()
        self._att_id = None
        self._att_auto = True
        self.att_list.clear()
        self._clear_attempt()
        self.refresh()

    def _on_card(self, cur, _prev=None):
        key = cur.data(Qt.ItemDataRole.UserRole) if cur else None
        if key == self._key:
            return
        self._key = key
        self._att_id = None
        self._att_auto = True
        self.members_list.clear()
        self.att_list.clear()
        self.d_say.clear()
        self._clear_attempt()
        self._paint_asked()
        if key:
            self._req("GET", "card", {"key": key, "last": 60}, self._got_detail, timeout=30)
            if self._is_mine(key):
                self._req("GET", "members", {"key": key}, self._got_members, timeout=30)
        else:
            self._show_detail(None)

    def _show_detail(self, d):
        self._detail = d
        self.detail_stack.setCurrentIndex(0 if d is None else 1)

    def _got_detail(self, d):
        if not isinstance(d, dict) or d.get("key") != self._key:
            if isinstance(d, dict) and d.get("error"):
                self._say(self.d_say, t("ar.err", e=d["error"]), "bad")
            return
        self._show_detail(d)
        c = d["card"]
        solo = bool(d.get("solo"))
        ver = c.get("verification") or {}
        k = ver.get("k", 1)
        ev = c.get("evaluator") or {}
        m = c.get("metric") or {}
        self.d_title.setText(c.get("objective", ""))
        door = "mine" if solo else "network"
        self.d_door.setText(t("ar.badge_mine") if solo else
                            t("ar.badge_network", h=c.get("owner", "")))
        self.d_door.setStyleSheet(f"QLabel {{ color:{_DOOR_COLOR[door]}; font-size:12px; "
                                  f"font-weight:700; background:transparent; }}")
        self.d_how.setText(_how_told(c))
        meta = [t("ar.min_gain", p=_num(c.get("min_improvement"))),
                t("ar.solo_meta") if solo else t("ar.votes", k=k, n=ver.get("n", max(3, k))),
                t("ar.on_host") if ev.get("runner") == "host" else t("ar.in_container")]
        if ev.get("model"):
            meta.append(t("ar.measures_with", m=ev["model"]))
        if ev.get("gpu"):
            meta.append(t("ar.needs_gpu"))
        self.d_meta.setText(" · ".join(meta))
        self.d_meta.setToolTip(d["key"])
        warns = list(d.get("platform_misses") or [])
        if d.get("finished"):
            warns.insert(0, t("ar.finished_note", note=d.get("finish_note") or "—"))
        elif not d.get("joined"):
            warns.insert(0, t("ar.not_joined"))
        self.d_warn.setText("\n".join(warns))
        self.d_warn.setVisible(bool(warns))

        lp = d.get("loop") or {}
        running = lp.get("state") == "running"
        if running:
            self.d_state.setText("● " + t("ar.running", model=lp.get("model") or "base",
                                          since=_when(lp.get("since"))))
            self.d_state.setStyleSheet(f"QLabel {{ color:{_OK}; font-size:13px; font-weight:700; "
                                       f"background:transparent; }}")
        else:
            self.d_state.setText("○ " + t("ar.stopped"))
            self.d_state.setStyleSheet(f"QLabel {{ color:{_INK_SOFT}; font-size:13px; "
                                       f"font-weight:700; background:transparent; }}")
        self._live = lp.get("live") if running else None
        self._paint_live()
        self._auto.setInterval(TICK_RUNNING_MS if running else TICK_MS)
        self._fill_models(lp.get("model"))
        can_run = d.get("joined") and not d.get("finished") and not d.get("platform_misses")
        self.b_go.setEnabled(bool(can_run) and not running)
        self.b_stop.setEnabled(running)
        self.d_model.setEnabled(not running)
        self.b_verify.setEnabled(bool(can_run) and not running)
        self.b_verify.setVisible(not solo)
        self.b_sync.setVisible(not solo)
        self._fill_better(d)
        self.b_dup.setVisible(bool(d.get("mine")))
        self.b_export.setEnabled(any(s.get("seq") for s in d.get("standards") or []))
        self.b_leave.setVisible(not d.get("mine") and bool(d.get("joined")))
        self.owner_box.setVisible(bool(d.get("mine")))
        for w in (self.owner_section, self.members_list, self.b_allow, self.b_deny):
            w.setVisible(not solo)
        self.b_finish.setEnabled(not d.get("finished"))
        self.finish_note.setEnabled(not d.get("finished"))

        self._paint_hero(d)
        stds = d.get("standards") or []
        self._fill(self.std_list, [
            (f"#{s.get('seq')}  " + (t("ar.baseline", c=(s.get("commit") or "")[:12])
                                    if not s.get("seq") else
                                    f"{_gain(s.get('gain_pct'))}  {s.get('explanation') or ''}"
                                    + (f"  — {t('ar.made_here')}" if solo else
                                       f"  — {s.get('author') or ''}, "
                                       + t("ar.checked_by", who=", ".join(s.get("verifiers") or [])))
                                    + f"  {_when(s.get('ts'))}"))
            for s in reversed(stds)])
        self._fit(self.std_list, 5)
        self.claims_head.setVisible(not solo)
        self.claims_list.setVisible(not solo)
        self._fill(self.claims_list, [
            f"{_when(cl.get('ts'))}  [{_status_word(cl.get('status'))}]  "
            f"{_gain(cl.get('gain_pct'))}  {cl.get('description') or cl.get('explanation') or ''}"
            + (f"  — {cl['why']}" if cl.get("why") else "")
            for cl in reversed(d.get("claims") or [])], t("ar.claims_empty"))
        self._fit(self.claims_list, 4)
        self._fill_attempts(d)

    def _fill_better(self, d):
        rows = []
        for a in d.get("series") or []:
            if a.get("status") == "keep":
                rows.append((a.get("ts") or 0, a.get("id"),
                             f"✓  {_gain(a.get('gain_pct'))}   "
                             f"{a.get('description') or t('ar.a_no_words')}\n"
                             f"     {_when(a.get('ts'))}"))
        if not d.get("solo"):
            own = {cl.get("seq") for cl in d.get("claims") or [] if cl.get("status") == "standard"}
            for s in d.get("standards") or []:
                if s.get("seq") and s["seq"] not in own:
                    rows.append((s.get("ts") or 0, f"std{s['seq']}",
                                 f"✓  {_gain(s.get('gain_pct'))}   "
                                 f"{s.get('explanation') or t('ar.a_no_words')}\n"
                                 f"     {s.get('author') or ''}, "
                                 + t("ar.checked_by", who=", ".join(s.get("verifiers") or []))
                                 + f" · {_when(s.get('ts'))}"))
        rows = [r[1:] for r in sorted(rows, key=lambda r: r[0], reverse=True)]
        ids = [r[0] for r in rows]
        if [self.better_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.better_list.count())] == ids and ids:
            return
        self.better_list.clear()
        for aid, text in rows:
            it = QListWidgetItem(text)
            it.setData(Qt.ItemDataRole.UserRole, aid)
            it.setForeground(QColor(_INK_STRONG))
            self.better_list.addItem(it)
        if not rows:
            it = QListWidgetItem(t("ar.better_empty"))
            it.setForeground(QColor(_INK_SOFT))
            self.better_list.addItem(it)

    def _paint_asked(self):
        self.q_chat.clear()
        for role, text in self._asked.get(self._key, []):
            self.q_chat.add(role, text)
        if not self._asked.get(self._key):
            self.q_chat.add("note", t("ar.ask_about_hint"))

    def _ask(self):
        q = self.q_input.text().strip()
        key = self._key
        if not (q and key):
            return
        talk = self._asked.setdefault(key, [])
        if not talk:
            self.q_chat.clear()
        history = [{"role": r, "text": x} for r, x in talk]
        talk.append(("person", q))
        self.q_chat.add("person", q)
        self.q_input.clear()
        self.b_ask.setEnabled(False)
        self.q_chat.waiting(True, t("ar.thinking"))

        def done(d):
            self.b_ask.setEnabled(True)
            if key != self._key:
                return
            self.q_chat.waiting(False)
            if not isinstance(d, dict) or d.get("error") or not d.get("say"):
                self.q_chat.add("note", t("ar.err", e=(d or {}).get("error", "?")))
                return
            talk.append(("model", d["say"]))
            self.q_chat.add("model", d["say"])
        self._req("POST", "ask", {"key": key, "question": q, "history": history,
                                  "model": _alias(self.d_model)},
                  done, timeout=600)

    def _paint_hero(self, d):
        c = d["card"]
        m = c.get("metric") or {}
        series = d.get("series") or []
        start = next((a.get("base_value") for a in series
                      if isinstance(a.get("base_value"), (int, float))), None)
        keeps = [a for a in series if _stands(a)]
        now = keeps[-1]["value"] if keeps else start
        measured = [a for a in series if isinstance(a.get("value"), (int, float))
                    and (a.get("status") != "verify" or _stands(a))]
        if start is None:
            self.h_value.setText(f"<span style='font-size:28px; font-weight:700; "
                                 f"color:{_INK_SOFT}'>—</span>")
            self.h_gain.setText("")
        else:
            col = _OK if keeps else _INK_STRONG
            self.h_value.setText(
                f"<span style='font-size:20px; font-weight:600; color:{_INK_SOFT}'>{_num(start)}</span>"
                f"<span style='font-size:20px; color:{_DIM}'>&nbsp;→&nbsp;</span>"
                f"<span style='font-size:28px; font-weight:800; color:{col}'>{_num(now)}</span>")
            j = c.get("judge") or {}
            scale = (1.0 if j and j.get("use", "metric") == "metric" else
                     next((a["scale"] for a in series if a.get("scale")), None) or abs(start))
            if keeps and scale:
                diff = (now - start) if m.get("direction") == "max" else (start - now)
                self.h_gain.setText(t("ar.hero_gain", g=_gain(100.0 * diff / scale)))
            elif keeps:
                self.h_gain.setText("")
            else:
                self.h_gain.setText(t("ar.hero_nothing_yet"))
        self.h_gain.setStyleSheet(f"QLabel {{ color:{_OK if keeps else _INK_SOFT}; font-size:14px; "
                                  f"font-weight:700; background:transparent; }}")
        self.h_unit.setText(f"{m.get('name') or ''}" + (f" ({m['unit']})" if m.get("unit") else "")
                            + f" · {t('ar.dir_' + (m.get('direction') or 'max'))}")
        self.h_counts.setText(t("ar.hero_counts", k=len(keeps), n=len(series), m=len(measured)))
        self.curve.set_data(series, start, m.get("direction"), m.get("unit"), self._att_id)

    def _fill_attempts(self, d):
        rows = list(reversed(d.get("attempts") or []))
        ids = [a.get("id") for a in rows]
        have = [self.att_list.item(i).data(Qt.ItemDataRole.UserRole)
                for i in range(self.att_list.count())]
        if have != ids:
            self.att_list.blockSignals(True)
            self.att_list.clear()
            for a in rows:
                st = a.get("status")
                unit = (((d.get("card") or {}).get("metric") or {}).get("unit") or "")
                val = (f"  → {_num(a.get('value'))} {unit}".rstrip() if a.get("value") is not None else "")
                gain = f"  {_gain(a.get('gain_pct'))}" if a.get("gain_pct") is not None else ""
                desc = a.get("description") or (a.get("why") or "")[:140]
                it = QListWidgetItem(f"{_MARK.get(st, '·')}  {_status_word(st)}{gain}{val}"
                                     f"   {_when(a.get('ts'))}"
                                     + (f" · {_dur(a.get('duration_s'))}" if a.get("duration_s") else "")
                                     + (f"\n{desc}" if desc else ""))
                it.setData(Qt.ItemDataRole.UserRole, a.get("id"))
                it.setForeground(QColor(_MARK_COLOR.get(st, _INK)))
                self.att_list.addItem(it)
            if not rows:
                self.att_list.addItem(t("ar.attempts_empty"))
            self.att_list.blockSignals(False)
        if self._att_auto and ids and ids[0] is not None and ids[0] != self._att_id:
            self._load_attempt(ids[0])
        elif self._att_id in ids:
            self.att_list.blockSignals(True)
            self.att_list.setCurrentRow(ids.index(self._att_id))
            self.att_list.blockSignals(False)
        self.a_hint.setVisible(not ids)

    def _on_attempt_row(self, cur, _prev=None):
        aid = cur.data(Qt.ItemDataRole.UserRole) if cur else None
        if aid is None or aid == self._att_id:
            return
        self._att_auto = False
        self._load_attempt(aid)

    def _pick_attempt(self, aid):
        self._att_auto = False
        self._load_attempt(aid)

    def _load_attempt(self, aid):
        self._att_id = aid
        self.curve.select(aid)
        for i in range(self.att_list.count()):
            if self.att_list.item(i).data(Qt.ItemDataRole.UserRole) == aid:
                self.att_list.blockSignals(True)
                self.att_list.setCurrentRow(i)
                self.att_list.blockSignals(False)
        key = self._key
        self._req("GET", "attempt", {"key": key, "id": aid},
                  lambda a: self._got_attempt(key, aid, a), timeout=30)

    def _clear_attempt(self):
        for w in (self.a_head, self.a_desc, self.a_facts, self.a_why, self.a_rule, self.a_judged):
            w.clear()
        for w in (self.a_diff, self.a_log, self.a_model):
            w.setPlainText("")
        self.a_samples.set_data([], [])

    def _got_attempt(self, key, aid, a):
        if key != self._key or aid != self._att_id or not isinstance(a, dict):
            return
        if a.get("error"):
            self._clear_attempt()
            self._say(self.a_why, t("ar.err", e=a["error"]), "bad")
            return
        st = a.get("status")
        unit = ((self._detail or {}).get("card", {}).get("metric") or {}).get("unit") or ""
        head = f"{_MARK.get(st, '·')}  {_status_word(st)}"
        if a.get("gain_pct") is not None:
            head += f"   {_gain(a.get('gain_pct'))}"
        self.a_head.setText(head)
        self.a_desc.setText(a.get("description") or "")
        self.a_desc.setVisible(bool(a.get("description")))
        self.a_head.setStyleSheet(f"QLabel {{ color:{_MARK_COLOR.get(st, _INK)}; font-size:14px; "
                                  f"font-weight:700; background:transparent; }}")
        facts = []
        if a.get("value") is not None:
            facts.append(t("ar.a_value", v=f"{_num(a.get('value'))} {unit}".strip(),
                           b=f"{_num(a.get('base_value'))} {unit}".strip()))
        if a.get("duration_s"):
            facts.append(_dur(a["duration_s"]))
        tr = a.get("trace") or {}
        if tr.get("prompt_tokens"):
            facts.append(t("ar.a_tokens", n=_tokens(tr["prompt_tokens"]), c=tr.get("model_calls", 0)))
        facts.append(_when(a.get("ts")))
        self.a_facts.setText(" · ".join(f for f in facts if f))
        why = self._why(a)
        self.a_why.setText(why)
        self.a_why.setVisible(bool(why))
        self.a_diff.setPlainText(a.get("diff") or t("ar.a_no_diff"))
        smp = a.get("samples") or {}
        self.a_samples.set_data(smp.get("standard"), smp.get("candidate"))
        rule = []
        if a.get("ci95_pct"):
            lo, hi = a["ci95_pct"]
            rule.append(t("ar.a_ci", lo=_gain(lo), hi=_gain(hi)))
        cons = a.get("constraints") or {}
        if cons:
            rule.append(t("ar.a_constraints", v=", ".join(
                f"{'✓' if ok else '✕'} {name}" for name, ok in cons.items())))
        self.a_rule.setText("\n".join(rule))
        jg = a.get("judged") or []
        self.a_judged.setText((t("ar.a_judged") + "\n" + "\n".join(
            t("ar.a_judged_case", c=j.get("case", ""), s=_num(j.get("standard")),
              n=_num(j.get("candidate")), w=j.get("why") or "") for j in jg)) if jg else "")
        self.a_log.setPlainText(a.get("eval_log") or t("ar.a_no_log"))
        parts = []
        if a.get("reply"):
            parts.append(t("ar.a_said") + "\n" + a["reply"])
        if tr.get("tools"):
            parts.append(t("ar.a_tools") + "\n" + "\n".join(
                f"  {x.get('tool')}  {x.get('args') or ''}" for x in tr["tools"]))
        if tr.get("thoughts"):
            parts.append(t("ar.a_thoughts") + "\n" + "\n\n".join(tr["thoughts"]))
        self.a_model.setPlainText("\n\n".join(parts) or t("ar.a_no_trace"))

    def _why(self, a):
        st = a.get("status")
        if st in ("crash", "refused"):
            return a.get("why") or ""
        if st == "keep":
            return t("ar.why_keep")
        if st != "discard":
            return ""
        if a.get("why") == "stopped":
            return t("ar.why_stopped")
        failed = [k for k, ok in (a.get("constraints") or {}).items() if not ok]
        if failed:
            return t("ar.why_constraints", v=", ".join(failed))
        mi = ((self._detail or {}).get("card") or {}).get("min_improvement")
        g = a.get("gain_pct")
        if g is None:
            return a.get("why") or ""
        if mi is not None and g < float(mi):
            return t("ar.why_small", g=_gain(g), m=_num(mi))
        return t("ar.why_noise")

    def _paint_live(self):
        lv = self._live
        if not lv:
            self.d_live.hide()
            return
        phase = lv.get("phase") or "starting"
        bits = [t("ar.attempt_n", n=lv.get("attempt") or 1) if lv.get("attempt") else "",
                t("ar.phase_" + phase) if not t("ar.phase_" + phase).startswith("ar.") else phase]
        if phase == "proposing" and lv.get("tool"):
            bits.append(t("ar.live_tool", tool=lv["tool"]))
        if lv.get("tokens"):
            bits.append(t("ar.live_tokens", n=_tokens(lv["tokens"])))
        if lv.get("since"):
            bits.append(_dur(max(0, time.time() - float(lv["since"]))))
        self.d_live.setText("●  " + "  ·  ".join(b for b in bits if b))
        self.d_live.show()

    @staticmethod
    def _fill(lst, rows, empty=""):
        rows = rows or ([empty] if empty else [])
        if [lst.item(i).text() for i in range(lst.count())] == rows:
            return
        lst.clear()
        for r in rows:
            lst.addItem(r)

    @staticmethod
    def _fit(lst, most):
        n = max(1, min(lst.count(), most))
        h = sum(max(lst.sizeHintForRow(i), 30) for i in range(n)) if lst.count() else 34
        lst.setFixedHeight(h + 6)

    def _pool(self):
        if self._where:
            return self._where_models or [("base", "")]
        got = self._models_fn() or []
        items = list(got.items()) if isinstance(got, dict) else [(n, "") for n in got]
        served = dict(items)
        return [("base", served.get("base") or "")] + [(a, m) for a, m in items if a and a != "base"]

    @staticmethod
    def _fill_combo(combo, pool, keep=None):
        have = [(combo.itemData(i), combo.itemText(i)) for i in range(combo.count())]
        want = [(a, a + (f"  ·  {m}" if m and m != a else "")) for a, m in pool]
        keep = keep or combo.currentData()
        if have != want:
            combo.blockSignals(True)
            combo.clear()
            for a, label in want:
                combo.addItem(label, a)
            combo.blockSignals(False)
        _pick(combo, keep)

    def _fill_models(self, current):
        self._fill_combo(self.d_model, self._pool(), current)

    def _got_members(self, data):
        if not isinstance(data, dict) or data.get("key") != self._key:
            return
        if data.get("error"):
            self._say(self.d_say, t("ar.err", e=data["error"]), "bad")
            return
        rows = data.get("members") or []
        sel = self.members_list.currentItem()
        sel = sel.data(Qt.ItemDataRole.UserRole) if sel else None
        self.members_list.clear()
        for m in rows:
            it = QListWidgetItem(f"{m.get('handle')}  ·  {_status_word(m.get('status'))}")
            it.setData(Qt.ItemDataRole.UserRole, m.get("handle"))
            self.members_list.addItem(it)
            if m.get("handle") == sel:
                self.members_list.setCurrentItem(it)
        if not rows:
            self.members_list.addItem(t("ar.members_empty"))

    def _act_done(self, data, ok_text=None):
        if isinstance(data, dict) and data.get("error"):
            self._say(self.d_say, t("ar.err", e=data["error"]), "bad")
        elif ok_text:
            self._say(self.d_say, ok_text)
        self.refresh()

    def _go(self):
        if not self._key:
            return
        self.b_go.setEnabled(False)
        self._req("POST", "loop", {"key": self._key, "action": "start",
                                   "model": _alias(self.d_model)},
                  self._act_done)

    def _stop(self):
        if not self._key:
            return
        self.b_stop.setEnabled(False)
        self._say(self.d_say, t("ar.stopping"), "plain")
        self._req("POST", "loop", {"key": self._key, "action": "stop"},
                  lambda d: self._act_done(d, t("ar.stopped_ok")), timeout=200)

    def _verify(self):
        if not self._key:
            return
        self.b_verify.setEnabled(False)
        self._say(self.d_say, t("ar.verifying"), "plain")

        def done(data):
            if not isinstance(data, dict) or data.get("error"):
                return self._act_done(data)
            r = data.get("result")
            if not r:
                return self._act_done(data, t("ar.nothing_to_verify"))
            if r.get("skipped"):
                return self._act_done(data, t("ar.verify_skipped", why=r["skipped"]))
            if r.get("status") == "crash":
                return self._act_done({"error": r.get("why") or "?"})
            self._act_done(data, t("ar.verified_yes" if r.get("improved") else "ar.verified_no",
                                   h=r.get("author") or "", g=_gain(r.get("gain_pct")),
                                   why=r.get("why") or ""))
        self._req("POST", "verify", {"key": self._key}, done, timeout=3600)

    def _export(self):
        if not self._key:
            return
        self.b_export.setEnabled(False)

        def done(d):
            self.b_export.setEnabled(True)
            if not isinstance(d, dict) or d.get("error"):
                return self._act_done(d)
            if not d.get("standards"):
                return self._say(self.d_say, t("ar.export_none"), "warn")
            if d.get("branch"):
                return self._say(self.d_say, t("ar.exported_branch", b=d["branch"], r=d.get("repo") or ""))
            QApplication.clipboard().setText(d.get("patch") or "")
            self._say(self.d_say, t("ar.exported_patch", n=len((d.get("patch") or "").splitlines())))
        self._req("POST", "export", {"key": self._key}, done, timeout=600)

    def _sync(self):
        self._req("POST", "sync", {}, lambda d: self._act_done(d, t("ar.synced")), timeout=120)

    def _leave(self):
        if self._key:
            self._req("POST", "leave", {"key": self._key}, lambda d: self._act_done(d, t("ar.left")),
                      timeout=120)

    def _decide(self, allow):
        it = self.members_list.currentItem()
        handle = it.data(Qt.ItemDataRole.UserRole) if it else None
        if not (self._key and handle):
            self._say(self.d_say, t("ar.pick_member"), "warn")
            return
        key = self._key

        def done(data):
            self._act_done(data, t("ar.decided_in" if allow else "ar.decided_out", h=handle))
            self._req("GET", "members", {"key": key}, self._got_members, timeout=30)
        self._req("POST", "decide", {"key": key, "handle": handle, "allow": allow}, done)

    def _finish(self):
        if not self._key:
            return
        if self.b_finish.text() != t("ar.finish_sure"):
            self.b_finish.setText(t("ar.finish_sure"))
            QTimer.singleShot(6000, lambda: self.b_finish.setText(t("ar.finish")))
            return
        self.b_finish.setText(t("ar.finish"))
        self._req("POST", "finish", {"key": self._key, "note": self.finish_note.text().strip()},
                  lambda d: self._act_done(d, t("ar.finished")))

    def _duplicate(self):
        if not self._detail:
            return
        c = dict(self._detail["card"])
        mine = [x for x in self._cards if x["key"].split("@")[0] == c.get("id")]
        c["version"] = max([int(x["key"].split("@")[1]) for x in mine] + [int(c.get("version", 1))]) + 1
        self.form_from_card(c)
        self.tabs.setCurrentIndex(2)
        self._show_all(True)
        self._say(self.pub_say, t("ar.duplicated", v=c["version"]), "plain")


    def _build_explore(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 10, 10, 10)
        bar = QHBoxLayout()
        self.ex_q = QLineEdit()
        self.ex_q.setPlaceholderText(t("ar.search"))
        self.ex_q.returnPressed.connect(self._explore)
        bar.addWidget(self.ex_q, 1)
        bar.addWidget(_button(t("ar.search_btn"), self._explore))
        lay.addLayout(bar)
        split = QSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(split, 1)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 8, 0)
        self.ex_list = _list()
        self.ex_list.currentItemChanged.connect(self._on_peek)
        ll.addWidget(self.ex_list, 1)
        self.ex_say = _label("")
        ll.addWidget(self.ex_say)
        split.addWidget(left)

        inner = QWidget()
        d = QVBoxLayout(inner)
        d.setContentsMargins(8, 0, 4, 0)
        d.setSpacing(10)
        self.p_title = _label("", 16, True, _INK_STRONG)
        self.p_meta = _label("")
        d.addWidget(self.p_title)
        d.addWidget(self.p_meta)
        d.addWidget(_section(t("ar.risk")))
        self.p_risk = _label("", 13, False, _INK_STRONG)
        self.p_risk.setStyleSheet("QLabel { color:#f8fafc; font-size:13px; background:#3b2a0a; "
                                  "border:1px solid #92400e; border-radius:8px; padding:10px 12px; }")
        d.addWidget(self.p_risk)
        d.addWidget(_section(t("ar.runs_here")))
        self.p_rows = [_label("") for _ in range(7)]
        for lb in self.p_rows:
            d.addWidget(lb)
        self.p_warn = _label("", color=_WARN)
        d.addWidget(self.p_warn)
        row = QHBoxLayout()
        self.b_join = _button(t("ar.join"), self._join, _CHIP_GO)
        row.addWidget(self.b_join)
        row.addStretch(1)
        d.addLayout(row)
        self.p_say = _label("")
        d.addWidget(self.p_say)
        d.addStretch(1)
        self.peek_box = inner
        self.peek_stack = QStackedWidget()
        self.peek_stack.addWidget(_label(""))
        self.peek_stack.addWidget(self.peek_box)
        split.addWidget(self.peek_stack)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 2)
        split.setSizes([400, 800])
        return page

    def _explore(self):
        self._say(self.ex_say, t("ar.searching"), "plain")
        self._req("GET", "explore", {"q": self.ex_q.text().strip()}, self._got_explore, timeout=60)

    def _got_explore(self, data):
        if not isinstance(data, dict) or data.get("error"):
            self._say(self.ex_say, t("ar.err", e=(data or {}).get("error", "?")), "bad")
            return
        rows = data.get("cards") or []
        self.ex_list.blockSignals(True)
        self.ex_list.clear()
        for c in rows:
            state = c.get("membership")
            tag = (t("ar.tag_finished") if c.get("finished") else
                   _status_word(state) if state else "")
            it = QListWidgetItem(f"{c.get('objective')}\n     {c['key']} · {c.get('owner')} · "
                                 + t("ar.n_members", n=c.get("members", 0)) + " · "
                                 + t("ar.n_standards", n=c.get("standards", 0))
                                 + (f" · {tag}" if tag else ""))
            it.setData(Qt.ItemDataRole.UserRole, c["key"])
            self.ex_list.addItem(it)
        self.ex_list.blockSignals(False)
        self._say(self.ex_say, t("ar.found", n=len(rows)) if rows else t("ar.found_none"),
                  "plain")
        if rows:
            self.ex_list.setCurrentRow(0)
        else:
            self.peek_stack.setCurrentIndex(0)

    def _on_peek(self, cur, _prev=None):
        key = cur.data(Qt.ItemDataRole.UserRole) if cur else None
        self._peek_key = key
        self.p_say.clear()
        if key:
            self._req("GET", "peek", {"key": key}, self._got_peek, timeout=60)

    def _got_peek(self, d):
        if not isinstance(d, dict):
            return
        if d.get("error"):
            self.peek_stack.setCurrentIndex(1)
            self.p_title.setText(self._peek_key or "")
            self._say(self.p_say, t("ar.err", e=d["error"]), "bad")
            self.b_join.setEnabled(False)
            return
        if d.get("key") != self._peek_key:
            return
        c = d["card"]
        ver = c.get("verification") or {}
        k = ver.get("k", 1)
        joins = (c.get("joins") or {}).get("mode", "open")
        self.peek_stack.setCurrentIndex(1)
        self.p_title.setText(c.get("objective", ""))
        self.p_meta.setText(" · ".join([
            d["key"], t("ar.owner", h=d.get("owner", "")), _metric(c.get("metric")),
            t("ar.min_gain", p=c.get("min_improvement")),
            t("ar.votes", k=k, n=ver.get("n", max(3, k))),
            t("ar.n_members", n=d.get("members", 0)), t("ar.n_standards", n=d.get("standards", 0)),
            t("ar.joins_" + joins), t("ar.expires", d=c.get("expires", ""))]))
        self.p_risk.setText(c.get("risk_notice", ""))
        ev = c.get("evaluator") or {}
        plat = c.get("platform") or {}
        img = ev.get("image", "")
        for lb, text in zip(self.p_rows, [
            t("ar.image", v=img if len(img) < 60 else img[:img.find("@sha256:") + 20] + "…"),
            t("ar.command", v=shlex.join(ev.get("command") or [])[:400]),
            t("ar.timeout", s=ev.get("timeout_s", "")),
            t("ar.network_" + (c.get("network") or "loopback")),
            t("ar.editable", v=", ".join(c.get("editable") or [])),
            t("ar.repo", v=(c.get("baseline") or {}).get("repo", ""),
              c=((c.get("baseline") or {}).get("commit") or "")[:12]),
            t("ar.platform", v=", ".join(f"{a}={b}" for a, b in plat.items()) or t("ar.any_machine")),
        ]):
            lb.setText(text)
        self.p_rows[0].setToolTip(img)
        warns = list(d.get("platform_misses") or [])
        if d.get("finished"):
            warns.insert(0, t("ar.finished_note", note=d.get("finish_note") or "—"))
        self.p_warn.setText("\n".join(warns))
        self.p_warn.setVisible(bool(warns))
        state = d.get("membership")
        if state == "joined" and d.get("held"):
            self.b_join.setText(t("ar.joined"))
            self.b_join.setEnabled(False)
        elif state == "pending":
            self.b_join.setText(t("ar.asked"))
            self.b_join.setEnabled(False)
        elif state == "denied":
            self.b_join.setText(t("ar.denied"))
            self.b_join.setEnabled(False)
        else:
            self.b_join.setText(t("ar.ask_join" if joins == "approval" else "ar.join"))
            self.b_join.setEnabled(not d.get("finished"))

    def _join(self):
        key = self._peek_key
        if not key:
            return
        self.b_join.setEnabled(False)

        def done(data):
            if isinstance(data, dict) and data.get("error"):
                self._say(self.p_say, t("ar.err", e=data["error"]), "bad")
                self.b_join.setEnabled(True)
                return
            st = (data or {}).get("status")
            self._say(self.p_say, t("ar.join_" + (st if st in ("joined", "pending", "denied")
                                                 else "other"), s=st or ""),
                      "ok" if st == "joined" else "warn")
            self.refresh()
            self._req("GET", "peek", {"key": key}, self._got_peek, timeout=60)
        self._req("POST", "join", {"key": key}, done, timeout=600)


    def _build_publish(self):
        inner = QWidget()
        outer = QVBoxLayout(inner)
        outer.setContentsMargins(0, 12, 8, 12)
        outer.setSpacing(12)

        self.n_steps = QLabel("")
        self.n_steps.setTextFormat(Qt.TextFormat.RichText)
        self.n_steps.setStyleSheet("QLabel { background:transparent; font-size:13px; }")
        outer.addWidget(self.n_steps)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.n_door_mine = self._door_chip("mine")
        self.n_door_net = self._door_chip("network")
        top.addWidget(self.n_door_mine)
        top.addWidget(self.n_door_net)
        top.addSpacing(14)
        self.n_repo = QLineEdit()
        self.n_repo.setPlaceholderText(t("ar.ask_folder_ph"))
        top.addWidget(self.n_repo, 1)
        self.b_pick = _button(t("ar.ask_pick"), self._pick_folder)
        top.addWidget(self.b_pick)
        top.addSpacing(14)
        top.addWidget(_label(t("ar.ask_model"), 12, color=_INK_SOFT, wrap=False))
        self.n_model = QComboBox()
        self.n_model.setMinimumWidth(190)
        self.n_model.setToolTip(t("ar.ask_model_tip"))
        top.addWidget(self.n_model)
        outer.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(12)
        chat = _card("chatCard")
        cl = QVBoxLayout(chat)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(10)
        cl.addWidget(_label(t("ar.ask_title"), 17, True, _INK_STRONG))
        self.n_chat = _Chat(300)
        cl.addWidget(self.n_chat, 1)
        self.n_examples = QWidget()
        exl = QHBoxLayout(self.n_examples)
        exl.setContentsMargins(0, 0, 0, 0)
        exl.setSpacing(6)
        for k in ("ar.example_1", "ar.example_2", "ar.example_3", "ar.example_4"):
            exl.addWidget(_button(t(k), lambda _=False, k=k: self.n_goal.setPlainText(t(k))))
        exl.addStretch(1)
        cl.addWidget(self.n_examples)
        ir = QHBoxLayout()
        ir.setSpacing(8)
        self.n_goal = QPlainTextEdit()
        self.n_goal.setPlaceholderText(t("ar.ask_goal_ph"))
        self.n_goal.setFixedHeight(64)
        self.n_goal.setStyleSheet("QPlainTextEdit { font-size:14px; padding:6px 10px; }")
        ir.addWidget(self.n_goal, 1)
        self.b_design = _button(t("ar.send"), self._design, _CHIP_GO)
        self.b_design.setMinimumHeight(40)
        ir.addWidget(self.b_design)
        cl.addLayout(ir)
        self.n_say = _label("", 12)
        cl.addWidget(self.n_say)
        body.addWidget(chat, 3)

        self.draft = _card("draftCard")
        self.draft.setMinimumWidth(380)
        dl = QVBoxLayout(self.draft)
        dl.setContentsMargins(18, 14, 18, 16)
        dl.setSpacing(10)
        dl.addWidget(_label(t("ar.draft_title"), 17, True, _INK_STRONG))
        self.dr_empty = _label(t("ar.draft_empty"), 13, color=_INK_SOFT)
        dl.addWidget(self.dr_empty)
        self.dr_expl = _label("", 13.5, color=_INK)
        dl.addWidget(self.dr_expl)
        self.dr_summary = QLabel("")
        self.dr_summary.setTextFormat(Qt.TextFormat.RichText)
        self.dr_summary.setWordWrap(True)
        self.dr_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.dr_summary.setStyleSheet(f"QLabel {{ color:{_INK}; font-size:13px; background:transparent; }}")
        dl.addWidget(self.dr_summary)
        self.b_eval_show = _button("▸  " + t("ar.draft_eval_show"), self._toggle_eval, _LINK)
        dl.addWidget(self.b_eval_show)
        self.n_eval = QPlainTextEdit()
        self.n_eval.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.n_eval.setMinimumHeight(260)
        self.n_eval.setStyleSheet(f"QPlainTextEdit {{ font-family:{_MONO}; font-size:12px; }}" + _SCROLL)
        self.n_eval.hide()
        dl.addWidget(self.n_eval)
        tr = QHBoxLayout()
        tr.setSpacing(10)
        self.b_try = _button(t("ar.try"), self._try)
        self.b_try.setToolTip(t("ar.try_tip"))
        tr.addWidget(self.b_try)
        self.try_say = _label("", 12.5)
        tr.addWidget(self.try_say, 1)
        dl.addLayout(tr)
        self.b_try_log = _button("▸  " + t("ar.try_log"), self._toggle_try_log, _LINK)
        self.b_try_log.hide()
        dl.addWidget(self.b_try_log)
        self.try_log = _mono_box(160)
        self.try_log.hide()
        dl.addWidget(self.try_log)
        dl.addStretch(1)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.run_label = _label(t("ar.run_model"), 12, color=_INK_SOFT, wrap=False)
        bar.addWidget(self.run_label)
        self.n_run_model = QComboBox()
        self.n_run_model.setMinimumWidth(170)
        self.n_run_model.setToolTip(t("ar.model_tip"))
        bar.addWidget(self.n_run_model)
        bar.addStretch(1)
        self.b_publish = _button(t("ar.publish_solo"), self._publish, _CHIP_GO)
        bar.addWidget(self.b_publish)
        dl.addLayout(bar)
        self.pub_say = _label("")
        dl.addWidget(self.pub_say)
        body.addWidget(self.draft, 2)
        bw = QWidget()
        bw.setLayout(body)
        bw.setMinimumHeight(520)
        outer.addWidget(bw)

        self.b_all = _button("▸  " + t("ar.all_fields"), lambda: self._show_all(None), _LINK)
        self.b_all.setToolTip(t("ar.pub_intro"))
        outer.addWidget(self.b_all)
        self.all_box = QWidget()
        grid = QGridLayout(self.all_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        self._rows = {}
        self._groups = {}

        def group(key, r, c):
            box = _card("grp" + key.replace(".", ""))
            gl = QVBoxLayout(box)
            gl.setContentsMargins(16, 12, 16, 14)
            gl.setSpacing(8)
            gl.addWidget(_section(t(key)))
            f = QFormLayout()
            f.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
            f.setHorizontalSpacing(12)
            f.setVerticalSpacing(8)
            f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            gl.addLayout(f)
            gl.addStretch(1)
            grid.addWidget(box, r, c)
            self._groups[key] = box
            return f

        def row(f, key, w, tip=None):
            lb = _label(t(key), 12, color=_INK_SOFT, wrap=False)
            if tip:
                lb.setToolTip(t(tip))
                w.setToolTip(t(tip))
            f.addRow(lb, w)
            self._rows[id(w)] = f
            return w

        g = group("ar.g_challenge", 0, 0)
        self.f_scope = row(g, "ar.f_scope", QComboBox(), "ar.f_scope_tip")
        self.f_scope.addItem(t("ar.scope_solo"), "solo")
        self.f_scope.addItem(t("ar.scope_fed"), "federation")
        self.pub_owner = _label(t("ar.no_identity"), bold=True, color=_INK_STRONG)
        g.addRow(_label(t("ar.f_owner"), 12, color=_INK_SOFT, wrap=False), self.pub_owner)
        self._rows[id(self.pub_owner)] = g
        self.f_id = row(g, "ar.f_id", QLineEdit(), "ar.f_id_tip")
        self.f_version = row(g, "ar.f_version", QSpinBox())
        self.f_version.setRange(1, 9999)
        self.f_objective = row(g, "ar.f_objective", QLineEdit(), "ar.f_objective_tip")

        g = group("ar.g_measure", 0, 1)
        self.f_mname = row(g, "ar.f_metric", QLineEdit(), "ar.f_metric_tip")
        self.f_unit = row(g, "ar.f_unit", QLineEdit())
        self.f_dir = row(g, "ar.f_direction", QComboBox())
        self.f_dir.addItem(t("ar.dir_max"), "max")
        self.f_dir.addItem(t("ar.dir_min"), "min")
        self.f_min = row(g, "ar.f_min_gain", QDoubleSpinBox(), "ar.f_min_gain_tip")
        self.f_min.setRange(0.01, 10000)
        self.f_min.setValue(1.0)
        self.f_min.setSuffix(" %")

        g = group("ar.g_project", 1, 0)
        repo = QHBoxLayout()
        self.f_repo = QLineEdit()
        self.f_repo.setPlaceholderText(t("ar.f_repo_ph"))
        repo.addWidget(self.f_repo, 1)
        self.b_pin_repo = _button(t("ar.pin_commit"), self._pin_repo)
        repo.addWidget(self.b_pin_repo)
        g.addRow(_label(t("ar.f_repo"), 12, color=_INK_SOFT, wrap=False), repo)
        self.f_commit = row(g, "ar.f_commit", QLineEdit(), "ar.f_commit_tip")
        self.f_editable = row(g, "ar.f_editable", QLineEdit(), "ar.f_editable_tip")

        g = group("ar.g_evaluator", 1, 1)
        self.f_runner = row(g, "ar.f_runner", QComboBox(), "ar.f_runner_tip")
        self.f_runner.addItem(t("ar.runner_host"), "host")
        self.f_runner.addItem(t("ar.runner_container"), "container")
        img = QHBoxLayout()
        self.f_image = QLineEdit()
        self.f_image.setPlaceholderText("python:3.12-slim")
        img.addWidget(self.f_image, 1)
        self.b_pin_image = _button(t("ar.pin_image"), self._pin_image)
        img.addWidget(self.b_pin_image)
        lb = _label(t("ar.f_image"), 12, color=_INK_SOFT, wrap=False)
        lb.setToolTip(t("ar.f_image_tip"))
        g.addRow(lb, img)
        self._img_row = img
        self._img_form = g
        self.f_command = row(g, "ar.f_command", QLineEdit(), "ar.f_command_tip")
        self.f_timeout = row(g, "ar.f_timeout", QSpinBox())
        self.f_timeout.setRange(1, 86400)
        self.f_timeout.setValue(600)
        self.f_timeout.setSuffix(" s")
        self.f_network = row(g, "ar.f_network", QComboBox())
        self.f_network.addItem(t("ar.net_loopback"), "loopback")
        self.f_network.addItem(t("ar.net_open"), "open")
        self.f_model = row(g, "ar.f_model", QComboBox(), "ar.f_model_tip")
        self.f_gpu = row(g, "ar.f_gpu", QCheckBox(), "ar.f_gpu_tip")

        g = group("ar.g_network", 3, 0)
        self.f_k = row(g, "ar.f_k", QSpinBox(), "ar.f_k_tip")
        self.f_k.setRange(1, 50)
        self.f_k.setValue(2)
        self.f_n = row(g, "ar.f_n", QSpinBox(), "ar.f_n_tip")
        self.f_n.setRange(1, 100)
        self.f_n.setValue(3)
        self.f_k.valueChanged.connect(lambda v: self.f_n.setValue(max(v, self.f_n.value())))
        self.f_hours = row(g, "ar.f_hours", QDoubleSpinBox(), "ar.f_hours_tip")
        self.f_hours.setRange(0.1, 720)
        self.f_hours.setValue(2)
        self.f_hours.setSuffix(" h")
        self.f_joins = row(g, "ar.f_joins", QComboBox())
        self.f_joins.addItem(t("ar.joins_open"), "open")
        self.f_joins.addItem(t("ar.joins_approval"), "approval")
        self.f_allow = row(g, "ar.f_allow", QLineEdit(), "ar.f_allow_tip")
        self.f_vis = row(g, "ar.f_visibility", QComboBox())
        self.f_vis.addItem(t("ar.vis_contacts"), "contacts")
        self.f_vis.addItem(t("ar.vis_public"), "public")
        self.f_expires = row(g, "ar.f_expires", QDateEdit())
        self.f_expires.setCalendarPopup(True)
        self.f_expires.setDisplayFormat("yyyy-MM-dd")
        self.f_expires.setDate(QDate.currentDate().addYears(1))
        self.f_risk = row(g, "ar.f_risk", QPlainTextEdit(), "ar.f_risk_tip")
        self.f_risk.setFixedHeight(70)

        g = group("ar.g_judge", 2, 0)
        self.f_jcrit = row(g, "ar.f_jcriteria", QPlainTextEdit(), "ar.f_jcriteria_tip")
        self.f_jcrit.setFixedHeight(70)
        self.f_jmodel = row(g, "ar.f_jmodel", QComboBox(), "ar.f_jmodel_tip")
        self.f_juse = row(g, "ar.f_juse", QComboBox(), "ar.f_juse_tip")
        self.f_juse.addItem(t("ar.juse_metric"), "metric")
        self.f_juse.addItem(t("ar.juse_constraint"), "constraint")

        g = group("ar.g_machine", 2, 1)
        self.f_os = row(g, "ar.f_os", QLineEdit(), "ar.f_platform_tip")
        self.f_arch = row(g, "ar.f_arch", QLineEdit(), "ar.f_platform_tip")
        self.f_cpu = row(g, "ar.f_cpu", QLineEdit(), "ar.f_platform_tip")
        self.f_cores = row(g, "ar.f_cores", QSpinBox(), "ar.f_platform_tip")
        self.f_cores.setRange(0, 1024)
        self.f_ram = row(g, "ar.f_ram", QDoubleSpinBox(), "ar.f_platform_tip")
        self.f_ram.setRange(0, 4096)
        self.f_ram.setSuffix(" GB")
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.all_box.hide()
        outer.addWidget(self.all_box)

        for w in (self.f_objective, self.f_mname, self.f_unit, self.f_editable, self.f_command,
                  self.f_repo, self.f_commit, self.f_id):
            w.textChanged.connect(self._summary_later)
        for w in (self.f_dir, self.f_runner, self.f_model, self.f_scope):
            w.currentIndexChanged.connect(self._summary_later)
        self.f_min.valueChanged.connect(self._summary_later)
        self.f_jcrit.textChanged.connect(self._summary_later)
        self.f_jmodel.currentIndexChanged.connect(self._summary_later)
        self.f_juse.currentIndexChanged.connect(self._summary_later)
        self.f_scope.currentIndexChanged.connect(self._form_shape)
        self.f_runner.currentIndexChanged.connect(self._form_shape)
        self.f_model.currentIndexChanged.connect(self._form_shape)
        outer.addStretch(1)
        self._summary_timer = QTimer(self)
        self._summary_timer.setSingleShot(True)
        self._summary_timer.setInterval(150)
        self._summary_timer.timeout.connect(self._paint_summary)
        self._fill_form_models()
        self._form_shape()
        self._set_door("mine")
        self._paint_steps()
        return _scroll(inner)

    def _door_chip(self, door):
        b = QPushButton(t("ar.door_" + door))
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        col = _DOOR_COLOR[door]
        b.setStyleSheet(f"QPushButton {{ background:{_PANEL}; color:{_INK_SOFT}; "
                        f"border:1px solid {_LINE_STRONG}; border-radius:12px; padding:6px 14px; "
                        f"font-size:13px; font-weight:600; }}"
                        f"QPushButton:checked {{ color:{_INK_STRONG}; border-color:{col}; "
                        f"background:#0e171a; }}"
                        f"QPushButton:disabled {{ color:{_DIM}; border-color:{_LINE}; }}")
        b.clicked.connect(lambda: self._set_door(door))
        return b

    def _set_door(self, door):
        if door == "network" and not self.n_door_net.isEnabled():
            door = "mine"
        self._door = door
        self.n_door_mine.setChecked(door == "mine")
        self.n_door_net.setChecked(door == "network")
        self.f_scope.setCurrentIndex(self.f_scope.findData("solo" if door == "mine" else "federation"))
        self.f_runner.setCurrentIndex(self.f_runner.findData("host" if door == "mine" else "container"))

    def _paint_steps(self):
        has = bool(self.f_id.text().strip() and self.n_eval.toPlainText().strip())
        now = 3 if (has and self._tried_ok) else (2 if has else 1)
        parts = []
        for n, k in ((1, "ar.step_1"), (2, "ar.step_2"), (3, "ar.step_3")):
            col = _OK if n == now else (_INK_SOFT if n < now else _DIM)
            weight = 700 if n == now else 500
            mark = "✓" if n < now else str(n)
            parts.append(f"<span style='color:{col}; font-weight:{weight}'>{mark}&nbsp;&nbsp;{t(k)}</span>")
        self.n_steps.setText(f"&nbsp;&nbsp;<span style='color:{_DIM}'>—</span>&nbsp;&nbsp;".join(parts))
        self.dr_empty.setVisible(not has)
        for w in (self.dr_summary, self.b_eval_show, self.b_try, self.try_say, self.run_label,
                  self.n_run_model, self.b_publish):
            w.setVisible(has)
        if not has:
            self.n_eval.hide()
            self.dr_expl.hide()
        self.n_examples.setVisible(not self._talk)

    def _set_row(self, w, visible):
        f = self._rows.get(id(w))
        if f is not None:
            f.setRowVisible(w, visible)

    def _show_all(self, on=None):
        on = (not self.all_box.isVisible()) if on is None else on
        self.all_box.setVisible(on)
        self.b_all.setText(("▾  " if on else "▸  ") + t("ar.all_fields"))
        if on:
            self.draft.show()
            self._paint_summary()

    def _toggle_eval(self):
        on = not self.n_eval.isVisible()
        self.n_eval.setVisible(on)
        self.b_eval_show.setText(("▾  " if on else "▸  ") + t("ar.draft_eval_show"))

    def _toggle_try_log(self):
        on = not self.try_log.isVisible()
        self.try_log.setVisible(on)
        self.b_try_log.setText(("▾  " if on else "▸  ") + t("ar.try_log"))


    def _got_children(self, data):
        kids = [k for k in (data or {}).get("children") or [] if k.get("handle")]
        want = [("", t("ar.where_here"))] + [
            (k["handle"], t("ar.where_child", h=k["handle"]) if k.get("online")
             else t("ar.where_child_off", h=k["handle"])) for k in kids]
        if self._where and self._where not in [h for h, _ in want]:
            want.append((self._where, t("ar.where_child_off", h=self._where)))
        have = [(self.where.itemData(i), self.where.itemText(i))
                for i in range(self.where.count())]
        if have != want:
            self.where.blockSignals(True)
            self.where.clear()
            for h, label in want:
                self.where.addItem(label, h)
            self.where.setCurrentIndex(max(0, [h for h, _ in want].index(self._where)))
            self.where.blockSignals(False)
        shown = len(want) > 1
        self.where.setVisible(shown)
        self.where_label.setVisible(shown)

    def _on_where(self, _i):
        h = self.where.currentData() or ""
        if h == self._where:
            return
        self._where = h
        self._gen += 1
        self._where_models = []
        self._key = None
        self._detail = None
        self._att_id = None
        self._cards = []
        self.cards_list.clear()
        self.n_repo.setPlaceholderText(t("ar.ask_folder_child_ph", h=h) if h
                                       else t("ar.ask_folder_ph"))
        self.b_pick.setEnabled(not h)
        self.b_pick.setToolTip(t("ar.ask_pick_child", h=h) if h else "")
        if h:
            self._req("GET", "models", None, self._got_where_models, timeout=60)
        self.refresh(members=False)

    def _got_where_models(self, data):
        rows = (data or {}).get("models") or []
        self._where_models = [(r.get("alias") or "", r.get("model") or "")
                              for r in rows if r.get("alias")] or [("base", "")]
        self._fill_models(self.d_model.currentData())
        self._fill_form_models()

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, t("ar.ask_pick"), self.n_repo.text().strip())
        if d:
            self.n_repo.setText(d)

    def _fill_form_models(self):
        full = self._pool()
        for combo in (self.n_model, self.n_run_model):
            self._fill_combo(combo, full)
        pool = [a for a, _m in full]
        labels = {a: a + (f"  ·  {m}" if m and m != a else "") for a, m in full}
        for combo, none in ((self.f_model, "ar.model_none"), (self.f_jmodel, "ar.judge_none")):
            have = [combo.itemData(i) for i in range(combo.count())]
            if have == [""] + pool:
                continue
            cur = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(t(none), "")
            for n in pool:
                combo.addItem(labels[n], n)
            i = combo.findData(cur)
            if cur and i < 0:
                combo.addItem(cur, cur)
                i = combo.findData(cur)
            combo.setCurrentIndex(max(0, i))
            combo.blockSignals(False)

    def _form_shape(self, *_):
        solo = self.f_scope.currentData() == "solo"
        host_i = self.f_runner.findData("host")
        item = self.f_runner.model().item(host_i)
        item.setEnabled(solo)
        if not solo and self.f_runner.currentData() == "host":
            self.f_runner.setCurrentIndex(self.f_runner.findData("container"))
        host = self.f_runner.currentData() == "host"
        if self.f_model.currentData() and not host:
            self.f_network.setCurrentIndex(self.f_network.findData("open"))
        self.f_repo.setPlaceholderText(t("ar.f_repo_ph_solo" if solo else "ar.f_repo_ph"))
        self._img_form.setRowVisible(self._img_row, not host)
        self._set_row(self.f_network, not host)
        self._set_row(self.pub_owner, not solo)
        self._groups["ar.g_network"].setVisible(not solo)
        self.b_publish.setText(t("ar.publish_solo" if solo else "ar.publish"))
        if self._door != ("mine" if solo else "network"):
            self._door = "mine" if solo else "network"
            self.n_door_mine.setChecked(solo)
            self.n_door_net.setChecked(not solo)
        self._summary_later()

    def _summary_later(self, *_):
        self._summary_timer.start()

    def _paint_summary(self):
        if not self.draft.isVisible():
            return
        self._paint_steps()
        c = self.card_from_form()
        ev = c.get("evaluator") or {}
        rows = [
            (t("ar.sum_objective"), c.get("objective") or "—"),
            (t("ar.sum_how"), _how_told(c) if (c.get("metric") or {}).get("name") else "—"),
            (t("ar.sum_wins"), t("ar.min_gain", p=_num(c.get("min_improvement")))),
            (t("ar.sum_editable"), ", ".join(c.get("editable") or []) or "—"),
            (t("ar.sum_project"), f"{(c.get('baseline') or {}).get('repo') or '—'}"
             + (f" @ {c['baseline']['commit'][:10]}" if (c.get("baseline") or {}).get("commit") else "")),
            (t("ar.sum_runs"), t("ar.on_host") if ev.get("runner") == "host" else t("ar.in_container")),
        ]
        if ev.get("model"):
            rows.append((t("ar.sum_model"), ev["model"]))
        import html
        self.dr_summary.setText(
            "<table cellspacing='0' cellpadding='3'>" + "".join(
                f"<tr><td style='color:{_INK_SOFT}; padding-right:14px; white-space:nowrap' "
                f"valign='top'>{html.escape(k)}</td><td style='color:{_INK_STRONG}'>"
                f"{html.escape(str(v))}</td></tr>"
                for k, v in rows) + "</table>")

    def form_from_card(self, c):
        ev = c.get("evaluator") or {}
        m = c.get("metric") or {}
        b = c.get("baseline") or {}
        self.f_scope.setCurrentIndex(self.f_scope.findData("solo" if c.get("solo") else "federation"))
        self.f_id.setText(c.get("id") or "")
        self.f_version.setValue(int(c.get("version") or 1))
        self.f_objective.setText(c.get("objective") or "")
        self.f_mname.setText(m.get("name") or "")
        self.f_unit.setText(m.get("unit") or "")
        self.f_dir.setCurrentIndex(max(0, self.f_dir.findData(m.get("direction") or "max")))
        self.f_min.setValue(float(c.get("min_improvement") or 1))
        self.f_repo.setText(b.get("repo") or "")
        self.f_commit.setText(b.get("commit") or "")
        self.f_editable.setText(" ".join(c.get("editable") or []))
        self.f_runner.setCurrentIndex(max(0, self.f_runner.findData(ev.get("runner") or "container")))
        self.f_image.setText(ev.get("image") or "")
        self.f_command.setText(shlex.join(ev.get("command") or []))
        self.n_eval.setPlainText(ev.get("script") or "")
        j = c.get("judge") or {}
        self.f_jcrit.setPlainText(j.get("criteria") or "")
        self.f_juse.setCurrentIndex(max(0, self.f_juse.findData(j.get("use") or "metric")))
        self.f_timeout.setValue(int(ev.get("timeout_s") or 600))
        self._fill_form_models()
        i = self.f_model.findData(ev.get("model") or "")
        if ev.get("model") and i < 0:
            self.f_model.addItem(ev["model"], ev["model"])
            i = self.f_model.findData(ev["model"])
        self.f_model.setCurrentIndex(max(0, i))
        i = self.f_jmodel.findData(j.get("model") or "")
        if j.get("model") and i < 0:
            self.f_jmodel.addItem(j["model"], j["model"])
            i = self.f_jmodel.findData(j["model"])
        self.f_jmodel.setCurrentIndex(max(0, i))
        self.f_gpu.setChecked(bool(ev.get("gpu")))
        if c.get("network"):
            self.f_network.setCurrentIndex(max(0, self.f_network.findData(c["network"])))
        plat = c.get("platform") or {}
        self.f_os.setText(plat.get("os") or "")
        self.f_arch.setText(plat.get("arch") or "")
        self.f_cpu.setText(plat.get("cpu") or "")
        self.f_cores.setValue(int(plat.get("min_cores") or 0))
        self.f_ram.setValue(float(plat.get("min_ram_gb") or 0))
        if not c.get("solo"):
            ver = c.get("verification") or {}
            self.f_k.setValue(int(ver.get("k") or 2))
            self.f_n.setValue(int(ver.get("n") or max(3, self.f_k.value())))
            self.f_hours.setValue(float(ver.get("timeout_h") or 2))
            j = c.get("joins") or {}
            self.f_joins.setCurrentIndex(max(0, self.f_joins.findData(j.get("mode") or "open")))
            self.f_allow.setText(" ".join(j.get("allow") or []))
            self.f_vis.setCurrentIndex(max(0, self.f_vis.findData(c.get("visibility") or "contacts")))
            if c.get("expires"):
                self.f_expires.setDate(QDate.fromString(c["expires"], "yyyy-MM-dd"))
            self.f_risk.setPlainText(c.get("risk_notice") or "")
        self._form_shape()
        self.draft.show()
        self._paint_summary()

    def _has_draft(self):
        return bool(self.f_id.text().strip() and self.n_eval.toPlainText().strip())

    def _design(self):
        text = self.n_goal.toPlainText().strip()
        repo = self.n_repo.text().strip()
        if not text:
            return
        if not repo:
            self._say(self.n_say, t("ar.ask_need"), "warn")
            return
        self._talk.append({"role": "person", "text": text})
        self.n_chat.add("person", text)
        self.n_goal.clear()
        self.b_design.setEnabled(False)
        self.n_say.clear()
        self.n_chat.waiting(True, t("ar.designing"))
        self._paint_steps()
        draft = None
        if self._has_draft():
            draft = dict(self.card_from_form(), evaluator_py=self.n_eval.toPlainText())

        def done(d):
            self.b_design.setEnabled(True)
            self.n_chat.waiting(False)
            if not isinstance(d, dict) or d.get("error"):
                self.n_chat.add("note", t("ar.err", e=(d or {}).get("error", "?")))
                return
            say = d.get("say") or (t("ar.designed") if d.get("card") else "")
            if say:
                self._talk.append({"role": "model", "text": say})
                self.n_chat.add("model", say)
            if d.get("card"):
                self.form_from_card(d["card"])
                self.dr_expl.setText(d.get("explanation") or "")
                self.dr_expl.setVisible(bool(d.get("explanation")))
                self._tried_ok = False
                self.try_say.clear()
                self.try_log.hide()
                self.b_try_log.hide()
                _pick(self.n_run_model, _alias(self.n_model))
            self._paint_steps()
        self._req("POST", "design", {"repo": repo, "messages": list(self._talk),
                                     "model": _alias(self.n_model),
                                     "draft": draft, "door": self._door},
                  done, timeout=1800)

    def _try(self):
        self.b_try.setEnabled(False)
        self._say(self.try_say, t("ar.trying"), "plain")

        def note(text):
            self._talk.append({"role": "try", "text": text})
            self.n_chat.add("note", text)

        def done(d):
            self.b_try.setEnabled(True)
            if not isinstance(d, dict) or (d.get("error") and "ok" not in d):
                err = (d or {}).get("error", "?")
                self._say(self.try_say, t("ar.err", e="\n• " + err.replace("; ", "\n• ")), "bad")
                return
            unit = self.f_unit.text().strip()
            log = d.get("log") or ""
            self.try_log.setPlainText(log or t("ar.a_no_log"))
            self.b_try_log.setVisible(True)
            if not d.get("ok"):
                self._tried_ok = False
                self._say(self.try_say, t("ar.try_failed", e=d.get("error") or "?"), "bad")
                self.try_log.show()
                self.b_try_log.setText("▾  " + t("ar.try_log"))
                note(t("ar.try_note_failed", e=(d.get("error") or "?")[:600]))
                self._paint_steps()
                return
            msg = t("ar.try_ok", v=f"{_num(d.get('value'))} {unit}".strip(),
                    a=f"{_num(d.get('value_again'))} {unit}".strip(), s=_dur(d.get("duration_s")))
            kind = "ok"
            if d.get("judged"):
                msg += "\n" + t("ar.try_judged", n=len(d["judged"]))
            if d.get("failed"):
                msg += "\n" + t("ar.try_constraints", v=", ".join(d["failed"]))
                kind = "bad"
            if d.get("zero"):
                msg += "\n" + t("ar.try_zero")
                kind = "bad"
            elif d.get("noisy"):
                msg += "\n" + t("ar.try_noisy", n=_num(d.get("spread_pct")), m=_num(self.f_min.value()))
                kind = "warn" if kind == "ok" else kind
            self._tried_ok = kind != "bad"
            self._say(self.try_say, msg, kind)
            note(t("ar.try_note", m=msg))
            self._paint_steps()
        self._req("POST", "try", {"card": self.card_from_form()}, done, timeout=3600)

    def _pin_repo(self):
        repo = self.f_repo.text().strip()
        if not repo:
            return
        self.b_pin_repo.setEnabled(False)

        def done(d):
            self.b_pin_repo.setEnabled(True)
            if isinstance(d, dict) and d.get("commit"):
                self.f_commit.setText(d["commit"])
                self._say(self.pub_say, t("ar.pinned", v=d["commit"][:12]))
            else:
                self._say(self.pub_say, t("ar.err", e=(d or {}).get("error", "?")), "bad")
        self._req("POST", "pin", {"repo": repo}, done, timeout=90)

    def _pin_image(self):
        image = self.f_image.text().strip()
        if not image:
            return
        self.b_pin_image.setEnabled(False)
        self._say(self.pub_say, t("ar.pinning"), "plain")

        def done(d):
            self.b_pin_image.setEnabled(True)
            if isinstance(d, dict) and d.get("image"):
                self.f_image.setText(d["image"])
                self._say(self.pub_say, t("ar.pinned", v=d["image"]))
            else:
                self._say(self.pub_say, t("ar.err", e=(d or {}).get("error", "?")), "bad")
        self._req("POST", "pin", {"image": image}, done, timeout=960)

    def card_from_form(self):
        def words(s):
            return [w for w in s.replace(",", " ").split() if w]
        try:
            cmd = shlex.split(self.f_command.text())
        except ValueError:
            cmd = [self.f_command.text()]
        plat = {}
        for k, w in (("os", self.f_os), ("arch", self.f_arch), ("cpu", self.f_cpu)):
            if w.text().strip():
                plat[k] = w.text().strip()
        if self.f_cores.value():
            plat["min_cores"] = self.f_cores.value()
        if self.f_ram.value():
            plat["min_ram_gb"] = self.f_ram.value()
        joins = {"mode": self.f_joins.currentData()}
        if words(self.f_allow.text()):
            joins["allow"] = words(self.f_allow.text())
        solo = self.f_scope.currentData() == "solo"
        host = self.f_runner.currentData() == "host"
        ev = {"runner": self.f_runner.currentData(), "timeout_s": self.f_timeout.value()}
        if cmd:
            ev["command"] = cmd
        if self.n_eval.toPlainText().strip():
            ev["script"] = self.n_eval.toPlainText()
        if not host:
            ev["image"] = self.f_image.text().strip()
        if self.f_model.currentData():
            ev["model"] = self.f_model.currentData()
        if self.f_gpu.isChecked():
            ev["gpu"] = True
        card = {
            "id": self.f_id.text().strip(), "version": self.f_version.value(),
            "owner": self._me or ("local" if solo else ""),
            "objective": self.f_objective.text().strip(),
            "metric": {"name": self.f_mname.text().strip(), "unit": self.f_unit.text().strip(),
                       "direction": self.f_dir.currentData()},
            "min_improvement": self.f_min.value(), "platform": plat,
            "baseline": {"repo": self.f_repo.text().strip(), "commit": self.f_commit.text().strip()},
            "editable": words(self.f_editable.text()),
            "evaluator": ev,
        }
        if not host:
            card["network"] = self.f_network.currentData()
        if self.f_jmodel.currentData() and self.f_jcrit.toPlainText().strip():
            card["judge"] = {"criteria": self.f_jcrit.toPlainText().strip(),
                             "model": self.f_jmodel.currentData(),
                             "use": self.f_juse.currentData()}
        if solo:
            card["solo"] = True
        else:
            card.update({
                "verification": {"k": self.f_k.value(), "n": max(self.f_k.value(), self.f_n.value()),
                                 "timeout_h": self.f_hours.value()},
                "joins": joins, "visibility": self.f_vis.currentData(),
                "expires": self.f_expires.date().toString("yyyy-MM-dd"),
                "risk_notice": self.f_risk.toPlainText().strip()})
        return card

    def _publish(self):
        solo = self.f_scope.currentData() == "solo"
        self.b_publish.setEnabled(False)
        self._say(self.pub_say, t("ar.publishing_solo" if solo else "ar.publishing"), "plain")
        model = _alias(self.n_run_model)

        def started(d, key):
            self.b_publish.setEnabled(True)
            self._reset_new()
            if isinstance(d, dict) and d.get("error"):
                self._say(self.pub_say, t("ar.published_not_started", name=key, e=d["error"]), "warn")
            else:
                self._say(self.pub_say, t("ar.published_started", name=key))
            self._choose(key)
            self.tabs.setCurrentIndex(0)

        def done(d):
            if isinstance(d, dict) and d.get("key"):
                key = d["key"]
                self._req("POST", "loop", {"key": key, "action": "start", "model": model},
                          lambda r: started(r, key))
                return
            self.b_publish.setEnabled(True)
            err = (d or {}).get("error", "?")
            self._say(self.pub_say, t("ar.err", e="\n• " + err.replace("; ", "\n• ")), "bad")
        self._req("POST", "card/publish", {"card": self.card_from_form()}, done, timeout=120)

    def _reset_new(self):
        self._talk = []
        self._tried_ok = False
        self.n_chat.clear()
        for w in (self.f_id, self.f_objective, self.f_mname, self.f_unit, self.f_editable,
                  self.f_command, self.f_commit):
            w.clear()
        self.n_eval.clear()
        self.f_jcrit.clear()
        self.dr_expl.clear()
        self.try_say.clear()
        self.pub_say.clear()
        self.try_log.hide()
        self.b_try_log.hide()
        self._paint_steps()
