#!/usr/bin/env python3

import math
import os
import random
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSplitter,
                             QStackedWidget, QVBoxLayout, QWidget)

import agent_cases
import living
from hoplita_i18n import t
from outcome_card import Card, plain as _plain, short as _short
from tabs_overview import _tint, ago, draw_spot

INK, SOFT, HOT = "#e6edf7", "#a9b6b5", "#ffb38a"
COLOURS = ("#5ad1c0", "#efc983", "#a5b4ff", "#7fd6a0", "#c89bff", "#6fb7f0", "#f0a0b8")
IDLE = "#7d9096"
FRAME_MS = 40
FLY_S = 1.8
FRESH_S = 30
OWN_FILES = 2
MAX_AGENTS = 24
MAX_CASES = 60
MAX_COUNCILS = 3


def _font(px, bold=False):
    f = QFont()
    f.setPixelSize(px)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


class Map(QWidget):
    picked = pyqtSignal(str)
    opened = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(260)
        self.setMouseTracking(True)
        self.agents, self.files, self.links, self.key = {}, {}, [], {}
        self.pos, self.goal, self.colour = {}, {}, {}
        self.path = ()
        self.route = ()
        self.pick = ""
        self.flights = []
        self.mute = set()
        self._dust = {}
        self._clock = QTimer(self)
        self._clock.setInterval(FRAME_MS)
        self._clock.timeout.connect(self._frame)

    def show_picture(self, agents):
        live = [a for a in agents if a.get("live")]
        rest = sorted((a for a in agents if not a.get("live")), key=lambda a: -(a.get("t0") or 0))
        old = [a for a in rest if a.get("kind") == "council"][MAX_COUNCILS:]
        rest = [a for a in rest if a not in old]
        far = [a for a in rest if a.get("kind") == "far"]
        rest = [a for a in rest if a not in far]
        keep = (live + far + rest)[:MAX_AGENTS]
        self.agents = {a["id"]: a for a in keep}
        self.key = {a["id"]: a["key"] for a in keep}
        for a in keep:
            self.tint(self.key[a["id"]])
        users = {}
        for a in live:
            for f in a.get("files") or {}:
                users.setdefault(f, []).append(a["id"])
        shown = {f: u for f, u in users.items() if len(u) > 1}
        for a in live:
            own = [f for f, works in reversed(list((a.get("files") or {}).items()))
                   if works and f not in shown][:OWN_FILES]
            shown.update({f: [a["id"]] for f in own})
        self.files = shown
        self.links = [(self.key[u], "f:" + f) for f, us in shown.items() for u in us]
        self.links += [(self.key[a["id"]], self.key[a["parent"]]) for a in keep
                       if a.get("parent") in self.agents]
        self._place()
        if self.pick and self.pick not in self.agents:
            self.pick = ""
        self._wake()

    def tint(self, key):
        return self.colour.setdefault(key, COLOURS[len(self.colour) % len(COLOURS)])

    def nodes(self):
        return [self.key[i] for i in self.agents] + ["f:" + f for f in self.files]

    def _place(self):
        nodes = self.nodes()
        same = getattr(self, "_shape", None) == (sorted(nodes), sorted(self.links), self.size())
        if same:
            return
        self._shape = (sorted(nodes), sorted(self.links), self.size())
        w, h = max(300, self.width()), max(200, self.height())
        p = {}
        n = max(1, len(self.agents))
        for i, k in enumerate(nodes):
            if k in self.goal:
                p[k] = list(self.goal[k])
                continue
            near = [self.goal.get(b if a == k else a) or p.get(b if a == k else a)
                    for a, b in self.links if k in (a, b)]
            near = [q for q in near if q]
            r = random.Random(k)
            if near:
                p[k] = [sum(q[0] for q in near) / len(near) + r.uniform(-60, 60),
                        sum(q[1] for q in near) / len(near) + r.uniform(-60, 60)]
            else:
                ang = 2 * math.pi * i / n + 0.5 + r.uniform(-.2, .2)
                p[k] = [w / 2 + math.cos(ang) * w * .3, h / 2 + math.sin(ang) * h * .28]
        link = set(self.links)
        for step in range(220):
            cool = 1 - step / 220
            for i, a in enumerate(nodes):
                for b in nodes[i + 1:]:
                    dx, dy = p[a][0] - p[b][0], (p[a][1] - p[b][1]) * 1.7
                    d = math.hypot(dx, dy) or 1.0
                    both_files = a[:2] == "f:" and b[:2] == "f:"
                    want = 120 if both_files else 260 if "f:" not in (a[:2], b[:2]) else 150
                    if d < want:
                        push = (want - d) / d * .5 * cool
                        for q, s in ((a, 1), (b, -1)):
                            p[q][0] += s * dx * push
                            p[q][1] += s * dy / 1.7 * push
                    elif d > 270 and ((a, b) in link or (b, a) in link):
                        pull = (d - 270) / d * .12 * cool
                        for q, s in ((a, -1), (b, 1)):
                            p[q][0] += s * dx * pull
                            p[q][1] += s * dy / 1.7 * pull
            for k in nodes:
                p[k][0] = min(w - 100, max(100, p[k][0]))
                p[k][1] = min(h - 66, max(44, p[k][1]))
        self.mute = self._apart(nodes, p, w, h)
        self.goal = {k: tuple(v) for k, v in p.items()}
        for k in nodes:
            self.pos.setdefault(k, self.goal[k])

    def _apart(self, nodes, p, w, h, mute=()):
        small = {self.key[i] for i, a in self.agents.items() if a.get("parent")}
        fm = QFontMetricsF(_font(12, True))

        def room(k):
            if k[2:] in mute and k[:2] == "f:":
                return 6, 6, 6
            if k[:2] == "f:":
                return min(184, fm.horizontalAdvance(os.path.basename(k[2:]))) / 2 + 5, 7, 27
            return 97, 24, 64 if k in small else 71
        box = {k: room(k) for k in nodes}

        def over(a, b):
            (wa, ua, da), (wb, ub, db) = box[a], box[b]
            return (wa + wb - abs(p[a][0] - p[b][0]),
                    (da + ub if p[a][1] <= p[b][1] else db + ua) - abs(p[a][1] - p[b][1]))
        for _step in range(160):
            moved = False
            for i, a in enumerate(nodes):
                for b in nodes[i + 1:]:
                    x, y = over(a, b)
                    if x <= 0 or y <= 0:
                        continue
                    moved = True
                    axis, by = (0, x) if x < y * 1.6 else (1, y)
                    way = 1 if p[a][axis] > p[b][axis] else -1
                    for k, s in ((a, way), (b, -way)):
                        p[k][axis] += s * (by / 2 + .5)
                        p[k][0] = min(w - box[k][0], max(box[k][0], p[k][0]))
                        p[k][1] = min(h - box[k][2], max(box[k][1], p[k][1]))
            if not moved:
                return set(mute)
        if mute:
            return set(mute)
        alone = {f for f, users in self.files.items() if len(users) < 2}
        return self._apart(nodes, p, w, h, alone) if alone else set()

    def fly(self, a, b):
        if a in self.agents and b in self.agents and living.ENABLED:
            self.flights.append((self.key[a], self.key[b], time.monotonic()))
            self._wake()

    def light(self, ids=(), route=()):
        self.path, self.route = tuple(ids), tuple(route)
        self.update()

    def _moving(self):
        return bool(self.flights) or any(
            abs(self.pos[k][0] - g[0]) + abs(self.pos[k][1] - g[1]) > .6
            for k, g in self.goal.items()) or (
                living.ENABLED and any(a["live"] for a in self.agents.values()))

    def _wake(self):
        if self.isVisible() and self._moving() and not self._clock.isActive():
            self._clock.start()
        self.update()

    def _frame(self):
        now = time.monotonic()
        self.flights = [f for f in self.flights if now - f[2] < FLY_S]
        for k, g in self.goal.items():
            x, y = self.pos.get(k, g)
            self.pos[k] = (x + (g[0] - x) * .18, y + (g[1] - y) * .18) if living.ENABLED else g
        if not self.isVisible() or not self._moving():
            self._clock.stop()
        self.update()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._wake()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.agents:
            self._place()
            self.pos = dict(self.goal)

    def _at(self, pt):
        best = min(((math.hypot(pt.x() - self.pos[self.key[i]][0], pt.y() - self.pos[self.key[i]][1]), i)
                    for i in self.agents), default=(99, ""))
        return best[1] if best[0] < 46 else ""

    def mouseMoveEvent(self, ev):
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._at(ev.position())
                       else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, ev):
        i = self._at(ev.position())
        self.pick = "" if i == self.pick else i
        self.path = self.route = ()
        self.picked.emit(self.pick)
        self.update()

    def mouseDoubleClickEvent(self, ev):
        i = self._at(ev.position())
        if i:
            self.opened.emit(self.agents[i]["conv"])

    @staticmethod
    def _curve(a, b, bend=.13):
        mx, my = (a[0] + b[0]) / 2 - (b[1] - a[1]) * bend, (a[1] + b[1]) / 2 + (b[0] - a[0]) * bend
        return a, (mx, my), b

    @staticmethod
    def _on(c, u):
        (x0, y0), (x1, y1), (x2, y2) = c
        v = 1 - u
        return v * v * x0 + 2 * u * v * x1 + u * u * x2, v * v * y0 + 2 * u * v * y1 + u * u * y2

    def _dim(self, *ids):
        if self.path:
            return not any(i in self.path for i in ids)
        if self.pick:
            return self.pick not in ids
        return False

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.monotonic()
        by_key = {self.key[i]: i for i in self.agents}
        if not self.agents:
            p.setFont(_font(13))
            p.setPen(QColor(SOFT))
            p.drawText(QRectF(self.rect()).adjusted(40, 0, -40, 0), int(
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), t("sib.empty"))
            p.end()
            return
        for a, b in self.links:
            i = by_key.get(a)
            shared = b[:2] == "f:" and len(self.files.get(b[2:], ())) > 1
            c = self._curve(self.pos[a], self.pos[b])
            path = QPainterPath(QPointF(*c[0]))
            path.quadTo(QPointF(*c[1]), QPointF(*c[2]))
            alpha = .85 if shared else .45
            if self._dim(i, by_key.get(b)):
                alpha = .12
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_tint(self.colour[a], alpha), 1.7 if shared else 1.1))
            p.drawPath(path)
        for f, us in self.files.items():
            x, y = self.pos["f:" + f]
            shared, dim = len(us) > 1, self._dim(*us)
            if shared and not dim:
                draw_spot(p, x, y, 22, HOT, .85)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_tint("#ffd9c2" if shared else "#8fa3a6", .25 if dim else 1))
            p.drawEllipse(QPointF(x, y), 4.5 if shared else 3.2, 4.5 if shared else 3.2)
            if f not in self.mute:
                self._words(p, x, y + 9, os.path.basename(f), 12, "#ffd9c2" if shared else SOFT, dim, shared)
        for i, a in self.agents.items():
            self._agent(p, i, a, now)
        for a, b, t0 in self.flights:
            if a not in self.pos or b not in self.pos:
                continue
            c = self._curve(self.pos[a], self.pos[b], .3)
            u = min(1.0, (now - t0) / (FLY_S * .8))
            u = u * u * (3 - 2 * u)
            for j in range(16):
                if u - j * .018 > 0:
                    x, y = self._on(c, u - j * .018)
                    draw_spot(p, x, y, 13 - j * .6, HOT, .95 * (1 - j / 16) ** 1.4)
        for way in self.route:
            if not all(i in self.key for i in way):
                continue
            c = self._curve(*(self.pos[self.key[i]] for i in way), .3)
            path = QPainterPath(QPointF(*c[0]))
            path.quadTo(QPointF(*c[1]), QPointF(*c[2]))
            p.setPen(QPen(QColor(HOT), 2.2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
            draw_spot(p, *self._on(c, .93), 11, HOT, 1)
        p.end()

    def _agent(self, p, i, a, now):
        k = self.key[i]
        x, y = self.pos[k]
        live, dim = a["live"], self._dim(i)
        far = a.get("kind") == "far"
        col = self.colour[k] if live or far and a.get("online") else IDLE
        size = 20 if a.get("parent") else 27
        weight = .3 if dim else 1.0
        breath = 1 + (.06 * math.sin(now * 1.6 + x) if live and living.ENABLED else 0)
        draw_spot(p, x, y, size * 2.5 * breath, col, (.55 if live else .22) * weight)
        if live:
            dust = self._dust.get(k)
            if dust is None:
                r = random.Random(k)
                dust = self._dust[k] = [(r.random() * math.tau, .5 + abs(r.gauss(0, .5)),
                                         r.uniform(.6, 1.6), r.uniform(.3, .95), r.uniform(.05, .22))
                                        for _ in range(size * 3)]
            p.setPen(Qt.PenStyle.NoPen)
            turn = now if living.ENABLED else 0
            for ang, d, s, al, v in dust:
                g = ang + turn * v
                p.setBrush(_tint(col, al * weight))
                p.drawEllipse(QPointF(x + math.cos(g) * d * size, y + math.sin(g) * d * size), s, s)
        p.setPen(QPen(QColor(INK), 1.6) if i == self.pick else Qt.PenStyle.NoPen)
        p.setBrush(_tint(col, weight))
        p.drawEllipse(QPointF(x, y), size * .34, size * .34)
        if a.get("kind") == "council":
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(_tint(col, .8 * weight), 1.4))
            p.drawEllipse(QPointF(x, y), size * .72, size * .72)
        self._words(p, x, y + size + 6, a["title"] or t("sib.untitled"), 13, INK, dim, True)
        self._words(p, x, y + size + 24, self.state(a), 12, SOFT, dim, False)

    @staticmethod
    def state(a):
        live = a["live"]
        if a.get("kind") == "council":
            return t("sib.deliberating" if live else "sib.concluded")
        if a.get("kind") == "far":
            return t("sib.far_works" if live else "sib.far_ready" if a.get("online") else "fed.offline")
        if live:
            return a["doing"] or t("ovw.state_working")
        return t("ovw.state_idle")

    def _words(self, p, x, y, text, px, colour, dim, bold):
        f = _font(px, bold)
        fm = QFontMetricsF(f)
        s = fm.elidedText(" ".join(str(text).split()), Qt.TextElideMode.ElideRight, 184)
        p.setFont(f)
        p.setPen(_tint(colour, .35 if dim else 1))
        p.drawText(QRectF(x - 96, y, 192, fm.height() + 2), int(Qt.AlignmentFlag.AlignHCenter), s)


class _Row(QFrame):
    clicked = pyqtSignal(str)

    def __init__(self, case):
        super().__init__()
        self.cid = case["id"]
        self.setObjectName("row")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("QFrame#row { background:transparent; border:none; border-bottom:1px solid #16262c; } "
                           "QFrame#row:hover { background:#14242a; }")
        box = QVBoxLayout(self)
        box.setContentsMargins(10, 9, 10, 9)
        box.setSpacing(3)
        self.title = _label(_short(case["title"], 150) or t("sib.untitled"), 14, INK, True)
        box.addWidget(self.title)
        names = "  ·  ".join(_short(n, 28) or t("sib.untitled") for n in case["names"][:5])
        if len(case["names"]) > 5:
            names += f"  ·  +{len(case['names']) - 5}"
        box.addWidget(_label(names, 13, "#c9d6d8"))
        self.state = _label("", 12, HOT if case["open"] else SOFT)
        box.addWidget(self.state)
        self.when(case)

    @staticmethod
    def of(case):
        return case["id"], case["title"], tuple(case["names"]), len(case["steps"]), case["open"]

    def when(self, case):
        n = len(case["steps"])
        state = t("sib.case_open") if case["open"] else ago(time.time() - case["t"])
        self.state.setText(f"{state}  ·  " + (t("sib.steps", n=n) if n > 1 else t("sib.step_1")))

    def mousePressEvent(self, ev):
        self.clicked.emit(self.cid)


class _Step(QWidget):
    clicked = pyqtSignal(int)

    def __init__(self, s, colour, first, last):
        super().__init__()
        self.s, self.colour, self.first, self.last, self.on = s, colour, first, last, False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        box = QVBoxLayout(self)
        box.setContentsMargins(34, 8, 10, 10)
        box.setSpacing(3)
        box.addWidget(_label(self.head(s), 13, INK, True))
        self.text = _label("", 13, "#dbe5e6")
        box.addWidget(self.text)
        self.open(False)

    @staticmethod
    def head(s):
        at = time.localtime(s.get("t") or 0)
        when = time.strftime("%H:%M" if at[:3] == time.localtime()[:3] else "%d/%m %H:%M", at)
        a, b = _short(s.get("title"), 40) or t("sib.untitled"), _short(s.get("other_title"), 40) or t("sib.untitled")
        return f"{when}   " + t("sib.does_" + s["kind"], a=a, b=b)

    def words(self):
        s = self.s
        if s["kind"] == "met":
            return s.get("file") or ""
        if s["kind"] == "changed":
            return s.get("doing") or ""
        return _plain(s.get("text") or "")

    def open(self, on):
        self.on = on
        w = self.words()
        self.text.setText(w if on else _short(w, 220))
        self.text.setVisible(bool(w.strip()))
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.on:
            p.fillRect(self.rect(), QColor("#1b3037"))
        x, y = 16, 18
        p.setPen(QPen(QColor("#35515a"), 2))
        p.drawLine(QPointF(x, 0 if not self.first else y), QPointF(x, self.height() if not self.last else y))
        p.setPen(Qt.PenStyle.NoPen)
        if self.s["kind"] in ("told", "asked", "answered", "concluded", "ended"):
            draw_spot(p, x, y, 13, self.colour, .8)
        p.setBrush(QColor(self.colour))
        p.drawEllipse(QPointF(x, y), 5, 5)
        p.end()

    def mousePressEvent(self, ev):
        self.clicked.emit(self.s["n"])


def _label(text, px, colour, bold=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(True)
    w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    w.setStyleSheet(f"QLabel {{ color:{colour}; font-size:{px}px; font-weight:{600 if bold else 400}; "
                    f"background:transparent; border:none; }}")
    return w


def _button(text):
    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet(f"QPushButton {{ color:{INK}; background:#14242a; border:1px solid #2a4049; border-radius:7px; "
                    f"padding:5px 12px; font-size:13px; }} QPushButton:hover {{ background:#1d343c; }}")
    return b


def _column(*above):
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setStyleSheet("QScrollArea { background:transparent; }")
    body = QWidget()
    body.setStyleSheet("background:transparent;")
    out = QVBoxLayout(body)
    out.setContentsMargins(0, 0, 6, 0)
    for w in above:
        out.addWidget(w)
    lay = QVBoxLayout()
    lay.setSpacing(0)
    out.addLayout(lay, 1)
    lay.addStretch(1)
    scroll.setWidget(body)
    return scroll, lay


def _fill(lay, rows):
    while lay.count() > 1:
        w = lay.takeAt(0).widget()
        if w is not None:
            w.setParent(None)
            w.deleteLater()
    for i, w in enumerate(rows):
        lay.insertWidget(i, w)
        w.show()
    lay.activate()


class NeuralView(QWidget):
    open_conv = pyqtSignal(str)
    forget = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setStyleSheet("QSplitter::handle { background:#0b1214; }")
        self.map = Map()
        self.map.picked.connect(self._pick)
        self.map.opened.connect(self.open_conv.emit)
        self.camp = None
        self.drawing = QStackedWidget()
        self.drawing.addWidget(self.map)
        self.split.addWidget(self.drawing)
        self.side = QStackedWidget()
        self.side.setMinimumWidth(320)
        self.split.addWidget(self.side)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.setSizes([780, 480])
        out.addWidget(self.split)

        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(10, 4, 0, 0)
        self.card = Card()
        self.card.opened.connect(self.open_conv.emit)
        self.head = _label(t("sib.cases"), 15, INK, True)
        self.find = QLineEdit()
        self.find.setPlaceholderText(t("sib.find"))
        self.find.setClearButtonEnabled(True)
        self.find.setStyleSheet(f"QLineEdit {{ background:#0b1214; color:{INK}; border:1px solid #1d2f36; "
                                f"border-radius:8px; padding:7px 10px; font-size:13px; }}")
        self.find.textChanged.connect(lambda _t: self._list())
        self.none = _label(t("sib.story_none"), 13, SOFT)
        scroll, self.rows = _column(self.card, self.head, self.find, self.none)
        box.addWidget(scroll, 1)
        self.side.addWidget(page)

        page = QWidget()
        box = QVBoxLayout(page)
        box.setContentsMargins(10, 4, 0, 0)
        bar = QHBoxLayout()
        back = _button("‹  " + t("sib.cases"))
        back.clicked.connect(self.close_case)
        self.whole = _button(t("sib.whole"))
        self.whole.clicked.connect(lambda: self._to(None))
        keep = self.whole.sizePolicy()
        keep.setRetainSizeWhenHidden(True)
        self.whole.setSizePolicy(keep)
        drop = _button(t("sib.forget"))
        drop.clicked.connect(self._forget)
        bar.addWidget(back)
        bar.addWidget(self.whole)
        bar.addStretch(1)
        bar.addWidget(drop)
        box.addLayout(bar)
        self.what = _label("", 15, INK, True)
        self.how = _label("", 12, SOFT)
        self.end = Card()
        self.end.opened.connect(self.open_conv.emit)
        self.road, self.steps = _column(self.what, self.how, self.end)
        box.addWidget(self.road, 1)
        self.side.addWidget(page)

        self.story, self.n, self._first, self._agents = [], 0, True, []
        self.cases, self.case, self.at = [], "", None
        self._drawn = None

    def set_camera(self, take):
        self.card.camera = self.end.camera = take

    def show_camp(self, on):
        if on and self.camp is None:
            from camp_view import CampView
            self.camp = CampView()
            self.camp.picked.connect(self._camp_picked)
            self.camp.opened.connect(self.map.opened.emit)
            self.drawing.addWidget(self.camp)
            self._to_camp()
        self.drawing.setCurrentWidget(self.camp if on else self.map)
        if on:
            self.camp.pick(self.map.pick)
            if self.case:
                self._route()

    def on_camp(self):
        return self.camp is not None and self.drawing.currentWidget() is self.camp

    def _camp_picked(self, i):
        self.map.pick = i
        self._pick(i)
        self.map.update()

    def _to_camp(self):
        if self.camp is not None:
            self.camp.show_agents([dict(a, tint=self.map.tint(a["key"]), state=self.map.state(a))
                                   for a in self._agents])

    def _pick(self, _i):
        if self.case:
            self.close_case()
        self._list()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        want = Qt.Orientation.Horizontal if self.width() >= 900 else Qt.Orientation.Vertical
        if self.split.orientation() != want:
            self.split.setOrientation(want)

    def show_picture(self, pic):
        if pic.get("n", 0) < self.n:
            self.n, self.story = 0, []
        self._agents = pic.get("agents") or []
        self.map.show_picture(self._agents)
        new, fresh = [s for s in pic.get("story") or [] if s["n"] > self.n], []
        for s in new:
            self.story.append(s)
            if (s["kind"] in ("told", "asked", "answered") and not self._first
                    and time.time() - (s.get("t") or 0) < FRESH_S):
                self.map.fly(s["who"], s["other"])
                if self.on_camp():
                    fresh.append(s)
        self.n = pic.get("n", self.n)
        self._first = False
        if new or self._drawn is None:
            self.cases = agent_cases.gather(self.story)
            if self.case:
                self._route(told=False)
        self._to_camp()
        for s in fresh:
            self.camp.errand(s)
        self._list()

    def _list(self):
        who = self.map.pick
        key, name = self.map.key.get(who) if who else "", (self.map.agents.get(who) or {}).get("title")
        self.head.setText(t("sib.cases_of", name=_short(name, 40)) if who else t("sib.cases"))
        self._show_card(self.map.agents.get(who))
        words = self.find.text().strip()
        show = [c for c in self.cases if (not who or key in c["keys"]) and agent_cases.finds(c, words)]
        drawn = (len(show), [_Row.of(c) for c in show[:MAX_CASES]])
        if drawn == self._drawn:
            for i, c in enumerate(show[:MAX_CASES]):
                self.rows.itemAt(i).widget().when(c)
            return
        self._drawn = drawn
        rows = [_Row(c) for c in show[:MAX_CASES]]
        for row in rows:
            row.clicked.connect(self.open_case)
        if len(show) > MAX_CASES:
            rows.append(_label(t("sib.more_cases", n=len(show) - MAX_CASES), 13, SOFT))
        _fill(self.rows, rows)
        self.none.setText(t("sib.find_none") if self.cases else t("sib.story_none"))
        self.none.setVisible(not show)

    def _show_card(self, a):
        if not a:
            self.card.clear()
            return
        said, state = a.get("said") or "", self.map.state(a)
        if a.get("kind") == "far":
            said = next((s.get("text") for s in reversed(self.story)
                         if s["kind"] == "answered" and s["who"] == a["id"]), "")
            state = "\n\n".join([state] + [t(k, what=_short(_plain(a[of]), 320)) for k, of in
                                           (("sib.far_for", "card"), ("sib.far_asked", "doing")) if a.get(of)]
                                + ([t("sib.far_said")] if said else []))
        self.card.show_of(_short(a["title"], 80) or t("sib.untitled"), state, a["conv"], said, a.get("made") or [],
                          a.get("left"), canvas=not (a.get("parent") or a.get("kind")))

    def _show_end(self, case):
        s = case["end"]
        if not s:
            self.end.clear()
            return
        conv = next((a["conv"] for a in self.map.agents.values() if a["key"] == s.get("wk")), "")
        self.end.show_of(t("out.end"), "", conv, s.get("text"), s.get("made") or [], s.get("left"))

    def open_case(self, cid):
        self.case, self.at = cid, None
        self._route()
        self.side.setCurrentIndex(1)

    def close_case(self):
        self.case, self.at = "", None
        self.map.light()
        if self.camp is not None:
            self.camp.stop()
        self.side.setCurrentIndex(0)

    def _forget(self):
        cid = self.case
        self.close_case()
        ids = {s["n"] for c in self.cases if c["id"] == cid for s in c["steps"]}
        self.story = [s for s in self.story if s["n"] not in ids]
        self.cases = agent_cases.gather(self.story)
        self._list()
        self.forget.emit(cid)

    def _to(self, n):
        self.at = None if n == self.at else n
        self._route()

    def _route(self, told=True):
        case = next((c for c in self.cases if c["id"] == self.case), None) or next(
            (c for c in self.cases if any(s.get("case") == self.case for s in c["steps"])), None)
        if case is None:
            self.close_case()
            return
        steps, here = case["steps"], next((s for s in case["steps"] if s["n"] == self.at), None)
        if here:
            steps = agent_cases.road_to(steps, here)
        self.what.setText(_short(case["title"], 300) or t("sib.untitled"))
        self.how.setText(t("sib.road") if here else t("sib.road_hint"))
        self.whole.setVisible(bool(here))
        if here:
            self.end.clear()
        else:
            self._show_end(case)
        bar = self.road.verticalScrollBar()
        was = bar.value()
        rows = list(steps)
        if steps and steps[0].get("why"):
            rows.insert(0, dict(steps[0], kind="began", text=steps[0]["why"], other="", other_title=""))
        lines = []
        for i, s in enumerate(rows):
            w = _Step(s, self.map.tint(agent_cases.place(s, "w")), i == 0, i == len(rows) - 1)
            w.clicked.connect(self._to)
            w.open(s["n"] == self.at and s["kind"] != "began")
            lines.append(w)
        _fill(self.steps, lines)
        if not here:
            bar.setValue(was)
        keys = {agent_cases.place(s, end) for s in steps for end in "wo"}
        ids = {k: i for i, k in self.map.key.items()}
        ends = [tuple(ids.get(agent_cases.place(s, end)) for end in "wo") for s in steps
                if s["kind"] in ("told", "asked", "answered")]
        if told and self.on_camp():
            self.camp.play(case, [here] if here else None)
        self.map.light([ids[k] for k in keys if k in ids], dict.fromkeys(e for e in ends if all(e)))
