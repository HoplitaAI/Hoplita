#!/usr/bin/env python3

import os
import re
import time

from PyQt6.QtCore import QPoint, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QImageReader, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

import kit
import outcome
from hoplita_i18n import t

INK, SOFT, WARM = "#e6edf7", "#a9b6b5", "#efc983"
TALL = 210
SAID = 420


def plain(text):
    return re.sub(r"\*\*|`", "", re.sub(r"(?m)^[ \t]{0,3}(#{1,6}|>)[ \t]+|^[ \t]*-{3,}[ \t]*$", "", text))


def short(text, n):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def _line(px, colour, bold=False):
    w = QLabel()
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setWordWrap(True)
    w.setStyleSheet(f"QLabel {{ color:{colour}; font-size:{px}px; font-weight:{600 if bold else 400}; "
                    f"background:transparent; border:none; }}")
    return w


def _names(files):
    return "  ·  ".join(t("out.canvas") if f == outcome.CANVAS else os.path.basename(f) for f in files)


def left_lines(left):
    out = []
    if left.get("ended"):
        out.append(t("out.stopped") if left["ended"] == "stopped" else t("out.failed", what=left["ended"]))
    if left.get("objection"):
        out.append(t("out.objection", what=left["objection"]))
    if left.get("unseen"):
        out.append(t("out.unseen", what=_names(left["unseen"])))
    if left.get("open"):
        out.append(t("out.open", what="  ·  ".join(left["open"])))
    return out


class _Picture(QWidget):
    clicked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.pix = QPixmap()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        rule = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        rule.setHeightForWidth(True)
        self.setSizePolicy(rule)

    def put(self, pix):
        self.pix = pix
        self.updateGeometry()
        self.update()

    def _size(self, width):
        s = QSize(self.pix.size())
        s.scale(min(s.width(), max(80, width)), min(s.height(), TALL), Qt.AspectRatioMode.KeepAspectRatio)
        return s

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return 1 if self.pix.isNull() else max(1, self._size(width).height())

    def sizeHint(self):
        return QSize(300, self.heightForWidth(self.width()))

    def minimumSizeHint(self):
        return QSize(80, self.heightForWidth(self.width()))

    def paintEvent(self, _ev):
        if self.pix.isNull():
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        box = QRectF(QRect(QPoint(0, 0), self._size(self.width())))
        path = QPainterPath()
        path.addRoundedRect(box, 9, 9)
        p.setClipPath(path)
        p.drawPixmap(box, self.pix, QRectF(self.pix.rect()))
        p.end()

    def mousePressEvent(self, _ev):
        self.clicked.emit()


class Card(QFrame):
    opened = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.camera = None
        self.conv, self._now, self._asked = "", None, None
        self.setObjectName("card")
        self.setStyleSheet("QFrame#card { background:#101d22; border:none; border-radius:12px; }")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 12, 14, 13)
        box.setSpacing(7)
        top = QHBoxLayout()
        self.name = _line(15, INK, True)
        self.go = kit.button(t("out.open_conv"), px=28)
        self.go.clicked.connect(lambda: self.opened.emit(self.conv))
        top.addWidget(self.name, 1)
        top.addWidget(self.go, 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(top)
        self.state = _line(12, SOFT)
        self.picture = _Picture()
        self.picture.clicked.connect(lambda: self.conv and self.opened.emit(self.conv))
        self.source = _line(12, SOFT)
        self.said = _line(14, INK)
        self.made = _line(12, SOFT)
        self.check = _line(13, WARM, True)
        self.left = _line(13, INK)
        for w in (self.state, self.picture, self.source, self.said, self.made, self.check, self.left):
            box.addWidget(w)
        self.check.setText(t("out.to_check"))
        self.hide()

    def _fit(self):
        self.layout().invalidate()
        self.setFixedHeight(self.layout().totalHeightForWidth(max(200, self.width())))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if ev.size().width() != ev.oldSize().width():
            self._fit()

    def show_of(self, name="", state="", conv="", said="", made=(), left=None, canvas=True):
        now = (name, state, conv, said, [(m["what"], m["t"]) for m in made], left)
        if now == self._now and not self.isHidden():
            return
        fresh = self._now is None or self._now[2] != conv or self._now[4] != now[4]
        self._now, self.conv = now, conv
        self._put(self.name, name)
        self._put(self.state, state)
        self.go.setVisible(bool(conv))
        self._put(self.said, short(plain(said or ""), SAID))
        lines = left_lines(left or {})
        self.check.setVisible(bool(lines))
        self._put(self.left, "\n".join(lines))
        if fresh:
            self._look(list(made), conv if canvas else "")
        self.show()
        self._fit()

    @staticmethod
    def _put(w, text):
        w.setText(text)
        w.setVisible(bool(text))

    def _look(self, made, conv):
        self._asked = token = object()
        self.picture.hide()
        self.source.hide()
        self._rest(made)
        for m in made:
            if m["what"] == outcome.CANVAS:
                if not (self.camera and conv):
                    continue

                def got(pix, token=token):
                    if self._asked is token and not pix.isNull():
                        self._picture(pix, t("out.canvas_now"))
                        self._rest(made, outcome.CANVAS)
                self.camera(conv, got)
                return
            if outcome.is_picture(m["what"]):
                pix = _file(m)
                if not pix.isNull():
                    self._picture(pix, os.path.basename(m["what"]) + "  ·  " + time.strftime("%H:%M", time.localtime(m["t"])))
                    self._rest(made, m["what"])
                    return

    def _rest(self, made, shown=""):
        rest = [m["what"] for m in made if m["what"] != shown]
        self._put(self.made, t("out.made", what=_names(rest)) if rest else "")
        self._fit()

    def _picture(self, pix, source):
        self.picture.put(pix)
        self.picture.show()
        self._put(self.source, source)
        self._fit()

    def clear(self):
        self._now = self._asked = None
        self.hide()


def _file(m):
    try:
        if abs(os.stat(m["what"]).st_mtime - m["m"]) > .001:
            return QPixmap()
    except OSError:
        return QPixmap()
    r = QImageReader(m["what"])
    r.setAutoTransform(True)
    size = r.size()
    if size.isValid() and max(size.width(), size.height()) > 1600:
        size.scale(1600, 1600, Qt.AspectRatioMode.KeepAspectRatio)
        r.setScaledSize(size)
    return QPixmap.fromImage(r.read())
