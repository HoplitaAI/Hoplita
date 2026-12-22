import re
import sys
import time

from PyQt6.QtCore import QEvent, QRectF, QSize, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPen, QTextDocument
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

import kit
import sheet

WIDTH = 440
ALONE = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
         | Qt.WindowType.WindowStaysOnTopHint)
KEEP = 20


def _html(text):
    doc = QTextDocument()
    F = QTextDocument.MarkdownFeature
    doc.setMarkdown("  \n".join((text or "").strip().splitlines()),
                    F.MarkdownDialectGitHub | F.MarkdownNoHTML)
    return re.sub(r"(<a [^>]*>\s*<span style=\"[^\"]*?)(?<!-)color:#[0-9a-fA-F]{6}",
                  rf"\1color:{kit.TEAL}", doc.toHtml())


class _Bell(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 44)
        self._at = 1.0
        self._icon = kit.line_icon("bell", kit.ACC, 20, 2.0)
        self._run = QVariantAnimation(self)
        self._run.setStartValue(0.0)
        self._run.setEndValue(1.0)
        self._run.setLoopCount(3)
        self._run.valueChanged.connect(self._to)
        self._run.finished.connect(lambda: self._to(1.0))

    def _to(self, v):
        self._at = v
        self.update()

    def ring(self):
        self._run.stop()
        if kit.ms(1100):
            self._run.setDuration(kit.ms(1100))
            self._run.start()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QRectF(self.rect()).center()
        gold = QColor(kit.ACC)
        if self._at < 1.0:
            gold.setAlphaF(.55 * (1 - self._at))
            r = 15 + 6.5 * self._at
            p.setPen(QPen(gold, 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, r, r)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#2a2618"))
        p.drawEllipse(c, 16, 16)
        self._icon.paint(p, self.rect().adjusted(12, 12, -12, -12))
        p.end()


class AlarmCard(QWidget):
    opened = pyqtSignal()

    def __init__(self, t):
        super().__init__(None)
        self._t = t
        self.items = []
        self._in = None
        A = Qt.WidgetAttribute
        self.setWindowFlags(ALONE)
        self.setAttribute(A.WA_TranslucentBackground)
        self.setAttribute(A.WA_ShowWithoutActivating)
        self.setAttribute(A.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle("HOPLITA")
        self.setObjectName("alarm")
        self.setStyleSheet("QWidget#alarm { background:transparent; }")
        self.setFixedWidth(WIDTH)
        sheet._Card(self)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 10, 16)
        v.setSpacing(14)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setStyleSheet("QScrollArea { background:transparent; border:none; } "
                                "QScrollBar:vertical { background:transparent; width:8px; margin:0; } "
                                f"QScrollBar::handle:vertical {{ background:{kit.LINE3}; border-radius:4px; "
                                "min-height:28px; } "
                                "QScrollBar::add-line, QScrollBar::sub-line { height:0; } "
                                "QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }")
        self.area.viewport().setStyleSheet("background:transparent;")
        v.addWidget(self.area)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.setContentsMargins(0, 0, 6, 0)
        foot.addStretch(1)
        self.open_button = kit.button(t("alarm.open"), "plain", slot=self._open)
        self.ok_button = kit.main(kit.button(t("alarm.ok"), slot=self.clear))
        for b in (self.open_button, self.ok_button):
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            foot.addWidget(b)
        v.addLayout(foot)

    def ring(self, title, text, over=None):
        self.items.insert(0, (sheet._words(title or "").strip() or self._t("alarm.title"),
                              text or "", time.strftime("%H:%M")))
        del self.items[KEEP:]
        inside = over if over is not None and over.isActiveWindow() else None
        fresh = self.isHidden() or inside is not self._in
        if inside is not self._in:
            if self._in is not None:
                self._in.removeEventFilter(self)
            self._in = inside
            self.setParent(inside, Qt.WindowType.Widget if inside is not None else ALONE)
            if inside is not None:
                inside.installEventFilter(self)
        self.open_button.setVisible(inside is None)
        self._fill()
        if fresh:
            self._place(over)
            self.show()
        self.raise_()
        self.bell.ring()

    def _fill(self):
        body = QWidget()
        body.setStyleSheet("background:transparent;")
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 16, 0)
        v.setSpacing(16)
        for i, (title, text, at) in enumerate(self.items):
            row = QHBoxLayout()
            row.setSpacing(12)
            if i == 0:
                self.bell = _Bell()
                row.addWidget(self.bell, 0, Qt.AlignmentFlag.AlignTop)
            else:
                row.addSpacing(56)
            words = QVBoxLayout()
            words.setSpacing(4)
            head = QHBoxLayout()
            head.addWidget(kit.label(title, 15, kit.INK, 600, True), 1)
            head.addWidget(kit.label(at, 12, kit.INK2), 0, Qt.AlignmentFlag.AlignTop)
            words.addLayout(head)
            if text.strip():
                lb = kit.label("", 13, kit.TEXT, 400, True)
                lb.setTextFormat(Qt.TextFormat.RichText)
                lb.setText(_html(text))
                lb.setOpenExternalLinks(True)
                lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                           | Qt.TextInteractionFlag.LinksAccessibleByMouse)
                words.addWidget(lb)
            row.addLayout(words, 1)
            v.addLayout(row)
        v.addStretch(1)
        self.area.setWidget(body)
        room = WIDTH - 26
        body.setFixedWidth(room)
        need = v.heightForWidth(room) if v.hasHeightForWidth() else v.sizeHint().height()
        self.area.setFixedHeight(min(max(need, 48), 340))
        self.adjustSize()

    def clear(self):
        self.items = []
        self.hide()

    def _open(self):
        self.clear()
        self.opened.emit()

    def _place(self, over):
        mid = sys.platform == "darwin"
        across = lambda w, edge: (w - self.width()) // 2 if mid else w - self.width() - edge
        if self._in is not None:
            self.move(max(0, across(self._in.width(), 28)), 62)
            return
        if over is not None:
            g = over.geometry()
            self.move(g.left() + across(g.width(), 28), g.top() + 62)
            return
        s = QGuiApplication.primaryScreen()
        if s is not None:
            g = s.availableGeometry()
            self.move(g.left() + across(g.width(), 20), g.top() + 20)

    def eventFilter(self, obj, ev):
        if obj is self._in and ev.type() == QEvent.Type.Resize:
            self._place(None)
        return False

    def mousePressEvent(self, ev):
        win = self.windowHandle()
        if self._in is None and ev.button() == Qt.MouseButton.LeftButton and win is not None:
            win.startSystemMove()

    def sizeHint(self):
        return QSize(WIDTH, self.layout().sizeHint().height())
