import sys
import threading
import traceback

from PyQt6.QtCore import Qt, QEvent, QThread, QCoreApplication, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTabBar,
                             QStackedWidget, QPushButton, QLabel, QInputDialog,
                             QToolButton, QMenu)


class TerminalTabs(QWidget):
    _gui_call = pyqtSignal(object)
    changed = pyqtSignal()

    def __init__(self, make_terminal, labels=None, css=None, parent=None):
        super().__init__(parent)
        self._make = make_terminal
        self._L = dict(labels or {})
        css = dict(css or {})
        self._css = css
        self._groups = {}
        self._next = {}
        self._chat = None
        self._title = ""
        self.failed = ""
        self._gui_call.connect(lambda box: box["run"]())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        head = QWidget()
        head.setObjectName("termHead")
        if css.get("bar"):
            head.setStyleSheet(css["bar"])
        hl = QHBoxLayout(head)
        hl.setContentsMargins(10, 4, 8, 4)
        hl.setSpacing(6)
        self.owner = QLabel()
        if css.get("label"):
            self.owner.setStyleSheet(css["label"])
        hl.addWidget(self.owner)
        self.bar = QTabBar()
        self.bar.setTabsClosable(True)
        self.bar.setMovable(False)
        self.bar.setExpanding(False)
        self.bar.setDocumentMode(True)
        self.bar.setDrawBase(False)
        self.bar.setElideMode(Qt.TextElideMode.ElideNone)
        self.bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.bar.currentChanged.connect(self._on_current)
        self.bar.tabCloseRequested.connect(lambda i: self.close_terminal(self._chat, i))
        self.bar.tabBarDoubleClicked.connect(self._rename_at)
        self.bar.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.bar.customContextMenuRequested.connect(
            lambda pos: self._menu(self.bar.mapToGlobal(pos), self.bar.tabAt(pos)))
        head.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        head.customContextMenuRequested.connect(
            lambda pos: self._menu(head.mapToGlobal(pos), -1))
        hl.addWidget(self.bar)
        self.add_btn = QPushButton("+")
        self.add_btn.setToolTip(self._L.get("new_tip", ""))
        self.add_btn.setFixedSize(34, 30)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if css.get("add"):
            self.add_btn.setStyleSheet(css["add"])
        self.add_btn.clicked.connect(lambda: self.open_terminal(self._chat, focus=True))
        hl.addWidget(self.add_btn)
        hl.addStretch(1)
        lay.addWidget(head)
        self.stack = QStackedWidget()
        self._empty = QWidget()
        el = QVBoxLayout(self._empty)
        el.addStretch(1)
        self._empty_text = QLabel(self._L.get("empty", ""))
        self._empty_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_text.setWordWrap(True)
        if css.get("label"):
            self._empty_text.setStyleSheet(css["label"])
        el.addWidget(self._empty_text)
        self.empty_btn = QPushButton("+  " + self._L.get("open", ""))
        self.empty_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty_btn.setFixedHeight(34)
        if css.get("button"):
            self.empty_btn.setStyleSheet(css["button"])
        self.empty_btn.clicked.connect(lambda: self.open_terminal(self._chat, focus=True))
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.empty_btn)
        row.addStretch(1)
        el.addLayout(row)
        el.addStretch(1)
        self.stack.addWidget(self._empty)
        lay.addWidget(self.stack, 1)
        ctx = Qt.ShortcutContext.WidgetWithChildrenShortcut
        self._own_keys = []
        for keys, fn in (("Ctrl+Shift+T", lambda: self.open_terminal(self._chat, focus=True)),
                         ("Ctrl+Shift+W", self._close_current),
                         ("Ctrl+PgDown", lambda: self._step(1)),
                         ("Ctrl+PgUp", lambda: self._step(-1))):
            sc = QShortcut(QKeySequence(keys), self)
            sc.setContext(ctx)
            sc.activated.connect(fn)
            self._own_keys.append(QKeySequence(keys))
        self._app_mod = (Qt.KeyboardModifier.ControlModifier
                         if sys.platform == "darwin" else None)
        import kit
        kit.watch_app(self)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Type.ShortcutOverride and isinstance(obj, QWidget) \
                and self.stack.isAncestorOf(obj) and not self._empty.isAncestorOf(obj) \
                and obj is not self._empty:
            pressed = QKeySequence(ev.keyCombination())
            if self._app_mod is not None and ev.modifiers() & self._app_mod:
                return super().eventFilter(obj, ev)
            if not any(pressed == k for k in self._own_keys):
                ev.accept()
                return True
        return super().eventFilter(obj, ev)

    def on_gui(self, fn, timeout=30):
        app = QCoreApplication.instance()
        if app is None or threading.current_thread() is threading.main_thread() \
                or QThread.currentThread() == app.thread():
            return fn()
        box = {"ev": threading.Event(), "out": None, "err": None}

        def run():
            try:
                box["out"] = fn()
            except Exception as e:
                box["err"] = e
            finally:
                box["ev"].set()
        box["run"] = run
        self._gui_call.emit(box)
        box["ev"].wait(timeout)
        if box["err"] is not None:
            raise box["err"]
        return box["out"]

    def terminals(self, chat):
        return list(self._groups.get(chat) or [])

    def _unique(self, chat, name, skip=None):
        if not name:
            return ""
        taken = {e["name"].lower() for e in self._groups.get(chat) or []
                 if e["name"] and e is not skip}
        if name.lower() not in taken:
            return name
        n = 2
        while f"{name} {n}".lower() in taken:
            n += 1
        return f"{name} {n}"

    @staticmethod
    def label(e, i=None):
        return e["name"] or str(e["n"])

    def open_terminal(self, chat, name="", focus=False):
        def make():
            grp = self._groups.setdefault(chat, [])
            try:
                w = self._make(chat)
            except Exception as ex:
                self.failed = f"{type(ex).__name__}: {ex}"
                print(f"[TERMINAL] could not open a terminal: {self.failed}\n"
                      f"{traceback.format_exc()}", file=sys.stderr)
                if chat == self._chat:
                    self._render()
                return None
            self.failed = ""
            n = self._next.get(chat, 1)
            self._next[chat] = n + 1
            e = {"n": n, "name": self._unique(chat, str(name or "").strip()), "w": w}
            grp.append(e)
            self.stack.addWidget(e["w"])
            if chat == self._chat:
                self._render(select=len(grp) - 1 if focus or len(grp) == 1 else None)
            self.changed.emit()
            return e
        return self.on_gui(make)

    def close_terminal(self, chat, index):
        def close():
            grp = self._groups.get(chat) or []
            if not 0 <= index < len(grp):
                return False
            e = grp.pop(index)
            self._kill(e)
            if chat == self._chat:
                self._render()
            self.changed.emit()
            return True
        return self.on_gui(close)

    def renew(self, chat, only=None):
        def renew():
            grp = [e for e in self._groups.get(chat) or [] if only is None or e in only]
            for e in grp:
                try:
                    w = self._make(chat, e["w"].pty.where())
                except Exception as ex:
                    print(f"[TERMINAL] could not renew a terminal: {ex}", file=sys.stderr)
                    continue
                old = e["w"]
                self.stack.insertWidget(self.stack.indexOf(old), w)
                e["w"] = w
                try:
                    old.shutdown()
                except Exception:
                    pass
                self.stack.removeWidget(old)
                old.deleteLater()
            if chat == self._chat:
                self._render()
            self.changed.emit()
            return len(grp)
        return self.on_gui(renew)

    def drop_chat(self, chat):
        def drop():
            for e in self._groups.pop(chat, None) or []:
                self._kill(e)
            self._next.pop(chat, None)
            if chat == self._chat:
                self._render()
        self.on_gui(drop)

    def rename(self, chat, index, name):
        grp = self._groups.get(chat) or []
        name = str(name or "").strip()
        if not 0 <= index < len(grp):
            return False
        if name.lower() != grp[index]["name"].lower():
            grp[index]["name"] = self._unique(chat, name, skip=grp[index])
        if chat == self._chat:
            self.on_gui(self._render)
        self.changed.emit()
        return True

    def find(self, chat, which=None):
        grp = self._groups.get(chat) or []
        if which in (None, ""):
            return (0, grp[0]) if grp else (None, None)
        w = str(which).strip()
        for i, e in enumerate(grp):
            if e["name"] and e["name"].lower() == w.lower():
                return i, e
        if w.isdigit():
            for i, e in enumerate(grp):
                if e["n"] == int(w):
                    return i, e
        return None, None

    def _kill(self, e):
        try:
            e["w"].shutdown()
        except Exception:
            pass
        self.stack.removeWidget(e["w"])
        e["w"].deleteLater()

    def show_for(self, chat, title=""):
        self._chat, self._title = chat, title
        self.on_gui(self._render)

    def ensure_one(self):
        if self._chat is not None and not self._groups.get(self._chat):
            self.open_terminal(self._chat, focus=True)

    def _render(self, select=None):
        grp = self._groups.get(self._chat) or []
        cur = self.bar.currentIndex() if select is None else select
        self.bar.blockSignals(True)
        while self.bar.count():
            self.bar.removeTab(0)
        for i, e in enumerate(grp):
            self.bar.addTab(self.label(e, i))
            self.bar.setTabToolTip(i, self._L.get("tab_tip", ""))
            x = QToolButton()
            x.setText("×")
            x.setToolTip(self._L.get("close_tip", ""))
            x.setCursor(Qt.CursorShape.PointingHandCursor)
            if self._css.get("close"):
                x.setStyleSheet(self._css["close"])
            x.clicked.connect(lambda _=False, w=e["w"]: self._close_widget(w))
            self.bar.setTabButton(i, QTabBar.ButtonPosition.RightSide, x)
        self.bar.blockSignals(False)
        self.owner.setText(self._L.get("of", "{title}").format(title=self._title))
        if not grp:
            self._empty_text.setText(self._L.get("empty", "") + (
                "\n\n" + self._L.get("failed", "{error}").format(error=self.failed)
                if self.failed else ""))
            self.stack.setCurrentWidget(self._empty)
            return
        cur = min(max(cur, 0), len(grp) - 1)
        self.bar.setCurrentIndex(cur)
        self.stack.setCurrentWidget(grp[cur]["w"])

    def _close_widget(self, w):
        grp = self._groups.get(self._chat) or []
        for i, e in enumerate(grp):
            if e["w"] is w:
                self.close_terminal(self._chat, i)
                return

    def _close_current(self):
        i = self.bar.currentIndex()
        if i >= 0:
            self.close_terminal(self._chat, i)

    def _step(self, d):
        n = self.bar.count()
        if n:
            self.bar.setCurrentIndex((self.bar.currentIndex() + d) % n)

    def _menu(self, gpos, i):
        m = QMenu(self)
        a_new = m.addAction(self._L.get("menu_new", "New terminal"))
        a_ren = a_close = None
        if i >= 0:
            m.addSeparator()
            a_ren = m.addAction(self._L.get("rename", "Rename"))
            a_close = m.addAction(self._L.get("menu_close", "Close"))
        got = m.exec(gpos)
        if got is a_new:
            self.open_terminal(self._chat, focus=True)
        elif got is not None and got is a_ren:
            self._rename_at(i)
        elif got is not None and got is a_close:
            self.close_terminal(self._chat, i)

    def _on_current(self, i):
        grp = self._groups.get(self._chat) or []
        if 0 <= i < len(grp):
            self.stack.setCurrentWidget(grp[i]["w"])
            grp[i]["w"].setFocus()

    def _rename_at(self, i):
        grp = self._groups.get(self._chat) or []
        if not 0 <= i < len(grp):
            return
        name, ok = QInputDialog.getText(self, self._L.get("rename", ""),
                                        self._L.get("rename_prompt", ""),
                                        text=grp[i]["name"])
        if ok:
            self.rename(self._chat, i, name)

    def shutdown(self):
        for chat in list(self._groups):
            for e in self._groups.pop(chat) or []:
                try:
                    e["w"].shutdown()
                except Exception:
                    pass
