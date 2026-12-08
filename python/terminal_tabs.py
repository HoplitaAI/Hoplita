import sys
import threading
import traceback

from PyQt6.QtCore import Qt, QThread, QCoreApplication, pyqtSignal
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTabBar,
                             QStackedWidget, QPushButton, QLabel, QInputDialog,
                             QToolButton)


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
        self.bar.currentChanged.connect(self._on_current)
        self.bar.tabCloseRequested.connect(lambda i: self.close_terminal(self._chat, i))
        self.bar.tabBarDoubleClicked.connect(self._rename_at)
        hl.addWidget(self.bar, 1)
        self.add_btn = QPushButton("+")
        self.add_btn.setToolTip(self._L.get("new_tip", ""))
        self.add_btn.setFixedSize(28, 26)
        if css.get("button"):
            self.add_btn.setStyleSheet(css["button"])
        self.add_btn.clicked.connect(lambda: self.open_terminal(self._chat, focus=True))
        hl.addWidget(self.add_btn)
        lay.addWidget(head)
        self.stack = QStackedWidget()
        self._empty = QLabel(self._L.get("empty", ""))
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if css.get("label"):
            self._empty.setStyleSheet(css["label"])
        self.stack.addWidget(self._empty)
        lay.addWidget(self.stack, 1)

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

    def _unique(self, chat, name):
        taken = {e["name"].lower() for e in self._groups.get(chat) or []}
        if name and name.lower() not in taken:
            return name
        n = 1
        while str(n) in taken or (name and f"{name} {n}".lower() in taken):
            n += 1
        return f"{name} {n}" if name else str(n)

    def open_terminal(self, chat, name="", focus=False):
        def make():
            grp = self._groups.setdefault(chat, [])
            try:
                w = self._make()
            except Exception as ex:
                self.failed = f"{type(ex).__name__}: {ex}"
                print(f"[TERMINAL] could not open a terminal: {self.failed}\n"
                      f"{traceback.format_exc()}", file=sys.stderr)
                if chat == self._chat:
                    self._render()
                return None
            self.failed = ""
            e = {"name": self._unique(chat, str(name or "").strip()), "w": w}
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

    def drop_chat(self, chat):
        def drop():
            for e in self._groups.pop(chat, None) or []:
                self._kill(e)
            if chat == self._chat:
                self._render()
        self.on_gui(drop)

    def rename(self, chat, index, name):
        grp = self._groups.get(chat) or []
        name = str(name or "").strip()
        if not (0 <= index < len(grp)) or not name:
            return False
        if name.lower() != grp[index]["name"].lower():
            grp[index]["name"] = self._unique(chat, name)
        if chat == self._chat:
            self.on_gui(self._render)
        self.changed.emit()
        return True

    def find(self, chat, which=None):
        grp = self._groups.get(chat) or []
        if which in (None, ""):
            return (0, grp[0]) if grp else (None, None)
        w = str(which).strip()
        if w.isdigit() and 1 <= int(w) <= len(grp):
            return int(w) - 1, grp[int(w) - 1]
        for i, e in enumerate(grp):
            if e["name"].lower() == w.lower():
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
            self.bar.addTab(f"{i + 1} · {e['name']}" if e["name"] != str(i + 1) else e["name"])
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
            self._empty.setText(self._L.get("empty", "") + (
                "\n\n" + self._L.get("failed", "{error}").format(error=self.failed)
                if self.failed else ""))
            self._empty.setWordWrap(True)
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
