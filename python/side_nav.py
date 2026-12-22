import os

from PyQt6 import sip
from PyQt6.QtCore import QByteArray, QRectF, QSize, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                             QSizePolicy, QTabWidget, QVBoxLayout, QWidget)

INK, INK2, LINE, PANEL, ON, ACC = ("#e9efee", "#a9b6b5", "#16242a", "#0b1214",
                                   "#131f23", "#eecb88")
WIDTH, MIN_WIDTH, MAX_WIDTH = 228, 184, 380
ROW_H = 30


def line_icon(name, colour, px=16, dpr=1.0):
    from PyQt6.QtSvg import QSvgRenderer
    here = os.path.dirname(os.path.abspath(__file__))
    for d in (here, os.path.join(here, "..")):
        try:
            with open(os.path.join(d, "icons", f"{name}.svg"), encoding="utf-8") as f:
                svg = f.read()
            break
        except OSError:
            continue
    else:
        return QIcon()
    pix = QPixmap(round(px * dpr), round(px * dpr))
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    QSvgRenderer(QByteArray(svg.replace("currentColor", colour).encode())).render(
        p, QRectF(0, 0, px, px))
    p.end()
    return QIcon(pix)


def icon_url(name):
    here = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(here, "icons", name), os.path.join(here, "..", "icons", name)):
        if os.path.exists(p):
            return 'url("%s")' % p.replace(os.sep, "/")
    return "none"


def _tinted(icon, colour, px):
    pix = icon.pixmap(QSize(px, px))
    if pix.isNull():
        return icon
    out = QPixmap(pix)
    p = QPainter(out)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
    p.fillRect(out.rect(), QColor(colour))
    p.end()
    return QIcon(out)


class PageTabs(QTabWidget):
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tabBar().hide()

    def minimumSizeHint(self):
        cur = self.currentWidget()
        if cur is None:
            return QSize(0, 0)
        return cur.minimumSizeHint().expandedTo(cur.minimumSize())

    def tabInserted(self, i):
        super().tabInserted(i)
        self.tabBar().hide()
        self.changed.emit()

    def tabRemoved(self, i):
        super().tabRemoved(i)
        self.changed.emit()

    def setTabText(self, i, text):
        if text != self.tabText(i):
            super().setTabText(i, text)
            self.changed.emit()

    def setTabIcon(self, i, icon):
        super().setTabIcon(i, icon)
        self.changed.emit()

    def setTabVisible(self, i, on):
        super().setTabVisible(i, on)
        self.changed.emit()

    def setTabToolTip(self, i, text):
        if text != self.tabToolTip(i):
            super().setTabToolTip(i, text)
            self.changed.emit()


class NavRow(QPushButton):

    def __init__(self, text, icon=None, parent=None):
        super().__init__("  " + text, parent)
        self._on = False
        self.gliding = False
        self._dot = False
        self._icon = icon or QIcon()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(ROW_H)
        self.setIconSize(QSize(16, 16))
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 9, 0)
        h.addStretch(1)
        self.badge = QLabel("!")
        self.badge.setObjectName("attention_badge")
        self.badge.setFixedSize(16, 16)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.badge.setStyleSheet("QLabel { background:#ef4444; color:#ffffff; "
                                 "border-radius:8px; font-weight:800; font-size:12px; }")
        self.badge.hide()
        h.addWidget(self.badge)
        self.set_on(False, force=True)

    def set_on(self, on, force=False):
        if on == self._on and not force:
            return
        self._on = on
        self.setIcon(_tinted(self._icon, INK, 16) if on else self._icon)
        self.setStyleSheet(
            f"QPushButton {{ text-align:left; background:{ON if on else 'transparent'}; "
            f"color:{INK if on else INK2}; border:none; border-radius:8px; "
            f"padding:0 10px; font-size:13px; font-weight:{600 if on else 500}; "
            f"min-height:{ROW_H}px; max-height:{ROW_H}px; }} "
            f"QPushButton:hover {{ background:{ON}; color:{INK}; }}")

    def set_dot(self, on):
        self._dot = bool(on)
        self.update()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        if self._dot:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ACC))
            p.drawEllipse(QRectF(self.width() - 20, self.height() / 2 - 3.5, 7, 7))
            p.end()
        if self._on and not self.gliding:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(ACC))
            p.drawRoundedRect(QRectF(0, 7, 3, self.height() - 14), 1.5, 1.5)
            p.end()


class SideNav(QWidget):
    page_clicked = pyqtSignal(int)
    resized = pyqtSignal()

    def leave_top(self, px):
        self._column.setContentsMargins(8, 10 + px, 8, 10)

    def __init__(self, tabs, parent=None):
        super().__init__(parent)
        self.setObjectName("side_nav")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"#side_nav {{ background:{PANEL}; border-right:1px solid {LINE}; "
                           f"border-bottom-left-radius:14px; }}")
        self.setMinimumWidth(MIN_WIDTH)
        self.setMaximumWidth(MAX_WIDTH)
        self._tabs = tabs
        self._badges = {}
        self.rows = []
        self._as = {}
        self._own = {}
        self._run = None
        self._mark = QWidget(self)
        self._mark.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._mark.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._mark.setStyleSheet(f"background:{ACC}; border-radius:1px;")
        self._mark.hide()
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 10, 8, 10)
        v.setSpacing(1)
        self._column = v
        self._pages = QVBoxLayout()
        self._pages.setSpacing(1)
        v.addLayout(self._pages)
        self.heading = QLabel()
        self.heading.setStyleSheet(f"QLabel {{ color:{INK2}; background:transparent; "
                                   f"font-size:12px; padding:14px 10px 4px 10px; }}")
        v.addWidget(self.heading)
        self.actions = QVBoxLayout()
        self.actions.setSpacing(1)
        v.addLayout(self.actions)
        self.chats = QWidget()
        self.chats.setObjectName("chat_tab_bar")
        self.chats.setStyleSheet("#chat_tab_bar { background:transparent; }")
        self.scroll = QScrollArea()
        self.scroll.setObjectName("nav_scroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("#nav_scroll, #nav_scroll > QWidget { background:transparent; }")
        self.scroll.setMinimumHeight(40)
        self.scroll.setWidget(self.chats)
        v.addWidget(self.scroll, 1)
        self.foot = QVBoxLayout()
        self.foot.setSpacing(1)
        v.addLayout(self.foot)
        tabs.changed.connect(self.rebuild)
        tabs.currentChanged.connect(lambda _i: self.mark())
        self.rebuild()

    def own_row(self, page, row):
        self._own[page] = row
        self.rebuild()

    def as_page(self, page, of):
        self._as[page] = of
        self.rebuild()

    def rebuild(self):
        while self._pages.count():
            w = self._pages.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.rows = []
        for i in range(self._tabs.count()):
            if not self._tabs.isTabVisible(i):
                continue
            page = self._tabs.widget(i)
            if page in self._own or page in self._as:
                continue
            row = NavRow(self._tabs.tabText(i), self._tabs.tabIcon(i))
            row.setToolTip(self._tabs.tabToolTip(i))
            row.clicked.connect(lambda _=False, p=page: self._go(p))
            row.badge.setVisible(bool(self._badges.get(page)))
            self._pages.addWidget(row)
            self.rows.append((page, row))
        self.mark()

    def _go(self, page):
        i = self._tabs.indexOf(page)
        if i >= 0:
            self._tabs.setCurrentIndex(i)
            self.page_clicked.emit(i)

    def mark(self):
        cur = self._tabs.currentWidget()
        cur = self._as.get(cur, cur)
        every = self.rows + list(self._own.items())
        was = next((r for _p, r in every if r._on), None)
        for page, row in every:
            row.set_on(page is cur)
        now = self.row_of(cur)
        if was is not None and now is not None and was is not now and self.isVisible():
            self._glide(was, now)

    def _glide(self, was, now):
        import living
        if self._run is not None:
            self._run.stop()
            self._mark.hide()
        for _p, row in self.rows + list(self._own.items()):
            row.gliding = False
        if not living.ENABLED:
            return
        now.gliding = True
        mark = self._mark
        y0, y1, h = was.y() + 7.0, now.y() + 7.0, now.height() - 14.0
        run = self._run = QVariantAnimation(self)
        run.setDuration(280)
        run.setStartValue(0.0)
        run.setEndValue(1.0)

        def step(f):
            lead, trail = 1 - (1 - f) ** 4, f ** 2 * (3 - 2 * f)
            a, b = (trail, lead) if y1 > y0 else (lead, trail)
            top, bottom = y0 + (y1 - y0) * a, y0 + (y1 - y0) * b + h
            mark.setGeometry(now.x(), round(top), 3, max(3, round(bottom - top)))

        def done():
            mark.hide()
            if not sip.isdeleted(now):
                now.gliding = False
                now.update()
        run.valueChanged.connect(lambda f: None if sip.isdeleted(now) else step(f))
        run.finished.connect(done)
        step(0.0)
        mark.show()
        mark.raise_()
        run.start()

    def row_of(self, page):
        return self._own.get(page) or next((r for p, r in self.rows if p is page), None)

    def set_badge(self, page, on):
        self._badges[page] = bool(on)
        row = self.row_of(page)
        if row is not None:
            row.badge.setVisible(bool(on))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if ev.size().width() != ev.oldSize().width():
            self.resized.emit()


class EmptyState(QWidget):

    def __init__(self, view, title, hint="", action="", slot=None):
        super().__init__(view.viewport())
        self._view = view
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(6)
        v.addStretch(1)
        self.title = QLabel(title)
        self.title.setStyleSheet(f"color:{INK}; background:transparent; font-size:16px; "
                                 f"font-weight:600;")
        self.hint = QLabel(hint)
        self.hint.setStyleSheet(f"color:{INK2}; background:transparent; font-size:13px;")
        for lb in (self.title, self.hint):
            lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lb.setWordWrap(True)
            lb.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            v.addWidget(lb)
        self.hint.setVisible(bool(hint))
        self.button = None
        if action and slot is not None:
            self.button = QPushButton(action)
            self.button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.button.setStyleSheet(
                f"QPushButton {{ background:rgba(238,203,136,0.08); border:1px solid {ACC}; "
                f"color:{ACC}; border-radius:8px; padding:5px 18px; font-weight:600; }} "
                f"QPushButton:hover {{ background:rgba(238,203,136,0.16); }}")
            self.button.clicked.connect(lambda _=False: slot())
            v.addSpacing(6)
            v.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addStretch(1)
        self.setStyleSheet("background:transparent;")
        view.viewport().installEventFilter(self)
        m = view.model()
        for sig in (m.rowsInserted, m.rowsRemoved, m.modelReset):
            sig.connect(self.sync)
        self.sync()

    def eventFilter(self, obj, ev):
        if ev.type() == ev.Type.Resize and not sip.isdeleted(self._view):
            self.setGeometry(self._view.viewport().rect())
        return False

    def sync(self, *_rows):
        if sip.isdeleted(self._view) or sip.isdeleted(self):
            return
        empty = self._view.model().rowCount() == 0
        self.setGeometry(self._view.viewport().rect())
        self.setVisible(empty)
        if empty:
            self.raise_()
