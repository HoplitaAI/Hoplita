import datetime as dt
import math
import re
import unicodedata

import requests
from PyQt6 import sip
from PyQt6.QtCore import QEasingCurve, QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPen, QRadialGradient, QTextLayout
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLineEdit, QMenu, QPlainTextEdit, QScrollArea, QSizePolicy,
                             QStackedWidget, QVBoxLayout, QWidget)

import kit
from history_page import _Blank, _Paint, when
from hoplita_i18n import t
from pilot_light import PilotLine
from side_nav import line_icon

BLUE, VIOLET = "#9db7ff", "#c9a6ff"
LIVES = (("permanent", "mem.g_always", "mem.g_always_note", kit.TEAL),
         ("relevant", "mem.g_ongoing", "mem.g_ongoing_note", kit.ACC),
         ("volatile", "mem.g_passing", "mem.g_passing_note", BLUE), ("", "mem.g_unsorted", "", kit.INK2))
VIEWS = ("all", "facts", "lessons", "exp", "log", "review", "graph")
NARROW = 780
AT_ONCE = 40
PINNED = 3


def flat(s):
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if not unicodedata.combining(c))


def day_of(iso):
    try:
        return dt.datetime.fromisoformat(str(iso or "")[:19])
    except ValueError:
        return None


def day(iso):
    d = day_of(iso)
    ago = (dt.date.today() - d.date()).days if d else None
    if ago == 0:
        return t("mem.sky_today")
    return when(iso).lower() if ago == 1 else when(iso)


def wrap(text, font, width, most=0):
    out, lay = [], QTextLayout(text, font)
    lay.beginLayout()
    while True:
        ln = lay.createLine()
        if not ln.isValid():
            break
        ln.setLineWidth(max(40, width))
        if most and len(out) == most - 1:
            out.append(QFontMetrics(font).elidedText(text[ln.textStart():], Qt.TextElideMode.ElideRight, int(width)))
            break
        out.append(text[ln.textStart():ln.textStart() + ln.textLength()].rstrip())
    lay.endLayout()
    return out or [""]


def of_fact(f):
    archived = f.get("status") == "archived"
    life = f.get("life") if f.get("life") in ("permanent", "relevant", "volatile") else ""
    at = day_of((f.get("kept_by") or {}).get("ts")) or day_of(f.get("last_seen")) or day_of(f.get("ts"))
    pinned, meta, frac = int(f.get("hits") or 1) >= PINNED, [], 1.0
    if archived:
        why = f.get("archived_reason") or ""
        key = {"superseded": "mem.arch_superseded", "merged": "mem.arch_merged", "retire": "mem.arch_retire",
               "prune": "mem.arch_prune", "fade": "mem.arch_fade", "ask": "mem.arch_ask"}.get(why)
        meta = [when(f.get("archived_at")), t(key) if key else why]
    else:
        if pinned:
            meta.append(t("mem.pinned"))
        left = f.get("days_left")
        if f.get("asking"):
            meta.append(t("mem.left_asking"))
        elif left is not None:
            goes = life == "volatile" or f.get("until")
            meta.append(t(("mem.goes_today" if goes else "mem.asks_today") if left < 1
                          else ("mem.left_volatile" if goes else "mem.left_relevant"), n=left))
            quiet = max(0, (dt.datetime.now() - at).days) if at else 0
            frac = left / max(1, left + quiet)
        if at:
            meta.append(t("mem.talked", d=day(at.isoformat())))
    return {"key": f"f:{f.get('id')}", "kind": "archive" if archived else "facts", "life": life, "raw": f,
            "text": " ".join(str(f.get("text") or "").split()), "at": at, "meta": meta, "tags": f.get("tags") or [],
            "colour": kit.INK2 if archived else next(c for k, _w, _n, c in LIVES if k == life),
            "frac": frac, "weight": int(f.get("hits") or 1), "pinned": pinned and not archived}


def of_lesson(x):
    return {"key": f"l:{x.get('id')}", "kind": "lessons", "raw": x, "text": " ".join(str(x.get("text") or "").split()),
            "at": day_of(x.get("last_seen") or x.get("ts") or x.get("created")), "tags": x.get("tags") or [],
            "meta": [t("mem.sure", p=f"{x.get('confidence', 0):.0%}")], "colour": VIOLET, "frac": 1.0,
            "weight": 1 + 2 * float(x.get("confidence") or 0)}


def told(e):
    doc = str(e.get("doc") or "")
    asked = str(e.get("goal") or "")
    if "INTERNAL HARNESS MESSAGE" in asked:
        asked = ""
    body, _s, said = doc.partition("\n\nUSER SAID: ")
    body, _s, ended = body.partition("\nRESULT: ")
    steps = []
    for name, detail in re.findall(r"^  \[\d+\] ([^:\n]+):[ ]?(.*)$", body.partition("\nSTEPS:\n")[2], re.M):
        args = [m[1] for m in re.findall(r"""'\w+': (['"])(.*?)(?:\1(?=[,}])|$)""", detail)]
        steps.append((name.strip(), " ".join((max(args, key=len) if args else detail).split())))
    return {"asked": " ".join(asked.split()), "steps": steps, "said": said.strip(),
            "ended": re.sub(r"\*\*|^FAIL: ", "", ended).strip()}


def of_exp(e):
    good, say = e.get("feedback", ""), told(e)
    return {"key": f"e:{e.get('id')}", "kind": "exp", "raw": e,
            "text": say["asked"] or say["said"] or " ".join(say["ended"].split())[:200], "at": day_of(e.get("date")),
            "tags": e.get("tags") or [], "frac": 1.0, "weight": 1,
            "meta": [t({"ok": "mem.exp_ok", "partial": "mem.exp_partial"}.get(good, "mem.exp_bad")), when(e.get("date"))],
            "colour": {"ok": kit.GREEN, "partial": kit.AMBER}.get(good, kit.RED)}


def of_moment(m, i):
    said = m.get("messages") or []
    best = next((x for x in said if any(flat(w) in flat(x.get("text")) for w in m.get("matched_terms") or [])),
                said[0] if said else {})
    return {"key": f"m:{i}:{m.get('session')}", "kind": "log", "raw": m, "at": day_of(m.get("when")), "tags": [],
            "text": " ".join(str(best.get("text") or "").split())[:400], "meta": [when(m.get("when"))],
            "colour": kit.INK2, "frac": 1.0, "weight": 1}


def of_session(s):
    a, b = when(s.get("first")), when(s.get("last"))
    return {"key": f"s:{s.get('session')}", "kind": "log", "raw": s, "at": day_of(s.get("last")), "tags": [],
            "text": a if a == b else f"{a} → {b}", "meta": [t("hist.n_messages", n=s.get("n", 0))],
            "colour": kit.INK2, "frac": 1.0, "weight": 1}


class Sky(QWidget):
    over = pyqtSignal(str)
    chosen = pyqtSignal(str)
    MARKS = ((0, "mem.sky_today"), (7, "mem.sky_week"), (30, "mem.sky_month"), (365, "mem.sky_year"))

    def __init__(self):
        super().__init__()
        self.setFixedHeight(132)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.stars, self.lit, self.hot = [], None, ""
        self.glow, self.came, self._run = {}, 1.0, None
        self.setAccessibleName(t("mem.sky"))

    def fill(self, rows):
        now, first = dt.datetime.now(), not self.stars
        days = [max(0.0, (now - r["at"]).total_seconds() / 86400) if r["at"] else None for r in rows]
        self.far = max([400.0] + [d for d in days if d is not None])
        self.stars = []
        for r, d in zip(rows, days):
            seed = sum(ord(c) * (i + 7) * 131 for i, c in enumerate(r["key"]))
            self.stars.append({"key": r["key"], "x": self._at(d if d is not None else self.far),
                               "y": 0.10 + 0.72 * ((seed * 0.6180339887) % 1.0), "r": 2.1 + min(4.2, 0.9 * r["weight"]),
                               "colour": QColor(r["colour"]), "dim": 0.45 + 0.55 * r["frac"], "text": r["text"],
                               "pinned": bool(r.get("pinned"))})
        if first and self.stars and self.isVisible() and kit.ms(1):
            self._animate(620, lambda v: setattr(self, "came", v))
        self.update()

    def _at(self, days):
        return 1.0 - math.log1p(days) / math.log1p(self.far)

    def _animate(self, length, step):
        if self._run is not None and not sip.isdeleted(self._run):
            self._run.stop()
        run = self._run = QVariantAnimation(self)
        run.setDuration(kit.ms(length))
        run.setEasingCurve(QEasingCurve.Type.OutCubic)
        run.setStartValue(0.0)
        run.setEndValue(1.0)
        run.valueChanged.connect(lambda v: (step(float(v)), self.update()))
        run.start()

    def show_only(self, keys):
        if keys == self.lit:
            return
        self.lit = keys
        was = {s["key"]: self.glow.get(s["key"], 1.0) for s in self.stars}
        to = {k: 1.0 if keys is None or k in keys else 0.13 for k in was}

        def step(v):
            self.glow = {k: was[k] + (to[k] - was[k]) * v for k in was}
        if self.isVisible() and kit.ms(1):
            self.came = 1.0
            self._animate(200, step)
        else:
            step(1.0)
            self.update()

    def _spot(self, s):
        w, h = self.width() - 56, self.height() - 26
        x = 28 + w * (s["x"] + (1.0 - self.came) * (0.25 + 0.5 * s["y"]))
        return QPointF(x, 6 + h * s["y"])

    def _near(self, pos):
        best, far = "", 15.0
        for s in self.stars:
            if self.glow.get(s["key"], 1.0) < 0.5:
                continue
            q = self._spot(s)
            d = math.hypot(q.x() - pos.x(), q.y() - pos.y()) - s["r"]
            if d < far:
                best, far = s["key"], d
        return best

    def point(self, key):
        if key != self.hot:
            self.hot = key
            self.update()

    def mouseMoveEvent(self, ev):
        key = self._near(ev.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if key else Qt.CursorShape.ArrowCursor)
        if key != self.hot:
            self.point(key)
            self.over.emit(key)

    def leaveEvent(self, _ev):
        self.point("")
        self.over.emit("")

    def mousePressEvent(self, ev):
        key = self._near(ev.position())
        if key:
            self.chosen.emit(key)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QColor(kit.LINE))
        p.setBrush(QColor(kit.PANEL))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 12, 12)
        if not self.stars:
            return
        hot = next((s for s in self.stars if s["key"] == self.hot), None)
        p.setFont(kit.font(12))
        fm = p.fontMetrics()
        for days, word in self.MARKS:
            x = 28 + (w - 56) * self._at(days)
            p.setPen(QPen(QColor(kit.LINE2), 1))
            p.drawLine(QPointF(x, 8), QPointF(x, h - 25))
            if hot is None:
                p.setPen(QColor(kit.INK2))
                tw = fm.horizontalAdvance(t(word))
                p.drawText(QPointF(min(w - 14 - tw, max(14, x - tw / 2)), h - 9), t(word))
        p.setPen(Qt.PenStyle.NoPen)
        haze = min(1.0, 70 / len(self.stars))
        for s in self.stars:
            q, c = self._spot(s), QColor(s["colour"])
            light = self.glow.get(s["key"], 1.0) * s["dim"] * min(1.0, 0.2 + self.came)
            big = s["r"] * (1.5 if s is hot else 1.0)
            halo, clear = QRadialGradient(q, big * 4.2), QColor(c)
            clear.setAlphaF(0.0)
            c.setAlphaF(0.42 * light * haze)
            halo.setColorAt(0.0, c)
            halo.setColorAt(1.0, clear)
            p.setBrush(halo)
            p.drawEllipse(q, big * 4.2, big * 4.2)
            c.setAlphaF(light)
            p.setBrush(c)
            p.drawEllipse(q, big, big)
        if hot is not None:
            q = self._spot(hot)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(kit.INK), 1.4))
            p.drawEllipse(q, hot["r"] * 2.4, hot["r"] * 2.4)
            p.setPen(QColor(kit.TEXT))
            p.setFont(kit.font(13))
            p.drawText(QRectF(16, h - 25, w - 32, 20), Qt.AlignmentFlag.AlignCenter,
                       p.fontMetrics().elidedText(hot["text"], Qt.TextElideMode.ElideRight, w - 40))


class Flow(QScrollArea):

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea { background:transparent; border:none; }")
        self.on = _Surface(self)
        self.setWidget(self.on)
        self.viewport().setAutoFillBackground(False)
        self.on.setAutoFillBackground(False)

    def fill(self, items):
        self.on.fill(items)

    def reveal(self, key):
        self.on.lay()
        it = self.on.item(key)
        if it is not None:
            bar, y = self.verticalScrollBar(), int(it["y"])
            to = max(0, min(bar.maximum(), y - self.viewport().height() // 3))
            if not kit.ms(1):
                return bar.setValue(to)
            run = QVariantAnimation(self, startValue=bar.value(), endValue=to, duration=kit.ms(260))
            run.setEasingCurve(QEasingCurve.Type.OutCubic)
            run.valueChanged.connect(lambda v: bar.setValue(int(v)))
            run.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)


class _Surface(QWidget):
    LEFT, RIGHT = 46, 18

    def __init__(self, flow):
        super().__init__()
        self.flow, self.page = flow, flow.page
        self.items, self.hot, self.tool, self.at = [], "", "", ""
        self.shut, self.high = {}, {}
        self.open, self.panel, self.grown = "", None, 1.0
        self.chosen = set()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.f_text, self.f_meta, self.f_head = kit.font(15), kit.font(12), kit.font(12, 600)
        self.line = QFontMetrics(self.f_text).lineSpacing() + 2

    def fill(self, items):
        keep = {it["w"] for it in items if it.get("w") is not None}
        for it in self.items:
            if it.get("w") is not None and it["w"] not in keep:
                it["w"].hide()
                it["w"].deleteLater()
        self.items = items
        for it in items:
            if it.get("w") is not None and it["w"].parent() is not self:
                it["w"].setParent(self)
        keys = {it.get("key") for it in items}
        self.chosen &= keys
        if self.open and self.open not in keys:
            self._close_panel()
        self.high = {k: v for k, v in self.high.items() if k[0] in keys}
        self.lay()

    def item(self, key):
        return next((it for it in self.items if it.get("key") == key), None)

    def _lines(self, it, width):
        full = it["key"] == self.open
        k = (it["key"], width, full, it["row"]["text"])
        if k not in self.high:
            self.high[k] = wrap(it["row"]["text"], self.f_text, width, 0 if full else 3)
        return self.high[k]

    def lay(self):
        w, y = max(200, self.width()), 0.0
        text_w = w - self.LEFT - self.RIGHT - 108
        for it in self.items:
            it["y"] = y
            if it["what"] == "head":
                h = 40 if y else 30
            elif it["what"] == "more":
                h = 38
            elif it["what"] == "w":
                ww = it["w"]
                h = (ww.heightForWidth(w - 8) if ww.hasHeightForWidth() else ww.sizeHint().height()) + 10
                ww.setGeometry(4, int(y) + 2, w - 8, int(h) - 10)
                h *= self.shut.get(it.get("key"), 1.0)
                ww.setVisible(h > 24)
            else:
                h = len(self._lines(it, text_w)) * self.line + 36
                it["text_h"] = h
                if it["key"] == self.open and self.panel is not None:
                    pw = w - self.LEFT - self.RIGHT
                    ph = self.panel.heightForWidth(pw) if self.panel.hasHeightForWidth() else self.panel.sizeHint().height()
                    self.panel.setGeometry(self.LEFT, int(y + h), pw, ph)
                    h += (ph + 12) * self.grown
                h *= self.shut.get(it["key"], 1.0)
            it["h"] = h
            y += h
        self.setMinimumHeight(int(y) + 24)
        self.update()

    def resizeEvent(self, ev):
        if ev.size().width() != ev.oldSize().width():
            self.high = {}
            self.lay()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        top, end = ev.rect().top(), ev.rect().bottom()
        for it in self.items:
            if it["y"] + it["h"] < top or it["y"] > end or it["what"] == "w":
                continue
            r = QRectF(0, it["y"], self.width(), it["h"])
            if it["what"] == "head":
                self._head(p, r, it)
            elif it["what"] == "more":
                p.setFont(self.f_head)
                p.setPen(QColor(kit.ACC if self.hot == it["key"] else kit.INK2))
                p.drawText(r.adjusted(self.LEFT, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, it["text"])
            else:
                self._row(p, r, it)

    def _head(self, p, r, it):
        x = 18.0
        if it.get("colour"):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(it["colour"]))
            p.drawEllipse(QRectF(x + 1, r.bottom() - 18, 8, 8))
            x = self.LEFT
        p.setFont(self.f_head)
        p.setPen(QColor(kit.INK))
        box = QRectF(x, r.bottom() - 26, r.width() - x - 20, 24)
        p.drawText(box, Qt.AlignmentFlag.AlignVCenter, it["text"])
        if it.get("n"):
            x += p.fontMetrics().horizontalAdvance(it["text"]) + 9
            p.setFont(self.f_meta)
            p.setPen(QColor(kit.INK2))
            note = str(it["n"]) + ("   " + it["note"] if it.get("note") else "")
            p.drawText(QRectF(x, r.bottom() - 26, r.width() - x - 20, 24), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(note, Qt.TextElideMode.ElideRight, int(r.width() - x - 24)))

    def tools(self, it):
        names = self.page.tools_of(it["row"])
        x = self.width() - self.RIGHT - 32 * len(names)
        return [(n, QRect(int(x + 32 * i), int(it["y"]) + 6, 30, 30)) for i, n in enumerate(names)]

    def _row(self, p, r, it):
        row, left = it["row"], self.shut.get(it["key"], 1.0)
        p.save()
        if left < 1.0:
            p.setClipRect(r)
            p.setOpacity(max(0.0, left * 1.6 - 0.6))
        over, opened = it["key"] == self.hot, it["key"] == self.open
        pad = r.adjusted(2, 1, -4, -1)
        p.setPen(Qt.PenStyle.NoPen)
        if it["key"] in self.chosen:
            p.setBrush(QColor("#1d2b2a"))
            p.drawRoundedRect(pad, 10, 10)
        elif opened:
            p.setPen(QColor(kit.LINE2))
            p.setBrush(QColor(kit.RAISED))
            p.drawRoundedRect(pad.adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        elif over or (it["key"] == self.at and self.hasFocus()):
            p.setBrush(QColor("#0f191c"))
            p.drawRoundedRect(pad, 10, 10)
        self._ring(p, QPointF(23, r.y() + 10 + self.line / 2), row)
        y, text_w = r.y() + 10, self.width() - self.LEFT - self.RIGHT - 108
        p.setFont(self.f_text)
        for ln in self._lines(it, text_w):
            p.setPen(QColor(kit.TEXT))
            _Paint._words(p, self.LEFT, int(y), int(text_w) + 4, p.fontMetrics(), ln, self.page.terms)
            y += self.line
        p.setFont(self.f_meta)
        p.setPen(QColor(kit.INK2))
        bits = [b for b in row["meta"] if b] + ([" ".join("#" + x for x in row["tags"][:5])] if row["tags"] else [])
        p.drawText(QRectF(self.LEFT, y + 1, self.width() - self.LEFT - self.RIGHT, 18), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText("  ·  ".join(bits), Qt.TextElideMode.ElideRight,
                                              self.width() - self.LEFT - self.RIGHT))
        if over and not opened:
            for name, box in self.tools(it):
                hot = over and self.tool == name
                if hot:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor("#22343a"))
                    p.drawRoundedRect(QRectF(box), 7, 7)
                ink = kit.RED if hot and name == "bin" else kit.ACC if name == "pin" and row.get("pinned") else (
                    kit.INK if hot else kit.INK2)
                if name == "pin":
                    _Paint._star(p, QRectF(box).adjusted(7, 7, -7, -7), bool(row.get("pinned")), ink)
                else:
                    line_icon({"bin": "trash", "edit": "edit"}[name], ink, 16,
                              self.devicePixelRatioF()).paint(p, box.adjusted(7, 7, -7, -7))
        p.restore()

    def _ring(self, p, c, row):
        ink = QColor(row["colour"])
        if row["frac"] >= 1.0:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ink)
            p.drawEllipse(c, 4.5, 4.5)
            return
        box = QRectF(c.x() - 6, c.y() - 6, 12, 12)
        faint = QColor(ink)
        faint.setAlphaF(0.25)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(faint, 2.4))
        p.drawEllipse(box)
        pen = QPen(ink, 2.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.drawArc(box, 90 * 16, -int(360 * 16 * max(0.03, row["frac"])))

    def _under(self, pos):
        y = pos.y()
        it = next((x for x in self.items if x["y"] <= y < x["y"] + x["h"] and x["what"] in ("row", "more")), None)
        if it is None:
            return None, ""
        if it["what"] == "row" and it["key"] != self.open:
            for name, box in self.tools(it):
                if box.contains(pos.toPoint()):
                    return it, name
        return it, ""

    def point(self, key, tool=""):
        if (key, tool) != (self.hot, self.tool):
            self.hot, self.tool = key, tool
            self.update()

    def mouseMoveEvent(self, ev):
        it, tool = self._under(ev.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if it else Qt.CursorShape.ArrowCursor)
        self.setToolTip({"bin": t("mem.forget"), "edit": t("mem.edit"),
                         "pin": t("mem.unpin") if it and it.get("row", {}).get("pinned") else t("mem.pin")}.get(tool, ""))
        self.point(it["key"] if it else "", tool)
        self.page.sky.point(it["key"] if it and it["what"] == "row" else "")

    def leaveEvent(self, _ev):
        self.point("")
        self.page.sky.point("")

    def mousePressEvent(self, ev):
        if ev.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        it, tool = self._under(ev.position())
        if it is None:
            return
        if it["what"] == "more":
            return self.page.more(it["key"])
        key, mods = it["key"], ev.modifiers()
        if tool:
            return self.page.act(tool, key)
        if mods & Qt.KeyboardModifier.ControlModifier:
            self.chosen ^= {key}
        elif mods & Qt.KeyboardModifier.ShiftModifier and self.at:
            keys = [x["key"] for x in self.items if x["what"] == "row"]
            if self.at in keys:
                a, b = sorted((keys.index(self.at), keys.index(key)))
                self.chosen |= set(keys[a:b + 1])
        elif ev.position().y() > it["y"] + it["text_h"]:
            return
        else:
            self.chosen = set()
            self.toggle(key)
        self.at = key
        self.page.chose()
        self.update()

    def event(self, ev):
        if ev.type() == QEvent.Type.ShortcutOverride and ev.key() == Qt.Key.Key_Escape and (self.open or self.chosen):
            ev.accept()
            return True
        return super().event(ev)

    def keyPressEvent(self, ev):
        keys = [x["key"] for x in self.items if x["what"] == "row"]
        k, i = ev.key(), keys.index(self.at) if self.at in keys else -1
        if k in (Qt.Key.Key_Down, Qt.Key.Key_Up) and keys:
            if k == Qt.Key.Key_Up and i <= 0:
                return self.page.search.setFocus()
            self.at = keys[max(0, min(len(keys) - 1, i + (1 if k == Qt.Key.Key_Down else -1)))]
            it = self.item(self.at)
            self.flow.ensureVisible(10, int(it["y"] + it["h"] / 2), 0, int(it["h"] / 2) + 20)
            self.page.sky.point(self.at)
            self.update()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and i >= 0:
            self.toggle(self.at)
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and (self.chosen or i >= 0):
            self.page.forget(list(self.chosen) or [self.at])
        elif k == Qt.Key.Key_Escape and (self.open or self.chosen):
            self.chosen = set()
            self.page.chose()
            self.toggle(self.open)
        else:
            super().keyPressEvent(ev)

    def _close_panel(self):
        self.open, panel, self.panel = "", self.panel, None
        if panel is not None:
            panel.hide()
            panel.deleteLater()

    def toggle(self, key, editing=False):
        was = self.open
        self._close_panel()
        it = self.item(key) if key and (key != was or editing) else None
        if it is not None and it["what"] == "row":
            self.open = key
            self.panel = Opened(self.page, it["row"], editing)
            self.panel.setParent(self)
            self.panel.show()
            self.move_to(lambda v: setattr(self, "grown", v), 190)
        self.lay()

    def move_to(self, step, length, done=None):
        if not kit.ms(1) or not self.isVisible():
            step(1.0)
            self.lay()
            return done() if done else None
        run = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=kit.ms(length))
        run.setEasingCurve(QEasingCurve.Type.OutCubic)
        run.valueChanged.connect(lambda v: (step(float(v)), self.lay()))
        if done:
            run.finished.connect(done)
        run.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def close_rows(self, keys, done):
        if self.open in keys:
            self._close_panel()

        def step(v):
            for k in keys:
                self.shut[k] = 1.0 - v

        def end():
            if not sip.isdeleted(self):
                for k in keys:
                    self.shut.pop(k, None)
                done()
        self.move_to(step, 180, end)


class Opened(QWidget):

    def __init__(self, page, row, editing=False):
        super().__init__()
        self.page, self.row = page, row
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 2, 8, 4)
        v.setSpacing(10)
        raw, kind = row["raw"], row["kind"]
        if editing:
            self.box = QPlainTextEdit(raw.get("text", ""))
            self.box.setFixedHeight(92)
            self.box.setTabChangesFocus(True)
            self.box.setStyleSheet(
                f"QPlainTextEdit {{ background:{kit.BG}; color:{kit.TEXT}; border:1px solid {kit.LINE3}; border-radius:8px; "
                f"padding:8px 10px; font-size:15px; }} QPlainTextEdit:focus {{ border-color:{kit.ACC}; }}")
            v.addWidget(self.box)
            QTimer.singleShot(0, lambda: None if sip.isdeleted(self) else self.box.setFocus())
        for words, colour in self._story(raw, kind) if not editing else ():
            lb = kit.label(words, 13, colour, 400, True)
            lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v.addWidget(lb)
        acts = QHBoxLayout()
        acts.setSpacing(8)
        if editing:
            acts.addWidget(kit.button(t("ui.save"), "accent", px=30, slot=lambda: page.save(row, self.box.toPlainText())))
            acts.addWidget(kit.button(t("btn.cancel"), "quiet", px=30, slot=lambda: page.flow.on.toggle("")))
        else:
            names = page.tools_of(row)
            if "edit" in names:
                acts.addWidget(kit.button(t("mem.edit"), "plain", px=30, slot=lambda: page.act("edit", row["key"])))
            if "pin" in names:
                acts.addWidget(kit.button(t("mem.unpin" if row.get("pinned") else "mem.pin"), "plain", px=30,
                                          tip=t("mem.pin_tip"), slot=lambda: page.act("pin", row["key"])))
            if "bin" in names:
                acts.addWidget(kit.button(t("mem.forget_conv" if kind == "log" else "mem.forget"), "danger", px=30,
                                          tip=t("mem.forget_conv_tip") if kind == "log" else "",
                                          slot=lambda: page.act("bin", row["key"])))
        acts.addStretch(1)
        v.addLayout(acts)

    @staticmethod
    def _story(raw, kind):
        out = []
        if kind in ("facts", "archive"):
            kb = raw.get("kept_by") or {}
            if kb.get("text"):
                out.append((t("mem.kept_by", d=day(kb.get("ts"))), kit.INK2))
                out.append(("“" + " ".join(str(kb["text"]).split())[:500] + "”", kit.TEXT))
            out.append(("  ·  ".join(b for b in (
                t("mem.written", d=day(raw.get("ts"))) if raw.get("ts") else "",
                t("mem.came_up", n=raw.get("hits") or 1),
                t("mem.vague") if raw.get("generic") else "") if b), kit.INK2))
        elif kind == "lessons":
            out.append((t("mem.lesson_story"), kit.INK2))
        elif kind == "exp":
            say = told(raw)
            if say["said"] and say["asked"]:
                out += [(t("mem.exp_said"), kit.INK2), ("“" + say["said"] + "”", kit.TEXT)]
            if say["steps"]:
                out += [(t("mem.exp_did"), kit.INK2), ("\n".join(
                    f"{i}.  {name}" + (f"  —  {what[:220]}{'…' if len(what) > 220 else ''}" if what else "")
                    for i, (name, what) in enumerate(say["steps"][:12], 1)), kit.TEXT)]
            if say["ended"]:
                out += [(t("mem.exp_ended"), kit.INK2), (say["ended"], kit.TEXT)]
        elif raw.get("messages"):
            for m in raw["messages"]:
                mine = m.get("role") == "user"
                out.append(((t("label.user") if mine else "HOPLITA") + ": " + str(m.get("text") or "")[:900],
                            kit.TEXT if mine else kit.INK2))
        return out


class Card(QFrame):

    def __init__(self, page, p):
        super().__init__()
        self.setObjectName("memCard")
        self.setStyleSheet(f"#memCard {{ background:{kit.RAISED}; border:1px solid {kit.LINE2}; border-radius:12px; }}")
        act = str(p.get("action") or "").strip()
        days = (re.findall(r"\d+", p.get("why") or "") or ["?"])[0]
        head = {"retire": lambda: t("prop.retire"), "prune": lambda: t("prop.prune"), "fade": lambda: t("prop.fade"),
                "ask": lambda: t("prop.ask", days=days),
                "merge": lambda: t("prop.merge", n=len(p.get("absorbed") or []) + 1),
                "replace": lambda: t("prop.replace")}.get(act, lambda: t("prop.unknown", action=act))()
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 12, 12, 12)
        h.setSpacing(16)
        v = QVBoxLayout()
        v.setSpacing(4)
        v.addWidget(kit.label(head, 13, kit.ACC, 600, True))
        v.addWidget(kit.label(p.get("target_text") or p.get("target_id", ""), 15, kit.TEXT, 400, True))
        if p.get("new_text") and act in ("merge", "replace"):
            v.addWidget(kit.label("→ " + p["new_text"], 15, kit.GREEN, 400, True))
        if p.get("why") and act != "ask":
            v.addWidget(kit.label(p["why"], 13, kit.INK2, 400, True))
        for q in (p.get("quotes") or [])[:2]:
            v.addWidget(kit.label(f"“{str(q.get('text') or '')[:200]}”  {when(q.get('ts'))}", 13, kit.INK2, 400, True))
        h.addLayout(v, 1)
        b = QVBoxLayout()
        b.setSpacing(6)
        ask = act == "ask"
        b.addWidget(kit.button(t("prop.ask_yes") if ask else t("prop.accept"), "accent", px=30,
                               slot=lambda: page.decide([p], not ask)))
        b.addWidget(kit.button(t("prop.ask_no") if ask else t("prop.reject"), "plain", px=30,
                               tip="" if ask else t("prop.reject_tip"), slot=lambda: page.decide([p], ask)))
        b.addStretch(1)
        h.addLayout(b)


class Line(QFrame):

    def __init__(self, text, button="", slot=None, tip="", colour=kit.TEXT):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 4, 8, 4)
        h.setSpacing(12)
        h.addWidget(kit.label(text, 13, colour, 400, True), 1)
        if button:
            h.addWidget(kit.button(button, "plain", px=28, tip=tip, slot=slot), 0, Qt.AlignmentFlag.AlignTop)


class Sure(QFrame):

    def __init__(self):
        super().__init__()
        self.setObjectName("memSure")
        self.setStyleSheet(f"#memSure {{ background:#1d1312; border:1px solid #7d3a33; border-radius:12px; }}")
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 10, 12, 10)
        h.setSpacing(12)
        self.text = kit.label("", 13, kit.TEXT, 400, True)
        h.addWidget(self.text, 1)
        self.word = QLineEdit()
        self.word.setFixedWidth(150)
        self.word.setStyleSheet(f"QLineEdit {{ background:{kit.BG}; color:{kit.TEXT}; border:1px solid {kit.LINE3}; "
                                f"border-radius:8px; padding:5px 9px; font-size:13px; }}")
        h.addWidget(self.word)
        self.go = kit.button(" ", "danger", px=30, slot=self._go)
        h.addWidget(self.go)
        h.addWidget(kit.button(t("btn.cancel"), "quiet", px=30, slot=self.hide))
        self.word.textChanged.connect(self._typed)
        self.word.returnPressed.connect(self._go)
        self.hide()

    def ask(self, text, button, then, word=""):
        self._word, self._then = word, then
        self.text.setText(text)
        self.go.setText(button)
        self.word.clear()
        self.word.setPlaceholderText(word)
        self.word.setVisible(bool(word))
        self._typed()
        self.show()
        (self.word if word else self.go).setFocus()

    def _typed(self, *_a):
        self.go.setEnabled(not self._word or self.word.text().strip().upper() == self._word)

    def _go(self):
        if self.go.isEnabled():
            self.hide()
            self._then()


class MemoryPage(QWidget):

    def __init__(self, w):
        super().__init__()
        self.w = w
        self.view, self.terms, self.vague = "all", [], False
        self.rows, self.props, self.auto = [], [], {}
        self.moments, self.sessions, self.counts = [], [], {}
        self.gone, self.whole, self.error, self.loaded = {}, set(), "", False
        self.graph, self.said = None, ""
        self._asked = 0
        self.setObjectName("memoryPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"#memoryPage {{ background:{kit.BG}; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 16, 0)
        v.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(kit.label(t("tabs.memory"), 20, kit.INK, 600))
        self.count = kit.label("", 13, kit.INK2)
        head.addWidget(self.count, 0, Qt.AlignmentFlag.AlignBottom)
        head.addStretch(1)
        self.menu_btn = kit.button(t("mem.menu"), "quiet", px=30, slot=self._menu)
        head.addWidget(self.menu_btn)
        v.addLayout(head)
        self.search = kit.SearchField(t("mem.search"))
        self.search.textChanged.connect(self._typed)
        self.search.down.connect(self._into_list)
        self.choice = kit.Choice(VIEWS, self._names())
        self.choice.setCurrentText("all")
        self.choice.currentTextChanged.connect(self.show_view)
        bar = QHBoxLayout()
        bar.addStrut(32)
        bar.addWidget(self.choice)
        bar.addStretch(1)
        self.found_btn = kit.button(" ", "danger", px=30, slot=self._forget_found)
        self.found_btn.hide()
        bar.addWidget(self.found_btn)
        v.addLayout(bar)
        v.addWidget(self.search)
        self.sure = Sure()
        v.addWidget(self.sure)
        self.outside = kit.label("", 13, kit.AMBER, 400, True)
        self.outside.hide()
        v.addWidget(self.outside)
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)

        main = QWidget()
        mv = QVBoxLayout(main)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(6)
        self.sky = Sky()
        mv.addWidget(self.sky)
        self.flow = Flow(self)
        mv.addWidget(self.flow, 1)
        self.blank = _Blank("tab_memory")
        self.blank.hide()
        mv.addWidget(self.blank, 1)
        self.sky.over.connect(lambda k: self.flow.on.point(k))
        self.sky.chosen.connect(self.go_to)
        self.stack.addWidget(main)

        import review_tray
        rev = QWidget()
        rv = QVBoxLayout(rev)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(10)
        top = QHBoxLayout()
        self.pilot = PilotLine(lines=3)
        top.addWidget(self.pilot, 1)
        self.curate_btn = kit.button(t("prop.curate"), "plain", tip=t("prop.curate_tip"), slot=self.curate)
        top.addWidget(self.curate_btn, 0, Qt.AlignmentFlag.AlignTop)
        rv.addLayout(top)
        self.rev_flow = Flow(self)
        rv.addWidget(self.rev_flow, 3)
        self.review_panel = review_tray.ReviewPanel(w)
        rv.addWidget(self.review_panel, 2)
        self.stack.addWidget(rev)

        self.notice = kit.Notice(self, t("hist.undo"))
        self.notice.gone.connect(self.settle)
        self._ask = QTimer(self)
        self._ask.setSingleShot(True)
        self._ask.setInterval(320)
        self._ask.timeout.connect(self._ask_log)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._review_tick)
        self._polling = self._curating = False

    def _get(self, path):
        return requests.get(f"{self.w._mcp_url}{path}", timeout=15).json()

    def refresh(self):
        def work():
            try:
                got = {"facts": self._get("/facts/list"), "lessons": self._get("/lessons/list"),
                       "props": self._get("/memory/proposals"), "auto": self._get("/memory/autolog"),
                       "log": self._get("/log/sessions")}
            except Exception as e:
                return {"error": str(e)}
            ok, r, err = self.w._mcp_try("list_experience", {"limit": 200}, timeout=20)
            return dict(got, exp=r if ok else {})
        self.w._bg(work, self._got)

    def _got(self, got):
        if sip.isdeleted(self):
            return
        self.loaded, self.error = True, got.get("error", "")
        if not self.error:
            f = got["facts"]
            self.counts = {k: f.get(k) or 0 for k in ("live", "archived", "archived_bytes", "outside", "generic")}
            self.rows = ([of_fact(x) for x in f.get("facts") or []]
                         + [of_lesson(x) for x in got["lessons"].get("lessons") or [] if not x.get("stale")]
                         + [of_exp(x) for x in got["exp"].get("experiences") or []])
            oldest = dt.datetime.min
            self.rows.sort(key=lambda r: (not r.get("pinned"), -((r["at"] or oldest) - oldest).total_seconds()))
            self.props = got["props"].get("proposals") or []
            self.auto = got["auto"]
            self.sessions = [of_session(s) for s in got["log"].get("sessions") or []]
            self.counts["said"] = got["log"].get("total") or 0
            self.sky.fill([r for r in self.rows if r["kind"] != "archive"])
        self.show_rows()
        self.show_review()

    def _names(self):
        n = len(getattr(self, "props", ())) + self._others()
        names = {v: t("mem.s_" + v if self.width() < NARROW else "mem.v_" + v) for v in VIEWS}
        names["archive"] = t("mem.view_archive")
        if n:
            names["review"] += f"  {n}"
        return names

    def _others(self):
        a = getattr(self.w, "_attention", None) or {}
        return max(0, int(a.get("total") or 0) - len(getattr(self, "props", ())))

    def badge(self):
        self.choice.set_names(self._names())

    def _hit(self, r):
        hay = flat(r["text"] + " " + " ".join(map(str, r["tags"])))
        return all(flat(w) in hay for w in self.terms)

    def _seen(self):
        live = [r for r in self.rows if r["key"] not in self.gone and self._hit(r)]
        if self.vague:
            live = [r for r in live if r["raw"].get("generic") and r["kind"] == "facts"]
        kinds = {"all": ("facts", "lessons", "exp"), "log": ()}.get(self.view, (self.view,))
        return [r for r in live if r["kind"] in kinds]

    def show_rows(self):
        rows, items = self._seen(), []

        def group(key, title, some, colour="", note=""):
            if not some:
                return
            items.append({"what": "head", "text": title, "n": len(some), "colour": colour, "note": note})
            most = len(some) if key in self.whole or self.terms else AT_ONCE
            items.extend({"what": "row", "key": r["key"], "row": r} for r in some[:most])
            if len(some) > most:
                items.append({"what": "more", "key": "more:" + key, "text": t("mem.show_rest", n=len(some) - most)})
        if self.view == "all" and not self.terms and not self.vague:
            props = [p for p in self.props if f"p:{p['id']}" not in self.gone]
            if props:
                items.append({"what": "head", "text": t("mem.g_waits"), "n": len(props), "colour": kit.ACC})
                items += [{"what": "w", "key": f"p:{p['id']}", "w": Card(self, p)} for p in props[:3]]
            rest, n = len(props) - 3, self._others()
            if rest > 0 or n:
                items.append({"what": "w", "key": "p:rest", "w": Line(
                    "  ·  ".join(b for b in (t("mem.more_waits", n=rest) if rest > 0 else "",
                                             t("mem.others_wait", n=n) if n else "") if b),
                    t("mem.see"), lambda: self.choice.setCurrentText("review"), colour=kit.INK2)})
        for life, title, note, colour in LIVES:
            group("facts" + life, t(title), [r for r in rows if r["kind"] == "facts" and r["life"] == life], colour,
                  t(note) if note else "")
        group("lessons", t("mem.g_lessons"), [r for r in rows if r["kind"] == "lessons"], VIOLET, t("mem.g_lessons_note"))
        group("exp", t("mem.g_exp"), [r for r in rows if r["kind"] == "exp"], kit.GREEN, t("mem.g_exp_note"))
        group("archive", t("mem.view_archive"), [r for r in rows if r["kind"] == "archive"], kit.INK2,
              t("mem.archive_info", size=self.w._human_bytes(self.counts.get("archived_bytes", 0))))
        if self.terms and self.view in ("all", "log"):
            group("said", t("mem.g_said"), self.moments, kit.INK2, t("mem.g_said_note", n=self.counts.get("said", 0)))
        elif self.view == "log":
            group("log", t("mem.v_log"), [r for r in self.sessions if r["key"] not in self.gone], kit.INK2,
                  t("mem.g_said_note", n=self.counts.get("said", 0)))
        self.flow.fill(items)
        self.sky.setVisible(self.view != "log" and self.view != "archive" and bool(self.sky.stars))
        self.sky.show_only(None if self.view == "all" and not self.terms and not self.vague else {r["key"] for r in rows})
        self.blank.setVisible(not items)
        self.flow.setVisible(bool(items))
        if not items:
            self._say_blank()
        n = self.counts.get("live", 0)
        self.count.setText(t("mem.facts_total", total=n) if n else "")
        out = self.counts.get("outside", 0)
        self.outside.setText(t("mem.facts_outside", n=out) if out else "")
        self.outside.setVisible(bool(out) and self.view in ("all", "facts"))
        self.badge()
        self.chose()

    def _say_blank(self):
        if self.error:
            self.blank.say(t("mem.no_answer"), self.error, t("mem.again"), self.refresh)
        elif not self.loaded:
            self.blank.say(t("hist.loading"))
        elif self.terms or self.vague:
            self.blank.say(t("mem.none_found"), t("mem.none_found_hint"))
        else:
            title, hint = {"lessons": ("mem.no_lessons", "empty.lessons_hint"), "exp": ("mem.no_exp", "mem.exp_empty"),
                           "log": ("mem.no_log", ""), "archive": ("mem.archive_empty", "")}.get(
                               self.view, ("mem.no_facts", "empty.facts_hint"))
            self.blank.say(t(title), t(hint) if hint else "")

    def show_view(self, view):
        self.view, self.said = view, ""
        self.choice.drop("archive")
        self.sure.hide()
        self.vague = self.vague and view == "facts"
        self.search.setVisible(view not in ("graph", "review"))
        if view == "graph":
            self._show_graph()
        elif view == "review":
            self.stack.setCurrentIndex(1)
            self.outside.hide()
            self.found_btn.hide()
            self.review_panel.refresh()
            self._watch()
        else:
            self.stack.setCurrentIndex(0)
            self._ask_log()
            self.show_rows()
        self.w._attention_seen_if_shown()

    def _show_graph(self):
        if self.graph is None:
            from PyQt6.QtWebEngineWidgets import QWebEngineView
            self.graph = QWebEngineView()
            self.graph.page().setBackgroundColor(QColor(kit.BG))
            self.graph.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            self.stack.addWidget(self.graph)
        still = "" if self.w.config.getboolean("APP", "effects", fallback=True) else "?still=1"
        self.graph.load(QUrl(f"{self.w._mcp_url}/memory/graph/app{still}"))
        self.stack.setCurrentWidget(self.graph)
        self.outside.hide()
        self.found_btn.hide()

    def shows_what_waits(self):
        return self.view in ("all", "review")

    def _typed(self, text):
        self.terms = [w for w in text.split() if w]
        self.moments = []
        self._ask.start()
        self.show_rows()

    def _ask_log(self):
        q = " ".join(self.terms)
        if len(q) < 3 or self.view not in ("all", "log"):
            return
        self._asked += 1
        n = self._asked

        def done(res):
            if not sip.isdeleted(self) and n == self._asked and " ".join(self.terms) == q:
                self.moments = [of_moment(m, i) for i, m in enumerate((res or {}).get("moments") or [])] \
                    if isinstance(res, dict) else []
                self.show_rows()
        self.w._bg(lambda: self.w._mcp_call_json("session_moments", {"query": q, "limit": 8}), done)

    def _into_list(self):
        on = self.flow.on
        on.setFocus()
        on.at = next((x["key"] for x in on.items if x["what"] == "row"), "")
        on.update()

    def more(self, key):
        self.whole.add(key.partition(":")[2])
        self.show_rows()

    def go_to(self, key):
        on = self.flow.on
        if on.item(key) is None:
            r = next((x for x in self.rows if x["key"] == key), None)
            if r is None:
                return
            self.whole.add("facts" + r["life"] if r["kind"] == "facts" else r["kind"])
            self.show_rows()
        if on.open != key:
            on.toggle(key)
        on.at = key
        self.flow.reveal(key)

    def _menu(self):
        m = QMenu(self)
        n, vague = self.counts.get("archived", 0), self.counts.get("generic", 0)
        a = m.addAction(t("mem.view_archive") + (f"  {n}" if n else ""), lambda: self.choice.setCurrentText("archive"))
        a.setEnabled(bool(n))
        a = m.addAction(t("mem.only_generic") + (f"  {vague}" if vague else ""), self._only_vague)
        a.setToolTip(t("mem.only_generic_tip"))
        a.setEnabled(bool(vague))
        m.addSeparator()
        a = m.addAction(t("mem.purge_archive"), self.empty_archive)
        a.setEnabled(bool(n))
        a = m.addAction(t("mem.purge_all"), self.wipe_facts)
        a.setEnabled(bool(self.counts.get("live") or n))
        a = m.addAction(t("log.forget_all"), self.wipe_log)
        a.setEnabled(bool(self.counts.get("said")))
        m.setToolTipsVisible(True)
        m.popup(self.menu_btn.mapToGlobal(self.menu_btn.rect().bottomLeft()))

    def _only_vague(self):
        self.choice.setCurrentText("facts")
        self.vague = True
        self.show_rows()

    @staticmethod
    def tools_of(row):
        if row["kind"] == "facts":
            return ("edit", "pin", "bin")
        return ("bin",) if row["raw"].get("id") or row["raw"].get("session") else ()

    def act(self, what, key):
        row = next((r for r in self.rows + self.moments + self.sessions if r["key"] == key), None)
        if row is None:
            return
        if what == "edit":
            self.flow.on.toggle(key, editing=True)
        elif what == "pin":
            self._patch(row, {"hits": 2 if row.get("pinned") else max(PINNED, int(row["raw"].get("hits") or 1))})
        elif row["kind"] == "log":
            sid, n = row["raw"].get("session"), next(
                (s["raw"].get("n") for s in self.sessions if s["raw"].get("session") == row["raw"].get("session")), 0)
            self.sure.ask(t("log.forget_conv_q", n=n), t("mem.forget_conv"),
                          lambda: self._purge("/log/purge", {"session": sid}, "log.forgotten"))
        else:
            self.forget([key])

    def save(self, row, text):
        text = " ".join(text.split())
        if text and text != row["text"]:
            self._patch(row, {"text": text})
        self.flow.on.toggle("")

    def _patch(self, row, change):
        def work():
            try:
                return requests.patch(f"{self.w._mcp_url}/facts/{row['raw']['id']}", json=change, timeout=15).json()
            except Exception as e:
                return {"error": str(e)}

        def done(r):
            if r.get("error"):
                self.notice.say(t("mem.not_done", why=str(r["error"])[:200]))
            self.refresh()
        self.w._bg(work, done)

    def chose(self):
        on = self.flow.on
        n = len(on.chosen)
        found = self._found() if not n and (self.terms or self.vague) else []
        self.found_btn.setVisible((n > 1 or len(found) > 1) and self.view not in ("review", "graph"))
        self.found_btn.setText(t("mem.forget_chosen", n=n) if n else t("mem.forget_found", n=len(found)))

    def _found(self):
        return [r["key"] for r in self._seen()]

    def _forget_found(self):
        on = self.flow.on
        self.forget(list(on.chosen) or self._found())

    def forget(self, keys):
        rows = [r for r in self.rows if r["key"] in set(keys) and r["key"] not in self.gone]
        if not rows:
            return
        self.gone.update({r["key"]: r for r in rows})
        self.flow.on.chosen = set()
        n, one = sum(1 for k in self.gone if not k.startswith("p:")), rows[0]["text"]
        self.notice.say(t("mem.forgot_one", text=one if len(one) < 60 else one[:58] + "…") if n == 1
                        else t("mem.forgot_n", n=n), self.undo)
        self.flow.on.close_rows([r["key"] for r in rows], self.show_rows)

    def undo(self):
        self.gone = {k: r for k, r in self.gone.items() if k.startswith("p:")}
        self.notice.hide()
        self.show_rows()

    def settle(self, wait=False):
        gone = {k: r for k, r in self.gone.items() if not k.startswith("p:")}
        self.gone = {k: r for k, r in self.gone.items() if k.startswith("p:")}
        if not gone:
            return
        self.rows = [r for r in self.rows if r["key"] not in gone]
        url = self.w._mcp_url

        def work():
            try:
                facts = [r["raw"]["id"] for k, r in gone.items() if k.startswith("f:")]
                if facts:
                    requests.post(f"{url}/facts/purge", json={"ids": facts}, timeout=30).raise_for_status()
                for k, r in gone.items():
                    if not k.startswith("f:"):
                        where = "lessons" if k.startswith("l:") else "experience"
                        requests.delete(f"{url}/{where}/{r['raw']['id']}", timeout=15).raise_for_status()
            except Exception as e:
                return {"error": str(e)}
            return {}

        def done(r):
            if sip.isdeleted(self):
                return
            if r.get("error"):
                self.notice.say(t("mem.not_done", why=r["error"][:200]))
            self.refresh()
        if wait:
            work()
        else:
            self.w._bg(work, done)

    def _purge(self, path, body, said):
        self.gone = {}

        def work():
            try:
                return requests.post(f"{self.w._mcp_url}{path}", json=body, timeout=60).json()
            except Exception as e:
                return {"error": str(e)}

        def done(r):
            self.moments = []
            self.notice.say(t("mem.not_done", why=str(r["error"])[:200]) if r.get("error")
                            else t(said, n=r.get("deleted", 0)))
            self.refresh()
            self._ask_log()
        self.w._bg(work, done)

    def empty_archive(self):
        n = self.counts.get("archived", 0)
        if n:
            self.sure.ask(t("mem.purge_archive_q", n=n, size=self.w._human_bytes(self.counts.get("archived_bytes", 0))),
                          t("mem.purge_archive"),
                          lambda: self._purge("/facts/purge", {"archived": True}, "mem.archive_purged"))

    def wipe_facts(self):
        word = t("mem.purge_word")
        self.sure.ask(t("mem.purge_all_q", n=self.counts.get("live", 0) + self.counts.get("archived", 0)),
                      t("mem.purge_all"),
                      lambda: self._purge("/facts/purge", {"all": True, "confirm": word}, "mem.purged"), word)

    def wipe_log(self):
        word = t("mem.purge_word")
        self.sure.ask(t("log.forget_all_q"), t("log.forget_all"),
                      lambda: self._purge("/log/purge", {"all": True, "confirm": word}, "log.forgotten"), word)

    def show_review(self):
        props = [p for p in self.props if f"p:{p['id']}" not in self.gone]
        items = []
        if props:
            items.append({"what": "head", "text": t("mem.g_waits"), "n": len(props), "colour": kit.ACC})
            if len(props) > 1:
                items.append({"what": "w", "key": "p:all", "w": Line(
                    t("prop.count", n=len(props)), t("prop.accept_all"),
                    lambda: self.sure.ask(t("prop.confirm_all", n=len(props)), t("prop.accept_all"),
                                          lambda: self.decide(props, True)), colour=kit.INK2)})
            items += [{"what": "w", "key": f"p:{p['id']}", "w": Card(self, p)} for p in props]
        done = self.auto.get("entries") or []
        if done:
            items.append({"what": "head", "text": t("prop.auto_title"), "n": len(done), "colour": kit.GREEN})
        for e in done:
            back = not e.get("undone") and not e.get("undo_gone")
            items.append({"what": "w", "key": f"a:{e.get('id')}", "w": Line(
                self._did(e), t("hist.undo") if back else "", (lambda _=False, i=e.get("id"): self.undo_auto(i)),
                t("prop.undo_tip"), kit.TEXT if back else kit.INK2)})
        self.rev_flow.fill(items)
        self.rev_flow.setVisible(bool(items))
        if self.pilot.light.state == "off" and not self._curating and not self.said:
            last = str(self.auto.get("last_run") or "")
            self.pilot.setText(t("prop.auto_hint_run", when=when(last)) if last else t("prop.auto_hint"))

    @staticmethod
    def _did(e):
        s, at, kind = e.get("summary") or {}, when(e.get("ts")), str(e.get("kind") or "")
        if kind == "lessons_merged":
            out = t("prop.auto_merged", when=at, n=len(s.get("replaced") or []), merged=s.get("merged", ""))
            out += "".join(f"\n      ← “{x}”" for x in (s.get("replaced") or [])[:4])
        elif kind.startswith("facts_"):
            key = {"merge": "prop.auto_fact_merge", "retire": "prop.auto_fact_retire", "prune": "prop.auto_fact_prune",
                   "fade": "prop.auto_fact_fade", "arrange": "prop.auto_fact_arrange"}.get(
                       kind[6:], "prop.auto_fact_rewrite")
            out = t(key, when=at, fact=s.get("fact", ""), new=s.get("new_text", ""), n=s.get("count", 0))
        else:
            out = t("prop.auto_retired", when=at, n=s.get("count", 0))
            out += "".join(f"\n      ← “{x}”" for x in (s.get("texts") or [])[:4])
        if e.get("undo_gone"):
            out = t("prop.auto_undo_gone") + " " + out
        return t("prop.auto_undone") + " " + out if e.get("undone") else out

    def undo_auto(self, entry):
        def work():
            try:
                return requests.post(f"{self.w._mcp_url}/memory/autolog/{entry}/undo", timeout=20).json()
            except Exception as e:
                return {"error": str(e)}

        def done(r):
            if r.get("error"):
                self.notice.say(t("mem.not_done", why=str(r["error"])[:200]))
            self.refresh()
        self.w._bg(work, done)

    def decide(self, props, accept):
        keys = [f"p:{p['id']}" for p in props]
        self.gone.update({k: None for k in keys})

        def work():
            bad = ""
            for p in props:
                try:
                    r = requests.post(f"{self.w._mcp_url}/memory/proposals/{p['id']}",
                                      json={"accept": bool(accept)}, timeout=20).json()
                    bad = bad or str(r.get("error") or "")
                except Exception as e:
                    bad = bad or str(e)
            return bad

        def done(bad):
            for k in keys:
                self.gone.pop(k, None)
            if bad:
                self.notice.say(t("mem.not_done", why=bad[:200]))
            self.refresh()
            self.w._attention_poll()
        flow = self.flow if self.view == "all" else self.rev_flow
        flow.on.close_rows(keys, lambda: (self.show_rows(), self.show_review()))
        self.w._bg(work, done)

    def curate(self):
        self.curate_btn.setEnabled(False)
        self._curating = True
        self.pilot.working(t("prop.curating"))
        self._watch()

        def work():
            try:
                r = requests.post(f"{self.w._mcp_url}/memory/review", json={"limit": -1}, timeout=1800).json()
            except Exception as e:
                r = {"error": str(e)}
            return r if isinstance(r, dict) else {}
        self.w._bg(work, self._curated)

    def _watch(self):
        if not self._tick.isActive():
            self._tick.start()
        self._review_tick()

    STILL_S = {"classify": 330, "facts": 90, "lessons": 330, "duplicates": 330, "apply": 60, "related": 150,
               "arrange": 630}

    def _review_tick(self):
        if self._polling:
            return
        self._polling = True

        def work():
            try:
                return requests.get(f"{self.w._mcp_url}/memory/review/progress", timeout=2).json()
            except Exception:
                return None
        self.w._bg(work, self._review_paint)

    def _review_paint(self, p):
        if sip.isdeleted(self):
            return
        self._polling = False
        if not isinstance(p, dict):
            return
        if not p.get("running"):
            if self._curating:
                return
            self._tick.stop()
            if self.pilot.light.state != "off":
                self.pilot.done()
                self.refresh()
            return
        self.curate_btn.setEnabled(False)

        def clock(s):
            return f"{int(s) // 60}:{int(s) % 60:02d}"
        ph = p.get("phase") or ""
        line = t("prop.phase_" + ph) if ph in self.STILL_S else t("prop.curating")
        if p.get("total"):
            line = t("prop.progress", what=line, done=p.get("done", 0) + 1, total=p["total"],
                     time=clock(p.get("elapsed", 0)))
        else:
            line = t("prop.progress_one", what=line, time=clock(p.get("elapsed", 0)))
        if p.get("current"):
            line += "\n" + t("prop.progress_on", text=p["current"])
        if p.get("still", 0) > (p.get("limit") or self.STILL_S.get(ph, 90)) + 30:
            self.pilot.stalled(line + "\n" + t("prop.progress_still", still=clock(p["still"])))
        else:
            self.pilot.working(line)

    def _curated(self, r):
        self._curating = False
        self._tick.stop()
        self.curate_btn.setEnabled(True)
        self.pilot.done()
        self.said = self.verdict(r)
        self.pilot.setText(self.said)
        self.refresh()

    @staticmethod
    def verdict(r):
        if r.get("error"):
            return t("mem.log_err", e=r["error"])
        f, d, les = r.get("facts") or {}, r.get("duplicates") or {}, r.get("lessons") or {}
        errs = [f"{name}: {half['error']}" for name, half in (
            (t("mem.half_rules"), les), (t("mem.half_facts"), f), (t("mem.half_dups"), d))
            if isinstance(half, dict) and half.get("error")]
        stats = f.get("pool_stats") or {}
        if errs:
            return t("prop.half_err", errs=" · ".join(errs)[:300])
        if f.get("errors"):
            why = f.get("error_last") or (f.get("llm_breaker") or {}).get("last_error", "") or "?"
            return t("prop.fact_errors", failed=f.get("errors", 0), seen=f.get("asked", 0), why=why[:200])
        if not f.get("pool", 0) and not f.get("asked", 0) and stats.get("total", 0):
            return t("prop.pool_empty", total=stats.get("total", 0), recent=stats.get("recently_reviewed", 0),
                     due=stats.get("next_due_days") or 0, waiting=stats.get("awaiting_decision", 0),
                     rejected=stats.get("rejected", 0))
        msg = t("prop.reviewed", n=len(r["applied"]) if isinstance(r.get("applied"), list) else 0,
                seen=f.get("traced", f.get("asked", 0)), no_trace=f.get("untraced", len(f.get("no_trace") or [])),
                dups=d.get("looked_at", 0), merged=len(les.get("merged") or []), pending=f.get("pending", 0))
        ex = r.get("expired") or {}
        if isinstance(ex, dict) and (ex.get("faded") or ex.get("asked")):
            msg = t("prop.expired", faded=ex.get("faded", 0), asked=len(ex.get("asked") or [])) + "\n" + msg
        return msg

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if (ev.size().width() < NARROW) != (ev.oldSize().width() < NARROW):
            self.badge()

    def sizeHint(self):
        return QSize(900, 640)

    def minimumSizeHint(self):
        return QSize(420, 320)
