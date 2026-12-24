import datetime as dt
import time

from PyQt6.QtCore import QObject, QRectF, QSettings, QSize, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QPainter
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

import kit
from hoplita_i18n import t
from tabs_overview import _said

AWAY_S = 600
KINDS = (("waits", kit.ACC), ("failed", kit.RED), ("done", kit.GREEN))
WORDS = {"waits": ("away.g_waits", "away.n_waits_one", "away.n_waits"),
         "failed": ("away.g_failed", "away.n_failed_one", "away.n_failed"),
         "done": ("away.g_done", "away.n_done_one", "away.n_done")}
IN_ITS_TAB = "started in its tab"


def _words(text):
    prose = "\n".join(ln for ln in str(text or "").splitlines() if not ln.lstrip().startswith("|"))
    return (_said(prose) or _said(text))[:400]


def turn_of(tab, ctx, lines, at):
    said = ""
    for m in reversed(ctx.history or []):
        if m.get("role") == "user":
            break
        if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip():
            said = _words(m["content"])
            break
    why = next((str(text) for _at, sort, text in reversed(lines or []) if sort == "error"), "")
    return {"kind": "done" if said else "failed", "title": tab.get("title") or "", "said": said or _words(why),
            "at": at, "go": ("tab", tab["id"])}


def jobs_since(jobs, left, now):
    out = []
    for j in jobs or []:
        runs = []
        for r in j.get("log") or []:
            try:
                at = dt.datetime.fromisoformat(r.get("timestamp") or "").timestamp()
            except ValueError:
                continue
            if left <= at <= now and r.get("result") != IN_ITS_TAB:
                runs.append((at, r))
        if runs:
            at, r = runs[-1]
            out.append({"kind": "done" if r.get("status") == "ok" else "failed", "title": j.get("name") or "",
                        "said": _words(r.get("result")), "at": at, "go": ("job", j.get("id")), "times": len(runs)})
    return out


def appointments_since(rows, left, now):
    out = []
    for a in rows or []:
        try:
            at = dt.datetime.fromisoformat(str(a.get("date") or "").replace(" ", "T")[:16])
        except ValueError:
            continue
        if len(str(a.get("date") or "")) > 10 and left <= at.timestamp() <= now:
            out.append({"kind": "waits", "title": a.get("title") or "", "said": _words(a.get("description")),
                        "at": at.timestamp(), "go": ("appointment", a.get("id"))})
    return out


def counted(rows):
    n = {k: sum(1 for r in rows if r["kind"] == k) for k, _c in KINDS}
    return " · ".join(t(WORDS[k][1 if n[k] == 1 else 2], n=n[k]) for k, _c in KINDS if n[k])


class _Row(QWidget):
    picked = pyqtSignal(object)

    def __init__(self, row, colour):
        super().__init__()
        self.row, self.colour, self.p, self.over = row, colour, 1.0, False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{row['title']}. {row['said']}")
        self.f_title, self.f_said, self.f_at = kit.font(15, 600), kit.font(13), kit.font(12)

    def sizeHint(self):
        return QSize(300, 62 if self.row["said"] else 44)

    def land(self, wait):
        if not kit.ms(1):
            return
        self.p = 0.0
        a = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=260)
        a.valueChanged.connect(self._to)
        QTimer.singleShot(wait, a.start)

    def _to(self, v):
        self.p = float(v)
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if self.over or self.hasFocus():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(kit.HOVER))
            p.drawRoundedRect(QRectF(0, 1, w, h - 2), 10, 10)
        ease = 1 - (1 - self.p) ** 3
        p.setOpacity(ease)
        p.translate(0, 10 * (1 - ease))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.colour))
        p.drawEllipse(QRectF(16, 18, 8, 8))
        at = dt.datetime.fromtimestamp(self.row["at"]).strftime("%H:%M") if self.row.get("at") else ""
        if self.row.get("times", 1) > 1:
            at = t("away.times", n=self.row["times"], at=at)
        p.setFont(self.f_at)
        aw = p.fontMetrics().horizontalAdvance(at)
        p.setPen(QColor(kit.INK2))
        p.drawText(QRectF(w - 16 - aw, 10, aw + 2, 24), Qt.AlignmentFlag.AlignVCenter, at)
        end = Qt.TextElideMode.ElideRight
        p.setFont(self.f_title)
        p.setPen(QColor(kit.TEXT))
        p.drawText(QRectF(40, 10, w - 72 - aw, 24), Qt.AlignmentFlag.AlignVCenter,
                   p.fontMetrics().elidedText(self.row["title"], end, w - 76 - aw))
        if self.row["said"]:
            p.setFont(self.f_said)
            p.setPen(QColor(kit.INK2))
            p.drawText(QRectF(40, 33, w - 56, 20), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(self.row["said"], end, w - 60))
        p.end()

    def enterEvent(self, _ev):
        self.over = True
        self.update()

    def leaveEvent(self, _ev):
        self.over = False
        self.update()

    def focusInEvent(self, ev):
        super().focusInEvent(ev)
        self.update()

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.rect().contains(ev.position().toPoint()):
            self.picked.emit(self.row)

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.picked.emit(self.row)
        else:
            super().keyPressEvent(ev)


class _Scroll(QScrollArea):

    def keyPressEvent(self, ev):
        ev.ignore()


class AwayPage(QWidget):
    leave = pyqtSignal()
    picked = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.setObjectName("awayPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"#awayPage {{ background:{kit.BG}; }}")
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        self.scroll = _Scroll()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("QScrollArea { background:transparent; border:none; }")
        self.scroll.viewport().setAutoFillBackground(False)
        out.addWidget(self.scroll)
        self.rows = []

    def show_rows(self, rows, left, now):
        body = QWidget()
        body.setMaximumWidth(860)
        v = QVBoxLayout(body)
        v.setContentsMargins(28, 32, 28, 32)
        v.setSpacing(2)
        head = QHBoxLayout()
        head.addWidget(kit.label(t("away.title"), 26, kit.INK, 600))
        head.addStretch(1)
        head.addWidget(kit.button(t("away.back"), "quiet", slot=self.leave.emit))
        v.addLayout(head)
        a, b = dt.datetime.fromtimestamp(left), dt.datetime.fromtimestamp(now)
        span = t("away.span", a=a.strftime("%H:%M") if a.date() == b.date() else a.strftime("%d/%m %H:%M"), b=b.strftime("%H:%M"))
        v.addWidget(kit.label(span + "  ·  " + counted(rows), 14, kit.INK2, wrap=True))
        self.rows = []
        for kind, colour in KINDS:
            mine = sorted((r for r in rows if r["kind"] == kind), key=lambda r: -(r.get("at") or 0))
            if not mine:
                continue
            v.addSpacing(26)
            v.addWidget(kit.label(t(WORDS[kind][0]), 13, colour, 600))
            v.addSpacing(4)
            for r in mine:
                w = _Row(r, colour)
                w.picked.connect(self.picked)
                v.addWidget(w)
                self.rows.append(w)
        v.addStretch(1)
        holder = QWidget()
        h = QHBoxLayout(holder)
        h.setContentsMargins(0, 0, 0, 0)
        h.addStretch(1)
        h.addWidget(body, 1000)
        h.addStretch(1)
        holder.setStyleSheet("background:transparent;")
        self.scroll.setWidget(holder)
        for i, w in enumerate(self.rows):
            w.land(min(i, 12) * 45)
        if self.rows:
            self.rows[0].setFocus()

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.leave.emit()
        elif ev.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.rows:
            i = next((k for k, w in enumerate(self.rows) if w.hasFocus()), -1) + (1 if ev.key() == Qt.Key.Key_Down else -1)
            w = self.rows[max(0, min(len(self.rows) - 1, i))]
            w.setFocus()
            self.scroll.ensureWidgetVisible(w)
        else:
            super().keyPressEvent(ev)


class _Line(QFrame):

    def __init__(self, see, close):
        super().__init__()
        self.setObjectName("awayLine")
        self.setStyleSheet(f"#awayLine {{ background:{kit.RAISED}; border:none; border-bottom:1px solid {kit.LINE3}; }}")
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 7, 8, 7)
        h.setSpacing(12)
        h.addWidget(kit.label(t("away.title"), 13, kit.ACC, 600))
        self.what = kit.Elided()
        self.what.setStyleSheet(f"QLabel {{ color:{kit.TEXT}; font-size:13px; background:transparent; border:none; }}")
        self.what.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        h.addWidget(self.what, 1)
        h.addWidget(kit.button(t("away.see"), "plain", px=28, slot=see))
        h.addWidget(kit.button(t("away.close"), "quiet", px=28, slot=close))
        self.hide()


class Away(QObject):

    def __init__(self, win):
        super().__init__(win)
        self.win, self.page, self.turns, self.rows = win, None, [], []
        self.line = _Line(self.see, self.close)
        self._pointer, self._typed = None, None
        try:
            self.here = float(QSettings("hoplita", "hoplita").value("away/here") or 0) or time.time()
        except (TypeError, ValueError):
            self.here = time.time()
        self._kept = 0.0
        self._gathered = (0.0, 0.0)
        self._clock = QTimer(self)
        self._clock.setInterval(2000)
        self._clock.timeout.connect(self.look)
        self._clock.start()

    def _hand(self):
        if QGuiApplication.applicationState() != Qt.ApplicationState.ApplicationActive \
                or getattr(self.win, "_hands_tab", None) is not None:
            return False
        pointer, typed = QCursor.pos(), self.win.entry.toPlainText()
        moved = self._pointer is not None and (pointer != self._pointer or typed != self._typed)
        self._pointer, self._typed = pointer, typed
        return moved

    def look(self):
        if not self._hand():
            return
        now, left = time.time(), self.here
        self.here = now
        if now - self._kept > 30:
            self._kept = now
            QSettings("hoplita", "hoplita").setValue("away/here", now)
        if now - left >= AWAY_S:
            self.gather(left, now)
        elif not self.line.isVisible():
            self.turns = [r for r in self.turns if r["at"] >= left]

    def turn_ended(self, tab, ctx, lines):
        if tab is None or ctx is None or tab["id"] == "cron":
            return
        self.turns = [r for r in self.turns if r["go"] != ("tab", tab["id"])]
        self.turns.append(turn_of(tab, ctx, lines, time.time()))

    def add(self, rows):
        self.turns += rows
        if rows and time.time() - self._gathered[1] < 120:
            self.gather(*self._gathered)

    def gather(self, left, now):
        win = self.win
        self._gathered = (left, now)

        def work():
            return (jobs_since(win.cron_manager.get_jobs(), left, now)
                    + appointments_since(win.todo_manager.get_appointments(), left, now))

        def done(rows):
            self.told(list(rows or []) + self._of_the_window(left), left, now)
        win._bg(work, done)

    def _of_the_window(self, left):
        win = self.win
        rows = [dict(r, title=win._tab_by_id(r["go"][1]).get("title") or "") for r in self.turns
                if r["at"] >= left and win._tab_by_id(r["go"][1]) is not None]
        for tab in win._chat_tabs:
            c = win._chat_ctxs.get(tab["id"])
            if getattr(c, "pending_ack", None) is not None:
                rows = [r for r in rows if r["go"] != ("tab", tab["id"])]
                rows.append({"kind": "waits", "title": tab.get("title") or "", "said": t("away.asks"),
                             "at": getattr(c, "last_active", 0) or 0, "go": ("tab", tab["id"])})
        a = getattr(win, "_attention", None) or {}
        if int(a.get("total") or 0) and float(a.get("latest") or 0) >= left:
            rows.append({"kind": "waits", "title": t("tabs.proposals"), "said": t("attention.tip", n=int(a["total"])),
                         "at": float(a["latest"]), "go": ("proposals", "")})
        return rows

    def told(self, rows, left, now):
        news = [r for r in rows if not (r["kind"] == "done" and r["go"] == ("tab", self.win._active_tab_id)
                                        and self.win.tabs.currentWidget() is self.win._chat_page_widget)]
        if not news:
            return
        self.rows, self.span = rows, (left, now)
        self.line.what.setText(counted(news))
        self.line.what.setToolTip("\n".join(r["title"] for r in news[:12]))
        self.line.show()

    def see(self):
        self.line.hide()
        win = self.win
        if self.page is None:
            self.page = AwayPage()
            self.page.leave.connect(win._nav_to_chat)
            self.page.picked.connect(self.go)
            win.nav.as_page(self.page, win._chat_page_widget)
            win.tabs.addTab(self.page, t("away.title"))
        win.tabs.setCurrentWidget(self.page)
        self.page.show_rows(self.rows, *self.span)

    def close(self):
        self.line.hide()

    def go(self, row):
        kind, what = row["go"]
        win = self.win
        if kind == "tab":
            win._nav_to_chat(lambda: win._switch_chat_tab(what))
        elif kind == "proposals":
            win.show_memory_proposals()
        elif kind == "job":
            win.show_cron_job(what)
        elif kind == "appointment":
            win.show_appointments()
