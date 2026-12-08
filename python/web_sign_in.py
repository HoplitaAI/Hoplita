from PyQt6.QtCore import QUrl, Qt, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QVBoxLayout)

try:
    from PyQt6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile,
                                       QWebEngineUrlRequestInterceptor)
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    AVAILABLE = True
except Exception:
    AVAILABLE = False

_PROFILE = None


def _profile():
    global _PROFILE
    if _PROFILE is None:
        from PyQt6.QtCore import QCoreApplication
        _PROFILE = QWebEngineProfile("hoplita-sign-in", QCoreApplication.instance())
    return _PROFILE


if AVAILABLE:
    class _Catcher(QWebEngineUrlRequestInterceptor):

        def __init__(self, is_end, found):
            super().__init__()
            self._is_end, self._found = is_end, found

        def interceptRequest(self, info):
            url = info.requestUrl().toString()
            if self._is_end(url):
                info.block(True)
                self._found.emit(url)


class WebSignIn(QDialog):

    _found = pyqtSignal(str)

    def __init__(self, parent, url, is_end, title, labels):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(980, 760)
        self.end_url = ""
        self._url, self._is_end = url, is_end
        L = self._L = labels
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        top = QHBoxLayout()
        self.where = QLabel(L.get("where", ""))
        self.where.setWordWrap(True)
        top.addWidget(self.where, 1)
        ext = QPushButton(L.get("external", "Open in my browser"))
        ext.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self._url)))
        top.addWidget(ext)
        cp = QPushButton(L.get("copy", "Copy address"))
        cp.clicked.connect(lambda: QGuiApplication.clipboard().setText(self._url))
        top.addWidget(cp)
        lay.addLayout(top)
        self._found.connect(self._finish)
        if AVAILABLE:
            self.view = QWebEngineView(self)
            prof = _profile()
            self._catcher = _Catcher(is_end, self._found)
            prof.setUrlRequestInterceptor(self._catcher)
            self.view.setPage(QWebEnginePage(prof, self.view))
            self.view.urlChanged.connect(lambda u: self._seen(u.toString()))
            lay.addWidget(self.view, 1)
            self.view.load(QUrl(url))
        paste = QHBoxLayout()
        self.paste = QLineEdit()
        self.paste.setPlaceholderText(L.get("paste", ""))
        self.paste.returnPressed.connect(lambda: self._seen(self.paste.text().strip()))
        paste.addWidget(self.paste, 1)
        go = QPushButton(L.get("paste_go", "OK"))
        go.clicked.connect(lambda: self._seen(self.paste.text().strip()))
        paste.addWidget(go)
        lay.addLayout(paste)
        self.state = QLabel("")
        self.state.setWordWrap(True)
        lay.addWidget(self.state)

    def _seen(self, url):
        if url and self._is_end(url):
            self._finish(url)
        elif url and url == self.paste.text().strip():
            self.state.setText(self._L.get("not_end", ""))

    def _release(self):
        if not AVAILABLE or getattr(self, "view", None) is None:
            return
        try:
            _profile().setUrlRequestInterceptor(None)
            page = self.view.page()
            self.view.setPage(QWebEnginePage(self.view))
            from PyQt6 import sip
            sip.delete(page)
        except Exception:
            pass

    def _finish(self, url):
        if self.end_url:
            return
        self.end_url = url
        self._release()
        self.accept()

    def reject(self):
        self._release()
        super().reject()
