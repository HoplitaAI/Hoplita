import datetime as _dt
import html as _h
import re

from PyQt6 import sip
from PyQt6.QtCore import (QAbstractListModel, QDate, QEasingCurve, QEvent, QModelIndex, QRect,
                          QRectF, QSettings, QSize, Qt, QTimer, QVariantAnimation, pyqtSignal)
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (QAbstractItemView, QDateEdit, QFrame, QHBoxLayout, QListView,
                             QSizePolicy, QSplitter, QStyle, QStyledItemDelegate, QTextBrowser,
                             QVBoxLayout, QWidget)

import kit
from hoplita_i18n import t
from side_nav import line_icon

ROW_H, HEAD_H = 56, 36
NARROW = 760
READ_MESSAGES = 40
ROLE_ROW, ROLE_HEAD = Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 2
STAR = "#f5b800"


def when(iso, now=None, headed=False):
    now = now or _dt.datetime.now()
    try:
        d = _dt.datetime.fromisoformat((iso or "")[:19])
    except ValueError:
        return ""
    days = (now.date() - d.date()).days
    if days <= 0 or (headed and days == 1):
        return d.strftime("%H:%M")
    if days == 1:
        return t("hist.yesterday")
    if days < 7:
        return t("cal.weekdays_long").split("|")[d.weekday()]
    month = t("cal.months_in_date").split("|")[d.month - 1][:3]
    if d.year == now.year:
        return t("hist.day_month", d=d.day, m=month)
    return t("hist.day_month_year", d=d.day, m=month, y=d.year)


def group_of(row, now=None):
    now = now or _dt.datetime.now()
    if row.get("starred"):
        return t("hist.g_starred")
    try:
        d = _dt.datetime.fromisoformat((row.get("updated_at") or "")[:19])
    except ValueError:
        return t("hist.g_undated")
    days = (now.date() - d.date()).days
    if days <= 0:
        return t("hist.g_today")
    if days == 1:
        return t("hist.g_yesterday")
    if days < 7:
        return t("hist.g_week")
    month = t("cal.months").split("|")[d.month - 1].capitalize()
    return month if d.year == now.year else f"{month} {d.year}"


class _Rows(QAbstractListModel):

    def __init__(self):
        super().__init__()
        self.items = []
        self.shut = {}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, ix, role=Qt.ItemDataRole.DisplayRole):
        if not ix.isValid() or ix.row() >= len(self.items):
            return None
        kind, what = self.items[ix.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return what if kind == "head" else (what.get("title") or t("sess.untitled"))
        if role == ROLE_ROW:
            return what if kind == "row" else None
        if role == ROLE_HEAD:
            return what if kind == "head" else None
        if role == Qt.ItemDataRole.AccessibleTextRole and kind == "row":
            return f"{what.get('title') or t('sess.untitled')}, {when(what.get('updated_at'))}"
        return None

    def flags(self, ix):
        if not ix.isValid() or self.items[ix.row()][0] == "head":
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def fill(self, rows):
        items, last = [], None
        now = _dt.datetime.now()
        for r in rows:
            g = group_of(r, now)
            if g != last:
                items.append(("head", g))
                last = g
            items.append(("row", r))
        if items == self.items:
            return False
        self.beginResetModel()
        self.items = items
        self.endResetModel()
        return True

    def index_of(self, uuid):
        for i, (kind, what) in enumerate(self.items):
            if kind == "row" and what.get("uuid") == uuid:
                return self.index(i)
        return QModelIndex()

    def drop(self, uuids):
        for i in range(len(self.items) - 1, -1, -1):
            kind, what = self.items[i]
            gone = (kind == "row" and what.get("uuid") in uuids) or (
                kind == "head" and (i + 1 == len(self.items) or self.items[i + 1][0] == "head"))
            if gone:
                self.beginRemoveRows(QModelIndex(), i, i)
                del self.items[i]
                self.endRemoveRows()


class _Paint(QStyledItemDelegate):

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.f_title = kit.font(14, 600)
        self.f_meta = kit.font(12)
        self.f_head = kit.font(12, 600)

    def sizeHint(self, _opt, ix):
        if ix.data(ROLE_HEAD) is not None:
            return QSize(100, HEAD_H)
        r = ix.data(ROLE_ROW) or {}
        return QSize(100, max(1, round(ROW_H * self.page.model.shut.get(r.get("uuid"), 1.0))))

    @staticmethod
    def tools(rect):
        y = rect.y() + (ROW_H - 30) // 2
        return (QRect(rect.right() - 76, y, 30, 30), QRect(rect.right() - 42, y, 30, 30))

    def paint(self, p, opt, ix):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = opt.rect
        head = ix.data(ROLE_HEAD)
        if head is not None:
            p.setFont(self.f_head)
            p.setPen(QColor(kit.INK2))
            p.drawText(r.adjusted(18, 10, -8, 0), Qt.AlignmentFlag.AlignVCenter, head)
            p.restore()
            return
        row = ix.data(ROLE_ROW) or {}
        left = self.page.model.shut.get(row.get("uuid"), 1.0)
        if left < 1.0:
            p.setClipRect(r)
            p.setOpacity(max(0.0, left * 1.6 - 0.6))
        r = QRect(r.x(), r.y(), r.width(), ROW_H)
        on = bool(opt.state & QStyle.StateFlag.State_Selected)
        over = self.page.over == row.get("uuid")
        doomed = row.get("uuid") in self.page.doomed
        pad = QRectF(r).adjusted(4, 1, -4, -1)
        p.setPen(Qt.PenStyle.NoPen)
        if doomed:
            p.setBrush(QColor(240, 138, 126, 28))
            p.drawRoundedRect(pad, 9, 9)
        elif on or over:
            p.setBrush(QColor(kit.HOVER if on else "#0f191c"))
            p.drawRoundedRect(pad, 9, 9)
        if on:
            p.setBrush(QColor(kit.ACC))
            p.drawRoundedRect(QRectF(pad.x(), pad.y() + 13, 3, pad.height() - 26), 1.5, 1.5)
        x, right = r.x() + 18, r.right() - 16
        starred = bool(row.get("starred"))
        if over:
            right = self.tools(r)[0].x() - 8
        elif starred:
            right -= 22
            self._star(p, QRectF(r.right() - 32, r.center().y() - 7, 15, 15), True, STAR)
        p.setFont(self.f_title)
        p.setPen(QColor(kit.INK))
        fm = p.fontMetrics()
        title = " ".join((row.get("title") or t("sess.untitled")).split())
        self._words(p, x, r.y() + 10, right - x, fm, title, self.page.terms)
        p.setFont(self.f_meta)
        fm = p.fontMetrics()
        y = r.y() + 31
        said = self.page.said.get(row.get("uuid"))
        if said:
            p.setPen(QColor(kit.TEXT))
            self._words(p, x, y, right - x, fm, said, self.page.terms)
        else:
            bits = [when(row.get("updated_at"), headed=not starred), t("hist.n_messages", n=row.get("n", 0))]
            if row.get("anon"):
                bits.insert(0, "∅ " + t("chat.tab_anon"))
            if row.get("model"):
                bits.append(row["model"])
            if row.get("uuid") in self.page.open_now():
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(kit.TEAL))
                p.drawEllipse(QRectF(x, y + fm.height() / 2 - 3, 6, 6))
                x += 12
                bits.insert(0, t("hist.open_now"))
            rv = {"queued": "review.state_queued", "reviewing": "review.state_reviewing",
                  "done": "review.state_done", "failed": "review.state_failed"}.get(row.get("review") or "")
            if rv:
                bits.append(t(rv))
            p.setPen(QColor(kit.INK2))
            p.drawText(QRect(x, y, right - x, fm.height()), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText("  ·  ".join(b for b in bits if b),
                                     Qt.TextElideMode.ElideRight, right - x))
        if over:
            star, bin_ = self.tools(r)
            for box, hot in ((star, self.page.over_tool == "star"), (bin_, self.page.over_tool == "bin")):
                if hot:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor("#22343a"))
                    p.drawRoundedRect(QRectF(box), 7, 7)
            self._star(p, QRectF(star).adjusted(7, 7, -7, -7), starred, STAR if starred else kit.INK2)
            line_icon("trash", kit.RED if self.page.over_tool == "bin" else kit.INK2, 16,
                      p.device().devicePixelRatioF()).paint(p, bin_.adjusted(7, 7, -7, -7))
        p.restore()

    @staticmethod
    def _star(p, box, full, colour):
        import math
        c, path = box.center(), QPainterPath()
        for i in range(10):
            a = -math.pi / 2 + i * math.pi / 5
            k = box.width() / 2 * (1.0 if i % 2 == 0 else 0.45)
            q = (c.x() + math.cos(a) * k, c.y() + math.sin(a) * k)
            path.moveTo(*q) if i == 0 else path.lineTo(*q)
        path.closeSubpath()
        pen = QPen(QColor(colour), 1.4)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(QColor(colour) if full else Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    @staticmethod
    def _words(p, x, y, w, fm, text, terms):
        text = fm.elidedText(text, Qt.TextElideMode.ElideRight, max(10, w))
        ink = p.pen()
        for term in terms:
            for m in re.finditer(re.escape(term), text, re.I):
                x0 = fm.horizontalAdvance(text[:m.start()])
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(238, 203, 136, 70))
                p.drawRoundedRect(QRectF(x + x0 - 1, y, fm.horizontalAdvance(m.group()) + 2,
                                         fm.height()), 3, 3)
        p.setPen(ink)
        p.drawText(QRect(x, y, w, fm.height()), Qt.AlignmentFlag.AlignVCenter, text)


class _List(QListView):
    opened = pyqtSignal(str)
    starred = pyqtSignal(str)
    binned = pyqtSignal(list)
    left = pyqtSignal()
    up = pyqtSignal()
    typed = pyqtSignal(str)

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setMouseTracking(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setStyleSheet("QListView { background:transparent; border:none; outline:none; }")
        self.verticalScrollBar().setSingleStep(18)
        self.doubleClicked.connect(self._open)

    def _open(self, ix):
        r = ix.data(ROLE_ROW)
        if r and self.page.over_tool == "":
            self.opened.emit(r["uuid"])

    def picked(self):
        rows = [ix.data(ROLE_ROW) for ix in sorted(self.selectedIndexes(), key=lambda i: i.row())]
        return [r for r in rows if r]

    def _at(self, pos):
        ix = self.indexAt(pos)
        r = ix.data(ROLE_ROW) if ix.isValid() else None
        if not r:
            return None, ""
        star, bin_ = _Paint.tools(self.visualRect(ix))
        return r, "star" if star.contains(pos) else "bin" if bin_.contains(pos) else ""

    def mouseMoveEvent(self, ev):
        r, tool = self._at(ev.position().toPoint())
        now = (r["uuid"] if r else None, tool)
        if now != (self.page.over, self.page.over_tool):
            self.page.over, self.page.over_tool = now
            self.setToolTip({"star": t("sess.unstar") if r and r.get("starred") else t("sess.star"),
                             "bin": t("hist.delete")}.get(tool, ""))
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if r
                                      else Qt.CursorShape.ArrowCursor)
            self.viewport().update()
        super().mouseMoveEvent(ev)

    def leaveEvent(self, ev):
        self.page.over, self.page.over_tool = None, ""
        self.viewport().update()
        super().leaveEvent(ev)

    def mousePressEvent(self, ev):
        r, tool = self._at(ev.position().toPoint())
        if ev.button() == Qt.MouseButton.LeftButton and tool:
            if tool == "star":
                self.starred.emit(r["uuid"])
            else:
                self.binned.emit([r["uuid"]])
            return
        super().mousePressEvent(ev)

    def keyPressEvent(self, ev):
        k, rows = ev.key(), self.picked()
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and rows:
            self.opened.emit(rows[0]["uuid"])
        elif k in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and rows:
            self.binned.emit([r["uuid"] for r in rows])
        elif k == Qt.Key.Key_Escape:
            self.left.emit()
        elif k == Qt.Key.Key_Up and self.currentIndex().row() <= 1:
            self.up.emit()
        elif ev.text() and ev.text().isprintable() and not ev.modifiers() & (
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            self.typed.emit(ev.text())
        else:
            super().keyPressEvent(ev)


class _Blank(QWidget):

    def __init__(self, icon=""):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(32, 24, 32, 60)
        v.setSpacing(8)
        v.addStretch(1)
        self.pic = kit.label()
        self.pic.setPixmap(line_icon(icon or "strip_history", kit.LINE3, 44, 2.0).pixmap(44, 44))
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.pic)
        v.addSpacing(6)
        self.title = kit.label("", 16, kit.INK, 600, True)
        self.hint = kit.label("", 13, kit.INK2, 400, True)
        for lb in (self.title, self.hint):
            lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.addWidget(lb)
        self.act = kit.button(" ", "plain")
        v.addSpacing(8)
        v.addWidget(self.act, 0, Qt.AlignmentFlag.AlignHCenter)
        self.act.hide()
        v.addStretch(1)

    def say(self, title, hint="", act="", slot=None):
        self.title.setText(title)
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))
        self.act.setVisible(bool(act))
        if act:
            self.act.setText(act)
            try:
                self.act.clicked.disconnect()
            except TypeError:
                pass
            self.act.clicked.connect(lambda _=False: slot())


class HistoryPage(QWidget):
    leave = pyqtSignal()

    def __init__(self, w):
        super().__init__()
        self.w = w
        self.rows = []
        self.over, self.over_tool = None, ""
        self.terms, self.said = [], {}
        self.doomed = set()
        self.gone = {}
        self._commit = None
        self._read = {}
        self._shown = None
        self._loaded = False
        self._asked = 0
        self.setObjectName("historyPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"#historyPage {{ background:{kit.BG}; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        self.split.setStyleSheet(f"QSplitter::handle {{ background:{kit.LINE}; }}")
        v.addWidget(self.split, 1)

        side = QWidget()
        side.setMinimumWidth(320)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(16, 18, 12, 0)
        sv.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.title = kit.label(t("strip.history"), 20, kit.INK, 600)
        self.count = kit.label("", 13, kit.INK2)
        head.addWidget(self.title)
        head.addWidget(self.count, 0, Qt.AlignmentFlag.AlignBottom)
        head.addStretch(1)
        self.clean_btn = kit.button(t("hist.clean_up"), "quiet", px=30, tip=t("hist.clean_up_tip"),
                                    slot=self._clean_toggle)
        self.clean_btn.setCheckable(True)
        head.addWidget(self.clean_btn)
        sv.addLayout(head)
        self.search = kit.SearchField(t("hist.search"))
        self.search.textChanged.connect(self._search)
        self.search.down.connect(self._into_list)
        self.search.left.connect(self.leave)
        sv.addWidget(self.search)
        self.clean = self._clean_box()
        self.clean.hide()
        sv.addWidget(self.clean)
        self.model = _Rows()
        self.list = _List(self)
        self.list.setModel(self.model)
        self.list.setItemDelegate(_Paint(self))
        self.list.opened.connect(self.open)
        self.list.starred.connect(self.star)
        self.list.binned.connect(self.delete)
        self.list.left.connect(self.leave)
        self.list.up.connect(self.search.setFocus)
        self.list.typed.connect(self._typed)
        self.list.selectionModel().selectionChanged.connect(lambda *_: self._picked())
        sv.addWidget(self.list, 1)
        self.blank = _Blank()
        self.blank.hide()
        sv.addWidget(self.blank, 1)
        self.split.addWidget(side)

        self.read = QWidget()
        rv = QVBoxLayout(self.read)
        rv.setContentsMargins(28, 18, 20, 0)
        rv.setSpacing(0)
        self.r_title = kit.label("", 20, kit.INK, 600, True)
        self.r_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        rv.addWidget(self.r_title)
        self.r_meta = kit.label("", 13, kit.INK2)
        rv.addSpacing(4)
        rv.addWidget(self.r_meta)
        rv.addSpacing(14)
        acts = QHBoxLayout()
        acts.setSpacing(8)
        self.open_btn = kit.button(t("hist.open"), "accent", tip=t("hist.open_tip"), slot=lambda: self._act(self.open))
        self.star_btn = kit.button(t("hist.star"), "plain", slot=lambda: self._act(self.star))
        self.review_btn = kit.button(t("hist.review"), "plain", slot=lambda: self._act(self.review))
        self.bin_btn = kit.button(t("hist.delete"), "danger",
                                  slot=lambda: self.delete([r["uuid"] for r in self.list.picked()]))
        for b in (self.open_btn, self.star_btn, self.review_btn, self.bin_btn):
            acts.addWidget(b)
        acts.addStretch(1)
        rv.addLayout(acts)
        rv.addSpacing(14)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background:{kit.LINE}; border:none;")
        rv.addWidget(line)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.setFrameShape(QFrame.Shape.NoFrame)
        self.text.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.text.setStyleSheet(
            f"QTextBrowser {{ background:transparent; color:{kit.INK}; border:none; padding:0; "
            f"font-family:'Inter','Noto Sans','Segoe UI',sans-serif; font-size:14px; }}")
        self.text.document().setDocumentMargin(0)
        rv.addWidget(self.text, 1)
        self.r_blank = _Blank("tab_chat")
        rstack = QWidget()
        rs = QVBoxLayout(rstack)
        rs.setContentsMargins(0, 0, 0, 0)
        rs.addWidget(self.read)
        rs.addWidget(self.r_blank)
        self.read_side = rstack
        self.split.addWidget(rstack)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([400, 700])
        self.notice = kit.Notice(self, t("hist.undo"))
        self.notice.gone.connect(self.settle)
        self._wait = QTimer(self)
        self._wait.setSingleShot(True)
        self._wait.setInterval(110)
        self._wait.timeout.connect(self._read_now)
        self._ask = QTimer(self)
        self._ask.setSingleShot(True)
        self._ask.setInterval(260)
        self._ask.timeout.connect(self._search_said)
        self._reading(None)

    def open_now(self):
        return {getattr(c, "session_uuid", None)
                for c in (getattr(self.w, "_chat_ctxs", {}) or {}).values()}

    def showEvent(self, ev):
        super().showEvent(ev)
        self.refresh()
        QTimer.singleShot(0, self._focus)

    def _focus(self):
        if not sip.isdeleted(self) and self.isVisible():
            (self.list if self.list.picked() else self.search).setFocus()

    def refresh(self):
        if not self._loaded:
            self._say_blank(t("hist.loading"))

        def done(res):
            if sip.isdeleted(self):
                return
            rows = res.get("sessions") if isinstance(res, dict) else None
            if rows is None:
                if not self._loaded:
                    self._say_blank(t("hist.unreachable"), t("hist.unreachable_hint"),
                                    t("hist.retry"), self.refresh)
                return
            self._loaded = True
            self.rows = rows
            self._show()

        def work():
            res = self.w._mcp_call_json("chat_session_list", {})
            rows = res.get("sessions") if isinstance(res, dict) else None
            if rows is None:
                return res
            rows = rows + (self.w._anon_call("list").get("sessions") or [])
            rows.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
            rows.sort(key=lambda x: not x.get("starred"))
            return {"sessions": rows}
        self.w._bg(work, done)

    def _say_blank(self, *a):
        self.blank.say(*a)
        self.list.hide()
        self.blank.show()

    def _live(self):
        return [r for r in self.rows if r.get("uuid") not in self.gone]

    def _show(self):
        rows = self._live()
        n = len(rows)
        if self.terms:
            rows = [r for r in rows if r.get("uuid") in self.said
                    or all(x in (r.get("title") or "").lower() for x in self.terms)]
        self.count.setText(t("hist.found", n=len(rows), total=n) if self.terms
                           else str(n) if n else "")
        self.clean_btn.setVisible(bool(n) or self.clean.isVisible())
        self.search.setVisible(bool(n) or bool(self.terms))
        keep = [r["uuid"] for r in self.list.picked()]
        at = self.list.verticalScrollBar().value()
        if self.model.fill(rows):
            sel = self.list.selectionModel()
            for u in keep:
                ix = self.model.index_of(u)
                if ix.isValid():
                    sel.select(ix, sel.SelectionFlag.Select)
                    sel.setCurrentIndex(ix, sel.SelectionFlag.NoUpdate)
            self.list.verticalScrollBar().setValue(at)
        if rows:
            self.blank.hide()
            self.list.show()
            if not self.list.picked():
                self._pick(self.model.index(1))
        elif self.terms:
            self._say_blank(t("hist.nothing", q=self.search.text().strip()),
                            t("hist.nothing_hint"), t("hist.clear_search"), self.search.clear)
            self._reading(None)
        else:
            self._say_blank(t("sess.empty"), t("hist.empty_hint"), t("hist.new_chat"),
                            lambda: self.w._nav_to_chat(self.w._new_local_tab))
            self._reading(None)
        self._doom()
        self.list.viewport().update()

    def _pick(self, ix):
        if ix.isValid():
            sel = self.list.selectionModel()
            sel.setCurrentIndex(ix, sel.SelectionFlag.ClearAndSelect)

    def _typed(self, ch):
        self.search.setFocus()
        self.search.setText(self.search.text() + ch)

    def _into_list(self):
        self.list.setFocus()
        if not self.list.picked():
            self._pick(self.model.index(1))

    def _search(self, text):
        self.terms = [x for x in text.lower().split() if x]
        self.said = {}
        self._show()
        self._ask.stop()
        if len("".join(self.terms)) >= 3:
            self._ask.start()

    def _search_said(self):
        terms, self._asked = list(self.terms), self._asked + 1
        mine = self._asked

        def done(res):
            if sip.isdeleted(self) or mine != self._asked or terms != self.terms:
                return
            by = {}
            for r in self.rows:
                for k in (r.get("uuid"), r.get("sync_id")):
                    if k:
                        by[k] = r["uuid"]
            said = {}
            for m in (res.get("moments") or []) if isinstance(res, dict) else []:
                u = by.get(m.get("session"))
                if not u or u in said:
                    continue
                for line in m.get("messages") or []:
                    s = " ".join(re.sub(r"[*`#_>|]+", " ", str(line.get("text") or "")).split())
                    at = min((i for i in (s.lower().find(x) for x in terms) if i >= 0), default=-1)
                    if at >= 0:
                        lo = s.rfind(" ", 0, max(0, at - 16)) + 1 if at > 24 else 0
                        said[u] = ("… " if lo else "") + s[lo:at + 200]
                        break
            if said:
                self.said = said
                self._show()
        q = " ".join(terms)

        def work():
            res = self.w._mcp_call_json("session_moments", {"query": q, "limit": 40})
            return {"moments": ((res.get("moments") if isinstance(res, dict) else None) or [])
                    + (self.w._anon_call("search", query=q).get("moments") or [])}
        self.w._bg(work, done)

    def _picked(self):
        rows = self.list.picked()
        if len(rows) == 1:
            self._wait.start()
            self._heading(rows[0])
        else:
            self._wait.stop()
            self._reading(None, len(rows))

    def _heading(self, r):
        self.r_blank.hide()
        self.read.show()
        self.r_title.setText(r.get("title") or t("sess.untitled"))
        bits = [when(r.get("updated_at")), t("hist.n_messages", n=r.get("n", 0)), r.get("model") or ""]
        self.r_meta.setText("  ·  ".join(b for b in bits if b))
        self.open_btn.setText(t("hist.go_to") if r.get("uuid") in self.open_now() else t("hist.open"))
        self.star_btn.setText(t("hist.unstar") if r.get("starred") else t("hist.star"))
        self.star_btn.setToolTip(t("sess.unstar") if r.get("starred") else t("sess.star"))
        queued = (r.get("review") or "") in ("queued", "reviewing")
        self.review_btn.setText(t("hist.review_off") if queued else t("hist.review"))
        self.review_btn.setToolTip(t("review.card_off") if queued else t("review.card_on"))
        self.review_btn.setEnabled(r.get("review") != "reviewing")
        self.review_btn.setVisible(not r.get("anon"))
        if self._shown != r.get("uuid"):
            self.text.clear()

    def _reading(self, _none, n=0):
        self._shown = None
        self.read.hide()
        self.r_blank.show()
        if n > 1:
            self.r_blank.say(t("hist.n_picked", n=n), t("hist.n_picked_hint"),
                             t("hist.delete_n", n=n),
                             lambda: self.delete([r["uuid"] for r in self.list.picked()]))
        else:
            self.r_blank.say("", "")
        self.r_blank.pic.setVisible(n > 1)

    def _read_now(self):
        rows = self.list.picked()
        if len(rows) != 1 or not self.read_side.isVisible():
            return
        r = rows[0]
        had = self._read.get(r["uuid"])
        if had and had[0] == r.get("updated_at"):
            return self._paint(r, had[1])
        uuid = r["uuid"]

        def done(res):
            if sip.isdeleted(self):
                return
            sess = res.get("session") if isinstance(res, dict) else None
            now = self.list.picked()
            if sess:
                self._read[uuid] = (r.get("updated_at"), {"history": (sess.get("history") or [])})
                while len(self._read) > 12:
                    self._read.pop(next(iter(self._read)))
            if len(now) == 1 and now[0]["uuid"] == uuid:
                if sess:
                    self._paint(r, sess)
                else:
                    self.text.setHtml(f'<p style="color:{kit.INK2}">{_h.escape(t("hist.unread"))}</p>')
        self.w._bg(lambda: self.w._anon_call("load", uuid=uuid) if r.get("anon")
                   else self.w._mcp_call_json("chat_session_load", {"uuid": uuid}), done)

    def _paint(self, r, sess):
        import fed_agent
        key = (r["uuid"], tuple(self.terms))
        if self._shown == r["uuid"] and self.text.property("key") == str(key):
            return
        said = []
        for m in sess.get("history") or []:
            if m.get("role") == "user":
                x = fed_agent.user_said(m)
            elif m.get("role") == "assistant" and isinstance(m.get("content"), str):
                x = m["content"]
            else:
                continue
            if x.strip():
                said.append((m["role"], x.strip()))
        out = []
        for role, x in said[:READ_MESSAGES]:
            you = role == "user"
            cut = len(x) > 4000
            x = x[:4000]
            body = (_h.escape(x).replace("\n", "<br>") if you
                    else self.w._render_markdown(x, kit.INK))
            out.append(
                f'<p style="margin:{22 if out else 0}px 0 4px 0;"><span style="color:{kit.ACC if you else kit.TEAL};">●</span>'
                f'&nbsp;&nbsp;<b>{_h.escape(t("hist.you") if you else (r.get("model") or t("hist.model")))}</b></p>'
                f'<div>{body}{" …" if cut else ""}</div>')
        if len(said) > READ_MESSAGES:
            out.append(f'<p style="margin:22px 0;color:{kit.INK2};">'
                       f'{_h.escape(t("hist.more", n=len(said) - READ_MESSAGES))}</p>')
        if not said:
            out.append(f'<p style="color:{kit.INK2};margin-top:18px;">{_h.escape(t("hist.no_words"))}</p>')
        self.text.setHtml("".join(out) + "<p>&nbsp;</p>")
        root = self.text.document().rootFrame()
        fmt = root.frameFormat()
        fmt.setTopMargin(18)
        root.setFrameFormat(fmt)
        self.text.setProperty("key", str(key))
        self._shown = r["uuid"]
        self._light()

    def _light(self):
        marks, first = [], None
        for term in self.terms:
            cur = QTextCursor(self.text.document())
            while len(marks) < 200:
                cur = self.text.document().find(term, cur)
                if cur.isNull():
                    break
                s = QTextBrowser.ExtraSelection()
                s.cursor = cur
                f = QTextCharFormat()
                f.setBackground(QColor("#5a4c2c"))
                s.format = f
                marks.append(s)
                if first is None or cur.position() < first.position():
                    first = QTextCursor(cur)
        self.text.setExtraSelections(marks)
        bar = self.text.verticalScrollBar()
        bar.setValue(0)
        if first is not None:
            first.clearSelection()
            self.text.setTextCursor(first)
            self.text.ensureCursorVisible()
            if bar.value():
                bar.setValue(bar.value() + self.text.height() // 3)

    def _act(self, what):
        rows = self.list.picked()
        if len(rows) == 1:
            what(rows[0]["uuid"])

    def _row(self, uuid):
        return next((r for r in self.rows if r.get("uuid") == uuid), None)

    def open(self, uuid):
        r = self._row(uuid) or {}
        self.w._nav_to_chat(lambda: self.w._restore_session(
            uuid, pin=r.get("pinned_device"), anon=bool(r.get("anon"))))

    def star(self, uuid):
        r = self._row(uuid)
        if r is None:
            return
        on = not r.get("starred")

        def order():
            self.rows.sort(key=lambda x: x.get("updated_at") or "", reverse=True)
            self.rows.sort(key=lambda x: not x.get("starred"))
            self._show()
            if [x["uuid"] for x in self.list.picked()] == [uuid]:
                self._heading(r)
        r["starred"] = on
        order()

        def done(res):
            if sip.isdeleted(self) or (isinstance(res, dict) and res.get("ok")):
                return
            r["starred"] = not on
            order()
            self.notice.say(t("sess.star_fail", err=(res or {}).get("error", "?")
                              if isinstance(res, dict) else "?"))
        self.w._bg(lambda: self.w._anon_call("star", uuid=uuid, starred=on) if r.get("anon")
                   else self.w._mcp_call_json("chat_session_star",
                                                 {"uuid": uuid, "starred": on}), done)

    def review(self, uuid):
        import review_tray
        r = self._row(uuid)
        if r is None:
            return
        on = (r.get("review") or "") not in ("queued", "reviewing")
        review_tray.mark_session(self.w, uuid, r.get("title") or "", on, done=self.refresh)

    def _conv_ids(self, uuid):
        out = []
        for tid, c in (getattr(self.w, "_chat_ctxs", {}) or {}).items():
            if getattr(c, "session_uuid", "") == uuid:
                out += [i for i in (getattr(c, "sync_id", "") or "", str(tid or "")) if i]
        return out

    def delete(self, uuids, commit=None):
        uuids = [u for u in uuids if self._row(u) and u not in self.gone]
        if not uuids:
            return
        if not self.w._sure(t("dlg.delete_one_q", what=self._row(uuids[0]).get("title") or t("sess.untitled"))
                            if len(uuids) == 1 else t("hist.delete_n_q", n=len(uuids))):
            return
        if commit is not None or self._commit is not None:
            self.settle()
        for u in uuids:
            self.gone[u] = self._row(u)
        self._commit = commit
        self._next_after(uuids)
        n = len(self.gone)
        one = next(iter(self.gone.values())).get("title") or t("sess.untitled")
        self.notice.say(t("hist.deleted_one", title=one if len(one) < 42 else one[:40] + "…") if n == 1
                        else t("hist.deleted_n", n=n), self.undo)
        self._shut(uuids)

    def _next_after(self, uuids):
        on = {r["uuid"] for r in self.list.picked()}
        if on and not on & set(uuids):
            return
        at = [self.model.index_of(u).row() for u in uuids]
        order = [i for i in range(max(at) + 1, self.model.rowCount())] + list(range(min(at) - 1, -1, -1))
        for i in order:
            ix = self.model.index(i)
            r = ix.data(ROLE_ROW)
            if r and r["uuid"] not in self.gone:
                return self._pick(ix)
        self.list.clearSelection()

    def _shut(self, uuids):
        seen = [u for u in uuids if self.list.visualRect(self.model.index_of(u)).intersects(
            self.list.viewport().rect())]

        def end():
            if sip.isdeleted(self):
                return
            for u in uuids:
                self.model.shut.pop(u, None)
            self.model.drop([u for u in uuids if u in self.gone])
            self._show()
        if not seen or not kit.ms(1) or not self.list.isVisible():
            return end()
        run = QVariantAnimation(self)
        run.setDuration(170)
        run.setEasingCurve(QEasingCurve.Type.InOutCubic)
        run.setStartValue(1.0)
        run.setEndValue(0.0)

        def step(f):
            for u in seen:
                self.model.shut[u] = f
            self.list.scheduleDelayedItemsLayout()
        run.valueChanged.connect(step)
        run.finished.connect(end)
        run.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def undo(self):
        back = list(self.gone)
        self.gone = {}
        self.notice.hide()
        self._commit = None
        self._show()
        if back:
            ix = self.model.index_of(back[0])
            self._pick(ix)
            self.list.scrollTo(ix)

    def settle(self, wait=False):
        gone, self.gone = self.gone, {}
        commit, self._commit = self._commit, None
        if not gone:
            return
        self.rows = [r for r in self.rows if r.get("uuid") not in gone]
        ids = {u: self._conv_ids(u) for u in gone}

        def work():
            bad = []
            if commit is not None:
                r = commit()
                if not isinstance(r, dict) or r.get("error"):
                    return r
            for u in gone:
                if commit is not None and not gone[u].get("anon"):
                    continue
                r = self.w._anon_call("delete", uuid=u, files=True) if gone[u].get("anon") else self.w._mcp_call_json("chat_session_delete", {"uuid": u, "conv_ids": ids[u]})
                if not isinstance(r, dict) or r.get("error"):
                    bad.append((r or {}).get("error", "?") if isinstance(r, dict) else "?")
            return {"error": bad[0]} if bad else {"ok": True}

        def done(res):
            if sip.isdeleted(self):
                return
            if not isinstance(res, dict) or res.get("error"):
                self.notice.say(t("sess.prune_fail", err=(res or {}).get("error", "?")
                                  if isinstance(res, dict) else "?"))
            self.refresh()
        if wait:
            work()
        else:
            self.w._bg(work, done)

    def _clean_box(self):
        box = QFrame()
        box.setObjectName("cleanBox")
        box.setStyleSheet(
            f"#cleanBox {{ background:{kit.PANEL}; border:1px solid {kit.LINE2}; border-radius:11px; }} "
            f"QDateEdit {{ background:{kit.RAISED}; color:{kit.INK}; border:1px solid {kit.LINE2}; "
            f"border-radius:8px; padding:4px 8px; font-size:13px; }}")
        v = QVBoxLayout(box)
        v.setContentsMargins(14, 12, 14, 14)
        v.setSpacing(10)
        v.addWidget(kit.label(t("sess.prune_older"), 13, kit.INK, 600))
        self.cuts = kit.Choice(["1m", "6m", "1y", "pick"],
                               {"1m": t("sess.prune_1m"), "6m": t("sess.prune_6m"),
                                "1y": t("sess.prune_1y"), "pick": t("hist.pick_dates")})
        v.addWidget(self.cuts, 0, Qt.AlignmentFlag.AlignLeft)
        self.dates = QWidget()
        dh = QHBoxLayout(self.dates)
        dh.setContentsMargins(0, 0, 0, 0)
        dh.setSpacing(8)
        today, self._start = QDate.currentDate(), QDate(2000, 1, 1)
        self.d_from, self.d_to = QDateEdit(), QDateEdit()
        for d in (self.d_from, self.d_to):
            d.setCalendarPopup(True)
            kit.calendar(d.calendarWidget())
            d.setDisplayFormat("yyyy-MM-dd")
            d.setMinimumDate(self._start)
            d.setMaximumDate(today)
        self.d_from.setSpecialValueText(t("sess.prune_start"))
        self.d_from.setDate(self._start)
        dh.addWidget(kit.label(t("hist.from"), 13))
        dh.addWidget(self.d_from)
        dh.addWidget(kit.label(t("sess.prune_to"), 13))
        dh.addWidget(self.d_to)
        dh.addStretch(1)
        v.addWidget(self.dates)
        self.kept = kit.label("", 12, kit.INK2, 400, True)
        v.addWidget(self.kept)
        self.go_btn = kit.button(" ", "danger", slot=self._clean_go)
        v.addWidget(self.go_btn, 0, Qt.AlignmentFlag.AlignLeft)

        def cut(v_):
            self.dates.setVisible(v_ == "pick")
            back = {"1m": today.addMonths(-1), "6m": today.addMonths(-6),
                    "1y": today.addYears(-1)}.get(v_)
            if back is not None:
                self.d_from.setDate(self._start)
                self.d_to.setDate(back)
            self._doom()
        self.cuts.currentTextChanged.connect(cut)
        self.d_from.dateChanged.connect(lambda *_: self._doom())
        self.d_to.dateChanged.connect(lambda *_: self._doom())
        box.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        return box

    def _clean_toggle(self):
        on = self.clean.isHidden()
        self.clean.setVisible(on)
        self.clean_btn.setText(t("hist.clean_done") if on else t("hist.clean_up"))
        if on and not self.cuts.currentText():
            self.cuts.setCurrentText("1y")
        self._doom()

    def _keep(self):
        keep = self.open_now() | {r.get("uuid") for r in self.rows
                                  if r.get("pinned_device") or r.get("starred")}
        try:
            keep.add(QSettings("hoplita", "hoplita").value("cron_session_uuid", ""))
        except Exception:
            pass
        return {k for k in keep if k}

    def _span(self):
        lo = self.d_from.date()
        return ("" if lo == self._start else lo.toString("yyyy-MM-dd"),
                self.d_to.date().toString("yyyy-MM-dd"))

    def _doom(self):
        was, self.doomed = self.doomed, set()
        if not self.clean.isHidden():
            (lo, hi), keep, held, msgs = self._span(), self._keep(), 0, 0
            for r in self._live():
                day = (r.get("updated_at") or r.get("created_at") or "")[:10]
                if not day or (lo and day < lo) or day > hi:
                    continue
                if r.get("uuid") in keep:
                    held += 1
                else:
                    self.doomed.add(r["uuid"])
                    msgs += r.get("n", 0)
            n = len(self.doomed)
            self.go_btn.setEnabled(n > 0)
            self.go_btn.setText(t("sess.prune_go", n=n, msgs=msgs) if n else t("sess.prune_none"))
            self.kept.setText(t("sess.prune_kept", k=held) if held else "")
            self.kept.setVisible(bool(held))
        if was != self.doomed:
            self.list.viewport().update()

    def _clean_go(self):
        (lo, hi), keep = self._span(), sorted(self._keep())
        uuids = list(self.doomed)
        self._clean_toggle()
        self.delete(uuids, commit=lambda: self.w._mcp_call_json(
            "chat_session_prune", {"from": lo, "to": hi, "keep": keep}))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        W = QTextBrowser.LineWrapMode
        room = self.text.width() - 20
        self.text.setLineWrapMode(W.FixedPixelWidth if room > 720 else W.WidgetWidth)
        self.text.setLineWrapColumnOrWidth(720 if room > 720 else 0)
        wide = self.width() >= NARROW
        if wide != self.read_side.isVisibleTo(self):
            self.read_side.setVisible(wide)
            if wide:
                self._wait.start()

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == QEvent.Type.EnabledChange:
            self.list.viewport().update()
