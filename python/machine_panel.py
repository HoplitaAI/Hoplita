import json
import os
import time

from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtWidgets import QVBoxLayout, QWidget
from PyQt6.QtWebEngineWidgets import QWebEngineView

_PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     "machine_panel", "index.html")

_KEYS = {"turn": "mp.turn", "decode": "mp.decode", "prefill": "mp.prefill", "outside": "mp.outside", "context": "mp.context", "cache": "mp.cache",
         "table": "mp.table", "tools": "mp.tools",
         "no_tools": "mp.no_tools", "idle": "mp.idle", "working": "mp.working", "preparing": "mp.preparing",
         "st_answering": "mp.st_answering", "st_said": "mp.st_said",
         "st_waiting": "mp.st_waiting"}


TOOLS_KEPT = 300


def labels(t):
    out = {}
    for name, key in _KEYS.items():
        try:
            out[name] = t(key)
        except Exception:
            out[name] = ""
    return out


def fresh_state():
    return {"running": False, "t0": 0, "last_s": 0, "tps": 0, "spark": [],
            "llm_s": 0.0, "prefill_n": 0, "prefill_s": 0.0, "outside_s": None,
            "now": "", "prompt": 0, "limit": 0, "cached": None,
            "seats": [], "tools": [], "ntools": 0}


def fresh_turn(t0):
    return dict(running=True, t0=t0, now="", tools=[], ntools=0,
                llm_s=0.0, prefill_n=0, prefill_s=0.0, outside_s=None,
                prefill_approx=False, out_n=0, decode_n=0, decode_s=0.0)


def apply_event(st, ev, now=None):
    now = now or time.time()
    et = ev.get("event")
    if et == "asked":
        st.update(fresh_turn(now), asked=True, now="@preparing")
    elif et == "turn_start":
        t0 = st.get("t0") if st.get("asked") and st.get("running") else now
        st.update(fresh_turn(t0), asked=False)
    elif et == "llm_call":
        st["now"] = str(ev.get("model") or "").rsplit("/", 1)[-1]
    elif et == "tokens":
        if ev.get("prompt_tokens"):
            st["prompt"], st["prompt_est"] = int(ev["prompt_tokens"]), False
        if int(ev.get("context_limit") or 0) > 0:
            st["limit"] = int(ev["context_limit"])
        if ev.get("cached_tokens") is not None:
            st["cached"] = int(ev["cached_tokens"])
        ct, d = ev.get("completion_tokens"), ev.get("duration_s")
        dn, ds = ev.get("decode_tokens"), ev.get("decode_s")
        if d:
            st["llm_s"] = float(st.get("llm_s") or 0) + float(d)
        if ev.get("prefill_s") is not None:
            st["prefill_approx"] = bool(st.get("prefill_approx")) or ev.get("timing") == "client"
            st["prefill_n"] = int(st.get("prefill_n") or 0) + int(ev.get("prefill_tokens") or 0)
            st["prefill_s"] = float(st.get("prefill_s") or 0) + float(ev["prefill_s"])
        if dn and ds:
            st["decode_n"] = int(st.get("decode_n") or 0) + int(dn)
            st["decode_s"] = float(st.get("decode_s") or 0) + float(ds)
        if ct:
            st["out_n"] = int(st.get("out_n") or 0) + int(ct)
            waited = now - (st.get("t0") or now)
            if waited > 0:
                st["tps"] = round(st["out_n"] / waited, 1)
            if d:
                st["spark"] = (st.get("spark") or [])[-35:] + [
                    round(float(ct) / max(float(d), 0.05), 1)]
    elif et == "compacted":
        st["prompt"], st["prompt_est"] = int(ev.get("tokens_after") or 0), True
        st["cached"] = None
    elif et in ("tool_call", "client_tool_call"):
        st["ntools"] = int(st.get("ntools") or 0) + 1
        name = str(ev.get("tool") or "?")
        arg = str(ev.get("args_preview") or ev.get("args") or "")[:80]
        st["tools"] = (st.get("tools") or [])[-(TOOLS_KEPT - 1):] + [
            {"t": "", "at": now, "name": name, "arg": arg}]
        st["now"] = f"{name} {arg}".strip()[:90]
    elif et == "tool_result":
        for x in st.get("tools") or []:
            if not x.get("t") and x.get("name") == str(ev.get("tool") or "?"):
                x["t"] = f"{max(0.0, now - (x.get('at') or now)):.1f}s"
                break
    elif et == "council":
        c = ev.get("council") or {}
        m = c.get("member")
        if c.get("type") == "speak_start" and m:
            for s in st.get("seats") or []:
                if s.get("alias") == m:
                    s["state"] = "answering"
            st["now"] = f"{m} · {c.get('phase', '')}"
        elif c.get("type") in ("speak_done", "speak_failed") and m:
            for s in st.get("seats") or []:
                if s.get("alias") == m:
                    s["state"] = "said"
    elif et in ("reply", "error", "cancelled"):
        st["running"] = st["asked"] = False
        for x in st.get("tools") or []:
            x["t"] = x.get("t") or f"{max(0.0, now - (x.get('at') or now)):.1f}s"
        st["last_s"] = round(now - (st.get("t0") or now), 1)
        if st.get("llm_s"):
            st["outside_s"] = round(max(0.0, st["last_s"] - float(st["llm_s"])), 1)
        if st.get("out_n") and st["last_s"] > 0:
            st["tps"] = round(st["out_n"] / st["last_s"], 1)
        st["now"] = ""
        for s in st.get("seats") or []:
            if s.get("state") == "answering":
                s["state"] = "said"
    return st


class MachinePanel(QWidget):
    _state_sig = pyqtSignal(str)

    def __init__(self, parent=None):
        if not os.path.isfile(_PAGE):
            raise FileNotFoundError(_PAGE)
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = QWebEngineView()
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.view.page().setBackgroundColor(Qt.GlobalColor.transparent)
        lay.addWidget(self.view, 1)
        self.perch = None
        self._ready = False
        self._labels = None
        self._state = None
        self._pending = None
        self._throttle = QTimer(self)
        self._throttle.setSingleShot(True)
        self._throttle.setInterval(120)
        self._throttle.timeout.connect(self._flush)
        self._state_sig.connect(self._queue)
        self.view.loadFinished.connect(self._on_loaded)
        self.view.load(QUrl.fromLocalFile(_PAGE))

    PERCH_ROOM = 520

    def set_perch(self, perch):
        old, self.perch = self.perch, perch
        if old is not None:
            old.hide()
            old.deleteLater()
        if perch is not None:
            self.layout().addWidget(perch)
            perch.setVisible(self.height() >= self.PERCH_ROOM)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.perch is not None:
            self.perch.setVisible(self.height() >= self.PERCH_ROOM)

    def _js(self, code):
        if self._ready:
            self.view.page().runJavaScript(code)

    def _on_loaded(self, ok):
        self._ready = bool(ok)
        if self._labels is not None:
            self._js("mpLabels(" + json.dumps(self._labels) + ");")
        if self._state is not None:
            self._js("mpState(" + json.dumps(self._state) + ");")

    def set_labels(self, lab):
        self._labels = json.dumps(lab, ensure_ascii=False)
        self._js("mpLabels(" + json.dumps(self._labels) + ");")

    def show_state(self, st):
        self._state_sig.emit(json.dumps(st, ensure_ascii=False))

    def _queue(self, payload):
        self._pending = payload
        if not self._throttle.isActive():
            self._throttle.start()

    def _flush(self):
        if self._pending is None:
            return
        self._state = self._pending
        self._pending = None
        self._js("mpState(" + json.dumps(self._state) + ");")
