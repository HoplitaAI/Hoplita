import datetime as dt
import time

import requests
from PyQt6.QtCore import QObject, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget

import kit
from hoplita_background import EVENT_PREFIX as BG_EVENT_PREFIX
from hoplita_i18n import t

HOURS = (("1d", 24), ("1w", 168), ("1m", 720), ("0", 0))
TOKENS = (("0", 0), ("1M", 1_000_000), ("5M", 5_000_000), ("20M", 20_000_000))
SHOWN = 400


def span(secs):
    m = max(0, int(secs)) // 60
    d, h, m = m // 1440, m % 1440 // 60, m % 60
    return t("talk.t_dh", d=d, h=h) if d else t("talk.t_hm", h=h, m=m) if h else t("talk.t_m", m=m)


def moment(at):
    d = dt.datetime.fromtimestamp(at)
    return d.strftime("%H:%M" if d.date() == dt.date.today() else "%d/%m %H:%M")


def told(k, running, now=None):
    now, st = now or time.time(), k["state"]
    if st == "on":
        parts = [t("talk.n_stretch", n=max(1, k["stretch"])), span(now - k["since"])]
        if k["until"]:
            parts.append(t("talk.until", at=moment(k["until"])))
        if k["errors"]:
            return kit.AMBER, t("talk.s_retry", at=moment(k["next_at"])), k["why"]
        if not running and k["next_at"] > now:
            return kit.ACC, t("talk.s_waits", at=moment(k["next_at"])), " · ".join(parts)
        return kit.ACC, t("talk.s_on"), " · ".join(parts)
    if st == "asks":
        return kit.AMBER, t("talk.s_asks"), t("talk.s_asks_how")
    if st == "done":
        return kit.GREEN, t("talk.s_done"), k["text"]
    if st == "spent":
        return kit.AMBER, t("talk.s_spent_" + (k["why"] or "time")), k["text"]
    return kit.INK2, t("talk.s_stopped"), k["text"]


class _Dot(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(10, 10)
        self.colour = kit.INK2

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.colour))
        p.drawEllipse(QRectF(1, 1, 8, 8))
        p.end()


class TalkBar(QFrame):
    def __init__(self, talks):
        super().__init__()
        self.talks, self.peer = talks, ""
        self.setObjectName("talkBar")
        self.setStyleSheet(f"#talkBar {{ background:{kit.PANEL}; border:none; border-top:1px solid {kit.LINE}; }}")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 8, 12, 8)
        v.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.dot = _Dot()
        row.addWidget(self.dot)
        self.state = kit.label("", 13, kit.INK, 600)
        row.addWidget(self.state)
        self.rest = kit.Elided()
        self.rest.setStyleSheet(f"QLabel {{ color:{kit.INK2}; font-size:13px; background:transparent; border:none; }}")
        self.rest.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.rest, 1)
        self.b_keep = kit.button(t("talk.keep"), "plain", px=30, tip=t("talk.keep_tip"), slot=self.ask)
        self.b_stop = kit.button(t("talk.stop"), "danger", px=30, slot=lambda: self.talks.stop(self.peer))
        row.addWidget(self.b_keep)
        row.addWidget(self.b_stop)
        v.addLayout(row)
        self.form = QWidget()
        self.form.setObjectName("talkForm")
        self.form.setStyleSheet("#talkForm { background:transparent; }")
        f = QVBoxLayout(self.form)
        f.setContentsMargins(0, 0, 0, 4)
        f.setSpacing(10)
        self.what = QPlainTextEdit()
        self.what.setPlaceholderText(t("talk.what_ph"))
        self.what.setTabChangesFocus(True)
        self.what.setFixedHeight(86)
        self.what.setStyleSheet(
            f"QPlainTextEdit {{ background:{kit.BG}; color:{kit.TEXT}; border:1px solid {kit.LINE3}; "
            f"border-radius:8px; padding:8px 10px; font-size:14px; }} QPlainTextEdit:focus {{ border-color:{kit.ACC}; }}")
        self.what.textChanged.connect(lambda: self.b_go.setEnabled(bool(self.what.toPlainText().strip())))
        f.addWidget(self.what)
        self.hours = kit.Choice([k for k, _v in HOURS], {k: t("talk.h_" + k) for k, _v in HOURS})
        self.hours.setCurrentText("1w")
        self.tokens = kit.Choice([k for k, _v in TOKENS], {"0": t("talk.tk_0")})
        self.tokens.setCurrentText("0")
        for words, w in ((t("talk.how_long"), self.hours), (t("talk.how_much"), self.tokens)):
            line = QHBoxLayout()
            line.setSpacing(12)
            lb = kit.label(words, 13, kit.INK2)
            lb.setMinimumWidth(130)
            line.addWidget(lb)
            line.addWidget(w)
            line.addStretch(1)
            f.addLayout(line)
        end = QHBoxLayout()
        end.addWidget(kit.label(t("talk.how_it_works"), 12, kit.INK2, wrap=True), 1)
        end.addWidget(kit.button(t("talk.cancel"), "quiet", slot=self._cancel))
        self.b_go = kit.button(t("talk.start"), "accent", slot=self._go)
        self.b_go.setEnabled(False)
        end.addWidget(self.b_go)
        f.addLayout(end)
        v.addWidget(self.form)
        self.form.hide()
        self.hide()
        self._clock = QTimer(self)
        self._clock.setInterval(20_000)
        self._clock.timeout.connect(self.paint)

    def show_for(self, peer):
        if peer != self.peer:
            self.form.hide()
            self.what.clear()
        self.peer = peer
        self.setVisible(bool(peer))
        self._clock.start() if peer else self._clock.stop()
        self.paint()

    def paint(self):
        v = self.talks.views.get(self.peer)
        if not self.peer or v is None:
            return
        k, running = v.get("keep"), v.get("running")
        at_work = bool(k and k["state"] == "on")
        if k:
            colour, state, rest = told(k, running)
        else:
            colour, state, rest = kit.GREEN, t("talk.s_there", peer=self.peer), t("talk.s_there_how")
        self.dot.colour = colour
        self.dot.update()
        self.state.setText(state)
        self.rest.setText(" ".join(rest.split()))
        self.rest.setToolTip(k["text"] if k else "")
        self.b_stop.setVisible(bool(not running and (at_work or (k and k["state"] == "asks"))))
        self.b_keep.setVisible(not at_work and not (k and k["state"] == "asks"))

    def ask(self):
        if self.form.isVisible():
            self._cancel()
            return
        entry = self.talks.win.entry
        if not self.what.toPlainText().strip() and entry.toPlainText().strip():
            self.what.setPlainText(entry.toPlainText().strip())
            entry.clear()
        self.form.show()
        self.what.setFocus()

    def _cancel(self):
        entry, text = self.talks.win.entry, self.what.toPlainText().strip()
        self.form.hide()
        if text and not entry.toPlainText().strip():
            entry.setPlainText(text)
            self.what.clear()
        entry.setFocus()

    def _go(self):
        text = self.what.toPlainText().strip()
        if text:
            self.b_go.setEnabled(False)
            self.talks.keep(self.peer, text, dict(HOURS)[self.hours.currentText()], dict(TOKENS)[self.tokens.currentText()])

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key.Key_Escape and self.form.isVisible():
            self._cancel()
        else:
            super().keyPressEvent(ev)


class Talks(QObject):

    def __init__(self, win):
        super().__init__(win)
        self.win, self.views, self._online = win, {}, None
        self._page = {}
        self.bar = TalkBar(self)

    def _post(self, what, body, done=None):
        def work():
            try:
                r = requests.post(f"{self.win._mcp_url}/agent/talk/{what}", json=body, timeout=100)
                return r.json() if r.status_code == 200 else {"error": f"HTTP {r.status_code}"}
            except Exception as e:
                return {"error": str(e)}
        self.win._bg(work, done or (lambda _r: None))

    def scan(self, peer=""):
        self._post("scan", {"peer": peer})

    def children(self, rows):
        now = {str(c.get("handle")) for c in rows or [] if c.get("online")}
        back = now - (self._online if self._online is not None else now)
        self._online = now
        for peer in back:
            self.scan(peer)

    def on_event(self, peer, ev):
        win, tid = self.win, f"green:{peer}"
        v = ev.get("talk") or {"running": None, "keep": None, "n": 0}
        was = ((self.views.get(peer) or {}).get("keep") or {}).get("state")
        self.views[peer] = v
        if ev["event"] == "talk_open":
            fresh = win._tab_by_id(tid) is None
            win._sessions_closed.discard(tid)
            win._ensure_green_tab(peer)
            ns = {n["n"] for n in ev.get("news") or []}
            if fresh:
                self._page.pop(peer, None)
            if fresh or ns:
                self._bring(peer, tid, ev.get("uuid") or "", None if fresh else ns)
            win.away.add([self._row(tid, peer, n) for n in ev.get("news") or []][-1:])
        st = (v.get("keep") or {}).get("state")
        if st != was and st in ("asks", "done", "spent") and ev["event"] == "talk_state":
            last = v.get("last") or {}
            win.away.add([self._row(tid, peer, dict(last, end_at=time.time()), waits=st == "asks")])
        if v.get("canvas") and win._tab_by_id(tid) is not None \
                and self._page.get(peer, ("", 0)) != (v.get("conv"), v["canvas"]):
            self.canvas(peer, tid, v.get("conv") or "")
        self.refresh()

    def may_paint(self, peer, tid, ev):
        conv, v = self._page.get(peer, ("", 0))
        if conv == ev["conv"] and v >= ev["v"]:
            return False
        if ev.get("append") and ev["v"] != (v if conv == ev["conv"] else 0) + 1:
            self.canvas(peer, tid, ev["conv"])
            return False
        self._page[peer] = (ev["conv"], ev["v"])
        return True

    def canvas(self, peer, tid, conv):
        def done(r):
            now = self._page.get(peer, ("", 0))
            if r.get("html") and self.win._tab_by_id(tid) is not None and (now[0] != conv or now[1] < r["v"]):
                self._page[peer] = (conv, r["v"])
                self.win._render_canvas_html(r["html"], origin=tid)
        if conv:
            self._post("canvas", {"peer": peer, "conv": conv}, done)

    @staticmethod
    def _row(tid, peer, n, waits=False):
        return {"kind": "waits" if waits else "done" if n.get("end") == "reply" else "failed",
                "title": f"🟢 {peer}", "said": (t("talk.on_canvas") + " " if n.get("canvas") else "") + " ".join(str(n.get("said") or "").split())[:400],
                "at": n.get("end_at") or time.time(), "go": ("tab", tid)}

    def _bring(self, peer, tid, uuid, only):
        win = self.win

        def done(res):
            sess = (res or {}).get("session") if isinstance(res, dict) else None
            if sess and win._tab_by_id(tid) is not None:
                self.paint_history(peer, tid, sess.get("history") or [], only)
        win._bg(lambda: win._mcp_call_json("chat_session_load", {"uuid": uuid}), done)

    def paint_history(self, peer, tid, history, only=None):
        from fed_agent import user_said
        win = self.win
        rows = [m for m in history if only is None or m.get("talk_n") in only]
        if len(rows) > SHOWN:
            rows = rows[-SHOWN:]
            win._append_html_to_tab(tid, win._chat_frag(t("talk.earlier"), "#a9b6b5", t("label.system")))
        for m in rows:
            c = m.get("content") if isinstance(m.get("content"), str) else ""
            if m.get("role") == "user" and not m.get("tool_call_id"):
                said = user_said(m).strip()
                if said and not said.startswith(BG_EVENT_PREFIX):
                    win._append_html_to_tab(tid, win._chat_frag(said, "#38bdf8", "👤 " + t("label.user")))
                elif not said and m.get("talk_n"):
                    win._append_html_to_tab(tid, win._chat_frag(t("talk.by_itself"), "#a9b6b5", f"🤖 {peer}"))
            elif m.get("role") == "assistant":
                if c.strip():
                    win._append_html_to_tab(tid, win._chat_frag(c, "#22c55e", f"🤖 {peer}", rich=True))
                for tc in m.get("tool_calls") or []:
                    name = ((tc or {}).get("function") or {}).get("name") or "?"
                    win._append_html_to_tab(tid, win._chat_frag(f"🔧 {name}", "#a9b6b5", f"🤖 {peer}"))

    def of_active(self):
        tab = self.win._tab_by_id(self.win._active_tab_id) or {}
        peer = tab.get("peer") if tab.get("kind") == "green" else ""
        return peer if peer in self.views else ""

    def running(self, tab_id):
        v = self.views.get(tab_id[6:]) if str(tab_id).startswith("green:") else None
        return bool(v and v.get("running"))

    def by_itself(self, peer):
        return ((self.views.get(peer) or {}).get("running") or {}).get("by") == "self"

    def refresh(self):
        self.bar.show_for(self.of_active())
        self.win._stop_btn_place()
        self.win._tabs_working_check()

    def keep(self, peer, text, hours, tokens):
        win, tid = self.win, f"green:{peer}"

        def done(r):
            self.bar.b_go.setEnabled(True)
            if r.get("error"):
                win._append_html_to_tab(tid, win._chat_frag(
                    t("talk.not_started", why=str(r["error"])[:300]), "#ef4444", t("label.system")))
                return
            self.bar.form.hide()
            self.bar.what.clear()
            win._append_html_to_tab(tid, win._chat_frag(text, "#38bdf8", "👤 " + t("talk.objective")))
            mine, seen = r.get("talk") or {}, self.views.get(peer) or {}
            if (seen.get("keep") or {}).get("since") != (mine.get("keep") or {}).get("since"):
                self.views[peer] = mine
            self.refresh()
        self._post("keep", {"peer": peer, "text": text, "hours": hours, "tokens": tokens}, done)

    def stop(self, peer):
        def done(r):
            if r.get("error"):
                self.win._append_html_to_tab(f"green:{peer}", self.win._chat_frag(
                    t("talk.not_stopped", why=str(r["error"])[:300]), "#ef4444", t("label.system")))
            elif r.get("talk"):
                self.views[peer] = r["talk"]
            self.win._session_waiting.discard(f"green:{peer}")
            self.refresh()
        self._post("stop", {"peer": peer}, done)
