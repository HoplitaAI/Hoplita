import math
import sys
import time

from PyQt6.QtCore import QEvent, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QRegion, QTextCursor
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser,
                             QVBoxLayout, QWidget)

import every_desktop
from hands_hud import _is_wayland
from living import AMBER, BLUE, GREEN, RED, paint_eyes

WIDTH = 720
TALLEST = 380
AGAIN_S = 5 * 60
_LINK = ("QPushButton { background:transparent; border:0; color:#e6edf7; font-size:13px; padding:4px 0; }"
         "QPushButton:hover, QPushButton:focus { color:#eecb88; }")
_YES = ("QPushButton { background:#f5b800; border:0; border-radius:14px; color:#141004; font-size:13px;"
        " font-weight:600; padding:6px 16px; } QPushButton:hover { background:#ffd666; }")


class _Card(QWidget):

    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(QPen(QColor(230, 237, 247, 46), 1.2))
        p.setBrush(QColor(9, 13, 20))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.75, .75, -.75, -.75), 20, 20)
        tint, open_ = {"think": (RED, .75), "answer": (GREEN, 1.0), "ask": (AMBER, .95)}.get(self.bar.state, (BLUE, 1.0))
        power = 1.0 if self.bar.state in ("write", "answer") else .7 + .3 * math.sin(time.monotonic() * 2.0)
        paint_eyes(p, 54, 40, 52, open_, power, tint)
        p.end()


class AskBar(QWidget):
    asked = pyqtSignal(str)
    opened = pyqtSignal()
    stopped = pyqtSignal()
    consented = pyqtSignal(bool)

    def __init__(self, t, overlay=None):
        super().__init__(None)
        self.t, self.state, self.where = t, "write", ""
        self.question, self.key = "", ""
        self._overlay = _is_wayland() if overlay is None else bool(overlay)
        self.typing, self._came = False, 0.0
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.setWindowTitle(every_desktop.TITLE)
        self.setStyleSheet("QWidget { background:transparent; }")
        self.card = _Card(self)
        v = QVBoxLayout(self.card)
        v.setContentsMargins(100, 20, 28, 16)
        v.setSpacing(4)
        self.line = QLineEdit()
        self.line.setFrame(False)
        self.line.setFixedHeight(38)
        self.line.setStyleSheet("QLineEdit, QLineEdit:focus { background:transparent; border:0; padding:0;"
                                " color:#e6edf7; font-size:21px; }")
        self.line.returnPressed.connect(self._go)
        self.said = QLabel()
        self.said.setWordWrap(True)
        self.said.setTextFormat(Qt.TextFormat.PlainText)
        self.said.setStyleSheet("QLabel { color:#d3dcdb; font-size:13px; }")
        self.answer = QTextBrowser()
        self.answer.setOpenExternalLinks(True)
        self.answer.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.answer.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.answer.document().setDocumentMargin(0)
        self.answer.setStyleSheet("QTextBrowser { background:transparent; border:0; color:#e6edf7; font-size:16px; }"
                                  "QScrollBar:vertical { background:transparent; border:0; width:6px; margin:0; }"
                                  "QScrollBar::handle:vertical { background:#3d5058; border-radius:3px; min-height:28px; }"
                                  "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; border:0; }"
                                  "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:transparent; }")
        self.foot = QWidget()
        h = QHBoxLayout(self.foot)
        h.setContentsMargins(0, 6, 0, 0)
        h.setSpacing(20)
        self.open_btn, self.stop_btn = QPushButton(t("ask.open")), QPushButton(t("ask.stop"))
        self.yes_btn, self.no_btn = QPushButton(t("hands.consent_yes")), QPushButton(t("hands.consent_no"))
        for b in (self.yes_btn, self.no_btn, self.open_btn, self.stop_btn):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(_YES if b is self.yes_btn else _LINK)
            b.setAutoDefault(False)
            h.addWidget(b)
        h.addStretch(1)
        self.hint = QLabel()
        self.hint.setStyleSheet("QLabel { color:#a9b6b5; font-size:12px; }")
        h.addWidget(self.hint)
        for w in (self.line, self.said, self.answer, self.foot):
            v.addWidget(w)
        self.open_btn.clicked.connect(self.opened)
        self.stop_btn.clicked.connect(self.stopped)
        self.yes_btn.clicked.connect(lambda: self.consented.emit(True))
        self.no_btn.clicked.connect(lambda: self.consented.emit(False))
        for w in (self.card, self.line, self.answer.viewport()):
            w.installEventFilter(self)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.set_state("write")

    def set_state(self, state, text=""):
        self.state = state
        t = self.t
        shows = {"write": (), "think": ("stop",), "ask": ("yes", "no"), "answer": ("open",),
                 "wait": ("open", "stop")}[state]
        for name, b in (("yes", self.yes_btn), ("no", self.no_btn), ("open", self.open_btn), ("stop", self.stop_btn)):
            b.setVisible(name in shows)
        self.line.setReadOnly(state in ("think", "ask", "wait"))
        if self.line.isReadOnly():
            self.line.setCursorPosition(0)
        self.line.setPlaceholderText(t("ask.more") if state == "answer" else t("ask.line"))
        self.said.setText(text if state in ("ask", "wait") else t("ask.thinking") if state == "think"
                          else t("ask.about", what=self.where) if self.where else t("ask.about_front"))
        self.answer.setVisible(state == "answer")
        if state == "answer":
            self.line.clear()
            self.said.setText(self.question)
            self.answer.setMarkdown(text)
            self._breathe()
        self._say_keys()
        self.foot.setVisible(state != "write")
        self._fit()

    def _breathe(self):
        b = self.answer.document().begin()
        while b.isValid():
            f = b.blockFormat()
            f.setTopMargin(4 if b.textList() else 10 if b.previous().isValid() else 6)
            QTextCursor(b).setBlockFormat(f)
            b = b.next()

    def _say_keys(self):
        self.hint.setText(self.t("ask.esc") if self.typing
                          else self.t("ask.key", press=self.key) if self.key and self.state == "answer" else "")

    def _fit(self):
        inner = WIDTH - 128
        if self.answer.isVisibleTo(self):
            self.answer.document().setTextWidth(inner)
            tall = math.ceil(self.answer.document().size().height()) + 6
            self.answer.setFixedHeight(min(TALLEST, tall))
            if tall > TALLEST:
                self.answer.document().setTextWidth(inner - 14)
        self.said.setFixedHeight(self.said.heightForWidth(inner))
        self.card.layout().activate()
        h = self.card.layout().sizeHint().height()
        scr = QApplication.primaryScreen()
        a = scr.availableGeometry() if scr else None
        w = min(WIDTH, a.width() - 24) if a else WIDTH
        x = a.center().x() - w // 2 if a else 0
        y = a.top() + a.height() // 5 if a else 0
        if self._overlay:
            o = self.geometry().topLeft()
            self.card.setGeometry(x - o.x(), y - o.y(), w, h)
            self.setMask(QRegion(self.card.geometry()))
        else:
            self.setFixedSize(w, h)
            self.card.setGeometry(0, 0, w, h)
            self.move(x, y)
        self.card.update()

    def come(self, take_keys=True):
        every_desktop.keep(self)
        if self._overlay:
            scr = QApplication.primaryScreen()
            if scr:
                self.setGeometry(scr.geometry())
            self.showFullScreen()
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, sys.platform == "darwin" or not take_keys)
            self.show()
        self._timer.start(60)
        self._fit()
        self.typing, self._came = take_keys, time.monotonic()
        self.line.setAttribute(Qt.WidgetAttribute.WA_MacShowFocusRect, False)
        if take_keys:
            self.line.setFocus()
        else:
            self.line.clearFocus()
        self._say_keys()
        if sys.platform == "darwin":
            import mac_dialogs
            mac_dialogs.panel_in_front(self, take_keys)
        else:
            self.raise_()
            if take_keys:
                self.activateWindow()

    def _go(self):
        q = self.line.text().strip()
        if q and not self.line.isReadOnly():
            self.asked.emit(q)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(ev)

    def event(self, ev):
        if ev.type() == QEvent.Type.WindowDeactivate:
            QTimer.singleShot(120, self._left)
        return super().event(ev)

    def _tick(self):
        self.card.update(0, 0, 100, 80)
        if sys.platform == "darwin" and self.typing and time.monotonic() - self._came > .5:
            import mac_dialogs
            if not mac_dialogs.has_keys(self):
                self._left(sure=True)

    def _left(self, sure=False):
        if not self.isVisible() or (self.isActiveWindow() and not sure):
            return
        self.typing = False
        self._say_keys()
        if self.state == "write" and not self.line.text().strip():
            self.hide()

    def eventFilter(self, w, ev):
        if ev.type() == QEvent.Type.MouseButtonPress and not self.typing:
            self.typing = True
            self._say_keys()
        return super().eventFilter(w, ev)

    def hideEvent(self, ev):
        self.typing = False
        self._timer.stop()
        super().hideEvent(ev)


class Asker:

    def __init__(self, win, t):
        self.win, self.t = win, t
        self.bar = None
        self.tab = ""
        self.when = 0.0
        self.ack = ""
        self.mark = 0
        self.running = False
        self.seen = False
        import global_key
        self.key = global_key.make(self.call, "ask", t("tray.ask"))
        self.listen()

    def key_text(self):
        return (self.win.config.get("APP", "ask_key", fallback="ctrl+alt+j") or "").strip()

    def listen(self):
        import global_key
        global_key.take(self.key, self.key_text(), "ask_key")

    def _bar(self):
        if self.bar is None:
            b = self.bar = AskBar(self.t)
            b.asked.connect(self.ask)
            b.opened.connect(self.open)
            b.stopped.connect(self.stop)
            b.consented.connect(self._consented)
        if self.key is not None:
            import global_key
            self.bar.key = getattr(self.key, "real", "") or global_key.words(self.key_text())
        return self.bar

    def call(self):
        b = self._bar()
        if b.isVisible():
            if b.typing:
                b.hide()
            else:
                b.come()
            return
        if not self.running:
            b.where = self._front()
            if not self._goes_on():
                b.line.clear()
                b.set_state("write")
        b.come()

    def _board(self):
        w = getattr(getattr(self.win, "boards", None), "window", None)
        return w if w is not None and w.isVisible() and w.board.current else None

    def _front(self):
        board = self._board()
        if board is not None:
            return board.windowTitle()
        if sys.platform == "darwin":
            from mac_dialogs import front_app
        elif sys.platform == "win32":
            from win_front import front_app
        else:
            return ""
        name = front_app()
        return "" if name.upper().startswith("HOPLITA") else name

    def _ctx(self):
        return self.win._chat_ctxs.get(self.tab)

    def _goes_on(self):
        return bool(self.bar is not None and self.bar.state == "answer" and self._ctx() is not None
                    and time.time() - self.when < AGAIN_S)

    def ask(self, q):
        win = self.win
        old = self.tab if self._ctx() is not None and win._tab_by_id(self.tab) else ""
        if old and self.bar.state != "answer":
            if not self.seen and old != win._active_tab_id:
                win._close_chat_tab(old, notify=False)
            old = ""
        if not old:
            self.tab, self.seen = win._make_local_tab(q if len(q) <= 40 else q[:39].rstrip() + "…", switch=False), False
        ctx = self._ctx()
        self.when = time.time()
        where = self.bar.where
        board = self._board()
        note = ("[Asked from HOPLITA's bar. "
                + (f"In front of the person: HOPLITA's whiteboard {board.board.current}, of the project at "
                   f"{board.board.root}. Read it with the whiteboard tools and the project's files, not from the screen"
                   if board is not None else
                   (f"In front of the person: {where}. " if where else "")
                   + "If what they ask about is on their screen, read it there with the hands tools. What they ask to be "
                     "done, do there with the same tools, in that program and to its end, and look that it was done: "
                     "a text only written here has done nothing. What they did not ask to change stays as it is")
                + ". Your last words are read in a small box: three or four lines, the fact first, then what you did, if "
                  "anything; what is on their screen is not copied out.]")
        self.mark, self.running = len(ctx.history), True
        self.bar.question = q
        self.bar.set_state("think")
        import fed_agent
        win._run_queued_in_tab(self.tab, (note + fed_agent._INJECT_SEP + q, []), shown=q)

    def stop(self):
        self.running = False
        if self._ctx() is not None:
            self.win._overview_stop_turn(self.tab)
        self.bar.set_state("write")
        self.bar.hide()

    def open(self):
        self.bar.hide()
        self.seen = True
        self.win._come_forward()
        self.win.tabs.setCurrentIndex(0)
        self.win._switch_chat_tab(self.tab)

    def owns(self, tab):
        return bool(self.tab) and tab == self.tab and self.running

    def fold(self):
        if self.bar is not None:
            self.bar.hide()

    def consent(self, ev):
        self.ack = ev.get("ack_id", "")
        b = self._bar()
        b.set_state("ask", self.t("ask.consent", model=ev.get("model", ""), host=ev.get("host", "")))
        b.come()

    def _consented(self, yes):
        ack, self.ack = self.ack, ""
        self.bar.set_state("think")
        if ack:
            self.win._hands_answer_consent(ack, "run" if yes else "cancel")

    def waits(self):
        b = self._bar()
        b.set_state("wait", self.t("ask.waits"))
        b.come()

    def ended(self):
        self.running, self.when = False, time.time()
        ctx = self._ctx()
        text = ""
        since = self.mark if ctx is not None and self.mark < len(ctx.history) else 0
        for m in (ctx.history[since:] if ctx is not None else []):
            if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip():
                text = m["content"].strip()
        b = self._bar()
        if ctx is None or ctx.stop_requested.is_set():
            b.set_state("write")
            b.hide()
            return
        b.set_state("answer", text or self.t("ask.no_answer"))
        b.come(take_keys=False)
