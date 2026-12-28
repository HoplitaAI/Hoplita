#!/usr/bin/env python3

import json
import os
import sys

from PyQt6.QtCore import QSettings, Qt, QUrl, pyqtSignal
from PyQt6.QtWebEngineCore import QWebEnginePage
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import QVBoxLayout, QWidget

import agent_cases
import living
from hoplita_i18n import t
from outcome_card import left_lines, plain, short

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "camp_view", "index.html")
MAX_AGENTS = 100
TRAVELS = ("told", "asked", "answered", "failed")
HERE = "here"
OLD = "#8fa3a6"


class _Page(QWebEnginePage):
    def __init__(self, owner):
        super().__init__(owner)
        self._owner = owner

    def javaScriptConsoleMessage(self, level, message, line, source):
        if message.startswith("camp:"):
            self._owner.heard(*json.loads(message[5:]))
        elif level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            print(f"[CAMP] {message} ({source.rsplit('/', 1)[-1]}:{line})", file=sys.stderr)

    def acceptNavigationRequest(self, url, _kind, _main):
        return url.isLocalFile()


class _Whole(QWidget):
    left = pyqtSignal()

    def __init__(self):
        super().__init__(None, Qt.WindowType.Window)
        self.setStyleSheet("background:#04070b;")
        QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape:
            self.close()

    def closeEvent(self, ev):
        self.left.emit()
        super().closeEvent(ev)


class CampView(QWidget):
    picked = pyqtSignal(str)
    opened = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(260)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.view = QWebEngineView()
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.view.setPage(_Page(self))
        self.view.page().setBackgroundColor(Qt.GlobalColor.black)
        box.addWidget(self.view)
        self._ready, self._waiting = False, []
        self._agents, self._sent, self._case = [], None, None
        self._whole, self._extra = None, ()
        self.view.load(QUrl.fromLocalFile(PAGE))

    def _call(self, name, *args):
        line = f"{name}({', '.join(json.dumps(a, ensure_ascii=False) for a in args)});"
        if self._ready:
            self.view.page().runJavaScript(line)
        else:
            self._waiting.append(line)

    def heard(self, what, v):
        if what == "ready":
            self._ready = True
            keys = ("follow", "full", "leave", "all", "stop", "again")
            here = os.path.dirname(os.path.abspath(__file__))
            beside = os.path.join(here, "hoplita.png")
            pts, colours = living.shape(beside if os.path.isfile(beside) else os.path.join(here, "..", "hoplita.png"), 64)
            self._call("campLabels", dict({k: t("camp." + k) for k in keys}, offline=t("fed.offline")),
                       [[round(x, 3), round(y, 3), *colours[c].getRgb()[:3]] for x, y, _z, c in pts],
                       QSettings("hoplita", "hoplita").value("camp_follow", "1") != "0")
            self._call("campStill", not living.ENABLED)
            waiting, self._waiting = self._waiting, []
            for line in waiting:
                self.view.page().runJavaScript(line)
        elif what == "blind":
            self._waiting = []
            self.view.page().runJavaScript(f"campBlind({json.dumps(t('camp.blind'))});")
        elif what == "pick":
            self.picked.emit(v)
        elif what == "open":
            conv = next((a["conv"] for a in self._agents if a["id"] == v), "")
            if conv:
                self.fill(False)
                self.opened.emit(conv)
        elif what == "follow":
            QSettings("hoplita", "hoplita").setValue("camp_follow", "1" if v else "0")
        elif what == "full":
            self.fill(bool(v))

    def showEvent(self, ev):
        super().showEvent(ev)
        self._call("campStill", not living.ENABLED)
        self._call("campShow", True)

    def hideEvent(self, ev):
        super().hideEvent(ev)
        if self._whole is None:
            self._call("campShow", False)

    def fill(self, on):
        if on == (self._whole is not None):
            return
        if on:
            self._whole = _Whole()
            self._whole.left.connect(lambda: self.fill(False))
            self._whole.layout().addWidget(self.view)
            screen = self.screen()
            if screen is not None:
                self._whole.setGeometry(screen.geometry())
            self._whole.showFullScreen()
            self.view.setFocus()
        else:
            whole, self._whole = self._whole, None
            self.layout().addWidget(self.view)
            whole.hide()
            whole.deleteLater()
        self.view.show()
        self._call("campFull", on)
        self._call("campShow", True)

    def show_agents(self, agents):
        first = sorted(agents, key=lambda a: (not a["live"], a.get("kind") != "far", -(a.get("t0") or 0)))
        self._agents = first[:MAX_AGENTS]
        self._tell()

    def _tell(self):
        out, ids = [], {a["id"] for a in self._agents}
        for a in self._agents:
            far = a.get("kind") == "far"
            parent = a.get("parent") or ""
            if parent not in ids:
                parent = ""
            out.append({"key": a["key"], "id": a["id"], "name": short(a["title"], 60) or t("sib.untitled"),
                        "camp": a["key"] if far else HERE, "where": short(a["title"], 40) if far else t("camp.here"),
                        "on": bool(a.get("online")) if far else True, "live": a["live"], "kind": a.get("kind") or "",
                        "parent": parent, "tint": a["tint"]})
        out += self._extra
        now = json.dumps([out, bool(self._agents)])
        if now != self._sent:
            self._sent = now
            self._call("campTell", out, t("camp.here"), "" if self._agents else t("sib.empty"))

    def pick(self, i):
        self._call("campPick", i or "")

    def _leg(self, s):
        return {"a": agent_cases.place(s, "w"), "b": agent_cases.place(s, "o"), "kind": s["kind"], "n": s["n"],
                "head": t("sib.does_" + s["kind"], a=short(s.get("title"), 40) or t("sib.untitled"),
                          b=short(s.get("other_title"), 40) or t("sib.untitled")),
                "text": short(plain(s.get("text") or ""), 240)}

    def errand(self, s):
        self._call("campErrand", self._leg(s))

    def play(self, case, steps=None):
        legs = [self._leg(s) for s in steps or case["steps"] if s["kind"] in TRAVELS and s.get("other")]
        known = {a["key"] for a in self._agents}
        names = dict(zip(case["keys"], case["names"]))
        self._extra = [
            {"key": k, "id": "", "name": short(names.get(k), 60), "camp": k if k.startswith("far:") else HERE,
             "where": short(names.get(k), 40) if k.startswith("far:") else t("camp.here"), "on": True, "live": False,
             "kind": "far" if k.startswith("far:") else "", "parent": "", "tint": OLD}
            for k in dict.fromkeys(x for g in legs for x in (g["a"], g["b"])) if k not in known]
        self._tell()
        end = case.get("end")
        self._call("campPlay", {"legs": legs, "whole": not steps, "end": end and {
            "title": short(case["title"], 160), "said": short(plain(end.get("text") or ""), 320),
            "check": t("out.to_check"), "left": left_lines(end.get("left") or {})}})

    def stop(self):
        self._extra = ()
        self._call("campStop")
        self._tell()
