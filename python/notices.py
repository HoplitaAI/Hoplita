from PyQt6.QtCore import QEasingCurve, QObject, Qt, QTimer, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

import kit
from hoplita_i18n import t

SEEN_S = 15
SLIDE_MS, GLOW_MS = 220, 1400


class _Row(QFrame):
    closed = pyqtSignal()

    def __init__(self, text, buttons, asks):
        super().__init__()
        self.asks, self.seen, self._moves = asks, 0, []
        self.setObjectName("noticeRow")
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 8, 8, 8)
        h.setSpacing(8)
        self.what = kit.label(text, 13, kit.TEXT, wrap=True)
        self.what.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        h.addWidget(self.what, 1)
        self.buttons = [kit.button(words, kind, px=28, slot=slot) for words, kind, slot in buttons]
        for b in self.buttons:
            h.addWidget(b)
        self.shut = kit.button("", "quiet", "close", tip=t("notice.later" if asks else "notice.close"), px=28,
                               slot=self.closed.emit)
        self.shut.setAccessibleName(t("notice.later" if asks else "notice.close"))
        h.addWidget(self.shut)
        self._edge(0.0)

    def _edge(self, lit):
        a, b = QColor(kit.LINE3), QColor(kit.ACC)
        c = QColor(*(round(x + (y - x) * lit) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))
        self.setStyleSheet(f"#noticeRow {{ background:{kit.RAISED}; border:none; border-left:3px solid {c.name()};"
                           f" border-bottom:1px solid {kit.LINE3}; }}")

    def _run(self, ms, step, done=None, a=0.0, b=1.0):
        m = QVariantAnimation(self, startValue=a, endValue=b, duration=ms)
        m.setEasingCurve(QEasingCurve.Type.OutCubic)
        m.valueChanged.connect(lambda v: step(float(v)))
        if done:
            m.finished.connect(done)
        self._moves.append(m)
        m.start()

    def land(self):
        if not kit.ms(1):
            return
        full = max(self.heightForWidth(self.parentWidget().width() or 800), self.sizeHint().height())
        self.setMaximumHeight(0)
        self._run(SLIDE_MS, lambda v: self.setMaximumHeight(int(full * v)), lambda: self.setMaximumHeight(16777215))
        self._run(GLOW_MS, lambda v: self._edge(1.0 - v))

    def leave(self):
        self.setEnabled(False)
        for m in self._moves:
            m.stop()
        if not kit.ms(1) or not self.isVisible():
            self.hide()
            self.deleteLater()
            return
        full = self.height()
        self._run(SLIDE_MS, lambda v: self.setMaximumHeight(int(full * (1.0 - v))), self.deleteLater)


class Notices(QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win, self.rows = win, {}
        self.box = QWidget()
        self.lay = QVBoxLayout(self.box)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(0)
        self.box.hide()
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)
        self._empty = QTimer(self)
        self._empty.setSingleShot(True)
        self._empty.timeout.connect(self._fold)

    def put(self, key, text, buttons=(), stays=True):
        held = self.rows.get(key)
        if held is not None and not buttons and not held.asks and held.what.text() == text:
            held.seen = 0
            return
        self.drop(key)

        def then(fn):
            def go():
                self.drop(key)
                fn()
            return go
        row = _Row(text, [(w, kind, then(fn)) for w, kind, fn in buttons], bool(buttons) and stays)
        row.closed.connect(lambda: self.drop(key))
        self.rows[key] = row
        self.lay.addWidget(row)
        self.box.show()
        row.land()
        self._clock.start()

    def drop(self, key):
        row = self.rows.pop(key, None)
        if row is not None:
            row.leave()
        if not self.rows:
            self._clock.stop()
            self._empty.start(kit.ms(SLIDE_MS + 60))

    def _fold(self):
        if not self.rows:
            self.box.hide()

    def _tick(self):
        if QGuiApplication.applicationState() != Qt.ApplicationState.ApplicationActive or not self.box.isVisible():
            return
        for key, row in list(self.rows.items()):
            row.seen += 1
            if not row.asks and row.seen >= SEEN_S:
                self.drop(key)
