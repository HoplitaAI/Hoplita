import importlib.util
import math
import re
import time

from PyQt6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QFontMetricsF, QLinearGradient, QPainter,
                         QPainterPath, QPen, QRadialGradient, QRegion)
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea,
                             QSizePolicy, QSplitter, QStackedWidget, QToolTip, QVBoxLayout,
                             QWidget)

import kit
import living
from hoplita_i18n import t

_INK = "#e6edf7"
_RAIL = "#2a4049"
_CROSS = "#a9b6b5"
_CROSS_HOT = "#f87171"
_CROSS_BED = "#3a1d24"
_STATE_COL = {"working": "#38bdf8", "waiting": "#f5b800",
              "ended": "#8a9898", "idle": "#8a9898"}
_MAX_LINES = 24
_CLOCK_MAX = 14
_FRAME_MS = 33
_TURN_S = 1.1
_LAND_S = 0.6
_SETTLE_S = 0.7
_BEATS_S = 18.0
_WAVE_S = 0.9
_SLIDE_PX = 10
_PLAIN_SPIN = "◐"


def _said(text):
    out = []
    for ln in str(text or "").splitlines():
        ln = re.sub(r"^\s*(#{1,6}\s+|>\s?|```.*$|[-*+]\s+)", "", ln)
        if not re.fullmatch(r"[\s|:-]*", ln):
            out.append(ln)
    s = re.sub(r"!?\[([^\]]+)\]\([^)\s]+\)", r"\1", " ".join(" ".join(out).split()))
    s = re.sub(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", r"\2", s)
    return re.sub(r"`([^`]+)`", r"\1", s)


def ago(secs):
    secs = max(0, int(secs))
    if secs < 60:
        return t("ovw.secs", n=secs)
    if secs < 3600:
        return t("ovw.mins", n=secs // 60)
    if secs < 86400:
        return t("ovw.hours", n=secs // 3600)
    return t("ovw.days", n=secs // 86400)


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def _ease_out(p):
    p = min(1.0, max(0.0, p))
    return 1.0 - (1.0 - p) ** 3


def _mono():
    f = QFont()
    f.setFamilies(["DejaVu Sans Mono", "Menlo", "Consolas", "monospace"])
    f.setPixelSize(12)
    return f


def _tint(colour, alpha):
    c = QColor(colour)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def draw_arc(p, cx, cy, r, colour, now, width=1.6):
    rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
    p.setPen(QPen(_tint(colour, 0.22), width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(rect)
    p.setPen(QPen(QColor(colour), width, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap))
    start = -int(((now % _TURN_S) / _TURN_S) * 360 * 16)
    p.drawArc(rect, start, -270 * 16)


def draw_spot(p, x, y, r, colour, alpha):
    g = QRadialGradient(QPointF(x, y), r)
    g.setColorAt(0.0, _tint("#ffffff", alpha))
    g.setColorAt(0.22, _tint(colour, alpha))
    g.setColorAt(0.5, _tint(colour, alpha * 0.28))
    g.setColorAt(1.0, _tint(colour, 0.0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(QPointF(x, y), r, r)


def _one_line(text):
    text = re.sub(r"\s*[\r\n\t]\s*", " ", str(text or "")).rstrip()
    body, gap, tail = text.rpartition("  ")
    if gap and body.strip() and len(tail) <= _CLOCK_MAX and re.match(r"[<~≈]?\d", tail):
        return " ".join(body.split()) + "  " + tail
    return " ".join(text.split())


def line_key(line):
    key = line.get("key")
    if key:
        return str(key)
    return f"{line.get('kind', '')}:{str(line.get('text') or '').split('  ')[0]}"


class _Spin(QWidget):

    def __init__(self):
        super().__init__()
        self._colour = _STATE_COL["working"]
        self._now = 0.0
        self.setFixedSize(16, 16)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def frame(self, now):
        self._now = now
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_arc(p, 8, 8, 5.0, self._colour, self._now, 1.8)
        p.end()


class _Tree(QWidget):
    stop = pyqtSignal(str, str, str)

    def __init__(self):
        super().__init__()
        self.setObjectName("ovwTree")
        self.setFont(_mono())
        self._fm = QFontMetricsF(self.font())
        self._lh = int(self._fm.height()) + 3
        self._cell = self._fm.horizontalAdvance(_PLAIN_SPIN)
        self._cross_w = self._fm.horizontalAdvance("✕") + 10
        self._space = self._fm.horizontalAdvance(" ")
        self._recs = []
        self._now = time.monotonic()
        self._hover = -1
        self._hover_x = False
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)

    def set_lines(self, lines, now):
        prev = {r["key"]: r for r in self._recs}
        born = now - _LAND_S if not prev else now
        recs = []
        dirty = []
        for ln in [x for x in lines if isinstance(x, dict)][:_MAX_LINES]:
            key = line_key(ln)
            spin = ln.get("glyph") == "spin"
            rec = dict(ln)
            rec["key"] = key
            rec["text"] = _one_line(ln.get("text"))
            rec["spin"] = spin
            old = prev.get(key)
            if old is None:
                rec["born"] = born
                rec["settled"] = 0.0
            else:
                rec["born"] = old["born"]
                rec["settled"] = now if (old["spin"] and not spin) else old["settled"]
            recs.append(rec)
        n_old = len(self._recs)
        for i, rec in enumerate(recs):
            old = self._recs[i] if i < n_old else None
            if old is None or any(old.get(k) != rec.get(k) for k in
                                  ("key", "prefix", "glyph", "text", "color", "cancel")):
                dirty.append(i)
        self._recs = recs
        self._now = now
        if len(recs) != n_old:
            self.updateGeometry()
            self.update()
        else:
            for i in dirty:
                self.update(self._line_rect(i))

    def records(self):
        return [{k: v for k, v in r.items() if k != "_fit"} for r in self._recs]

    def text_lines(self):
        out = []
        for r in self._recs:
            glyph = _PLAIN_SPIN if r["spin"] else str(r.get("glyph") or "")
            out.append(f"{r.get('prefix') or ''}{glyph} {r.get('text') or ''}".rstrip())
        return out

    def moving(self, now):
        for r in self._recs:
            if r["spin"] or now - r["born"] < _LAND_S or \
                    (r["settled"] and now - r["settled"] < _SETTLE_S):
                return True
        return False

    def frame(self, now):
        self._now = now
        for i, r in enumerate(self._recs):
            settling = r["settled"] and now - r["settled"] < _SETTLE_S
            if r["spin"] or now - r["born"] < _LAND_S or settling:
                rect = self._line_rect(i)
                if settling and living.ENABLED:
                    rect = rect.adjusted(0, -self._lh, 0, self._lh)
                self.update(rect)
            if r["spin"] and living.ENABLED:
                way = self._way(i)
                if way:
                    x, y0, y1, _gx = way
                    self.update(QRect(int(x) - 9, int(y0) - 9, 18, int(y1 - y0) + 18))

    def _way(self, i):
        prefix = str(self._recs[i].get("prefix") or "")
        col = len(prefix) - 3
        if col < 0:
            return None
        j = next((j for j in range(i - 1, -1, -1)
                  if len(str(self._recs[j].get("prefix") or "")) <= col), None)
        if j is None:
            return None
        x = self._fm.horizontalAdvance(prefix[:col]) + self._cell / 2.0
        gx = self._fm.horizontalAdvance(prefix) + self._cell / 2.0
        return x, (j + 0.8) * self._lh, (i + 0.5) * self._lh, gx

    def _paint_ways(self, p, now):
        for i, r in enumerate(self._recs):
            way = self._way(i) if r["spin"] else None
            if way is None:
                continue
            x, y0, y1, gx = way
            down, across = y1 - y0, max(0.0, gx - 5.0 - x)
            whole = down + across
            colour = r.get("color") or "#38bdf8"
            lap = max(0.9, whole / 170.0)
            for k in range(2):
                head = ((now / lap + k / 2.0 + i * 0.37) % 1.0) * whole
                for j in range(9):
                    at = head - j * 3.4
                    if at < 0:
                        break
                    px, py = (x, y0 + at) if at <= down else (x + at - down, y1)
                    draw_spot(p, px, py, 7.0 - 0.45 * j, colour, 0.95 * (1.0 - j / 9.0) ** 1.5)

    def _split(self, r, avail):
        text = str(r.get("text") or "")
        cached = r.get("_fit")
        if cached and cached[0] == avail:
            return cached[1], cached[2]
        fm = self._fm
        body, tail = (text.rsplit("  ", 1) + [""])[:2] if "  " in text else (text, "")
        room = avail - (fm.horizontalAdvance(tail) + 2 * self._space if tail else 0)
        if room < 4 * self._cell:
            body, tail, room = text, "", avail
        body = fm.elidedText(body, Qt.TextElideMode.ElideRight, max(1.0, room))
        r["_fit"] = (avail, body, tail)
        return body, tail

    def sizeHint(self):
        return QSize(120, len(self._recs) * self._lh)

    def minimumSizeHint(self):
        return QSize(0, len(self._recs) * self._lh)

    def _line_rect(self, i):
        return QRect(0, i * self._lh, self.width(), self._lh)

    def line_at(self, pos):
        i = int(pos.y()) // self._lh if self._lh else -1
        return i if 0 <= i < len(self._recs) else -1

    def cross_rect(self, i):
        if not (0 <= i < len(self._recs)) or not self._recs[i].get("cancel"):
            return QRect()
        return QRect(int(self.width() - self._cross_w), i * self._lh,
                     int(self._cross_w), self._lh)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(self.font())
        now = self._now
        region = ev.region()
        w = self.width()
        lh = self._lh
        fm = self._fm
        for i, r in enumerate(self._recs):
            y = i * lh
            if not region.intersects(QRect(0, y, w, lh)):
                continue
            colour = r.get("color") or "#d3dcdb"
            land = _ease_out((now - r["born"]) / _LAND_S)
            settle = _ease_out((now - r["settled"]) / _SETTLE_S) if r["settled"] else 1.0
            if land < 1.0:
                p.fillRect(QRectF(0, y, w, lh), _tint(colour, 0.20 * (1.0 - land)))
            elif settle < 1.0:
                p.fillRect(QRectF(0, y, w, lh), _tint(colour, 0.14 * (1.0 - settle)))
            elif r["spin"] and living.ENABLED:
                at = ((now * 0.42 + i * 0.13) % 1.0) * (w + 260) - 130
                g = QLinearGradient(at - 130, 0, at + 130, 0)
                g.setColorAt(0.0, _tint(colour, 0.0))
                g.setColorAt(0.5, _tint(colour, 0.20))
                g.setColorAt(1.0, _tint(colour, 0.0))
                p.fillRect(QRectF(0, y, w, lh), g)
            x = _SLIDE_PX * (1.0 - land)
            prefix = str(r.get("prefix") or "")
            if prefix:
                p.setPen(QColor(_RAIL))
                p.drawText(QRectF(x, y, w, lh), Qt.AlignmentFlag.AlignVCenter, prefix)
                x += fm.horizontalAdvance(prefix)
            gx = x
            if r["spin"]:
                draw_arc(p, gx + self._cell / 2.0, y + lh / 2.0, 4.6, colour, now)
            else:
                glyph = str(r.get("glyph") or "")
                if glyph:
                    p.setPen(QColor(colour))
                    if settle < 1.0:
                        s = 1.0 + 0.6 * (1.0 - settle)
                        p.save()
                        p.translate(gx + self._cell / 2.0, y + lh / 2.0)
                        p.scale(s, s)
                        p.drawText(QRectF(-self._cell / 2.0, -lh / 2.0, self._cell * 2, lh),
                                   Qt.AlignmentFlag.AlignVCenter, glyph)
                        p.restore()
                    else:
                        p.drawText(QRectF(gx, y, w, lh), Qt.AlignmentFlag.AlignVCenter, glyph)
            x = gx + max(self._cell, fm.horizontalAdvance(
                _PLAIN_SPIN if r["spin"] else str(r.get("glyph") or ""))) + self._space
            right = w - (self._cross_w if r.get("cancel") else 2)
            body, tail = self._split(r, right - x)
            p.setPen(QColor(colour))
            if tail:
                tw = fm.horizontalAdvance(tail)
                p.drawText(QRectF(right - tw, y, tw, lh), Qt.AlignmentFlag.AlignVCenter, tail)
                right -= tw + 2 * self._space
            p.drawText(QRectF(x, y, max(1.0, right - x), lh),
                       Qt.AlignmentFlag.AlignVCenter, body)
            if r.get("cancel"):
                hot = i == self._hover and self._hover_x
                cr = self.cross_rect(i)
                if hot:
                    d = QRectF(cr.center().x() - 9, cr.center().y() - 9, 18, 18)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(_CROSS_BED))
                    p.drawEllipse(d)
                p.setPen(QColor(_CROSS_HOT if hot else _CROSS))
                p.drawText(QRectF(cr), Qt.AlignmentFlag.AlignCenter, "✕")
        if living.ENABLED:
            self._paint_ways(p, now)
            for i, r in enumerate(self._recs):
                f = (now - r["settled"]) / _SETTLE_S if r["settled"] else 1.0
                if f < 1.0:
                    x = fm.horizontalAdvance(str(r.get("prefix") or "")) + self._cell / 2.0
                    y, colour = (i + 0.5) * lh, r.get("color") or "#d3dcdb"
                    draw_spot(p, x, y, 16.0, colour, 0.8 * (1.0 - f) ** 2)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(_tint(colour, 0.9 * (1.0 - f)), 2.0 * (1.0 - f) + 0.3))
                    p.drawEllipse(QPointF(x, y), 4 + 20 * _ease_out(f), 4 + 20 * _ease_out(f))
        p.end()

    def _hit(self, pos):
        i = self.line_at(pos)
        return i, (i >= 0 and self.cross_rect(i).contains(pos))

    def mouseMoveEvent(self, ev):
        i, on_x = self._hit(ev.position().toPoint())
        if (i, on_x) != (self._hover, self._hover_x):
            for j in (self._hover, i):
                if j >= 0:
                    self.update(self._line_rect(j))
            self._hover, self._hover_x = i, on_x
        ev.ignore()

    def leaveEvent(self, ev):
        if self._hover >= 0:
            self.update(self._line_rect(self._hover))
        self._hover, self._hover_x = -1, False
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        _i, on_x = self._hit(ev.position().toPoint())
        if on_x and ev.button() == Qt.MouseButton.LeftButton:
            ev.accept()
        else:
            ev.ignore()

    def mouseReleaseEvent(self, ev):
        i, on_x = self._hit(ev.position().toPoint())
        if on_x and ev.button() == Qt.MouseButton.LeftButton:
            cancel = self._recs[i].get("cancel") or []
            if len(cancel) >= 2:
                self.stop.emit(str(cancel[0]), str(cancel[1]),
                               str(cancel[2]) if len(cancel) > 2 else "")
            ev.accept()
        else:
            ev.ignore()

    def event(self, ev):
        if ev.type() == QEvent.Type.ToolTip:
            i, _on_x = self._hit(ev.pos())
            tip = str(self._recs[i].get("tip") or "") if i >= 0 else ""
            if tip and tip != str(self._recs[i].get("text") or ""):
                QToolTip.showText(ev.globalPos(), tip, self, self._line_rect(i))
            else:
                QToolTip.hideText()
            return True
        return super().event(ev)


class _Card(QFrame):
    clicked = pyqtSignal(str)
    stop = pyqtSignal(str, str, str)

    def __init__(self, tab_id):
        super().__init__()
        self.tab_id = tab_id
        self.setObjectName("ovwCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.spin = _Spin()
        self.state = QLabel()
        self.state.setObjectName("ovwState")
        self.title = QLabel()
        self.title.setObjectName("ovwTitle")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.when = QLabel()
        self.when.setObjectName("ovwWhen")
        self.when.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.spin)
        head.addWidget(self.state)
        head.addWidget(self.title, 1)
        head.addWidget(self.when)
        lay.addLayout(head)
        for name in ("job", "goal"):
            lb = QLabel()
            lb.setObjectName("ovw_" + name)
            lb.setWordWrap(True)
            lb.setTextFormat(Qt.TextFormat.RichText)
            lay.addWidget(lb)
            setattr(self, name, lb)
        self.tree = _Tree()
        self.tree.stop.connect(self.stop.emit)
        lay.addSpacing(4)
        lay.addWidget(self.tree)
        lay.addSpacing(4)
        for name in ("last", "foot"):
            lb = QLabel()
            lb.setObjectName("ovw_" + name)
            lb.setWordWrap(True)
            lb.setTextFormat(Qt.TextFormat.RichText)
            lay.addWidget(lb)
            setattr(self, name, lb)
        lay.addStretch(1)
        self._skin = None
        self._state = "idle"
        self._texts = {}
        self.light = living.EdgeLight(self, 1.5, 8)

    def _set(self, label, text):
        if self._texts.get(label) != text:
            self._texts[label] = text
            label.setText(text)

    def moving(self, now):
        return self._state == "working" or self.tree.moving(now)

    def frame(self, now):
        if self._state == "working":
            self.spin.frame(now)
        self.tree.frame(now)
        if self.light.on and living.ENABLED:
            self.light.step()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if self.light.on and living.ENABLED:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.light.paint(p)
            p.end()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.tab_id)
        super().mouseReleaseEvent(ev)

    def paint(self, row, now):
        st = row.get("state", "idle")
        col = row.get("color") or "#3b82f6"
        scol = _STATE_COL.get(st, "#8a9898")
        skin = (st, col, bool(row.get("active")))
        if skin != self._skin:
            self._skin = skin
            self.setStyleSheet(
                f"#ovwCard {{ background:#0b1214; border:1px solid "
                f"{_INK if row.get('active') else '#131f23'}; "
                f"border-left:3px solid {col}; border-radius:8px; }} "
                f"#ovwCard:hover {{ background:#131f23; }} "
                f"#ovwCard QLabel {{ background:transparent; border:none; }} "
                f"#ovwTitle {{ color:{_INK}; font-size:14px; font-weight:600; }} "
                f"#ovwState {{ color:{scol}; font-size:13px; font-weight:600; }} "
                f"#ovwWhen {{ color:{scol}; font-size:12px; }} "
                f"#ovw_job, #ovw_goal {{ color:#d3dcdb; font-size:12px; }} "
                f"#ovw_last {{ color:{_INK}; font-size:12px; }} "
                f"#ovw_foot {{ color:#a9b6b5; font-size:12px; }}")
        self._state = st
        self.light.on = st == "working"
        self.spin.setVisible(st == "working")
        glyph = {"waiting": "⏸ ", "ended": "⏹ ", "idle": "· "}.get(st, "")
        self._set(self.state, f"{glyph}{t('ovw.state_' + st)}")
        self._set(self.title, row.get("title", ""))
        self._set(self.when, ago(row["since"]) if row.get("since") is not None else "")
        self.when.ensurePolished()
        self.when.setMinimumWidth(self.when.fontMetrics().horizontalAdvance(
            re.sub(r"\d", "0", self.when.text())) + 1)
        job = row.get("job") or ""
        if job:
            nxt = row.get("next_run") or ""
            self._set(self.job, "⏰ " + _esc(job)
                      + (" · " + _esc(t("ovw.next", when=nxt)) if nxt else ""))
        self.job.setVisible(bool(job))
        goal = row.get("goal") or ""
        self._set(self.goal, "🎯 " + _esc(goal[:160]))
        self.goal.setVisible(bool(goal))
        lines = row.get("tree") or []
        self.tree.set_lines(lines, now)
        self.tree.setVisible(bool(lines))
        last = _said(row.get("last"))
        if len(last) > 220:
            last = last[:220] + "…"
        self._set(self.last, _esc(last) if last else
                  f"<i>{_esc(t('ovw.empty'))}</i>")
        foot = [x for x in row.get("foot") or [] if x]
        self._set(self.foot, " · ".join(_esc(x) for x in foot))
        self.foot.setVisible(bool(foot))

    def tree_text(self):
        return self.tree.text_lines()


class _Row(QFrame):
    picked = pyqtSignal(str)
    opened = pyqtSignal(str)

    def __init__(self, tab_id):
        super().__init__()
        self.tab_id = tab_id
        self.setObjectName("ovwRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.spin = _Spin()
        self.mark = QLabel()
        self.mark.setObjectName("ovwRowMark")
        self.mark.setFixedSize(16, 16)
        self.title = QLabel()
        self.title.setObjectName("ovwRowTitle")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        head.addWidget(self.spin)
        head.addWidget(self.mark)
        head.addWidget(self.title, 1)
        lay.addLayout(head)
        self.when = QLabel()
        self.when.setObjectName("ovwRowWhen")
        self.when.setContentsMargins(24, 0, 0, 0)
        lay.addWidget(self.when)
        self._skin = None
        self._state = "idle"
        self._texts = {}
        self._title = ""
        self._colour = "#3b82f6"
        self._beats = []
        self._calls = None
        self._ended = 0.0
        self._now = 0.0

    def _set(self, label, text):
        if self._texts.get(label) != text:
            self._texts[label] = text
            label.setText(text)

    def paint(self, row, picked, now):
        st = row.get("state", "idle")
        col = row.get("color") or "#3b82f6"
        scol = _STATE_COL.get(st, "#8a9898")
        skin = (st, col, picked)
        if skin != self._skin:
            self._skin = skin
            self.setStyleSheet(
                f"#ovwRow {{ background:{'#131f23' if picked else '#0b1214'}; border:1px solid "
                f"{_INK if picked else '#131f23'}; border-left:3px solid {col}; "
                f"border-radius:8px; }} "
                f"#ovwRow:hover {{ background:#131f23; }} "
                f"#ovwRow QLabel {{ background:transparent; border:none; }} "
                f"#ovwRowTitle {{ color:{_INK}; font-size:13px; font-weight:600; }} "
                f"#ovwRowMark {{ color:{scol}; font-size:13px; }} "
                f"#ovwRowWhen {{ color:{scol}; font-size:12px; }}")
        if self._state == "working" and st != "working" and living.ENABLED:
            self._ended = now
        self._state, self._colour = st, col
        self._feel(row.get("tree") or [], now)
        self.spin.setVisible(st == "working")
        self.mark.setVisible(st != "working")
        self._set(self.mark, {"waiting": "⏸", "ended": "⏹"}.get(st, "·"))
        self._title = row.get("title", "")
        self._fit_title()
        when = t("ovw.state_" + st)
        if row.get("since") is not None:
            when += " · " + ago(row["since"])
        self._set(self.when, when)
        self.setToolTip(self._title + "\n" + when)

    def _fit_title(self):
        room = max(80, self.width() - 70)
        self._set(self.title, QFontMetricsF(self.title.font()).elidedText(
            self._title, Qt.TextElideMode.ElideRight, room))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit_title()

    def _feel(self, lines, now):
        seen = {line_key(x): (x.get("glyph") == "spin", x.get("color") or "#d3dcdb",
                              x.get("glyph") == "✗")
                for x in lines if isinstance(x, dict) and x.get("kind") in ("step", "agent_step")}
        was, self._calls = self._calls, seen
        if was is None:
            return
        for k, (runs, colour, failed) in seen.items():
            if k not in was:
                self._beats.append((now, "#ff7a45" if failed else colour, 1.0))
            elif was[k][0] and not runs:
                self._beats.append((now, "#ff7a45" if failed else "#9fe08a", 0.7))
        self._beats = [b for b in self._beats if now - b[0] < _BEATS_S][-60:]

    def moving(self, now):
        return self._state == "working" or now - self._ended < _WAVE_S

    def frame(self, now):
        self._now = now
        if self._state == "working":
            self.spin.frame(now)
        if living.ENABLED:
            self.update()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if not living.ENABLED:
            return
        now, w, h = self._now, self.width(), self.height()
        since = now - self._ended
        if self._state != "working" and not 0 <= since < _WAVE_S:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._state == "working":
            g = QLinearGradient(0, 0, 46, 0)
            g.setColorAt(0.0, _tint(self._colour, 0.30 + 0.10 * math.sin(now * 2.6)))
            g.setColorAt(1.0, _tint(self._colour, 0.0))
            p.fillRect(QRectF(1, 1, 46, h - 2), g)
            draw_spot(p, 2, h - (now * 0.7 % 1.0) * h, 13, self._colour, 0.95)
            self._paint_pulse(p, now)
        else:
            f = since / _WAVE_S
            at = _ease_out(f) * (w + 120) - 60
            g = QLinearGradient(at - 90, 0, at + 26, 0)
            g.setColorAt(0.0, _tint("#beffec", 0.0))
            g.setColorAt(0.8, _tint("#beffec", 0.42 * (1.0 - f)))
            g.setColorAt(1.0, _tint("#beffec", 0.0))
            p.fillRect(QRectF(1, 1, w - 2, h - 2), g)
        p.end()

    def _paint_pulse(self, p, now):
        words = QFontMetricsF(self.when.font()).horizontalAdvance(self.when.text())
        x0 = self.when.x() + 24 + words + 14
        x1 = self.width() - 14.0
        if x1 - x0 < 24:
            return
        y = self.when.geometry().center().y() + 1.0
        speed = (x1 - x0) / _BEATS_S
        beats = [(x1 - (now - at) * speed, c, tall) for at, c, tall in self._beats
                 if now - at < _BEATS_S]
        path = QPainterPath()
        n = int((x1 - x0) / 1.5)
        for i in range(n + 1):
            x = x0 + i * (x1 - x0) / n
            when = now - (x1 - x) / speed
            v = 1.3 * math.sin(when * 5.1) * math.sin(when * 1.7)
            for bx, _c, tall in beats:
                d = (x - bx) / 2.2
                if abs(d) < 4:
                    v += tall * 9.0 * (math.exp(-d * d) - 0.45 * math.exp(-(d - 1.9) ** 2))
            (path.lineTo if i else path.moveTo)(x, y - v)
        g = QLinearGradient(x0, 0, x1, 0)
        g.setColorAt(0.0, _tint(self._colour, 0.0))
        g.setColorAt(0.5, _tint(self._colour, 0.55))
        g.setColorAt(1.0, _tint(_INK, 1.0))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(g, 1.4))
        p.drawPath(path)
        for bx, c, tall in beats:
            a = (bx - x0) / (x1 - x0)
            draw_spot(p, bx, y - tall * 8.0, 8.0, c, 0.95 * max(0.0, a) ** 0.6)
        draw_spot(p, x1, y - 1.3 * math.sin(now * 5.1) * math.sin(now * 1.7), 9.0, self._colour, 1.0)

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(self.tab_id)
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.opened.emit(self.tab_id)
        super().mouseDoubleClickEvent(ev)


class TabsOverview(QWidget):
    open_tab = pyqtSignal(str)
    stop_turn = pyqtSignal(str)
    stop_job = pyqtSignal(str, str)
    open_conv = pyqtSignal(str)
    neural_asked = pyqtSignal()
    forget_case = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("tabsOverview")
        self.setStyleSheet("#tabsOverview { background:#0b1214; }")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(10)
        self.head = QLabel()
        self.head.setObjectName("ovwHead")
        self.head.setStyleSheet(f"QLabel {{ color:{_INK}; font-size:16px; "
                                "font-weight:600; background:transparent; }")
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(self.head)
        views = ["list", "neural"] + (["camp"] if importlib.util.find_spec("PyQt6.QtWebEngineWidgets") else [])
        self.view = kit.Choice(views, {v: t("ovw.view_" + v) for v in views})
        self.view.setCurrentText("list")
        self.view.currentTextChanged.connect(self._show_view)
        top.addWidget(self.view)
        top.addStretch(1)
        outer.addLayout(top)
        self.sub = QLabel(t("ovw.sub"))
        self.sub.setWordWrap(True)
        self.sub.setStyleSheet(f"QLabel {{ color:{_INK}; font-size:12px; "
                               "background:transparent; }")
        outer.addWidget(self.sub)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(6)
        split.setStyleSheet("QSplitter::handle { background:#0b1214; }")
        left = QScrollArea()
        left.setWidgetResizable(True)
        left.setFrameShape(QFrame.Shape.NoFrame)
        left.setStyleSheet("QScrollArea { background:transparent; }")
        left.setMinimumWidth(200)
        left.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lbody = QWidget()
        lbody.setStyleSheet("background:transparent;")
        self.list = QVBoxLayout(lbody)
        self.list.setContentsMargins(0, 0, 6, 0)
        self.list.setSpacing(6)
        self.list.setAlignment(Qt.AlignmentFlag.AlignTop)
        left.setWidget(lbody)
        self.detail = QScrollArea()
        self.detail.setWidgetResizable(True)
        self.detail.setFrameShape(QFrame.Shape.NoFrame)
        self.detail.setStyleSheet("QScrollArea { background:transparent; }")
        split.addWidget(left)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([260, 640])
        self.pages = QStackedWidget()
        self.pages.addWidget(split)
        outer.addWidget(self.pages, 1)
        self.neural = None
        self._hold = QWidget(self)
        self._hold.hide()
        self.rows_w = {}
        self.cards = {}
        self.picked = None
        self._order = []
        self._rows = []
        self._head = ""
        self._pulse = QTimer(self)
        self._pulse.setInterval(_FRAME_MS)
        self._pulse.timeout.connect(self._frame)

    def _show_view(self, which):
        agents = which in ("neural", "camp")
        if agents and self.neural is None:
            from neural_view import NeuralView
            self.neural = NeuralView()
            self.neural.open_conv.connect(self.open_conv.emit)
            self.neural.forget.connect(self.forget_case.emit)
            self.pages.addWidget(self.neural)
        self.pages.setCurrentIndex(1 if agents else 0)
        self.sub.setText(t("camp.sub" if which == "camp" else "sib.sub" if agents else "ovw.sub"))
        if agents:
            self.neural.show_camp(which == "camp")
            self.neural_asked.emit()

    def on_neural(self):
        return self.view.currentText() in ("neural", "camp")

    def _on_stop(self, kind, tab_id, job_id):
        if kind == "turn":
            self.stop_turn.emit(tab_id)
        elif kind == "job" and job_id:
            self.stop_job.emit(tab_id, job_id)

    def select(self, tab_id):
        card = self.cards.get(tab_id)
        if card is None:
            return
        self.picked = tab_id
        if self.detail.widget() is card:
            return
        old = self.detail.takeWidget()
        if old is not None:
            old.hide()
            old.setParent(self._hold)
        self.detail.setWidget(card)
        card.show()
        now = time.monotonic()
        for r in self._rows:
            w = self.rows_w.get(r["id"])
            if w is not None:
                w.paint(r, r["id"] == tab_id, now)

    def update_rows(self, rows):
        self._rows = list(rows)
        now = time.monotonic()
        n = len(rows)
        busy = sum(1 for r in rows if r.get("state") == "working")
        wait = sum(1 for r in rows if r.get("state") == "waiting")
        parts = [t("ovw.head_tab" if n == 1 else "ovw.head_tabs", n=n), t("ovw.head_busy", n=busy)]
        if wait:
            parts.append(t("ovw.head_wait", n=wait))
        head = " · ".join(parts)
        if head != self._head:
            self._head = head
            self.head.setText(head)
        ids = [r["id"] for r in rows]
        if ids != self._order:
            while self.list.count():
                self.list.takeAt(0)
            for gone in set(self.cards) - set(ids):
                card = self.cards.pop(gone)
                if self.detail.widget() is card:
                    self.detail.takeWidget()
                card.deleteLater()
                self.rows_w.pop(gone).deleteLater()
                if gone == self.picked:
                    self.picked = None
            for tid in ids:
                row = self.rows_w.get(tid)
                if row is None:
                    row = _Row(tid)
                    row.picked.connect(self.select)
                    row.opened.connect(self.open_tab.emit)
                    self.rows_w[tid] = row
                    card = _Card(tid)
                    card.clicked.connect(self.open_tab.emit)
                    card.stop.connect(self._on_stop)
                    card.setParent(self._hold)
                    self.cards[tid] = card
                self.list.addWidget(row)
            self.list.addStretch(1)
            self._order = ids
        if self.picked not in self.cards:
            self.picked = None
        if self.picked is None and rows:
            self.select(next((r["id"] for r in rows if r.get("active")), rows[0]["id"]))
        for r in rows:
            self.rows_w[r["id"]].paint(r, r["id"] == self.picked, now)
            self.cards[r["id"]].paint(r, now)
        if any(w.moving(now) for d in (self.cards, self.rows_w) for w in d.values()):
            if not self._pulse.isActive():
                self._pulse.start()
        else:
            self._pulse.stop()

    def _frame(self):
        if not self.isVisible():
            self._pulse.stop()
            return
        now = time.monotonic()
        alive = False
        for r in self.rows_w.values():
            if r.moving(now):
                alive = True
                r.frame(now)
        for tid, c in self.cards.items():
            if c.moving(now):
                alive = True
                if tid == self.picked:
                    c.frame(now)
        if not alive:
            self._pulse.stop()

    def tree_text(self, tab_id):
        c = self.cards.get(tab_id)
        return c.tree_text() if c is not None else []


def state_since(started, now=None):
    if not started:
        return None
    return (now or time.time()) - started
