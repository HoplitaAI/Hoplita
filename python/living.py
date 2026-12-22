import math
import random
import time

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QCursor, QImage, QPainter, QPainterPath, QPen, QPixmap,
                         QRadialGradient, QRegion)
from PyQt6.QtWidgets import QWidget

ENABLED = True
FRAME_MS = 33


def set_enabled(on):
    global ENABLED
    ENABLED = bool(on)


HOPLITE = "alive"


def set_hoplite(mode):
    global HOPLITE
    HOPLITE = mode if mode in ("alive", "still", "off") else "alive"
    return HOPLITE


def moves():
    return ENABLED and HOPLITE == "alive"



class EdgeLight:
    TAIL = 64
    STEP = 7.0
    LAPS_S = 0.10
    BAND = 13

    def __init__(self, host, margin, radius):
        self._host, self._m, self._r = host, margin, radius
        self.on = False
        self._head = 0.0
        self._pts, self._size = [], None
        self._last = 0.0

    def step(self):
        now = time.monotonic()
        self._head = (self._head + self.LAPS_S * min(0.2, now - self._last)) % 1.0
        self._last = now
        r, b = self._host.rect(), self.BAND
        self._host.update(QRegion(r) - QRegion(r.adjusted(b, b, -b, -b)))

    def _edge(self):
        size = self._host.size()
        if size == self._size and self._pts:
            return self._pts
        self._size = size
        m, r = self._m, self._r
        box = QRectF(m, m, size.width() - 2 * m, size.height() - 2 * m)
        if box.width() <= 2 * r or box.height() <= 2 * r:
            self._pts = []
            return self._pts
        path = QPainterPath()
        path.moveTo(box.left() + r, box.top())
        path.lineTo(box.right() - r, box.top())
        path.arcTo(QRectF(box.right() - 2 * r, box.top(), 2 * r, 2 * r), 90, -90)
        path.lineTo(box.right(), box.bottom() - r)
        path.arcTo(QRectF(box.right() - 2 * r, box.bottom() - 2 * r, 2 * r, 2 * r), 0, -90)
        path.lineTo(box.left() + r, box.bottom())
        path.arcTo(QRectF(box.left(), box.bottom() - 2 * r, 2 * r, 2 * r), 270, -90)
        path.lineTo(box.left(), box.top() + r)
        path.arcTo(QRectF(box.left(), box.top(), 2 * r, 2 * r), 180, -90)
        n = max(8, int(path.length() / self.STEP))
        self._pts = [path.pointAtPercent(i / n) for i in range(n)]
        return self._pts

    def _spot(self, p, pt, colour, alpha, size):
        g = QRadialGradient(pt, size)
        c = QColor(colour)
        c.setAlpha(alpha)
        g.setColorAt(0.0, c)
        c.setAlpha(alpha // 4)
        g.setColorAt(0.45, c)
        c.setAlpha(0)
        g.setColorAt(1.0, c)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(pt, size, size)

    def paint(self, p):
        pts = self._edge()
        if not pts or not ENABLED or not self.on:
            return
        n = len(pts)
        head = self._head % 1.0 * n
        i0 = int(head)
        for j in range(self.TAIL, 0, -1):
            a = (1.0 - j / self.TAIL) ** 2.2
            q1, q2 = pts[(i0 - j) % n], pts[(i0 - j + 1) % n]
            for width, share in ((26.0, 0.10), (13.0, 0.20), (5.0, 1.0)):
                pen = QPen(QColor(255, 214, 140, int(255 * a * share)))
                pen.setWidthF(width * (0.45 + 0.55 * a))
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                p.setPen(pen)
                p.drawLine(q1, q2)
        at = pts[i0 % n]
        self._spot(p, at, "#ffd68c", 235, 30)
        self._spot(p, at, "#ffffff", 255, 9)


class WindowLight:
    SPAN = 270
    CELL = 3
    MELT = 9
    LAP_S = 2.8
    FADE_S = 0.28
    END_S = 0.9
    COLOUR = (255, 60, 60)
    ENDED = (70, 235, 175)

    def __init__(self, host, margin):
        self._host, self._m = host, margin
        self._n = 0
        self._line_seen = False
        self._cells = [0.0] * (self.SPAN // self.CELL)
        self._t = 0.0
        self._level = 0.0
        self._end = 0.0
        self._last = 0.0
        self._timer = QTimer(host)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

    def running(self):
        return self._timer.isActive()

    def scanning(self):
        return self._n > 0 and not self._line_seen

    def ending(self):
        return time.monotonic() - self._end < self.END_S

    def set_work(self, n):
        if ENABLED and n < self._n:
            self._end = time.monotonic()
        self._n = n
        self._wake()

    def set_line_seen(self, seen):
        self._line_seen = bool(seen)
        self._wake()

    def _wake(self):
        if ENABLED and not self._timer.isActive() and (self.scanning() or self.ending()):
            self._last = time.monotonic()
            self._timer.start()

    def region(self):
        return QRegion(QRect((self._host.width() - self.SPAN) // 2, 0, self.SPAN, self._m + 2))

    def _tick(self):
        now = time.monotonic()
        dt, self._last = min(0.2, now - self._last), now
        step = dt / 0.35
        if self.scanning() and ENABLED:
            self._level = min(1.0, self._level + step)
        else:
            self._level = max(0.0, self._level - step)
        n = len(self._cells)
        if self._level <= 0.0:
            self._t = 0.0
            self._cells = [0.0] * n
            if not self.ending() or not ENABLED:
                self._timer.stop()
        else:
            def place(t):
                f = 0.5 - 0.5 * math.cos(2 * math.pi * t / self.LAP_S)
                return self.MELT + f * (n - 1 - 2 * self.MELT)
            a, self._t = place(self._t), self._t + dt
            b = place(self._t)
            keep = math.exp(-dt / self.FADE_S)
            lo, hi = min(a, b), max(a, b)
            for i, v in enumerate(self._cells):
                away = max(0.0, lo - i, i - hi)
                self._cells[i] = max(v * keep, math.exp(-(away / 2.2) ** 2))
        if self._host.isVisible():
            self._host.update(self.region())

    def paint(self, p):
        if not ENABLED:
            return
        f = (time.monotonic() - self._end) / self.END_S
        if f < 1.0:
            n = len(self._cells)
            half, fade = (1.0 - (1.0 - f) ** 3) * n / 2.0, (1.0 - f) ** 1.3
            self._row(p, [math.exp(-max(0.0, abs(i - (n - 1) / 2.0) - half) / 1.5)
                          for i in range(n)], self.ENDED, fade)
        elif self._level > 0.0:
            self._row(p, self._cells, self.COLOUR, self._level, 0.16)

    def _row(self, p, cells, colour, level, rest=0.0):
        x0, y, n = (self._host.width() - self.SPAN) / 2.0, self._m - 0.4, len(cells)
        r, g, b = colour
        p.setPen(Qt.PenStyle.NoPen)
        for i, v in enumerate(cells):
            a = level * min(1.0, (i + 1) / self.MELT, (n - i) / self.MELT)
            x = x0 + i * self.CELL
            for high, share in ((9.0, 0.10), (5.0, 0.20)):
                p.setBrush(QColor(r, g, b, int(255 * a * v * share)))
                p.drawRect(QRectF(x, y - high / 2, self.CELL, high))
            white = int(150 * v ** 6)
            p.setBrush(QColor(min(255, r + white), min(255, g + white), min(255, b + white),
                              int(255 * a * (rest + (1.0 - rest) * v))))
            p.drawRect(QRectF(x, y - 1.0, self.CELL, 2.0))



BLUE = ((170, 242, 255), (52, 190, 240))
AMBER = ((255, 226, 150), (245, 184, 0))
RED = ((255, 132, 112), (240, 48, 48))
GREEN = ((150, 255, 180), (34, 205, 110))

_SHAPES = {}

_EYES = ((0.344, 0.557), (0.656, 0.557))


def _shape(path, dots):
    if (path, dots) in _SHAPES:
        return _SHAPES[path, dots]
    img = QImage(path)
    if img.isNull():
        return [], []
    img = img.scaled(dots, dots, Qt.AspectRatioMode.KeepAspectRatio,
                     Qt.TransformationMode.SmoothTransformation)
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    w, h = img.width(), img.height()
    pts, colours = [], {}
    for y in range(h):
        for x in range(w):
            c = img.pixelColor(x, y)
            if c.alpha() < 150:
                continue
            light = (c.red() * 3 + c.green() * 6 + c.blue()) / 10
            if light < 52:
                continue
            u, v = (x + 0.5) / w - 0.5, (y + 0.5) / h - 0.5
            blue = c.blue() - c.red() > 40
            if blue:
                key = tuple(v // 26 * 26 for v in (c.red(), c.green(), c.blue()))
            else:
                g = int(light) // 20 * 20
                key = (int(g * 0.93), int(g * 0.97), g)
            idx = colours.setdefault(key, len(colours))
            depth = 1.0 - min(1.0, math.hypot(u * 1.7, (v - 0.05) * 1.2) * 1.5)
            pts.append((u, v, depth - (0.35 if v < -0.2 else 0.0), idx))
    out = pts, [QColor(min(255, r + 13), min(255, g + 13), min(255, b + 13))
                for r, g, b in colours]
    _SHAPES[path, dots] = out
    return out


class Hoplite(QWidget):
    GATHER_S, BURST_S = 1.7, 0.75
    changed = pyqtSignal(object)

    ROOM, MOST = (0.66, 0.60), 400

    def __init__(self, view, picture, host=None):
        super().__init__(host or view.viewport())
        self._view, self._picture = view, picture
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setStyleSheet("background:transparent;")
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self._state, self._t0 = "off", 0.0
        self._turn = [0.0, 0.0]
        self._drawn = None
        self._key = 0.0
        self._cache = QPixmap()
        self._side = 0
        self._dots = []
        self._sparks = []
        self.tint = BLUE
        self.eyes_left = False
        self.hide()
        if view is not None:
            view.document().contentsChanged.connect(self.sync)
        self.parentWidget().installEventFilter(self)

    def state(self):
        return self._state

    def _alive(self):
        from PyQt6 import sip
        return not (sip.isdeleted(self) or (self._view is not None and sip.isdeleted(self._view)))

    def sync(self):
        if not self._alive():
            return
        empty = self._view.document().characterCount() <= 1
        if HOPLITE == "off":
            if self._state != "off":
                self._off()
            return
        if empty and self._state in ("off", "burst"):
            self._enter()
        elif not empty and self._state in ("gather", "still"):
            if moves() and self._view.isVisible():
                self._leave()
            else:
                self._off()

    def typed(self):
        if moves():
            self._key = time.monotonic()

    def settle(self):
        self.sync()
        self._go()
        self.update()

    def _enter(self):
        if not self._place():
            return
        self._state = "gather" if moves() else "still"
        self._t0 = time.monotonic()
        self.changed.emit(self)
        self._cache = QPixmap()
        self.eyes_left = False
        self.show()
        self.raise_()
        self._go()

    def _leave(self):
        self._state, self._t0 = "burst", time.monotonic()
        self.changed.emit(self)
        self._go()

    def _off(self):
        self._state = "off"
        self._timer.stop()
        self.hide()
        self.changed.emit(self)

    def _go(self):
        if moves() and self.isVisible() and not self._timer.isActive():
            self._timer.start()

    def dots_at(self):
        k = self._side
        c = self.mapToGlobal(QPointF(self.width() / 2, self.height() / 2))
        return [(c.x() + u * k, c.y() + v * k) for u, v, *_ in self._dots]

    def eyes_at(self):
        return self.mapToGlobal(QPointF(self.width() / 2, self.height() / 2 + self._side * 0.057)), \
            self._side * 0.467

    def _place(self):
        vp = self.parentWidget().rect()
        side = int(min(vp.height() * self.ROOM[0], vp.width() * self.ROOM[1], self.MOST))
        if side < 150:
            self.hide()
            self._side = 0
            return False
        if self.geometry() != vp:
            self.setGeometry(vp)
        if side != self._side:
            self._side = side
            pts, self._colours = _shape(self._picture, max(44, side // 4))
            rnd = random.Random(7)
            self._dots = [(u, v, z, c, rnd.uniform(0, 2 * math.pi), rnd.uniform(0.5, 1.5),
                           rnd.random()) for u, v, z, c in pts]
            self._cache = QPixmap()
        return bool(self._dots)

    def eventFilter(self, _obj, ev):
        if ev.type() == ev.Type.Resize and self._alive():
            if self._state == "off":
                self.sync()
            elif self._place():
                self.show()
                self._go()
        return False

    def showEvent(self, ev):
        super().showEvent(ev)
        self._go()

    def hideEvent(self, ev):
        self._timer.stop()
        if self._state == "burst":
            self._state = "off"
        super().hideEvent(ev)

    def _tick(self):
        if not self._alive():
            return
        now = time.monotonic()
        if self._state == "burst" and now - self._t0 >= self.BURST_S:
            self._off()
            return
        if self._state == "gather" and now - self._t0 >= self.GATHER_S:
            self._state = "still"
            self._cache = QPixmap()
        if not moves():
            self._state = "still" if self._state != "burst" else "off"
            self._timer.stop()
            self.update()
            return
        away = self._state == "still" and not self.window().isActiveWindow()
        self._timer.setInterval(500 if away else FRAME_MS)
        if away:
            return
        c = self.mapFromGlobal(QCursor.pos())
        wide = max(200.0, self.width() * 0.7)
        for i, (a, mid) in enumerate(((c.x(), self.width() / 2), (c.y(), self.height() / 2))):
            want = max(-1.0, min(1.0, (a - mid) / wide))
            self._turn[i] += (want - self._turn[i]) * 0.14
        self.update(self._box())

    def _box(self):
        if self._state in ("gather", "burst"):
            return self.rect()
        k = int(self._side * 0.72)
        c = self.rect().center()
        return QRect(c.x() - k, c.y() - k, 2 * k, 2 * k).intersected(self.rect())

    def _points(self, f_in, f_out):
        s, cx, cy = self._side, self.width() / 2, self.height() / 2
        tx, ty = self._turn
        groups = [[] for _ in self._colours]
        reach = max(self.width(), self.height()) * 0.62
        for u, v, z, c, ang, far, late in self._dots:
            x = cx + (u + tx * z * 0.055) * s
            y = cy + (v + ty * z * 0.045) * s
            if f_in < 1.0:
                f = min(1.0, max(0.0, (f_in - late * 0.35) / 0.65))
                k = (1.0 - f) ** 3
                a = ang + k * 2.4
                x += math.cos(a) * far * reach * k
                y += math.sin(a) * far * reach * k
            if f_out > 0.0:
                k = 1.0 - (1.0 - f_out) ** 2
                x += (u * 2.6 + math.cos(ang) * 0.5) * far * reach * k
                y += (v * 2.6 + math.sin(ang) * 0.5) * far * reach * k - 40 * k
            groups[c].append(QPointF(x, y))
        return groups

    def _draw(self, p, groups, alpha):
        size = max(1.6, self._side / max(44, self._side // 4) * 0.62)
        for colour, pts in zip(self._colours, groups):
            if not pts:
                continue
            c = QColor(colour)
            c.setAlphaF(max(0.0, min(1.0, alpha)))
            pen = QPen(c)
            pen.setWidthF(size)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoints(pts)

    def _still_picture(self):
        turn = (round(self._turn[0], 2), round(self._turn[1], 2))
        if self._cache.isNull() or turn != self._drawn:
            dpr = self.devicePixelRatioF()
            pix = QPixmap(self.size() * dpr)
            pix.setDevicePixelRatio(dpr)
            pix.fill(Qt.GlobalColor.transparent)
            q = QPainter(pix)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._draw(q, self._points(1.0, 0.0), 0.92)
            q.end()
            self._cache, self._drawn = pix, turn
        return self._cache

    def paintEvent(self, _ev):
        if self._state == "off" or not self._dots:
            return
        now = time.monotonic()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = now - self._t0
        eyes = 1.0
        if self._state == "gather":
            f = min(1.0, t / self.GATHER_S)
            self._draw(p, self._points(f, 0.0), 0.15 + 0.77 * f)
            eyes = max(0.0, (f - 0.75) / 0.25)
        elif self._state == "burst":
            f = min(1.0, t / self.BURST_S)
            self._draw(p, self._points(1.0, f), 0.92 * (1.0 - f) ** 1.3)
            eyes = 0.0 if self.eyes_left else (1.0 - f) ** 2 * 1.6
        else:
            p.drawPixmap(0, 0, self._still_picture())
        typed = max(0.0, 1.0 - (now - self._key) / 0.45) if self._key else 0.0
        self._paint_eyes(p, now, eyes, typed)
        if self._state == "still" and moves():
            self._paint_sparks(p, now)
        p.end()

    def _paint_eyes(self, p, now, k, typed):
        if k <= 0:
            return
        s, cx, cy = self._side, self.width() / 2, self.height() / 2
        breath = 0.5 + 0.5 * math.sin(now * 1.5)
        p.setPen(Qt.PenStyle.NoPen)
        for ex, ey in _EYES:
            at = QPointF(cx + (ex - 0.5 + self._turn[0] * 0.045) * s,
                         cy + (ey - 0.5 + self._turn[1] * 0.037) * s)
            r = s * (0.135 + 0.02 * breath + 0.07 * typed)
            g = QRadialGradient(at, r)
            a = min(1.0, k * (0.42 + 0.16 * breath + 0.42 * typed))
            g.setColorAt(0.0, QColor(*self.tint[0], int(235 * a)))
            g.setColorAt(0.35, QColor(*self.tint[1], int(130 * a)))
            g.setColorAt(1.0, QColor(*self.tint[1], 0))
            p.setBrush(g)
            p.drawEllipse(at, r, r)

    def _paint_sparks(self, p, now):
        s, cx, cy = self._side, self.width() / 2, self.height() / 2
        if len(self._sparks) < 26 and random.random() < 0.5:
            self._sparks.append((now, random.uniform(-0.27, 0.27), random.uniform(1.4, 3.0),
                                 random.uniform(0, 6.3)))
        self._sparks = [q for q in self._sparks if now - q[0] < q[2]]
        for born, u, life, ph in self._sparks:
            f = (now - born) / life
            x = cx + (u + self._turn[0] * -0.02 + math.sin(ph + f * 5) * 0.018) * s
            y = cy + (-0.40 + abs(u) * 0.30 - f * 0.26) * s
            c = QColor(*self.tint[1], int(210 * math.sin(math.pi * min(1.0, f * 1.15 + 0.08))
                                         if f < 0.8 else 210 * (1 - f)))
            pen = QPen(c)
            pen.setWidthF(1.4 + 1.6 * (1 - f))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoint(QPointF(x, y))



def paint_eyes(p, cx, cy, span, open_=1.0, power=1.0, tint=BLUE):
    core, halo = tint
    w, h = span * 0.36, span * 0.36 * (0.10 + 0.50 * open_)
    p.save()
    p.setPen(Qt.PenStyle.NoPen)
    for side in (-1, 1):
        p.save()
        p.translate(cx + side * (span - w) / 2, cy)
        p.scale(-side, 1.0)
        r = w * (0.72 + 0.34 * power)
        p.save()
        p.scale(1.0, 0.42 + 0.30 * open_)
        g = QRadialGradient(QPointF(w * 0.05, 0), r)
        g.setColorAt(0.0, QColor(*halo, int(170 * power)))
        g.setColorAt(0.45, QColor(*halo, int(62 * power)))
        g.setColorAt(1.0, QColor(*halo, 0))
        p.setBrush(g)
        p.drawEllipse(QPointF(w * 0.05, 0), r, r)
        p.restore()
        slant = w * 0.17
        eye = QPainterPath(QPointF(-w / 2, -slant - h * 0.30))
        eye.quadTo(QPointF(w * 0.02, -slant * 0.10 - h * 0.42), QPointF(w / 2, slant + h * 0.18))
        eye.quadTo(QPointF(w * 0.10, slant * 0.7 + h * 0.80), QPointF(-w * 0.20, h * 0.42 - slant * 0.2))
        eye.quadTo(QPointF(-w * 0.44, h * 0.10 - slant * 0.6), QPointF(-w / 2, -slant - h * 0.30))
        k = 0.30 + 0.70 * power
        g = QRadialGradient(QPointF(w * 0.06, h * 0.05), w * 0.55)
        g.setColorAt(0.0, QColor(*(int(c * k + (255 - c) * 0.40 * power) for c in core)))
        g.setColorAt(0.45, QColor(*(int(c * k) for c in core)))
        g.setColorAt(1.0, QColor(*(int(c * k) for c in halo)))
        p.setBrush(g)
        p.drawPath(eye)
        p.restore()
    p.restore()


class Eyes(QWidget):
    SPAN, WIDE, HIGH = 58, 88, 44
    LOOK = {"rest": (0.12, 0.36), "think": (0.70, 0.80), "tool": (0.82, 0.88), "ask": (1.0, 1.0)}
    TINT = {"think": RED, "tool": GREEN, "ask": AMBER}
    SHUT = (0.0, 0.10)
    DONE_S, KEY_S, TOOL_S = 0.9, 0.5, 0.7
    closed = pyqtSignal()
    menu = pyqtSignal(object)

    def __init__(self, tip, bar, left=8, says=None):
        super().__init__(bar.parentWidget())
        self._bar = bar
        self.setMouseTracking(True)
        self._tip, self._says = tip, says or {}
        self._last, self._tool, self._next = BLUE, 0.0, None
        self._state, self._here = "rest", False
        self._look = list(self.SHUT)
        self._key = self._done = 0.0
        self._embers = []
        self._over = self._on_x = False
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self.setGeometry(left, 0, self.WIDE, self.HIGH)
        self.raise_()

    def middle(self):
        return QPointF(self.WIDE / 2 - 4, self.HIGH / 2)

    def cross(self):
        return QRectF(self.WIDE - 17, 2, 15, 15)

    def here(self):
        return self._here

    def state(self):
        return self._state

    def _want(self):
        return self.SHUT if not self._here else \
            self.LOOK["rest" if HOPLITE == "still" else self._state]

    def set_here(self, on):
        if on != self._here:
            self._here = on
            if on:
                self._look = list(self._want())
            self._go()

    def set_state(self, state, ended=False, again=False):
        now = time.monotonic()
        self._next = None
        if state == "tool" and (again or self._state != "tool"):
            if moves():
                self._look[0] = 0.05
            self._tool = now
        elif state == "think" and self._state == "tool" and moves() and self.isVisible() \
                and now - self._tool < self.TOOL_S:
            self._next = state
            return
        if state == self._state and not ended and not (again and state == "tool"):
            return
        self._state = state
        self._last = BLUE if HOPLITE == "still" else self.TINT.get(state, BLUE)
        if not self._on_x:
            self.setToolTip(self._says.get(state, ""))
        if ended and state == "rest" and moves():
            self._done = now
        self._go()

    def typed(self):
        if moves() and self._here:
            self._key = time.monotonic()
            self._go()

    def settle(self):
        self._last = BLUE if HOPLITE == "still" else self.TINT.get(self._state, BLUE)
        self._key = self._done = 0.0
        self._go()

    def _go(self):
        if moves() and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._look, self._embers = list(self._want()), []
        self.update()

    def _flash(self, now):
        key = max(0.0, 1.0 - (now - self._key) / self.KEY_S) if self._key else 0.0
        done = max(0.0, 1.0 - (now - self._done) / self.DONE_S) if self._done else 0.0
        return max(key, done)

    def _tick(self):
        if not moves():
            return self._go()
        now = time.monotonic()
        if self._next is not None and now - self._tool >= self.TOOL_S:
            self.set_state(self._next)
        want, still = self._want(), True
        for i in (0, 1):
            self._look[i] += (want[i] - self._look[i]) * 0.24
            if abs(want[i] - self._look[i]) < 0.01:
                self._look[i] = want[i]
            else:
                still = False
        works = self._here and self._state in ("think", "tool") and self.window().isActiveWindow()
        if works and len(self._embers) < 5 and random.random() < 0.07:
            self._embers.append((now, random.choice((-1, 1)) * random.uniform(0.18, 0.46),
                                 random.uniform(0.7, 1.3), random.uniform(0, 6.3)))
        self._embers = [e for e in self._embers if now - e[0] < e[2]]
        if still and not works and not self._embers and self._next is None and not self._flash(now):
            self._timer.stop()
        self.update()

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == ev.Type.ActivationChange:
            self._go()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._go()

    def hideEvent(self, ev):
        self._timer.stop()
        super().hideEvent(ev)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now, m = time.monotonic(), self.middle()
        (open_, power), tint = self._look, self._last if self._here else BLUE
        flash = self._flash(now) if self._here and self._state != "ask" else 0.0
        if flash > 0.0:
            open_, power = open_ + (1.0 - open_) * flash, power + (1.0 - power) * flash
            if flash > 0.25 or self._state == "rest":
                tint = BLUE
        paint_eyes(p, m.x(), m.y(), self.SPAN, open_, power, tint)
        for born, at, life, ph in self._embers:
            f = (now - born) / life
            pen = QPen(QColor(*tint[1], int(200 * (1.0 - f) * min(1.0, f * 6))))
            pen.setWidthF(1.0 + 0.8 * (1.0 - f))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoint(QPointF(m.x() + at * self.SPAN + math.sin(ph + f * 5) * 1.6, m.y() - 4 - f * 15))
        if self._over:
            x = self.cross()
            if self._on_x:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#1d2f36"))
                p.drawEllipse(x)
            pen = QPen(QColor("#e9efee" if self._on_x else "#8a9898"), 1.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            c = x.center()
            for d in (-1, 1):
                p.drawLine(QPointF(c.x() - 2.7, c.y() - 2.7 * d), QPointF(c.x() + 2.7, c.y() + 2.7 * d))
        p.end()

    def mouseMoveEvent(self, ev):
        on_x = self.cross().contains(ev.position())
        if (True, on_x) != (self._over, self._on_x):
            self._over, self._on_x = True, on_x
            self.setCursor(Qt.CursorShape.PointingHandCursor if on_x else Qt.CursorShape.ArrowCursor)
            self.setToolTip(self._tip if on_x else self._says.get(self._state, ""))
            self.update()

    def leaveEvent(self, ev):
        self._over = self._on_x = False
        self.update()
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        if not self._on_x and ev.button() == Qt.MouseButton.LeftButton:
            self._bar.mousePressEvent(ev)

    def contextMenuEvent(self, ev):
        self.menu.emit(ev.globalPos())

    def mouseDoubleClickEvent(self, ev):
        if not self._on_x:
            self._bar.mouseDoubleClickEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._on_x and ev.button() == Qt.MouseButton.LeftButton:
            self.closed.emit()


class Flight(QWidget):
    STAY_S, FLY_S, NAME_S = 0.16, 1.05, 1.75

    def __init__(self, host, big, eyes, landed, name=None, named=None):
        super().__init__(host)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setStyleSheet("background:transparent;")
        self.setGeometry(host.rect())
        self._landed, self._named = landed, named
        self._t0 = time.monotonic()
        self._last_s = self.NAME_S if name is not None else self.FLY_S
        self._tint = big.tint
        o = self.mapToGlobal(QPointF(0, 0))
        at, span = big.eyes_at()
        a, c = at - o, eyes.mapToGlobal(eyes.middle()) - o
        self._path = a, QPointF(c.x() + (a.x() - c.x()) * 0.20, a.y() * 0.72 + c.y() * 0.28), c
        self._spans = span, eyes.SPAN
        big.eyes_left = True
        rnd = random.Random(11)
        self._dust = []
        if name is not None:
            src = big.dots_at()
            for x, y, colour in name.pixels():
                to = name.mapToGlobal(QPointF(x, y)) - o
                sx, sy = rnd.choice(src)
                sx, sy = sx - o.x(), sy - o.y()
                t, far = rnd.uniform(0, 2 * math.pi), rnd.uniform(40, 220)
                out = (sx + (sx - a.x()) * 1.1 + math.cos(t) * far, sy + (sy - a.y()) * 0.8 + math.sin(t) * far)
                into = (to.x() + rnd.uniform(30, 260), to.y() + rnd.uniform(40, 170))
                self._dust.append(((sx, sy), out, into, (to.x(), to.y()), colour, rnd.random() * 0.30))
        self._sparks, self._now, self._area = [], [], QRect()
        self.step()
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self.show()
        self.raise_()
        self._timer.start()

    def _tick(self):
        if time.monotonic() - self._t0 >= self._last_s:
            self.finish()
        else:
            self.update(self.step())

    def _eyes(self, t):
        f = min(1.0, max(0.0, (t - self.STAY_S) / (self.FLY_S - self.STAY_S)))
        f = f * f * (3 - 2 * f)
        a, b, c = self._path
        m = 1.0 - f
        return a * (m * m) + b * (2 * m * f) + c * (f * f), \
            self._spans[0] + (self._spans[1] - self._spans[0]) * (1.0 - m * m)

    def step(self):
        now = time.monotonic()
        t = now - self._t0
        area = QRectF()
        self._trail = []
        if t < self.FLY_S:
            for i in range(18, -1, -1):
                at, span = self._eyes(max(0.0, t - i * 0.011))
                self._trail.append((at, span, 1.0 - i / 19))
                area = area.united(QRectF(at.x() - span * 0.75, at.y() - span * 0.45, span * 1.5, span * 0.9))
            if t > self.STAY_S:
                at, span, _k = self._trail[-1]
                for _ in range(5):
                    self._sparks.append((now, at.x() + random.choice((-1, 1)) * random.uniform(0.15, 0.5) * span,
                                         at.y() + random.uniform(-0.1, 0.1) * span, random.uniform(-26, 26),
                                         random.uniform(8, 70), random.uniform(0.25, 0.65)))
        else:
            self._land()
        self._sparks = [q for q in self._sparks if now - q[0] < q[5]]
        self._now = []
        f = min(1.0, t / (self.NAME_S * 0.88))
        for (ax, ay), (bx, by), (cx, cy), (dx, dy), colour, late in self._dust:
            k = min(1.0, max(0.0, (f - late) / 0.70))
            k = k * k * (3 - 2 * k)
            m = 1.0 - k
            a, b, c, d = m * m * m, 3 * m * m * k, 3 * m * k * k, k * k * k
            self._now.append((QPointF(a * ax + b * bx + c * cx + d * dx, a * ay + b * by + c * cy + d * dy),
                              colour, 2.0 * m + 1.25 * k))
        pts = [q[0] for q in self._now] + [QPointF(x + vx * (now - b), y + vy * (now - b))
                                           for b, x, y, vx, vy, _l in self._sparks]
        if pts:
            xs, ys = [q.x() for q in pts], [q.y() for q in pts]
            area = area.united(QRectF(min(xs), min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1))
        area = area.toAlignedRect().adjusted(-4, -4, 4, 4)
        old, self._area = self._area, area
        return area.united(old)

    def _land(self):
        landed, self._landed = self._landed, None
        if landed is not None:
            landed()

    def finish(self):
        if self._timer.isActive():
            self._timer.stop()
            self.hide()
            self._land()
            if self._named is not None:
                self._named()
            self.deleteLater()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.monotonic()
        for at, colour, size in self._now:
            pen = QPen(colour)
            pen.setWidthF(size)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoint(at)
        for born, x, y, vx, vy, life in self._sparks:
            f = (now - born) / life
            pen = QPen(QColor(*self._tint[1], int(230 * (1.0 - f))))
            pen.setWidthF(1.0 + 1.6 * (1.0 - f))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoint(QPointF(x + vx * (now - born), y + vy * (now - born)))
        for (a, sa, _k), (b, sb, k) in zip(self._trail, self._trail[1:]):
            pen = QPen(QColor(*self._tint[1], int(120 * k * k)))
            pen.setWidthF(max(0.6, sb * 0.13 * k))
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            for side in (-0.32, 0.32):
                p.drawLine(QPointF(a.x() + side * sa, a.y()), QPointF(b.x() + side * sb, b.y()))
        if self._trail:
            at, span, _k = self._trail[-1]
            paint_eyes(p, at.x(), at.y(), span, 1.0, 1.0, self._tint)
        p.end()


class Summons(Hoplite):
    ROOM, MOST = (0.70, 0.60), 520
    GATHER_S, BURST_S, HOLD_S = 1.0, 0.75, 0.9
    leaving = pyqtSignal()

    def __init__(self, host, picture):
        super().__init__(None, picture, host)
        self.tint = AMBER
        self._from = None
        from PyQt6.QtWidgets import QApplication
        QApplication.instance().installEventFilter(self)
        self._enter()

    def _place(self):
        side = self._side
        ok = super()._place()
        if ok and self._side != side:
            self._colours = list(self._colours)
            amber = {}
            for i, (u, v, z, c, *rest) in enumerate(self._dots):
                q = self._colours[c]
                near = min(math.hypot((u + 0.5 - ex) / 0.15, (v + 0.5 - ey) / 0.09) for ex, ey in _EYES)
                if near <= 1.0 and q.blue() - q.red() > 40:
                    if c not in amber:
                        amber[c] = len(self._colours)
                        k = q.lightness() / 255
                        self._colours.append(QColor(int(255 * min(1, k * 1.5)), int(205 * min(1, k * 1.5)), int(90 * k)))
                    self._dots[i] = (u, v, z, amber[c], *rest)
        return ok

    def sync(self):
        pass

    def held(self):
        return time.monotonic() - self._t0 >= self.GATHER_S + self.HOLD_S if self._state == "gather" \
            else self._state == "still" and time.monotonic() - self._stood >= self.HOLD_S

    def leave(self):
        if self._state in ("gather", "still"):
            self.leaving.emit()
            self._leave()

    def _tick(self):
        was = self._state
        super()._tick()
        if not self._alive():
            return
        if was == "gather" and self._state == "still":
            self._stood = time.monotonic()
        if self._state == "still" and (self._from is None or not self.window().isActiveWindow()):
            self._from = QCursor.pos()
        elif self._state == "still" and self.held() \
                and (QCursor.pos() - self._from).manhattanLength() > 4:
            self.leave()

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t in (t.KeyPress, t.MouseButtonPress, t.Wheel) and self._alive() and self._state == "still" \
                and self.held():
            self.leave()
        if t == t.Resize and self._alive() and obj is self.parentWidget():
            super().eventFilter(obj, ev)
            if not self._side and self._state != "off":
                self._off()
        return False

    def _box(self):
        return self.rect() if self._state != "still" else super()._box()

    def paintEvent(self, ev):
        if self._state == "off":
            return
        t = time.monotonic() - self._t0
        k = min(1.0, t / (self.GATHER_S * 0.7)) if self._state == "gather" else \
            max(0.0, 1.0 - t / (self.BURST_S * 0.8)) if self._state == "burst" else 1.0
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.fillRect(ev.rect(), QColor(4, 8, 9, int(205 * k)))
        p.end()
        super().paintEvent(ev)
