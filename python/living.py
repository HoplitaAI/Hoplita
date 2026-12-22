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



_SHAPES = {}

_EYES = ((0.344, 0.557), (0.656, 0.557))


def _even(img):
    out = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(out)
    p.setOpacity(0.5)
    p.drawImage(0, 0, out.mirrored(True, False))
    p.end()
    return out


def _shape(path, dots, even=False):
    if (path, dots, even) in _SHAPES:
        return _SHAPES[path, dots, even]
    img = QImage(path)
    if img.isNull():
        return [], []
    if even:
        img = _even(img)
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
    _SHAPES[path, dots, even] = out
    return out


class Hoplite(QWidget):
    GATHER_S, BURST_S = 1.7, 0.75
    changed = pyqtSignal(object)

    def __init__(self, view, picture):
        super().__init__(view.viewport())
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
        self.hide()
        view.document().contentsChanged.connect(self.sync)
        view.viewport().installEventFilter(self)

    def state(self):
        return self._state

    def _alive(self):
        from PyQt6 import sip
        return not (sip.isdeleted(self) or sip.isdeleted(self._view))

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
        return [(c.x() + u * k, c.y() + v * k, u, v) for u, v, *_ in self._dots], \
            max(1.6, k / max(44, k // 4) * 0.62)

    def _place(self):
        vp = self._view.viewport().rect()
        side = int(min(vp.height() * 0.66, vp.width() * 0.60, 400))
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
            eyes = (1.0 - f) ** 2 * 1.6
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
            g.setColorAt(0.0, QColor(160, 240, 255, int(235 * a)))
            g.setColorAt(0.35, QColor(52, 190, 240, int(130 * a)))
            g.setColorAt(1.0, QColor(20, 120, 220, 0))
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
            c = QColor(90, 200, 255, int(210 * math.sin(math.pi * min(1.0, f * 1.15 + 0.08))
                                         if f < 0.8 else 210 * (1 - f)))
            pen = QPen(c)
            pen.setWidthF(1.4 + 1.6 * (1 - f))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoint(QPointF(x, y))



BLUE = ((170, 242, 255), (52, 190, 240))
AMBER = ((255, 232, 170), (245, 184, 0))
RED = ((255, 190, 180), (240, 60, 60))
GREEN = ((205, 255, 215), (40, 205, 120))
TINTS = (BLUE, AMBER, RED, GREEN)


class Helmet:
    PITCH, POINTS_FROM = 2.5, 60

    def __init__(self, picture, side):
        self.side = side
        self._picture = picture
        self.pointed = side >= self.POINTS_FROM
        n = self.step = round(side / self.PITCH) if self.pointed else max(24, round(side / 2.55))
        pts, colours = _shape(picture, n, even=True)
        self.size = self.PITCH * 0.8 if self.pointed else max(1.3, side / n * 0.80)
        self.dots, self._lit_by = [], []
        for u, v, _z, c in pts:
            c = colours[c]
            near = self._eye(u + 0.5, v + 0.5)
            eye = near <= 1.0 and c.blue() - c.red() > 40 or near < 0.45
            self._lit_by.append(max(0.0, 1.0 - near) if eye else None)
            if eye:
                c = QColor(10, 26, 32)
            elif self.pointed:
                k = 0.35 + 0.85 * max(c.red(), c.green(), c.blue()) / 255
                c = QColor(*(min(255, int(q * k * 1.1) + 6) for q in (c.red(), c.green(), c.blue())))
            self.dots.append((u, v, c))
        if self.pointed:
            self._visor()
        self._dpr, self._dark, self._lit = 0, QPixmap(), {}

    def _visor(self):
        n, mid = self.step, (self.step - 1) / 2
        at = {(round((u + 0.5) * n - 0.5), round((v + 0.5) * n - 0.5)): i
              for i, (u, v, _c) in enumerate(self.dots)}

        def put(x, y, level):
            c = QColor(int(level * 0.93), int(level * 0.97), int(level))
            u, v = (x + 0.5) / n - 0.5, (y + 0.5) / n - 0.5
            if (x, y) in at:
                self.dots[at[x, y]] = (u, v, c)
            else:
                at[x, y] = len(self.dots)
                self.dots.append((u, v, c))
                self._lit_by.append(None)

        top, chin = round(n * 0.62), round(n * 0.91)
        for y in range(top, chin):
            half = n * (0.10 - 0.065 * (y - top) / (chin - 1 - top))
            row = [x for x in range(n) if half < abs(x - mid) <= n * 0.225]
            edge = min(abs(x - mid) for x in row)
            for x in row:
                d = abs(x - mid)
                if y - top < 2 and (x, y) not in at and d > half + 3:
                    continue
                put(x, y, 150 if d == edge else 46 + 4 * d * 34 / n)

    @staticmethod
    def _eye(x, y):
        return min(math.hypot((x - ex) / 0.15, (y - ey) / 0.10) for ex, ey in _EYES)

    def points(self, x, y):
        s = self.side
        return [(x + (u + 0.5) * s, y + (v + 0.5) * s, c) for u, v, c in self.dots]

    def _draw_points(self, dpr):
        n = round(self.side * dpr)
        made = []
        for tint in (None, *TINTS):
            pix = QPixmap(n, n)
            pix.setDevicePixelRatio(dpr)
            pix.fill(Qt.GlobalColor.transparent)
            q = QPainter(pix)
            q.setPen(Qt.PenStyle.NoPen)
            q.setRenderHint(QPainter.RenderHint.Antialiasing)
            for (x, y, c), lit in zip(self.points(0, 0), self._lit_by):
                if tint is not None:
                    if lit is None:
                        continue
                    core, halo = tint
                    c = QColor(*(int(b + (a - b) * lit) for a, b in zip(core, halo)))
                q.setBrush(c)
                r = self.PITCH / 2 * (0.52 + 0.42 * max(c.red(), c.green(), c.blue()) / 255)
                q.drawEllipse(QPointF(x, y), r, r)
            q.end()
            made.append(pix)
        self._dark, self._lit = made[0], dict(zip(TINTS, made[1:]))
        self._dpr = dpr

    def _draw(self, dpr):
        if self.pointed:
            return self._draw_points(dpr)
        n = round(self.side * dpr)
        img = QImage(self._picture)
        if img.isNull() or n < 1:
            return
        img = _even(img).scaled(n, n, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation) \
            .convertToFormat(QImage.Format.Format_ARGB32)
        dark, lit = img.copy(), {k: img if k is BLUE else img.copy() for k in TINTS}
        for y in range(n):
            for x in range(n):
                near = self._eye(x / n, y / n)
                c = img.pixelColor(x, y)
                if near > 1.0 or not (c.blue() - c.red() > 15 or (near < 0.6 and c.lightness() > 110)):
                    continue
                g = c.lightness() / 255
                dark.setPixelColor(x, y, QColor(int(26 * g), int(38 * g), int(44 * g), c.alpha()))
                for k in TINTS[1:]:
                    core, halo = k
                    w = max(0.0, min(1.0, 2 * g - 0.8))
                    lit[k].setPixelColor(x, y, QColor(*(int((b + (a - b) * w) * min(1.0, 1.4 * g))
                                                        for a, b in zip(core, halo)), c.alpha()))
        self._dark = QPixmap.fromImage(dark)
        self._lit = {k: QPixmap.fromImage(v) for k, v in lit.items()}
        for pix in (self._dark, *self._lit.values()):
            pix.setDevicePixelRatio(dpr)
        self._dpr = dpr

    def paint(self, p, x, y, eyes=0.0, tint=BLUE, dpr=1.0):
        if self._dpr != dpr:
            self._draw(dpr)
        at = QPointF(x, y)
        p.drawPixmap(at, self._dark)
        if eyes <= 0.0:
            return
        a = min(1.0, eyes)
        was = p.opacity()
        p.setOpacity(was * min(1.0, a * 1.8))
        p.drawPixmap(at, self._lit.get(tint, self._dark))
        p.setOpacity(was)
        a = max(0.0, a - 0.35) / 0.65
        if self.pointed:
            a = 0.25 + 0.75 * a if eyes > 0.3 else eyes * 0.8
        core, halo = tint
        p.setPen(Qt.PenStyle.NoPen)
        for ex, ey in _EYES:
            c = QPointF(x + ex * self.side, y + ey * self.side)
            r = self.side * ((0.10 + 0.03 * a) if self.pointed else (0.13 + 0.07 * a))
            g = QRadialGradient(c, r)
            g.setColorAt(0.0, QColor(*core, int(190 * a)))
            g.setColorAt(0.4, QColor(*halo, int(140 * a)))
            g.setColorAt(1.0, QColor(*halo, 0))
            p.setBrush(g)
            p.drawEllipse(c, r, r)


class Perch(QWidget):
    LARGE, SMALL, LOW = 85, 38, 640
    OUTLINE = 0.16
    LEVEL = {"rest": 0.0, "think": 0.6, "tool": 0.75, "ask": 1.0}
    TINT = {"think": RED, "tool": GREEN, "ask": AMBER}
    DONE_S, KEY_S, COME_S, TOOL_S = 0.9, 0.5, 0.25, 0.7
    closed = pyqtSignal()
    menu = pyqtSignal(object)
    fitted = pyqtSignal()

    def __init__(self, picture, tip, bar, left=8, says=None):
        super().__init__(bar.parentWidget())
        self._picture, self._bar, self._left = picture, bar, left
        self.SIDE = 0
        self.setMouseTracking(True)
        self._tip, self._says = tip, says or {}
        self._last, self._tool, self._next = BLUE, 0.0, None
        self._state, self._here = "rest", False
        self._level, self._key, self._done, self._came = 0.0, 0.0, 0.0, 0.0
        self._over = self._on_x = False
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self.parentWidget().installEventFilter(self)
        self.fit()

    def fit(self):
        side = self.SMALL if self.parentWidget().height() < self.LOW else self.LARGE
        if side == self.SIDE:
            return
        self.SIDE = side
        self.helmet = Helmet(self._picture, side)
        self.setGeometry(self._left, 2, side + 10, side + 4)
        self.raise_()
        self.fitted.emit()

    def eventFilter(self, _obj, ev):
        if ev.type() == ev.Type.Resize:
            self.fit()
        return False

    def below(self):
        return max(0, self.geometry().bottom() + 1 - self._bar.height())

    def spot(self):
        return QRectF(2, 2, self.SIDE, self.SIDE)

    def cross(self):
        return QRectF(self.SIDE - 6, 0, 16, 16)

    def here(self):
        return self._here

    def state(self):
        return self._state

    def set_here(self, on, coming=False):
        if on != self._here:
            self._here = on
            self._came = time.monotonic() if on and coming and moves() else 0.0
            self._go()
            self.update()

    def set_state(self, state, ended=False, again=False):
        now = time.monotonic()
        self._next = None
        if state == "tool" and (again or self._state != "tool"):
            if moves() and self._state == "tool":
                self._level = 0.15
            self._tool = now
        elif state == "think" and self._state == "tool" and moves() and self.isVisible() \
                and now - self._tool < self.TOOL_S:
            self._next = state
            return
        if state == self._state and not ended and not (again and state == "tool"):
            return
        self._state = state
        self._last = self.TINT.get(state, self._last)
        if not self._on_x:
            self.setToolTip(self._says.get(state, ""))
        if ended and state == "rest" and moves():
            self._done = time.monotonic()
        self._go()

    def typed(self):
        if moves() and self._here:
            self._key = time.monotonic()
            self._go()

    def _go(self):
        if moves() and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._level = self.LEVEL[self._state]
            self.update()

    def _flashes(self, now):
        key = max(0.0, 1.0 - (now - self._key) / self.KEY_S) if self._key else 0.0
        done = max(0.0, 1.0 - (now - self._done) / self.DONE_S) if self._done else 0.0
        return key, done

    def _tick(self):
        now = time.monotonic()
        if self._next is not None and now - self._tool >= self.TOOL_S:
            self.set_state(self._next)
        want = self.LEVEL[self._state]
        self._level += (want - self._level) * 0.22
        if abs(want - self._level) < 0.01:
            self._level = want
            if self._next is None and not any(self._flashes(now)) and now - self._came > self.COME_S:
                self._timer.stop()
        self.update()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._go()

    def hideEvent(self, ev):
        self._timer.stop()
        super().hideEvent(ev)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.monotonic()
        if not self._here:
            p.setOpacity(self.OUTLINE)
            self.helmet.paint(p, 2, 2, 0.0, BLUE, self.devicePixelRatioF())
            p.end()
            return
        key, done = self._flashes(now)
        still = HOPLITE == "still"
        ask = self._state == "ask" and not still
        s = self.spot()
        if self._came:
            p.setOpacity(min(1.0, max(self.OUTLINE, (now - self._came) / self.COME_S)))
        flash = 0.0 if ask else max(key, done)
        eyes, tint = max((self._level, self._last), (flash, BLUE), key=lambda e: e[0])
        self.helmet.paint(p, s.x(), s.y(), 0.0 if still else eyes, tint, self.devicePixelRatioF())
        p.setOpacity(1.0)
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
                p.drawLine(QPointF(c.x() - 2.8, c.y() - 2.8 * d), QPointF(c.x() + 2.8, c.y() + 2.8 * d))
        p.end()

    def mouseMoveEvent(self, ev):
        over = True
        on_x = over and self.cross().contains(ev.position())
        if (over, on_x) != (self._over, self._on_x):
            self._over, self._on_x = over, on_x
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
    FLY_S, LAND = 1.25, 0.84

    def __init__(self, host, big, perch, landed):
        super().__init__(host)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setStyleSheet("background:transparent;")
        self.setGeometry(host.rect())
        self._landed = landed
        self._t0 = time.monotonic()
        src, self._big = big.dots_at()
        self._small = perch.helmet.size
        o = self.mapToGlobal(QPointF(0, 0))
        s = perch.spot()
        at = perch.mapToGlobal(QPointF(s.x(), s.y())) - o
        near = {}
        for x, y, u, v in src:
            near.setdefault((int((u + 0.5) * 40), int((v + 0.5) * 40)), (x - o.x(), y - o.y()))
        any_ = [(x - o.x(), y - o.y()) for x, y, _u, _v in src]
        rnd = random.Random(11)
        self._dots = []
        for (tx, ty, colour), (u, v, _c) in zip(perch.helmet.points(at.x(), at.y()), perch.helmet.dots):
            sx, sy = near.get((int((u + 0.5) * 40), int((v + 0.5) * 40))) or rnd.choice(any_)
            a, far = rnd.uniform(0, 2 * math.pi), rnd.uniform(60, 190)
            out = (sx + u * 420 + math.cos(a) * far, sy + v * 300 + math.sin(a) * far - 40)
            into = (tx + rnd.uniform(50, 230), ty + rnd.uniform(60, 190))
            self._dots.append(((sx, sy), out, into, (tx, ty), colour, rnd.random() * 0.26))
        self._now, self._area = [], QRect()
        self.step()
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)
        self.show()
        self.raise_()
        self._timer.start()

    def _tick(self):
        if time.monotonic() - self._t0 >= self.FLY_S:
            self.finish()
        else:
            self.update(self.step())

    def step(self):
        f = min(1.0, (time.monotonic() - self._t0) / self.FLY_S)
        self._fade = min(1.0, (1.0 - f) / (1.0 - self.LAND))
        if f >= self.LAND:
            self._land()
        now, big, small = [], self._big, self._small
        for (ax, ay), (bx, by), (cx, cy), (dx, dy), colour, late in self._dots:
            k = min(1.0, max(0.0, (f - late) / (self.LAND + 0.04 - 0.26)))
            k = k * k * (3 - 2 * k)
            m = 1.0 - k
            a, b, c, d = m * m * m, 3 * m * m * k, 3 * m * k * k, k * k * k
            now.append((QPointF(a * ax + b * bx + c * cx + d * dx, a * ay + b * by + c * cy + d * dy),
                        colour, big * m + small * k))
        xs, ys = [q[0].x() for q in now], [q[0].y() for q in now]
        area = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).toAlignedRect() \
            .adjusted(-4, -4, 4, 4) if now else QRect()
        old, self._area, self._now = self._area, area, now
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
            self.deleteLater()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self._fade)
        for at, colour, size in self._now:
            pen = QPen(colour)
            pen.setWidthF(size)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawPoint(at)
        p.end()
