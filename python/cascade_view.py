import json
import os

from PyQt6.QtCore import Qt, QTimer, QUrl
from PyQt6.QtWidgets import QVBoxLayout, QWidget
from PyQt6.QtWebEngineWidgets import QWebEngineView

from machine_view import Machine

_PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "cascade_view", "index.html")

_KEYS = {"duration": "cv.duration", "rounds": "cv.rounds", "tools": "cv.tools",
         "agents": "cv.agents", "failed": "cv.failed", "log": "cv.log",
         "live": "cv.live", "done": "cv.done", "running": "cv.running",
         "lane_turn": "cv.lane_turn", "lane_agents": "cv.lane_agents",
         "lane_tools": "cv.lane_tools", "lane_results": "cv.lane_results",
         "lg_model": "cv.lg_model", "lg_agent": "cv.lg_agent",
         "ev_model": "cv.ev_model", "ev_call": "cv.ev_call", "ev_ok": "cv.ev_ok",
         "empty": "cv.empty", "fam_read": "cv.fam_read", "fam_run": "cv.fam_run",
         "fam_web": "cv.fam_web", "fam_write": "cv.fam_write",
         "fam_memory": "cv.fam_memory", "fam_canvas": "cv.fam_canvas",
         "fam_plan": "cv.fam_plan", "fam_other": "cv.fam_other",
         "turns": "cv.turns", "tokens": "cv.tokens", "cache": "cv.cache",
         "last_turn": "cv.last_turn", "lane_turns": "cv.lane_turns",
         "lane_model": "cv.lane_model", "highlights": "cv.highlights",
         "detail": "cv.detail", "empty_title": "cv.empty_title",
         "idle": "cv.idle", "replay": "cv.replay", "ok_n": "cv.ok_n",
         "failed_one": "cv.failed_one", "agent": "cv.agent", "seat": "cv.seat",
         "highlights_sub": "cv.highlights_sub", "no_highlights": "cv.no_highlights",
         "pick": "cv.pick", "k_turn": "cv.k_turn", "k_model": "cv.k_model",
         "k_call": "cv.k_call", "k_ok": "cv.k_ok", "d_what": "cv.d_what",
         "d_when": "cv.d_when", "d_took": "cv.d_took", "d_end": "cv.d_end",
         "turn_n": "cv.turn_n", "whole_session": "cv.whole_session", "d_rounds": "cv.d_rounds", "cached_w": "cv.cached_w", "untitled": "cv.untitled",
         "c_tokens": "cv.c_tokens", "c_speed": "cv.c_speed", "c_context": "cv.c_context",
         "c_tools": "cv.c_tools", "k_cached": "cv.k_cached", "k_new": "cv.k_new",
         "k_out": "cv.k_out", "k_in": "cv.k_in", "k_prompt": "cv.k_prompt",
         "k_hit": "cv.k_hit", "k_avg": "cv.k_avg", "k_max": "cv.k_max",
         "k_reading": "cv.k_reading", "k_writing": "cv.k_writing",
         "k_kinds": "cv.k_kinds", "k_of_window": "cv.k_of_window"}


def labels(t):
    out = {}
    for name, key in _KEYS.items():
        try:
            out[name] = t(key)
        except Exception:
            out[name] = ""
    return out


def snapshot(m, title=""):
    return {"alive": bool(m.alive), "model": m.model, "title": title,
            "log": list(m.log)}


class CascadeView(QWidget):

    def __init__(self, parent=None):
        if not os.path.isfile(_PAGE):
            raise FileNotFoundError(_PAGE)
        super().__init__(parent)
        self.setObjectName("machineView")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = QWebEngineView()
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.view.page().setBackgroundColor(Qt.GlobalColor.transparent)
        lay.addWidget(self.view)
        self._m = Machine()
        self._title = ""
        self._ready = False
        self._labels = None
        self._dirty = False
        self._throttle = QTimer(self)
        self._still = False
        self._throttle.setSingleShot(True)
        self._throttle.setInterval(150)
        self._throttle.timeout.connect(self._flush)
        self.view.loadFinished.connect(self._on_loaded)
        self.view.load(QUrl.fromLocalFile(_PAGE))

    def set_labels(self, lab):
        self._labels = json.dumps(lab, ensure_ascii=False)
        if self._ready:
            self.view.page().runJavaScript("cvLabels(" + json.dumps(self._labels) + ");")

    def set_effects(self, on):
        self._still = not on
        if self._ready:
            self.view.page().runJavaScript(f"cvStill({json.dumps(self._still)});")

    def _on_loaded(self, ok):
        self._ready = bool(ok)
        if self._still:
            self.view.page().runJavaScript("cvStill(true);")
        if self._labels is not None:
            self.view.page().runJavaScript("cvLabels(" + json.dumps(self._labels) + ");")
        self._flush()

    def set_machine(self, m):
        self._m = m
        self.poke()

    def set_title(self, title):
        self._title = str(title or "")
        self.poke()

    def machine(self):
        return self._m

    def poke(self):
        if not self._throttle.isActive():
            self._throttle.start()

    def _flush(self):
        if not self._ready:
            return
        self.view.page().runJavaScript(
            "cvState(" + json.dumps(json.dumps(snapshot(self._m, self._title), ensure_ascii=False)) + ");")

    def sizeHint(self):
        from PyQt6.QtCore import QSize
        return QSize(760, 560)
