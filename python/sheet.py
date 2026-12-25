import types

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QRectF, Qt, QVariantAnimation
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QApplication, QCalendarWidget, QColorDialog, QDialog, QDialogButtonBox, QFileDialog,
                             QFontDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
                             QPushButton, QVBoxLayout, QWidget)

import kit

_real = None
_SYSTEM = (QFileDialog, QColorDialog, QFontDialog)


class _Scrim(QWidget):

    def __init__(self, host):
        super().__init__(host)
        self._a = 0.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        host.installEventFilter(self)
        self.setGeometry(host.rect())
        self.show()
        self.raise_()
        self._run = QVariantAnimation(self)
        self._run.setDuration(kit.ms(140))
        self._run.setStartValue(0.0)
        self._run.setEndValue(1.0)
        self._run.valueChanged.connect(self._to)
        self._run.start()

    def _to(self, v):
        self._a = v
        self.update()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Resize and not sip.isdeleted(self):
            self.setGeometry(obj.rect())
        return False

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(2, 5, 6, int(165 * self._a)))
        host = self.parentWidget()
        frame = host.centralWidget() if hasattr(host, "centralWidget") else None
        m = getattr(frame, "_margin", 0) if getattr(frame, "_glow_enabled", False) else 0
        r = getattr(frame, "_radius", 14) if m else 0 if frame is not None else 14
        p.drawRoundedRect(QRectF(self.rect()).adjusted(m, m, -m, -m), r, r)
        p.end()


class _Card(QWidget):

    def __init__(self, dlg):
        super().__init__(dlg)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        dlg.installEventFilter(self)
        self.setGeometry(dlg.rect())
        self.lower()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.Resize and not sip.isdeleted(self):
            self.setGeometry(obj.rect())
        return False

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(kit.LINE3), 1))
        p.setBrush(QColor(kit.PANEL))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 14, 14)
        p.end()


def title_of(dlg):
    return dlg.windowTitle() or str(dlg.property("hoplita_title") or "")


def _words(title):
    head, _, rest = title.partition(" ")
    return rest.strip() if rest and head and not any(c.isalnum() or c in "'\"«(¿¡" for c in head) else title


class _Head(QWidget):

    def __init__(self, dlg):
        super().__init__(dlg)
        self.setStyleSheet("background:transparent;")
        h = QHBoxLayout(self)
        h.setContentsMargins(20, 14, 10, 0)
        h.setSpacing(12)
        self.title = kit.label(_words(title_of(dlg)), 16, kit.INK, 600, True)
        h.addWidget(self.title, 1, Qt.AlignmentFlag.AlignVCenter)
        self.x = kit.button("", "quiet", icon="close", px=30, slot=dlg.reject)
        self.x.setAutoDefault(False)
        self.x.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        h.addWidget(self.x, 0, Qt.AlignmentFlag.AlignTop)
        dlg.windowTitleChanged.connect(lambda s: self.title.setText(_words(s)))

    def mousePressEvent(self, ev):
        win = self.window().windowHandle()
        if ev.button() == Qt.MouseButton.LeftButton and win is not None:
            win.startSystemMove()


def _host(dlg):
    p = dlg.parentWidget()
    w = p.window() if p is not None else None
    return w if w is not None and w is not dlg and w.isVisible() and not w.isMinimized() else None


def dress(dlg):
    if isinstance(dlg, QInputDialog):
        dlg.sizeHint()
    if dlg.property("sheet") or dlg.layout() is None:
        return
    dlg.setProperty("sheet", "1")
    dlg.setWindowFlags(dlg.windowFlags() | Qt.WindowType.FramelessWindowHint)
    dlg.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    dlg.setStyleSheet(dlg.styleSheet() + f"""
        QDialog[sheet="1"] {{ background:transparent; border:none; }}
        QDialog[sheet="1"] QLabel {{ background:transparent; }}
        QDialog[sheet="1"] QPushButton {{ color:{kit.TEXT}; }}
        QDialog[sheet="1"] QPushButton:disabled {{ color:#5d6d6d; }}
        QDialog[sheet="1"] QSizeGrip {{ image:none; background:transparent; width:16px; height:16px; }}
        QDialog[sheet="1"] QDialogButtonBox, QDialog[sheet="1"] {{ button-layout:3; }}""")
    _Card(dlg).show()
    said = _words(title_of(dlg)).strip()
    for lb in dlg.findChildren(QLabel):
        if said and not isinstance(dlg, (QMessageBox, QInputDialog)) and _words(lb.text()).strip() == said:
            lb.hide()
    if isinstance(dlg, QMessageBox):
        dlg.setIcon(QMessageBox.Icon.NoIcon)
        lay = dlg.layout()
        lay.setContentsMargins(20, 8, 20, 18)
        for lb in dlg.findChildren(QLabel):
            if lb.objectName() in ("qt_msgbox_label", "qt_msgbox_informativelabel"):
                lb.setStyleSheet(f"color:{kit.TEXT}; font-size:13px; padding:0;")
                lb.setContentsMargins(0, 0, 0, 0)
                lb.setIndent(0)
    else:
        lay = dlg.layout()
        m = lay.contentsMargins()
        lay.setContentsMargins(max(m.left(), 20), max(m.top(), 10), max(m.right(), 20),
                               max(m.bottom(), 18))
        if dlg.minimumSize() != dlg.maximumSize():
            dlg.setSizeGripEnabled(True)
    lay.setMenuBar(_Head(dlg))
    if isinstance(dlg, QMessageBox):
        lay.activate()
        words = dlg.findChild(QLabel, "qt_msgbox_label")
        for lb in (words, dlg.findChild(QLabel, "qt_msgbox_informativelabel")):
            if lb is not None:
                lb.ensurePolished()
                lb.setWordWrap(False)
                wide = min(460, max(340, lb.sizeHint().width() + 2))
                lb.setWordWrap(True)
                lb.setMinimumWidth(wide)
                lb.setMinimumHeight(lb.heightForWidth(wide))
        if words is not None:
            m = lay.contentsMargins()
            lay.setContentsMargins(max(0, m.left() - (words.x() - 20)), m.top(), m.right(), m.bottom())
    for b in dlg.findChildren(QPushButton):
        box = b.parentWidget()
        R = QDialogButtonBox.ButtonRole
        role = box.buttonRole(b) if isinstance(box, QDialogButtonBox) else None
        if isinstance(dlg, QMessageBox):
            accepts = len(dlg.buttons()) == 1 or b.isDefault() and role not in (R.NoRole, R.RejectRole)
        else:
            accepts = b.isDefault() or role == R.AcceptRole
        if accepts and not b.styleSheet():
            kit.main(b)
    for cal in dlg.findChildren(QCalendarWidget):
        kit.calendar(cal)
    if not isinstance(dlg, QMessageBox) and lay.hasHeightForWidth():
        need = lay.totalHeightForWidth(dlg.width())
        if dlg.height() < need <= dlg.maximumHeight():
            dlg.resize(dlg.width(), need)


class _Going(QWidget):

    def __init__(self):
        super().__init__()
        self.setFixedHeight(3)
        self._at = 0.0
        self._run = QVariantAnimation(self)
        self._run.setDuration(1500)
        self._run.setStartValue(0.0)
        self._run.setEndValue(1.0)
        self._run.setLoopCount(-1)
        self._run.valueChanged.connect(self._to)

    def _to(self, v):
        self._at = v
        self.update()

    def showEvent(self, _ev):
        self._run.start()

    def hideEvent(self, _ev):
        self._run.stop()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(kit.LINE2))
        p.drawRoundedRect(QRectF(self.rect()), 1.5, 1.5)
        w = self.width() * .28
        p.setBrush(QColor(kit.ACC))
        p.setClipRect(self.rect())
        p.drawRoundedRect(QRectF((self.width() + w) * self._at - w, 0, w, 3), 1.5, 1.5)
        p.end()


def waiting(title, hint):
    dlg = QDialog()
    dlg.setWindowTitle(title)
    v = QVBoxLayout(dlg)
    v.setSpacing(14)
    v.addWidget(kit.label(hint, 13, kit.TEXT, 400, True))
    v.addWidget(_Going())
    dlg.setFixedWidth(440)
    dress(dlg)
    dlg.layout().menuBar().x.hide()
    dlg.setFixedHeight(dlg.layout().totalHeightForWidth(440))
    return dlg


def _exec(dlg):
    if isinstance(dlg, _SYSTEM) or getattr(dlg, "own_frame", False):
        return _real(dlg)
    dress(dlg)
    host = _host(dlg)
    app = QApplication.instance()
    if app is not None and app.applicationState() != Qt.ApplicationState.ApplicationActive:
        app.alert(host or dlg)
    if host is None:
        return _real(dlg)
    scrim = _Scrim(host)
    try:
        return _real(dlg)
    finally:
        if not sip.isdeleted(scrim):
            scrim.hide()
            scrim.deleteLater()


def _ask(icon):
    B = QMessageBox.StandardButton
    usual = B.Yes | B.No if icon == QMessageBox.Icon.Question else B.Ok

    def static(parent, title, text, buttons=usual, defaultButton=B.NoButton):
        box = QMessageBox(parent)
        box.setIcon(icon)
        box.setWindowTitle(title)
        box.setText(text)
        box.setStandardButtons(buttons)
        if defaultButton == B.NoButton and buttons == B.Yes | B.No:
            defaultButton = B.No
        if defaultButton != B.NoButton:
            box.setDefaultButton(defaultButton)
        box.exec()
        hit = box.clickedButton()
        return B.Cancel if hit is None else box.standardButton(hit)
    return static


def _get_text(parent, title, label, echo=QLineEdit.EchoMode.Normal, text="", *_a, **_k):
    d = QInputDialog(parent)
    d.setInputMode(QInputDialog.InputMode.TextInput)
    d.setWindowTitle(title)
    d.setLabelText(label)
    d.setTextEchoMode(echo)
    d.setTextValue(text or "")
    d.resize(420, d.sizeHint().height())
    ok = d.exec() == QDialog.DialogCode.Accepted
    return (d.textValue() if ok else ""), ok


def _get_item(parent, title, label, items, current=0, editable=True, *_a, **_k):
    d = QInputDialog(parent)
    d.setWindowTitle(title)
    d.setLabelText(label)
    d.setComboBoxItems(list(items))
    d.setComboBoxEditable(editable)
    if 0 <= current < len(items):
        d.setTextValue(items[current])
    d.resize(420, d.sizeHint().height())
    ok = d.exec() == QDialog.DialogCode.Accepted
    return (d.textValue() if ok else (items[current] if items else "")), ok


def install():
    global _real
    if _real is not None:
        return

    def put(cls, name, f):
        if not isinstance(getattr(cls, name), types.FunctionType):
            setattr(cls, name, staticmethod(f))
    _real = QDialog.exec
    QDialog.exec = _exec
    I = QMessageBox.Icon
    for name, icon in (("question", I.Question), ("warning", I.Warning),
                       ("information", I.Information), ("critical", I.Critical)):
        put(QMessageBox, name, _ask(icon))
    put(QInputDialog, "getText", _get_text)
    put(QInputDialog, "getItem", _get_item)
