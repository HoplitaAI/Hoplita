import re
import time

from PyQt6 import sip
from PyQt6.QtCore import QPoint, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PyQt6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLineEdit, QMenu, QScrollArea, QVBoxLayout,
                             QWidget)

import kit
import ran
import turn_steps as TS
from hoplita_i18n import t
from tools_firewall import category_label
from turn_view import _Detail

INKS = {"do": kit.INK, "word": "#a9bcba", "join": kit.DIM, "write": kit.AMBER}
LINES = 5


def _tick(p, x, y, state):
    p.setPen(QPen(QColor(kit.ACC if state else "#5d7378"), 1.4))
    p.setBrush(QColor(kit.ACC) if state == 2 else Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(x + 0.5, y + 0.5, 15, 15), 4, 4)
    if state == 2:
        p.setPen(QPen(QColor("#14100a"), 2))
        p.drawPolyline([QPoint(x + 4, y + 8), QPoint(x + 7, y + 11), QPoint(x + 12, y + 5)])
    elif state == 1:
        p.setPen(QPen(QColor(kit.ACC), 2))
        p.drawLine(QPoint(x + 4, y + 8), QPoint(x + 12, y + 8))


def _state(calls, ticked):
    n = sum(c.key in ticked for c in calls)
    return 2 if calls and n == len(calls) else 1 if n else 0


class Rail(QWidget):
    picked = pyqtSignal(object)
    toggled = pyqtSignal(object)
    ROW = 28

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.rows, self.on, self.ticked, self._over = [], (), set(), -1
        self.f = [kit.font(13, 600), kit.font(13), kit.font(12)]

    def set(self, tree, every, on, ticked):
        self.on, self.ticked = on, ticked
        self.rows = [((), t("ran.everything"), every)]
        for fam, cs, groups in tree:
            self.rows.append(((fam,), t("ran.commands") if fam == ran.SHELL else category_label(fam), cs))
            for g, gs, verbs in groups:
                self.rows.append(((fam, g), g, gs))
                if on[:2] == (fam, g):
                    self.rows += [((fam, g, v), v, vs) for v, vs in verbs.items()]
        self.setFixedHeight(len(self.rows) * self.ROW + 12)
        self.update()

    def _at(self, ev):
        i = int(ev.position().y() - 4) // self.ROW
        return i if 0 <= i < len(self.rows) else -1

    def mouseMoveEvent(self, ev):
        i = self._at(ev)
        self.setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)
        if i != self._over:
            self._over = i
            self.update()

    def leaveEvent(self, _ev):
        self._over = -1
        self.update()

    def mousePressEvent(self, ev):
        i = self._at(ev)
        if i < 0:
            return
        path, _name, calls = self.rows[i]
        if ev.position().x() < 14 + 14 * len(path) + 14:
            self.toggled.emit(calls)
        else:
            self.picked.emit(path)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, (path, name, calls) in enumerate(self.rows):
            y = 4 + i * self.ROW
            if y > ev.rect().bottom() or y + self.ROW < ev.rect().top():
                continue
            on = path == self.on
            if on or i == self._over:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#1b2c31" if on else "#101b1f"))
                p.drawRoundedRect(QRectF(2, y + 1, self.width() - 6, self.ROW - 2), 7, 7)
            x = 10 + 14 * max(0, len(path) - 1)
            _tick(p, x, y + 6, _state(calls, self.ticked))
            n = str(len(calls))
            p.setFont(self.f[2])
            nw = QFontMetrics(self.f[2]).horizontalAdvance(n) + 4
            p.setPen(QColor(kit.INK2))
            p.drawText(QRect(self.width() - nw - 14, y, nw, self.ROW),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, n)
            f = self.f[0 if len(path) < 2 else 1]
            p.setFont(f)
            p.setPen(QColor(kit.INK if on or len(path) < 2 else kit.TEXT))
            room = self.width() - x - 24 - nw - 20
            p.drawText(QRect(x + 24, y, room, self.ROW), Qt.AlignmentFlag.AlignVCenter,
                       QFontMetrics(f).elidedText(name, Qt.TextElideMode.ElideRight, room))
        p.end()


class Runs(QWidget):
    toggled = pyqtSignal(object)
    grew = pyqtSignal()
    X = 140

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.calls, self.ticked, self.open = [], set(), {}
        self.rows = []
        self.at, self._over, self.empty = "", -1, ""
        self.f_do = kit.font(13, 600, mono=True)
        self.f_word = kit.font(13, mono=True)
        self.f_small = kit.font(12)
        self.f_head = kit.font(13, 600)
        self.step = QFontMetrics(self.f_word).lineSpacing() + 3

    @staticmethod
    def told(c):
        said = c.said
        telling = [s for s in said if not s.quiet] or said
        where = next((s.bits[1][1] for s in said if s.quiet and len(s.bits) > 1
                      and s.bits[0][1] in ("cd", "pushd", "Set-Location")), "")
        gone = len(said) - min(len(telling), LINES) - (1 if where and len(telling) < len(said) else 0)
        return telling[:LINES], max(0, gone), where if len(telling) < len(said) else ""

    def _under(self, c):
        out = []
        if c.command:
            _s, gone, where = self.told(c)
            if where:
                out.append(t("ran.in", folder=where))
            if gone:
                out.append(t("ran.left_out_one") if gone == 1 else t("ran.left_out", n=gone))
        if c.who:
            out.append(c.who)
        if c.cut:
            out.append(t("ran.cut"))
        return "  ·  ".join(out)

    def set(self, calls, ticked):
        self.calls, self.ticked = calls, ticked
        keys = {c.key for c in calls}
        for k in [k for k in self.open if k not in keys]:
            self._shut(k)
        self.lay()

    def lay(self):
        y, self.rows, asked, i, n = 4, [], None, 0, len(self.calls)
        full = max(80, self.width() - self.X - 20)
        while i < n:
            c = self.calls[i]
            if c.asked != asked:
                asked = c.asked
                j = i
                while j < n and self.calls[j].asked == asked:
                    j += 1
                self.rows.append((y + 8, 30, None, self.calls[i:j]))
                y += 40
            h = 12 + self.step * (max(1, len(self.told(c)[0])) if c.command else 1)
            h += 18 if self._under(c) else 0
            fs = self.open.get(c.key)
            if fs:
                fy = y + h + 4
                for f in fs:
                    f.setGeometry(self.X, fy + 18, full, f.height_for(full))
                    f.show()
                    fy += f.height() + 24
                h = fy - y + 6
            self.rows.append((y, h, c, [c]))
            y += h
            i += 1
        self.setFixedHeight(max(60, y + 16))
        self.update()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if ev.size().width() != ev.oldSize().width() and self.open:
            QTimer.singleShot(0, lambda: None if sip.isdeleted(self) else self.lay())

    def _shut(self, key):
        for f in self.open.pop(key, ()):
            f.hide()
            f.deleteLater()

    def flip(self, c):
        self.at = c.key
        if c.key in self.open:
            self._shut(c.key)
        else:
            self.open[c.key] = [_Detail(x, True, 420, self) for x in (c.whole(), TS.tidy(c.back)) if x]
        self.lay()
        self.grew.emit()

    def _hit(self, y):
        for n, (top, h, _c, _cs) in enumerate(self.rows):
            if top <= y < top + h:
                return n
        return -1

    def mouseMoveEvent(self, ev):
        n = self._hit(ev.position().y())
        if n != self._over:
            self._over = n
            self.setCursor(Qt.CursorShape.PointingHandCursor if n >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _ev):
        self._over = -1
        self.update()

    def mousePressEvent(self, ev):
        n = self._hit(ev.position().y())
        if n < 0:
            return
        _y, _h, c, cs = self.rows[n]
        if c is None or ev.position().x() < 34:
            self.toggled.emit(cs)
        else:
            self.flip(c)

    def keyPressEvent(self, ev):
        k, keys = ev.key(), [c.key for c in self.calls]
        i = keys.index(self.at) if self.at in keys else -1
        if k in (Qt.Key.Key_Down, Qt.Key.Key_Up) and keys:
            self.at = keys[max(0, min(len(keys) - 1, i + (1 if k == Qt.Key.Key_Down else -1)))]
            self.update()
            self.grew.emit()
        elif k == Qt.Key.Key_Space and i >= 0:
            self.toggled.emit([self.calls[i]])
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and i >= 0:
            self.flip(self.calls[i])
        else:
            super().keyPressEvent(ev)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.rows:
            p.setFont(kit.font(13))
            p.setPen(QColor(kit.INK2))
            p.drawText(QRect(16, 16, self.width() - 32, 60), Qt.TextFlag.TextWordWrap, self.empty)
        for n, (y, h, c, cs) in enumerate(self.rows):
            if y > ev.rect().bottom():
                break
            if y + h >= ev.rect().top():
                (self._head if c is None else self._call)(p, n, y, h, c, cs)
        p.end()

    def _head(self, p, n, y, h, _c, cs):
        _tick(p, 10, y + 7, _state(cs, self.ticked))
        p.setFont(self.f_head)
        p.setPen(QColor(kit.ACC))
        room = self.width() - 34 - 16
        p.drawText(QRect(34, y, room, h), Qt.AlignmentFlag.AlignVCenter, QFontMetrics(self.f_head).elidedText(
            " ".join(cs[0].asked.split()) or t("ran.before"), Qt.TextElideMode.ElideRight, room))

    def _call(self, p, n, y, h, c, _cs):
        Mid = Qt.AlignmentFlag.AlignVCenter
        if n == self._over or c.key == self.at and self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#101b1f"))
            p.drawRoundedRect(QRectF(4, y + 1, self.width() - 8, h - 2), 8, 8)
        _tick(p, 10, y + 8, 2 if c.key in self.ticked else 0)
        p.setFont(self.f_small)
        p.setPen(QColor(kit.INK2))
        p.drawText(QRect(30, y + 6, 40, self.step), Mid | Qt.AlignmentFlag.AlignRight, str(c.n))
        if c.at:
            p.drawText(QRect(80, y + 6, 58, self.step), Mid, time.strftime("%H:%M:%S", time.localtime(c.at)))
        end = "" if c.dur is None else TS.span(c.dur)
        if not c.ok:
            end = t("ran.failed") + ("  " + end if end else "")
        ew = QFontMetrics(self.f_small).horizontalAdvance(end) + 4
        p.setPen(QColor(kit.INK2 if c.ok else kit.RED))
        p.drawText(QRect(self.width() - ew - 14, y + 6, ew, self.step), Mid | Qt.AlignmentFlag.AlignRight, end)
        room, ty = self.width() - self.X - ew - 28, y + 6
        if c.command:
            for s in self.told(c)[0]:
                self._bits(p, s.bits, self.X, ty, room)
                ty += self.step
        else:
            self._bits(p, [("do", c.tool), ("word", c.line())], self.X, ty, room)
            ty += self.step
        under = self._under(c)
        if under:
            p.setFont(self.f_small)
            p.setPen(QColor(kit.INK2))
            p.drawText(QRect(self.X, ty, room, 18), Mid, QFontMetrics(self.f_small).elidedText(
                under, Qt.TextElideMode.ElideMiddle, room))
        fs = self.open.get(c.key)
        if fs:
            p.setFont(self.f_small)
            p.setPen(QColor(kit.INK2))
            for head, f in zip((t("tu.asked"), t("tu.came")), fs):
                p.drawText(QRect(self.X, f.y() - 19, room, 18), Mid, head)

    def _bits(self, p, bits, x, y, room):
        Mid, end = Qt.AlignmentFlag.AlignVCenter, x + room
        for kind, text in bits:
            f = self.f_do if kind == "do" else self.f_word
            fm = QFontMetrics(f)
            w = fm.horizontalAdvance(text) if len(text) < 400 else room + 1
            p.setFont(f)
            p.setPen(QColor(INKS[kind]))
            if x + w > end:
                p.drawText(QRect(x, y, end - x + 2, self.step), Mid,
                           fm.elidedText(text[:400], Qt.TextElideMode.ElideRight, end - x))
                return
            p.drawText(QRect(x, y, w + 2, self.step), Mid, text)
            x += w + 8


def _scroll(widget):
    s = QScrollArea()
    s.setFrameShape(QFrame.Shape.NoFrame)
    s.setWidgetResizable(True)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    s.setWidget(widget)
    s.setStyleSheet("QScrollArea { background:transparent; border:none; }")
    s.viewport().setStyleSheet(f"background:{kit.PANEL};")
    widget.setStyleSheet(f"background:{kit.PANEL};")
    s.verticalScrollBar().setSingleStep(24)
    return s


class RanView(QWidget):
    closed = pyqtSignal()
    evaluate = pyqtSignal(str, str, int, str)

    def __init__(self, models, parent=None):
        super().__init__(parent)
        self.setObjectName("ranView")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget {{ background:transparent; }} #ranView {{ background:{kit.PANEL}; }}")
        self.models = models
        self.calls, self.shown, self.ticked, self.on = [], [], set(), ()
        self.tab = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 6, 8)
        lay.setSpacing(8)
        head = QHBoxLayout()
        words = QVBoxLayout()
        words.setSpacing(1)
        self.heading = kit.label("", 15, kit.INK, 600)
        self.heading.setMinimumWidth(10)
        self.numbers = kit.label("", 13, kit.INK2)
        self.numbers.setMinimumWidth(10)
        words.addWidget(self.heading)
        words.addWidget(self.numbers)
        head.addLayout(words, 1)
        self.close_button = kit.button(t("ran.back"), "quiet", px=30, slot=self.closed.emit)
        head.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        head.addSpacing(4)
        lay.addLayout(head)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.search = kit.SearchField(t("ran.search"))
        self.search.textChanged.connect(self._filter)
        self.search.left.connect(self.closed.emit)
        self.search.down.connect(lambda: self.runs.setFocus())
        row.addWidget(self.search, 1)
        self.only = kit.Choice(["all", "bad", "write", "ticked"])
        self.only.setCurrentText("all")
        self.only.currentTextChanged.connect(self._filter)
        row.addWidget(self.only)
        row.addSpacing(10)
        lay.addLayout(row)
        body = QHBoxLayout()
        body.setSpacing(8)
        self.rail, self.runs = Rail(), Runs()
        self.rail_scroll, self.scroll = _scroll(self.rail), _scroll(self.runs)
        self.rail_scroll.setFixedWidth(248)
        self.rail.picked.connect(self._pick)
        self.rail.toggled.connect(self._toggle)
        self.runs.toggled.connect(self._toggle)
        self.runs.grew.connect(self._reveal)
        body.addWidget(self.rail_scroll)
        body.addWidget(self.scroll, 1)
        lay.addLayout(body, 1)
        foot = QFrame()
        foot.setObjectName("ranFoot")
        foot.setStyleSheet(f"#ranFoot {{ border-top:1px solid {kit.LINE2}; }}")
        f = QVBoxLayout(foot)
        f.setContentsMargins(0, 10, 10, 2)
        f.setSpacing(8)
        self.question = QLineEdit(t("ran.question"))
        self.question.setFixedHeight(36)
        self.question.setPlaceholderText(t("ran.question_hint"))
        self.question.setStyleSheet(
            f"QLineEdit {{ background:{kit.RAISED}; color:{kit.INK}; border:1px solid {kit.LINE2}; "
            f"border-radius:9px; padding:0 10px; font-size:13px; }} QLineEdit:focus {{ border-color:{kit.ACC}; }}")
        self.question.setCursorPosition(0)
        f.addWidget(self.question)
        k = QHBoxLayout()
        k.setSpacing(8)
        self.count = kit.label("", 13, kit.TEXT)
        self.count.setMinimumWidth(10)
        k.addWidget(self.count, 1)
        self.with_back = kit.Switch()
        self.with_back.toggled.connect(self._count)
        k.addWidget(self.with_back)
        k.addWidget(kit.label(t("ran.with_back"), 13, kit.TEXT))
        k.addSpacing(8)
        self.copy_button = kit.button(t("ran.copy"), px=32, slot=self._copy)
        k.addWidget(self.copy_button)
        self.ask_button = kit.button(t("ran.evaluate"), "accent", px=32, slot=self._ask)
        k.addWidget(self.ask_button)
        f.addLayout(k)
        lay.addWidget(foot)

    def show_calls(self, tab, heading, calls):
        fresh = tab != self.tab
        self.tab, self.calls = tab, calls
        self.heading.setText(heading)
        if fresh:
            self.ticked.clear()
            self.search.clear()
            self.only.setCurrentText("all")
            self.on = (ran.SHELL,) if any(c.command for c in calls) else ()
        self.ticked &= {c.key for c in calls}
        self.tree = ran.tree(calls)
        known = {()} | {(f,) for f, _c, _g in self.tree} | {(f, g) for f, _c, gs in self.tree for g, _x, _v in gs} \
            | {(f, g, v) for f, _c, gs in self.tree for g, _x, vs in gs for v in vs}
        while self.on not in known:
            self.on = self.on[:-1]
        n, cmds, bad = len(calls), sum(bool(c.command) for c in calls), sum(not c.ok for c in calls)
        self.numbers.setText(t("ran.numbers", n=n, commands=cmds) + (t("ran.numbers_bad", n=bad) if bad else ""))
        self._filter()
        if fresh:
            self.scroll.verticalScrollBar().setValue(0)

    def _of(self, path):
        for fam, cs, groups in self.tree:
            if path[:1] == (fam,):
                if len(path) == 1:
                    return cs
                for g, gs, verbs in groups:
                    if g == path[1]:
                        return gs if len(path) == 2 else verbs.get(path[2], [])
        return self.calls

    def _filter(self, *_):
        words = self.search.text().lower().split()
        nums = {int(w.strip("[]#,")) for w in words if re.fullmatch(r"\[\d+\],?|#\d+,?", w)}
        words = [w for w in words if not re.fullmatch(r"\[\d+\],?|#\d+,?", w)]
        only = self.only.currentText()
        self.shown = [c for c in self._of(self.on)
                      if (not nums or c.n in nums) and (only != "bad" or not c.ok) and (only != "ticked" or c.key in self.ticked)
                      and (only != "write" or any(b[0] == "write" for s in c.said for b in s.bits))
                      and (not words or all(w in f"{c.tool} {c.whole()} {c.back}".lower() for w in words))]
        self.runs.empty = t("ran.none") if self.calls else t("ran.nothing")
        self.rail.set(self.tree, self.calls, self.on, self.ticked)
        self.runs.set(self.shown, self.ticked)
        self.only.set_names({"all": t("ran.f_all"), "bad": t("ran.f_bad"), "write": t("ran.f_write"),
                             "ticked": t("ran.f_ticked", n=len(self.ticked))})
        self._count()

    def _pick(self, path):
        self.on = path
        self._filter()
        self.scroll.verticalScrollBar().setValue(0)

    def go_to(self, rid):
        c = next((c for c in self.shown if c.rid == rid), None)
        if c is not None:
            y = next(y for y, _h, x, _cs in self.runs.rows if x is c)
            self.runs.at = c.key
            QTimer.singleShot(0, lambda: None if sip.isdeleted(self) else
                              self.scroll.verticalScrollBar().setValue(max(0, y - 48)))

    def _toggle(self, calls):
        keys = {c.key for c in calls}
        if keys <= self.ticked:
            self.ticked -= keys
        else:
            self.ticked |= keys
        if self.only.currentText() == "ticked":
            self._filter()
        else:
            self.rail.update()
            self.runs.update()
            self.only.set_names(dict(self.only._names, ticked=t("ran.f_ticked", n=len(self.ticked))))
            self._count()

    def chosen(self):
        return [c for c in self.calls if c.key in self.ticked] or self.shown

    def text(self):
        heads = {k: t("ran.t_" + k) for k in ("asked", "by", "failed", "cut", "more", "came")}
        return ran.as_text(self.chosen(), lambda at: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)),
                           heads, outputs=self.with_back.isChecked())

    def _count(self, *_):
        n = len(self.chosen())
        size = len(self.text()) // 4 if n else 0
        size = f"{size / 1000:.0f}k" if size >= 9500 else f"{size / 1000:.1f}k" if size >= 1000 else str(size)
        self.count.setText((t("ran.ticked", n=n) if self.ticked else t("ran.shown", n=n))
                           + "  ·  " + t("ran.tokens", n=size))
        self.copy_button.setEnabled(bool(n))
        self.ask_button.setEnabled(bool(n))

    def _reveal(self):
        for y, h, c, _cs in self.runs.rows:
            if c is not None and c.key == self.runs.at:
                bar, room = self.scroll.verticalScrollBar(), self.scroll.viewport().height()
                if y < bar.value():
                    bar.setValue(y - 8)
                elif y + min(h, room) > bar.value() + room:
                    bar.setValue(y + min(h, room) - room + 8)

    def _copy(self):
        QApplication.clipboard().setText(self.text())
        self.copy_button.setText(t("ran.copied"))
        QTimer.singleShot(1500, lambda: None if sip.isdeleted(self) else self.copy_button.setText(t("ran.copy")))

    def _ask(self):
        menu = QMenu(self)
        for name, model in self.models():
            menu.addAction(f"{name}  ·  {model}" if model and model != name else name).triggered.connect(
                lambda _=False, n=name: self.ask(n))
        menu.exec(self.ask_button.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 4)))

    def ask(self, name):
        calls = self.chosen()
        if calls:
            self.evaluate.emit(self.text(), self.question.text().strip() or t("ran.question"), len(calls), name)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.closed.emit()
            return
        super().keyPressEvent(ev)
