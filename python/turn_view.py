import time

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QTextLayout, QTextOption
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QPlainTextEdit, QScrollArea, QSizePolicy,
                             QToolTip, QVBoxLayout, QWidget)

import kit
import turn_steps as TS
from hoplita_i18n import t
from side_nav import line_icon

THINK = "#c9a767"
DID = kit.TEAL
BAD = kit.RED
WIDE = 820


def tint(step):
    if step.what == "note":
        return kit.DIM if step.ok else BAD
    return THINK if step.what == "think" else DID if step.ok else BAD


def family(tool):
    n = (tool or "").lower()
    if n in ("run_command", "exec_command") or n.startswith(("terminal", "background_")):
        return "tab_terminal"
    if n.startswith(("browse", "browser_", "scrape", "fetch")) or "web" in n or "url" in n:
        return "globe"
    if "search" in n or n in ("recall", "grep"):
        return "search"
    if "note" in n:
        return "tab_notes"
    if "patch" in n or "write" in n or "edit" in n:
        return "edit"
    if "file" in n or "dir" in n or n.startswith(("code_", "git_", "office_")):
        return "file"
    return "tab_tools"


class Strip(QWidget):
    picked = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(26)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.steps, self.end, self.on, self._over = [], 1.0, -1, -1

    def set(self, steps, end):
        self.steps, self.end = steps, max(0.5, end)
        self.update()

    def _box(self, s):
        k = self.width() / self.end
        dur = (self.end - s.at) if s.running else s.dur
        return QRectF(s.at * k, 4, max(2.0, dur * k - 1.0), self.height() - 8)

    def _at(self, x):
        best, far = -1, 7.0
        for i, s in enumerate(self.steps):
            if s.what == "note":
                continue
            r = self._box(s)
            d = 0 if r.left() <= x <= r.right() else min(abs(x - r.left()), abs(x - r.right()))
            if d < far:
                best, far = i, d
        return best

    def mouseMoveEvent(self, ev):
        i = self._at(ev.position().x())
        if i != self._over:
            self._over = i
            self.update()
            s = self.steps[i] if i >= 0 else None
            QToolTip.showText(ev.globalPosition().toPoint() + QPoint(0, 8), "" if s is None else
                              f"{s.name if s.what == 'tool' else t('tu.thinking')} · "
                              f"{TS.span(s.dur if s.dur is not None else self.end - s.at)}", self)

    def leaveEvent(self, _ev):
        self._over = -1
        self.update()

    def mousePressEvent(self, ev):
        i = self._at(ev.position().x())
        if i >= 0:
            self.picked.emit(i)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 4, self.width(), self.height() - 8), 5, 5)
        p.fillPath(clip, QColor("#101b1f"))
        p.setClipPath(clip)
        p.setPen(Qt.PenStyle.NoPen)
        for i, s in enumerate(self.steps):
            if s.what == "note":
                continue
            c = QColor(tint(s))
            c.setAlphaF(1.0 if i in (self._over, self.on) else 0.62 if s.what == "think" else 0.85)
            p.fillRect(self._box(s), c)
        p.end()


class _Detail(QPlainTextEdit):

    def __init__(self, text, mono, most, parent):
        super().__init__(parent)
        self.most = most
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFont(kit.font(12 if mono else 13, mono=mono))
        fam = ("'JetBrains Mono','DejaVu Sans Mono',Menlo,Consolas,monospace" if mono
               else "'Inter','Noto Sans','Segoe UI',sans-serif")
        self.setStyleSheet(
            f"QPlainTextEdit {{ background:{'#0e171a' if mono else 'transparent'}; color:{kit.TEXT}; "
            f"border:none; border-radius:8px; padding:{'8px 10px' if mono else '0'}; "
            f"font-family:{fam}; font-size:{12 if mono else 13}px; }}")
        self.document().setDocumentMargin(0)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setPlainText(text)
        self.pad = 16 if mono else 0

    def height_for(self, w):
        fm, room = QFontMetrics(self.font()), max(40, w - (26 if self.pad else 4))
        n, line = 0, fm.lineSpacing()
        for para in self.toPlainText().split("\n"):
            n += max(1, -(-fm.horizontalAdvance(para) * 1.04 // room)) if para else 1
            if n * line > self.most:
                break
        return int(min(self.most, n * line + self.pad + 4))

    def wheelEvent(self, ev):
        if self.verticalScrollBar().maximum() <= 0:
            ev.ignore()
            return
        super().wheelEvent(ev)


class Story(QWidget):
    grew = pyqtSignal()
    X = 38
    LINES = 3

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.steps, self.plan, self.end = [], [], 0.0
        self.show_ = "all"
        self.open = {}
        self.tops = []
        self._over = -1
        self.at = -1
        self._cut = {}
        self.empty = ""
        self.f_name = kit.font(13, 600)
        self.f_text = kit.font(13)
        self.f_small = kit.font(12)

    def shows(self, s):
        return {"all": True, "tools": s.what == "tool", "think": s.what == "think" and bool(s.size),
                "bad": not s.ok}[self.show_]

    def _side(self):
        return int(self.width() * 0.34) if self.width() >= WIDE else 0

    def _room(self):
        return max(60, self.width() - self.X - 16 - (self._side() or 64))

    def _folded(self, i, w):
        key = (i, w)
        got = self._cut.get(key)
        s = self.steps[i]
        if got is not None and got[2] == len(s.text):
            return got
        text = " ".join(s.text.split())
        lay = QTextLayout(text[:1200], self.f_text)
        o = QTextOption()
        o.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        lay.setTextOption(o)
        lay.beginLayout()
        lines, more = [], False
        while True:
            ln = lay.createLine()
            if not ln.isValid():
                break
            ln.setLineWidth(w)
            if len(lines) == self.LINES:
                more = True
                break
            lines.append(text[ln.textStart():ln.textStart() + ln.textLength()])
        lay.endLayout()
        if more and lines:
            fm = QFontMetrics(self.f_text)
            lines[-1] = fm.elidedText(lines[-1].rstrip() + "  " + "x" * 40, Qt.TextElideMode.ElideRight, w)
        got = (lines, more, len(s.text))
        self._cut[key] = got
        return got

    def _height(self, i, w):
        s = self.steps[i]
        if s.what == "think":
            h = 34
            if i in self.open:
                h += self.open[i][0].height_for(w) + 10
            elif s.text:
                h += len(self._folded(i, w)[0]) * QFontMetrics(self.f_text).lineSpacing() + 10
            return h
        h = 34
        for f in self.open.get(i, ()):
            h += f.height_for(self.width() - self.X - 16) + 26
        return h + (8 if i in self.open else 0)

    def lay(self):
        w, y, self.tops = self._room(), 6, []
        if self.plan and self.show_ == "all":
            y += 30 + 24 * len(self.plan) + 12
        for i, s in enumerate(self.steps):
            if self.shows(s):
                h = self._height(i, w)
                self.tops.append((i, y, h))
                if i in self.open:
                    fy = y + 34
                    full = self.width() - self.X - 16
                    for f in self.open[i]:
                        fw = w if s.what == "think" else full
                        if s.what != "think":
                            fy += 20
                        f.setGeometry(self.X, fy, fw, f.height_for(fw))
                        f.show()
                        fy += f.height() + 6
                y += h
            else:
                for f in self.open.get(i, ()):
                    f.hide()
        self.setFixedHeight(max(y + 20, 60))
        self.update()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if ev.size().width() != ev.oldSize().width():
            self._cut = {}
            QTimer.singleShot(0, lambda: None if sip.isdeleted(self) else self.lay())

    def can_open(self, i):
        s = self.steps[i]
        if s.what == "think":
            return bool(s.text)
        return s.what == "tool" or len(s.text) > 60

    def toggle(self, i):
        if i in self.open:
            for f in self.open.pop(i):
                f.hide()
                f.deleteLater()
        elif self.can_open(i):
            s = self.steps[i]
            if s.what == "think":
                self.open[i] = [_Detail(s.text, False, 100000, self)]
            elif s.what == "note":
                self.open[i] = [_Detail(s.text, True, 300, self)]
            else:
                asked = "\n".join(f"{k}: {v}" if k else v for k, v in TS.pairs(s.args))
                self.open[i] = [_Detail(x, True, 320, self) for x in (
                    asked, t("tu.waiting") if s.running else TS.tidy(s.back)) if x]
        self.lay()
        self.grew.emit()

    def shut_all(self):
        for fs in self.open.values():
            for f in fs:
                f.hide()
                f.deleteLater()
        self.open = {}

    def refresh_open(self, first):
        for i in [i for i in self.open if i >= first]:
            for _ in range(2):
                self.toggle(i)

    def _hit(self, y):
        for i, top, h in self.tops:
            if top <= y < top + h:
                return i, y - top
        return -1, 0

    def mouseMoveEvent(self, ev):
        i, dy = self._hit(ev.position().y())
        i = i if i >= 0 and self.can_open(i) and (dy < 34 or i not in self.open) else -1
        if i != self._over:
            self._over = i
            self.setCursor(Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, _ev):
        self._over = -1
        self.update()

    def mousePressEvent(self, ev):
        i, dy = self._hit(ev.position().y())
        if i >= 0 and (dy < 34 or i not in self.open):
            self.at = i
            self.toggle(i)

    def keyPressEvent(self, ev):
        k = ev.key()
        seen = [i for i, _y, _h in self.tops]
        if k in (Qt.Key.Key_Down, Qt.Key.Key_Up) and seen:
            n = seen.index(self.at) + (1 if k == Qt.Key.Key_Down else -1) if self.at in seen else 0
            self.at = seen[max(0, min(len(seen) - 1, n))]
            self.grew.emit()
            self.update()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.at in seen:
            self.toggle(self.at)
        else:
            super().keyPressEvent(ev)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = ev.rect()
        if not self.tops and self.empty:
            p.setFont(self.f_text)
            p.setPen(QColor(kit.INK2))
            p.drawText(QRect(16, 16, self.width() - 32, 40), Qt.TextFlag.TextWordWrap, self.empty)
        if self.plan and self.show_ == "all":
            self._plan(p)
        if self.tops:
            p.setPen(QPen(QColor(kit.LINE2), 1.4))
            y0, y1 = self.tops[0][1] + 17, self.tops[-1][1] + 17
            p.drawLine(QPoint(19, y0), QPoint(19, y1))
        for i, y, h in self.tops:
            if y + h >= clip.top() and y <= clip.bottom():
                self._step(p, i, y, h)
        p.end()

    def _plan(self, p):
        done = sum(1 for g in self.plan if g[1] == "done")
        p.setFont(self.f_name)
        p.setPen(QColor(kit.INK))
        p.drawText(QRect(12, 6, self.width() - 24, 26), Qt.AlignmentFlag.AlignVCenter,
                   t("tu.plan", n=done, total=len(self.plan)))
        fm = QFontMetrics(self.f_text)
        for n, (goal, how) in enumerate(self.plan):
            y = 36 + n * 24
            c = QRectF(13, y + 5, 12, 12)
            col = {"done": DID, "failed": BAD, "doing": kit.ACC}.get(how, kit.LINE3)
            p.setPen(QPen(QColor(col), 1.6))
            p.setBrush(QColor(col) if how in ("done", "failed") else Qt.BrushStyle.NoBrush)
            p.drawEllipse(c)
            if how == "done":
                p.setPen(QPen(QColor("#0b1214"), 1.7))
                p.drawPolyline([QPoint(16, y + 11), QPoint(18, y + 13), QPoint(22, y + 9)])
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setFont(self.f_text)
            p.setPen(QColor(kit.INK if how == "doing" else kit.TEXT))
            p.drawText(QRect(self.X, y, self.width() - self.X - 16, 22), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(goal, Qt.TextElideMode.ElideRight, self.width() - self.X - 16))

    def _step(self, p, i, y, h):
        s, w, side = self.steps[i], self._room(), self._side()
        col = QColor(tint(s))
        if i == self._over or (i == self.at and self.hasFocus()):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#101b1f"))
            p.drawRoundedRect(QRectF(4, y + 1, self.width() - 8, (34 if i in self.open else h) - 2), 8, 8)
        mid = y + 17
        p.setPen(Qt.PenStyle.NoPen)
        if s.what == "tool":
            p.setBrush(QColor(kit.PANEL))
            p.drawEllipse(QRectF(7, mid - 12, 24, 24))
            bed = QColor(col)
            bed.setAlpha(38)
            p.setBrush(bed)
            p.drawEllipse(QRectF(8, mid - 11, 22, 22))
            line_icon(family(s.name), col.name(), 13, p.device().devicePixelRatioF()).paint(
                p, QRect(12, mid - 7, 14, 14))
        else:
            r = 4.5 if s.what == "think" else 3
            p.setBrush(QColor(kit.PANEL))
            p.drawEllipse(QRectF(19 - r - 3, mid - r - 3, 2 * r + 6, 2 * r + 6))
            p.setBrush(col)
            p.drawEllipse(QRectF(19 - r, mid - r, 2 * r, 2 * r))
        Mid = Qt.AlignmentFlag.AlignVCenter
        x = self.X
        if s.what == "note":
            p.setFont(self.f_text)
            p.setPen(QColor(BAD if not s.ok else kit.INK2))
            p.drawText(QRect(x, y, w, 34), Mid, QFontMetrics(self.f_text).elidedText(
                " ".join(s.text.split()), Qt.TextElideMode.ElideRight, w))
        elif s.what == "think":
            p.setFont(self.f_name)
            p.setPen(QColor(kit.INK if s.text else kit.INK2))
            title = t("tu.thinking") if s.size else t("tu.called", model=s.name)
            if s.size and not s.text:
                title += t("tu.think_gone")
            p.drawText(QRect(x, y, w, 34), Mid, QFontMetrics(self.f_name).elidedText(
                title, Qt.TextElideMode.ElideRight, w))
            if s.text and i not in self.open:
                p.setFont(self.f_text)
                p.setPen(QColor(kit.TEXT))
                step = QFontMetrics(self.f_text).lineSpacing()
                for n, ln in enumerate(self._folded(i, w)[0]):
                    p.drawText(QRect(x, y + 32 + n * step, w + 4, step), Mid, ln)
        else:
            p.setFont(self.f_name)
            fm = QFontMetrics(self.f_name)
            p.setPen(QColor(kit.INK if s.ok else "#ffb4aa"))
            nw = min(w, fm.horizontalAdvance(s.name) + 3)
            p.drawText(QRect(x, y, nw + 2, 34), Mid, fm.elidedText(s.name, Qt.TextElideMode.ElideRight, nw))
            left = w - nw - 10
            if left > 30:
                p.setFont(self.f_text)
                p.setPen(QColor(kit.INK2))
                p.drawText(QRect(x + nw + 10, y, left, 34), Mid, QFontMetrics(self.f_text).elidedText(
                    TS.short(s.args), Qt.TextElideMode.ElideRight, left))
            if i in self.open:
                p.setFont(self.f_small)
                p.setPen(QColor(kit.INK2))
                heads = [t("tu.asked"), t("tu.came")]
                for n, f in enumerate(self.open[i]):
                    head = heads[n] if len(self.open[i]) == 2 else heads[0 if s.args else 1]
                    p.drawText(QRect(x, f.y() - 19, w, 18), Mid, head)
        dur = s.dur if s.dur is not None else max(0.0, self.end - s.at)
        if s.what != "note":
            p.setFont(self.f_small)
            p.setPen(QColor(kit.ACC if s.running else kit.INK2 if s.ok else BAD))
            p.drawText(QRect(self.width() - 74, y, 60, 34), Mid | Qt.AlignmentFlag.AlignRight, TS.span(dur))
            if side and self.end > 0:
                x0, room = self.width() - side, side - 90
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#101b1f"))
                p.drawRoundedRect(QRectF(x0, mid - 3, room, 6), 3, 3)
                p.setBrush(col)
                bx = x0 + room * min(1.0, s.at / self.end)
                p.drawRoundedRect(QRectF(bx, mid - 3, max(4.0, min(room - (bx - x0), room * dur / self.end)), 6),
                                  3, 3)


class TurnView(QWidget):

    closed = pyqtSignal()
    full_toggled = pyqtSignal()
    save_chain = pyqtSignal(str)
    ran = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("turnView")
        self.setMinimumWidth(300)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"QWidget {{ background:transparent; }} #turnView {{ background:{kit.PANEL}; }}")
        self._rid, self._rec, self.full = 0, {}, False
        self.reader = TS.Reader()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 6, 0)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(4)
        words = QVBoxLayout()
        words.setSpacing(1)
        self.heading = kit.label("", 15, kit.INK, 600)
        self.heading.setMinimumWidth(10)
        self.numbers = kit.label("", 13, kit.INK2)
        self.numbers.setMinimumWidth(10)
        words.addWidget(self.heading)
        words.addWidget(self.numbers)
        head.addLayout(words, 1)
        self.full_button = kit.button(t("tu.widen"), "quiet", px=30, slot=self.full_toggled.emit)
        self.close_button = kit.button("", "quiet", icon="close", px=30, tip=t("tu.close"),
                                       slot=self.closed.emit)
        self.ran_button = kit.button(t("ran.open"), "quiet", px=30, tip=t("ran.open_tip"),
                                     slot=lambda: self.ran.emit(self._rid))
        head.addWidget(self.ran_button, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.full_button, 0, Qt.AlignmentFlag.AlignTop)
        head.addWidget(self.close_button, 0, Qt.AlignmentFlag.AlignTop)
        head.addSpacing(4)
        lay.addLayout(head)
        lay.addSpacing(8)
        strip = QHBoxLayout()
        strip.setContentsMargins(0, 0, 10, 0)
        self.strip = Strip()
        self.strip.picked.connect(self.go_to)
        strip.addWidget(self.strip)
        lay.addLayout(strip)
        lay.addSpacing(8)
        self.filter = kit.Choice(["all", "think", "tools", "bad"])
        self.filter.setCurrentText("all")
        self.filter.currentTextChanged.connect(self._filtered)
        lay.addWidget(self.filter, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addSpacing(8)
        self.story = Story()
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.story)
        self.scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")
        self.scroll.viewport().setStyleSheet(f"background:{kit.PANEL};")
        self.story.setStyleSheet(f"background:{kit.PANEL};")
        bar = self.scroll.verticalScrollBar()
        bar.setSingleStep(24)
        self._at_end = False
        bar.valueChanged.connect(lambda v: setattr(self, "_at_end", v >= bar.maximum() - 4))
        bar.rangeChanged.connect(lambda _lo, hi: self._at_end and bar.setValue(hi))
        self.story.grew.connect(self._reveal)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.scroll)
        lay.addLayout(body, 1)
        self.keep = QFrame()
        self.keep.setObjectName("turnKeep")
        self.keep.setStyleSheet(f"#turnKeep {{ border-top:1px solid {kit.LINE2}; }}")
        k = QHBoxLayout(self.keep)
        k.setContentsMargins(0, 8, 8, 8)
        k.setSpacing(8)
        self.keep_line = kit.label("", 13, kit.INK2, 400, True)
        k.addWidget(self.keep_line, 1)
        self.keep_buttons = {}
        for kind, key in (("skill", "tu.keep_skill"), ("lesson", "tu.keep_lesson")):
            b = kit.button(t(key), px=30, slot=lambda kd=kind: self.save_chain.emit(kd))
            b.setObjectName(f"keep_{kind}")
            k.addWidget(b)
            self.keep_buttons[kind] = b
        self.keep.hide()
        lay.addWidget(self.keep)
        self._tick = QTimer(self)
        self._tick.setInterval(250)
        self._tick.timeout.connect(self._clock)

    def sizeHint(self):
        return QSize(520, 520)

    def rid(self):
        return self._rid

    def set_full(self, on):
        self.full = bool(on)
        self.full_button.setText(t("tu.narrow") if on else t("tu.widen"))
        self.full_button.setToolTip(t("tu.panel_tip") if on else t("tu.full_tip"))

    def lines_shown(self):
        return self.reader.seen

    def steps(self):
        return self.reader.steps

    def plain(self):
        out = []
        for i, _y, _h in self.story.tops:
            s = self.steps()[i]
            out.append(s.text if s.what != "tool" else f"{s.name} {TS.short(s.args)}")
            out += [f.toPlainText() for f in self.story.open.get(i, ())]
        return "\n".join(out)

    def show_turn(self, rid, rec, heading=""):
        if int(rid) != self._rid:
            self.filter.setCurrentText("all")
        self._rid = int(rid)
        self.story.shut_all()
        self.story._cut, self.story.at = {}, -1
        self.reader = TS.Reader()
        self.story.steps = self.reader.steps
        self.follow(rec, heading, end=not rec.get("done"))
        if rec.get("done"):
            self.scroll.verticalScrollBar().setValue(0)
            self._at_end = False

    def follow(self, rec, heading="", end=None):
        self._rec = rec
        bar = self.scroll.verticalScrollBar()
        if end is not None:
            self._at_end = end
        first = self.reader.feed(rec)
        self.story.plan = [(str(g.get("goal") or ""), str(g.get("status") or ""))
                           for g in rec.get("route") or []]
        self.story.refresh_open(first)
        self._numbers(heading)
        self.story.empty = "" if self.steps() else t("tu.nothing")
        self._clock()
        self.story.lay()
        if self._at_end:
            bar.setValue(bar.maximum())
        chain = bool(rec.get("chain")) and bool(rec.get("done"))
        self.keep.setVisible(chain)
        if chain and not self.keep_line.property("busy"):
            self.keep_line.setText(t("tu.keep_hint"))
        if rec.get("done"):
            self._tick.stop()
        elif self.isVisible():
            self._tick.start()

    def _numbers(self, heading):
        steps = self.steps()
        tools = sum(s.what == "tool" for s in steps)
        bad = sum(not s.ok for s in steps)
        think = sum(s.what == "think" and bool(s.size) for s in steps)
        self.heading.setText(heading or t("tu.tab"))
        self.filter.set_names({"all": t("tu.f_all"), "think": t("tu.f_think", n=think),
                               "tools": t("tu.f_tools", n=tools), "bad": t("tu.f_bad", n=bad)})

    def _clock(self):
        rec, steps = self._rec, self.steps()
        last = max((s.at + (s.dur or 0) for s in steps), default=0.0)
        now = float(rec.get("secs") or 0) if rec.get("done") else time.time() - float(rec.get("t0") or time.time())
        self.story.end = max(now, last, 0.1)
        self.strip.set(steps, self.story.end)
        spent = sum(s.dur if s.dur is not None else self.story.end - s.at for s in steps if s.what == "think")
        text = t("tu.took" if rec.get("done") else "tu.going", s=TS.span(self.story.end))
        if spent:
            text += "  ·  " + t("tu.of_it", s=TS.span(spent))
        self.numbers.setText(text)
        if not rec.get("done"):
            self.story.update()

    def showEvent(self, ev):
        super().showEvent(ev)
        if self._rec and not self._rec.get("done"):
            self._tick.start()

    def hideEvent(self, ev):
        self._tick.stop()
        super().hideEvent(ev)

    def _filtered(self, what):
        self.story.show_ = what
        self.story.empty = t("tu.none_of_these") if self.steps() else t("tu.nothing")
        self.story.lay()
        self.scroll.verticalScrollBar().setValue(0)

    def _reveal(self):
        self._show_step(self.story.at, near=True)

    def go_to(self, i):
        if not self.story.shows(self.steps()[i]):
            self.filter.setCurrentText("all")
        self.story.at = self.strip.on = i
        self.story.setFocus()
        self._show_step(i)
        self.story.update()
        self.strip.update()

    def _show_step(self, i, near=False):
        for n, y, h in self.story.tops:
            if n == i:
                bar, room = self.scroll.verticalScrollBar(), self.scroll.viewport().height()
                top = bar.value()
                if not near:
                    bar.setValue(max(0, y - room // 3))
                elif y < top:
                    bar.setValue(y - 8)
                elif y + min(h, room) > top + room:
                    bar.setValue(y + min(h, room) - room + 8)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.closed.emit()
            return
        super().keyPressEvent(ev)

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == QEvent.Type.FontChange:
            self.story.lay()

    def set_saving(self, kind):
        self.keep_line.setProperty("busy", True)
        self.keep_line.setText(t("tu.keep_saving"))
        for b in self.keep_buttons.values():
            b.setEnabled(False)

    def set_saved(self, kind, ok, error=""):
        self.keep_line.setProperty("busy", False)
        self.keep_line.setText(t("tu.keep_saved") if ok else t("tu.keep_failed", e=error or "?"))
        for b in self.keep_buttons.values():
            b.setEnabled(True)
