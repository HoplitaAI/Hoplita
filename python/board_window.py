import sys

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QApplication, QVBoxLayout, QWidget


class BoardWindow(QWidget):

    def __init__(self, url, title):
        mac = sys.platform == "darwin"
        super().__init__(None, Qt.WindowType.Tool if mac else Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        if mac:
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle(title)
        self.setStyleSheet("QWidget { background:#070d0e; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        from whiteboard_widget import WhiteboardWidget
        self.board = WhiteboardWidget(url)
        lay.addWidget(self.board)
        QShortcut(QKeySequence.StandardKey.Close, self, activated=self.close)
        scr = QApplication.primaryScreen()
        if scr:
            a = scr.availableGeometry()
            w, h = min(1500, int(a.width() * .86)), min(980, int(a.height() * .86))
            self.setGeometry(QRect(a.center().x() - w // 2, a.center().y() - h // 2, w, h))

    def come(self):
        self.show()
        if sys.platform == "darwin":
            import mac_dialogs
            mac_dialogs.panel_in_front(self)
        else:
            self.raise_()
            self.activateWindow()
        self.board.view.setFocus()


class Boards:

    def __init__(self, win, t):
        self.win, self.t, self.window = win, t, None
        import global_key
        self.key = global_key.make(self.call, "board", t("tray.board"))
        self.listen()

    def listen(self):
        import global_key
        global_key.take(self.key, (self.win.config.get("APP", "board_key", fallback="") or "").strip(), "board_key")

    def call(self):
        if self.window is not None:
            self.window.close()
            return
        win = self.win
        url, root = win._wb_url(), (win._code_project or "").rstrip("/\\")
        shown = getattr(win, "_wb_shown_id", "") if root and root == getattr(win, "_wb_root_shown", None) else ""
        if root:
            self._open(url, root, shown)
            return
        import requests

        def ask():
            try:
                got = requests.get(f"{url}/wb/api/list", timeout=10).json()
            except Exception:
                return "", ""
            own = [w for w in got if isinstance(w, dict) and w.get("repositoryPath")] if isinstance(got, list) else []
            last = max(own, key=lambda w: w.get("lastEditAt") or w.get("createdAt") or "", default=None)
            return (last["repositoryPath"], last["id"]) if last else ("", "")
        win._bg(ask, lambda r: self._open(url, *(r or ("", ""))))

    def _open(self, url, root, wid):
        if self.window is not None:
            return
        import os
        name = os.path.basename(root)
        w = self.window = BoardWindow(url, self.t("board.title", project=name) if name else self.t("code.wb_title"))
        w.destroyed.connect(self._gone)
        w.board.host_request.connect(self._host)
        w.board.show_whiteboard(wid or None, root)
        w.come()

    def _gone(self, *_a):
        self.window = None

    def _host(self, action, q):
        if action == "open":
            self.win._come_forward()
        self.win._on_wb_host(action, q)
