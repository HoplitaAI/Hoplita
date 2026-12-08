from PyQt6.QtCore import QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QVBoxLayout)

from hoplita_i18n import t

POLL_MS = 1500
CODE_PAGE = "https://platform.claude.com/oauth/code/callback"


class _Call(QThread):
    done = pyqtSignal(object)

    def __init__(self, url, body=None, timeout=30):
        super().__init__()
        self.url, self.body, self.timeout = url, body, timeout

    def run(self):
        try:
            import requests
            r = (requests.get(self.url, timeout=self.timeout) if self.body is None
                 else requests.post(self.url, json=self.body, timeout=self.timeout))
            self.done.emit(r.json())
        except Exception as e:
            self.done.emit({"ok": False, "error": str(e)})


class ClaudeSignInDialog(QDialog):
    _FIELD = ("QLineEdit, QComboBox { background:#070c0d; color:#e2e8f0; "
              "border:1px solid #1d2f36; border-radius:6px; padding:7px; }")

    def __init__(self, parent, mcp_url):
        super().__init__(parent)
        self.mcp = mcp_url.rstrip("/")
        self.signed_in = False
        self.account = ""
        self._calls = []
        self._waiting = False
        self.setWindowTitle(t("claude.sign_in_title"))
        self.setMinimumWidth(520)
        self.setStyleSheet("QDialog { background:#0e171a; } QLabel { color:#e2e8f0; } "
                           + self._FIELD)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        intro = QLabel(t("claude.sign_in_intro"))
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self.kind = QComboBox()
        self.kind.addItem(t("claude.sign_in_subscription"), False)
        self.kind.addItem(t("claude.sign_in_console"), True)
        lay.addWidget(self.kind)

        self.go = QPushButton(t("claude.sign_in_go"))
        self.go.clicked.connect(self._start)
        lay.addWidget(self.go)

        self.link = QLabel()
        self.link.setWordWrap(True)
        self.link.setOpenExternalLinks(True)
        self.link.hide()
        lay.addWidget(self.link)
        self.copy = QPushButton(t("claude.sign_in_copy"))
        self.copy.clicked.connect(self._copy_link)
        self.copy.hide()
        lay.addWidget(self.copy)
        self._url = ""

        self.code_row = QHBoxLayout()
        self.code = QLineEdit()
        self.code.setPlaceholderText(t("claude.sign_in_code_ph"))
        self.code.returnPressed.connect(self._send_code)
        self.send = QPushButton(t("claude.sign_in_code_send"))
        self.send.clicked.connect(self._send_code)
        self.code_row.addWidget(self.code, 1)
        self.code_row.addWidget(self.send)
        lay.addLayout(self.code_row)
        self.code.hide()
        self.send.hide()

        self.state = QLabel()
        self.state.setWordWrap(True)
        lay.addWidget(self.state)

        self.timer = QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self._poll)

    def _call(self, path, body, cb, timeout=30):
        c = _Call(self.mcp + path, body, timeout)
        c.done.connect(cb)
        c.finished.connect(lambda c=c: c in self._calls and self._calls.remove(c))
        self._calls.append(c)
        c.start()

    def _start(self):
        self.go.setEnabled(False)
        self.state.setText(t("claude.sign_in_opening"))
        self._call("/agent/engine/claude/login",
                   {"console": bool(self.kind.currentData())}, self._started, timeout=40)

    def _started(self, r):
        r = r if isinstance(r, dict) else {}
        if not r.get("ok"):
            self.go.setEnabled(True)
            self.state.setText(t("claude.sign_in_failed", e=str(r.get("error", "?"))[-400:]))
            return
        url = str(r.get("url", ""))
        self._url = url
        self.link.setText(t("claude.sign_in_link", url=url))
        self.link.show()
        self.copy.show()
        self.code.show()
        self.send.show()
        self.state.setText(t("claude.sign_in_waiting"))
        self._waiting = True
        self.timer.start()
        if url:
            self._browse(url)

    def _browse(self, url):
        from urllib.parse import parse_qs, urlparse
        from web_sign_in import WebSignIn
        back = urlparse((parse_qs(urlparse(url).query).get("redirect_uri") or
                         [CODE_PAGE])[0])

        def is_end(u):
            p = urlparse(u)
            return (p.scheme, p.hostname, p.path) == (back.scheme, back.hostname, back.path) \
                and "code" in parse_qs(p.query)
        dlg = WebSignIn(self, url, is_end, t("claude.sign_in_title"), {
            "where": t("claude.sign_in_browser"),
            "external": t("web.open_external"), "copy": t("web.copy_address"),
            "paste": t("web.paste_end"), "paste_go": t("web.paste_go"),
            "not_end": t("web.not_end")})
        if dlg.exec() and dlg.end_url:
            q = parse_qs(urlparse(dlg.end_url).query)
            code = q["code"][0] + (("#" + q["state"][0]) if q.get("state") else "")
            self.code.setText(code)
            self._send_code()

    def _copy_link(self):
        if self._url:
            QGuiApplication.clipboard().setText(self._url)
            self.copy.setText(t("claude.sign_in_copied"))

    def _send_code(self):
        code = self.code.text().strip()
        if not code:
            return
        self.send.setEnabled(False)
        self._call("/agent/engine/claude/login/code", {"code": code}, self._code_sent)

    def _code_sent(self, r):
        self.send.setEnabled(True)
        r = r if isinstance(r, dict) else {}
        if not r.get("ok"):
            self.state.setText(t("claude.sign_in_failed", e=str(r.get("error", "?"))))

    def _poll(self):
        self._call("/agent/engine/claude/login", None, self._polled)

    def _polled(self, r):
        r = r if isinstance(r, dict) else {}
        if r.get("waiting") or not self._waiting:
            return
        self.timer.stop()
        self._waiting = False
        if r.get("signed_in"):
            self.signed_in = True
            self.account = str(r.get("account", ""))
            self.state.setText(t("claude.sign_in_done", who=self.account or "Claude"))
            QTimer.singleShot(900, self.accept)
            return
        self.link.hide()
        self.copy.hide()
        self.code.hide()
        self.send.hide()
        self.go.setEnabled(True)
        self.state.setText(t("claude.sign_in_failed",
                             e=(str(r.get("output", "")).strip()[-400:] or "?")))

    def reject(self):
        if self._waiting:
            self.timer.stop()
            self._waiting = False
            self._call("/agent/engine/claude/login/cancel", {}, lambda _r: None)
        super().reject()
