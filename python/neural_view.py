#!/usr/bin/env python3

import math
import os
import random
import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QFrame, QLabel, QScrollArea, QSplitter, QVBoxLayout, QWidget

import living
from hoplita_i18n import t
from tabs_overview import _tint, ago, draw_spot

INK, SOFT, HOT = "#e6edf7", "#a9b6b5", "#ffb38a"
COLOURS = ("#5ad1c0", "#efc983", "#a5b4ff", "#7fd6a0", "#c89bff", "#6fb7f0", "#f0a0b8")
IDLE = "#7d9096"
FRAME_MS = 40
FLY_S = 1.8
OWN_FILES = 2
MAX_AGENTS = 24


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
        self.agents, self.files, self.links = {}, {}, []
        self.pos, self.goal, self.colour = {}, {}, {}
        self.path = ()
        self.pick = ""
        self.flights = []
        self._dust = {}
        self._clock = QTimer(self)
        self._clock.setInterval(FRAME_MS)
        self._clock.timeout.connect(self._frame)

    def show_picture(self, agents):
        live = [a for a in agents if a.get("live")]
        rest = sorted((a for a in agents if not a.get("live") and not a.get("parent")),
                      key=lambda a: -(a.get("t0") or 0))
        keep = (live + rest)[:MAX_AGENTS]
        self.agents = {a["id"]: a for a in keep}
        self.key = {a["id"]: (a["conv"] if not a["parent"] else a["id"]) or a["id"] for a in keep}
        for a in keep:
            k = self.key[a["id"]]
            if k not in self.colour:
                self.colour[k] = COLOURS[len(self.colour) % len(COLOURS)]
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
                ang = 2 * math.pi * i / n + 0.5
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
        self.goal = {k: tuple(v) for k, v in p.items()}
        for k in nodes:
            self.pos.setdefault(k, self.goal[k])

    def fly(self, a, b):
        if a in self.agents and b in self.agents and living.ENABLED:
            self.flights.append((self.key[a], self.key[b], time.monotonic()))
            self._wake()

    def light(self, ids=()):
        self.path = tuple(ids)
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
        self.path = ()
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
        if len(self.path) == 2 and all(i in self.key for i in self.path):
            c = self._curve(*(self.pos[self.key[i]] for i in self.path), .3)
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
        col = self.colour[k] if live else IDLE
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
        self._words(p, x, y + size + 6, a["title"] or t("sib.untitled"), 13, INK, dim, True)
        self._words(p, x, y + size + 24, (a["doing"] or t("ovw.state_working")) if live
                    else t("ovw.state_idle"), 12, SOFT, dim, False)

    def _words(self, p, x, y, text, px, colour, dim, bold):
        f = _font(px, bold)
        fm = QFontMetricsF(f)
        s = fm.elidedText(" ".join(str(text).split()), Qt.TextElideMode.ElideRight, 184)
        p.setFont(f)
        p.setPen(_tint(colour, .35 if dim else 1))
        p.drawText(QRectF(x - 96, y, 192, fm.height() + 2), int(Qt.AlignmentFlag.AlignHCenter), s)


class _Told(QLabel):
    clicked = pyqtSignal(object)

    def __init__(self, s, words):
        super().__init__(words)
        self.s = s
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lit(False)

    def lit(self, on):
        edge = HOT if self.s["kind"] == "told" else "#2a4049"
        self.setStyleSheet(f"QLabel {{ color:{INK}; font-size:13px; padding:6px 10px; border:none; "
                           f"border-left:3px solid {edge}; background:{'#1b3037' if on else 'transparent'}; }}")

    def mousePressEvent(self, ev):
        self.clicked.emit(self)


class NeuralView(QWidget):
    open_conv = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        split.setStyleSheet("QSplitter::handle { background:#0b1214; }")
        self.map = Map()
        self.map.picked.connect(lambda _i: self._sift())
        self.map.opened.connect(self.open_conv.emit)
        split.addWidget(self.map)
        low = QWidget()
        box = QVBoxLayout(low)
        box.setContentsMargins(0, 4, 0, 0)
        self.head = QLabel(t("sib.story"))
        self.head.setStyleSheet(f"QLabel {{ color:{INK}; font-size:13px; font-weight:600; background:transparent; }}")
        box.addWidget(self.head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { background:transparent; }")
        body = QWidget()
        body.setStyleSheet("background:transparent;")
        self.lines = QVBoxLayout(body)
        self.lines.setContentsMargins(0, 0, 6, 0)
        self.lines.setSpacing(2)
        self.none = QLabel(t("sib.story_none"))
        self.none.setWordWrap(True)
        self.none.setStyleSheet(f"QLabel {{ color:{SOFT}; font-size:13px; background:transparent; }}")
        self.lines.addWidget(self.none)
        self.lines.addStretch(1)
        self.scroll.setWidget(body)
        box.addWidget(self.scroll, 1)
        split.addWidget(low)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setSizes([520, 220])
        out.addWidget(split)
        self.told, self.n, self._first, self._lit = [], 0, True, None

    @staticmethod
    def words(s):
        at = time.strftime("%H:%M", time.localtime(s.get("t") or 0))
        a, b = s.get("title") or t("sib.untitled"), s.get("other_title") or t("sib.untitled")
        if s["kind"] == "met":
            said = t("sib.met", a=a, b=b, file=os.path.basename(s.get("file") or ""))
        elif s["kind"] == "told":
            said = t("sib.told" if s.get("read_now") else "sib.told_later", a=a, b=b, text=s.get("text") or "")
        else:
            said = t("sib.changed", a=a, after=s.get("after") or "", doing=s.get("doing") or "—")
        return f"{at}   {said}"

    def show_picture(self, pic):
        if pic.get("n", 0) < self.n:
            self.n = 0
        self.map.show_picture(pic.get("agents") or [])
        for s in pic.get("story") or []:
            if s["n"] <= self.n:
                continue
            w = _Told(s, self.words(s))
            w.clicked.connect(self._line)
            self.lines.insertWidget(0, w)
            self.told.insert(0, w)
            if s["kind"] == "told" and not self._first:
                self.map.fly(s["who"], s["other"])
        for w in self.told[300:]:
            w.deleteLater()
        del self.told[300:]
        self.n = pic.get("n", self.n)
        self._first = False
        self._sift()

    def _sift(self):
        who = self.map.pick
        name = (self.map.agents.get(who) or {}).get("title") if who else ""
        self.head.setText(t("sib.story_of", name=name) if name else t("sib.story"))
        seen = 0
        for w in self.told:
            on = not who or who in (w.s.get("who"), w.s.get("other"))
            w.setVisible(on)
            seen += on
        self.none.setVisible(not seen)

    def _line(self, w):
        same = self._lit is w
        if self._lit is not None:
            self._lit.lit(False)
        self._lit = None if same else w
        if not same:
            w.lit(True)
        self.map.light(() if same else [i for i in (w.s.get("who"), w.s.get("other")) if i])
