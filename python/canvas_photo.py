#!/usr/bin/env python3

from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtGui import QPixmap
from PyQt6.QtWebEngineWidgets import QWebEngineView

SIZE = (900, 570)
LOAD_MS = 6000
SETTLE_MS = 180

_COVER = """(function(){var n=0,s=document.createElement('style');s.setAttribute('data-photo','1');
s.textContent='::-webkit-scrollbar{display:none!important}';document.head.appendChild(s);for(const c of document.querySelectorAll('canvas')){try{
const r=c.getBoundingClientRect();if(!r.width||!r.height)continue;const i=new Image();
i.src=c.toDataURL('image/png');i.setAttribute('data-photo','1');
i.style.cssText='position:fixed;margin:0;padding:0;border:0;max-width:none;z-index:2147483000;left:'+r.left+'px;top:'
+r.top+'px;width:'+r.width+'px;height:'+r.height+'px';document.body.appendChild(i);n++}catch(e){}}return n})()"""
_UNCOVER = "document.querySelectorAll('[data-photo]').forEach(e=>e.remove())"


class Camera(QObject):

    def __init__(self, dashboard):
        super().__init__(dashboard)
        self.dash, self.view, self.job, self.busy = dashboard, None, None, False

    def take(self, key, done):
        self.job = (key, done)
        if not self.busy:
            self._next()

    def _next(self):
        if self.job is None:
            return
        (key, done), self.job = self.job, None
        d = self.dash
        if key not in d._pages and key not in d._frozen or d.view.isVisible() and key == d._shown:
            done(d.view.grab() if key in d._pages else QPixmap())
            self._next()
            return
        self.busy = True
        made_now = key not in d._pages
        page = d._page(key)
        if self.view is None:
            self.view = QWebEngineView()
            self.view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            self.view.resize(*SIZE)
        self.view.setPage(page)
        self.view.show()

        def back(pix):
            self.busy = False
            if d._pages.get(key) is page:
                page.runJavaScript(_UNCOVER)
                if d._shown == key and d.view.page() is not page:
                    d.view.setPage(page)
            self.view.hide()
            done(pix)
            self._next()

        def shoot(_n=None):
            QTimer.singleShot(SETTLE_MS, lambda: back(self.view.grab() if self.view.page() is page else QPixmap()))

        def ready(_ok=True, once=[False]):
            if once[0]:
                return
            once[0] = True
            QTimer.singleShot(SETTLE_MS, lambda: page.runJavaScript(_COVER, shoot))
        if made_now:
            page.loadFinished.connect(ready)
            QTimer.singleShot(LOAD_MS, ready)
        else:
            ready()
