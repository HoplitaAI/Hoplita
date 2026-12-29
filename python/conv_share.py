import html as _h
import threading
import re
import uuid

import requests
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QScrollArea, QVBoxLayout, QWidget)

from hoplita_i18n import t

GUEST_COLOR = "#a7b8f0"


def _mcp(w, path, body=None, timeout=60):
    url = f"{w._mcp_url}{path}"
    try:
        r = (requests.get(url, timeout=timeout) if body is None
             else requests.post(url, json=body, timeout=timeout))
        return r.json()
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


def _bg(w, fn, done=None):
    w._bg(fn, done)


def _say(w, tab_id, text, color="#a9b6b5"):
    w._append_html_to_tab(tab_id, w._chat_frag(text, color, t("label.system")))



def contacts(w):
    cache = getattr(w, "_fed_cache", {}) or {}
    kids = {str(c.get("handle") or "").lower() for c in cache.get("children") or []
            if isinstance(c, dict)}
    out = []
    for x in cache.get("contacts") or []:
        if not isinstance(x, dict) or x.get("local") or x.get("kind") == "local_child":
            continue
        h = str(x.get("handle") or "")
        if str(x.get("status") or "accepted") == "accepted" and h and h.lower() not in kids:
            out.append(h)
    return sorted(set(out), key=str.lower)


def _ui(w):
    import sys
    return getattr(sys.modules.get(type(w).__module__), "UI", None) or {
        "bg": "#070c0d", "panel": "#0b1214", "panel2": "#0e171a", "line": "#16242a",
        "line2": "#1d2f36", "line3": "#2a4049", "ink": "#e9efee", "ink2": "#a9b6b5",
        "dim": "#6b7b7b", "acc": "#eecb88", "teal": "#5fd4c4"}


class _Person(QPushButton):

    def __init__(self, handle, u):
        super().__init__()
        self.handle = handle
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(50)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(12)
        self.ring = QLabel(handle[:1].upper())
        self.ring.setFixedSize(34, 34)
        self.ring.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name = QLabel(handle)
        name.setStyleSheet(f"color:{u['ink']}; font-size:14px; background:transparent;")
        name.setFixedHeight(34)
        name.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(name, 1, Qt.AlignmentFlag.AlignVCenter)
        self.tick = QLabel("")
        self.tick.setStyleSheet(f"color:{u['acc']}; font-size:16px; background:transparent;")
        lay.addWidget(self.tick)
        self._u = u
        self.toggled.connect(self._paint)
        self._paint(False)

    def _paint(self, on):
        u = self._u
        self.setStyleSheet(
            f"QPushButton {{ background:{'rgba(238,203,136,0.07)' if on else 'transparent'};"
            f" border:1px solid {u['acc'] if on else 'transparent'}; border-radius:8px; }}"
            f"QPushButton:hover {{ background:{u['panel2']}; }}")
        self.ring.setStyleSheet(
            f"background:{u['panel2']}; color:{u['acc'] if on else u['ink2']};"
            f" border:1px solid {u['acc'] if on else u['line3']}; border-radius:17px;"
            f" font-weight:600; font-size:14px;")
        self.tick.setText("✓" if on else "")


class SendDialog(QDialog):

    def __init__(self, parent, kind, people, history):
        super().__init__(parent)
        self.kind = kind
        u = _ui(parent)
        self.setWindowTitle(t("conv.copy_title" if kind == "copy" else "conv.invite_title"))
        self.setMinimumWidth(440)
        self.setStyleSheet(f"QDialog {{ background:{u['panel']}; }}"
                           f"QLabel {{ color:{u['ink2']}; background:transparent; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 20)
        lay.setSpacing(14)
        head = QLabel(t("conv.copy_title" if kind == "copy" else "conv.invite_title"))
        head.setStyleSheet(f"color:{u['ink']}; font-size:16px; font-weight:600;")
        lay.addWidget(head)
        note = QLabel(t("conv.copy_note", n=len(clean_history(history))) if kind == "copy"
                      else t("conv.invite_note"))
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{u['ink2']}; font-size:12px; line-height:140%;")
        lay.addWidget(note)
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("conv.search"))
        self.search.setStyleSheet(
            f"QLineEdit {{ background:{u['bg']}; color:{u['ink']}; border:1px solid {u['line2']};"
            f" border-radius:8px; padding:7px 10px; }}")
        self.search.textChanged.connect(self._filter)
        self.search.setVisible(len(people) > 6)
        lay.addWidget(self.search)
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(4)
        self.people = []
        group = QButtonGroup(self)
        group.setExclusive(True)
        for h in people:
            p = _Person(h, u)
            group.addButton(p)
            p.toggled.connect(lambda _on: self._ready())
            p.clicked.connect(lambda _c=False: self._ready())
            bl.addWidget(p)
            self.people.append(p)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background:transparent; }")
        box.setStyleSheet("background:transparent;")
        scroll.setWidget(box)
        scroll.setFixedHeight(min(6, max(1, len(people))) * 54)
        lay.addWidget(scroll)
        if kind == "copy":
            n_tools = sum(1 for m in history or [] if m.get("role") == "tool")
            self.tools = QCheckBox(t("conv.with_tools", n=n_tools))
            self.tools.setStyleSheet(f"QCheckBox {{ color:{u['ink2']}; }}")
            self.tools.setEnabled(n_tools > 0)
            lay.addWidget(self.tools)
        else:
            seg = QHBoxLayout()
            seg.setSpacing(0)
            self.write = QPushButton(t("conv.mode_write"))
            self.read = QPushButton(t("conv.mode_read"))
            mg = QButtonGroup(self)
            for i, b in enumerate((self.write, self.read)):
                b.setCheckable(True)
                b.setCursor(Qt.CursorShape.PointingHandCursor)
                r = "border-top-left-radius:8px; border-bottom-left-radius:8px;" if i == 0 else \
                    "border-top-right-radius:8px; border-bottom-right-radius:8px;"
                b.setStyleSheet(
                    f"QPushButton {{ background:transparent; color:{u['ink2']};"
                    f" border:1px solid {u['line2']}; {r} padding:7px 16px; }}"
                    f"QPushButton:checked {{ background:{u['panel2']}; color:{u['ink']};"
                    f" border-color:{u['line3']}; font-weight:600; }}")
                mg.addButton(b)
                seg.addWidget(b)
            seg.addStretch(1)
            self.write.setChecked(True)
            lay.addLayout(seg)
            self.tools = QCheckBox(t("conv.show_tools"))
            self.tools.setStyleSheet(f"QCheckBox {{ color:{u['ink2']}; }}")
            self.tools.setToolTip(t("conv.show_tools_tip"))
            self.tools.setChecked(True)
            lay.addWidget(self.tools)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton(t("btn.cancel"))
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setStyleSheet(
            f"QPushButton {{ background:transparent; color:{u['ink2']}; border:1px solid {u['line2']};"
            f" border-radius:8px; padding:7px 16px; }} QPushButton:hover {{ color:{u['ink']}; }}")
        cancel.clicked.connect(self.reject)
        self.go = QPushButton(t("conv.send" if kind == "copy" else "conv.invite"))
        self.go.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go.setStyleSheet(
            f"QPushButton {{ background:{u['acc']}; color:#1a1408; border:none; border-radius:8px;"
            f" padding:7px 20px; font-weight:600; }}"
            f"QPushButton:disabled {{ background:{u['line2']}; color:{u['dim']}; }}")
        self.go.clicked.connect(self.accept)
        self.go.setDefault(True)
        row.addWidget(cancel)
        row.addWidget(self.go)
        lay.addLayout(row)
        if len(self.people) == 1:
            self.people[0].setChecked(True)
        self.adjustSize()
        self._ready()

    def _filter(self, text):
        q = (text or "").strip().lower()
        for p in self.people:
            p.setVisible(not q or q in p.handle.lower())

    def _ready(self):
        self.go.setEnabled(any(p.isChecked() for p in self.people))

    def chosen(self):
        return next((p.handle for p in self.people if p.isChecked()), "")

    def values(self):
        if self.kind == "copy":
            return self.chosen(), self.tools.isChecked()
        return self.chosen(), "write" if self.write.isChecked() else "read"


def clean_history(history, with_tools=False):
    import fed_agent
    out = []
    for m in history or []:
        r = m.get("role")
        if r == "user":
            said = fed_agent.user_said(m)
            if said.strip():
                out.append({"role": "user", "content": said})
            continue
        if not with_tools:
            c = m.get("content")
            if r == "assistant" and isinstance(c, str) and c.strip():
                out.append({"role": "assistant", "content": c})
            continue
        out.append(m)
    return out



TURNS_SENT = 60


def tool_records(w, tab_id):
    from hoplita_selfcfg import mask_result
    out = {}
    mine = [(k, r) for k, r in sorted(w._tu_store().items()) if r.get("tab") == tab_id and r.get("done")]
    for rid, rec in mine[-TURNS_SENT:]:
        s = w._tu_for_save(rec)
        out[str(rid)] = {
            "t0": s.get("t0"), "secs": s.get("secs"), "tools": s.get("tools"), "errors": s.get("errors"),
            "at": s.get("at") or [], "label": s.get("label") or "", "route": s.get("route") or [],
            "sub": bool(s.get("sub")), "who": [str(x) for x in s.get("who") or []],
            "lines": [[ts, kind, mask_result(text)] for ts, kind, text in s["lines"]],
            "more": {i: mask_result(v) for i, v in s["more"].items()}}
    return out


def _num(v, kind=float):
    try:
        return kind(v or 0)
    except (TypeError, ValueError, OverflowError):
        return kind(0)


def take_records(w, tab_id, tools):
    store = w._tu_store()
    good = {}
    for k, r in (tools.items() if isinstance(tools, dict) else ()):
        if not str(k).isdigit() or not isinstance(r, dict) \
                or (int(k) in store and store[int(k)].get("tab") != tab_id):
            continue
        lines = [[str(x) for x in ln] for ln in r.get("lines") or []
                 if isinstance(ln, (list, tuple)) and len(ln) == 3]
        good[k] = {
            "t0": _num(r.get("t0")), "secs": _num(r.get("secs")), "tools": _num(r.get("tools"), int),
            "errors": _num(r.get("errors"), int), "at": [_num(x) for x in r.get("at") or []],
            "label": str(r.get("label") or ""), "sub": bool(r.get("sub")),
            "who": [str(x) for x in r.get("who") or []], "lines": lines, "painted": True,
            "route": [{"goal": str(g.get("goal") or ""), "status": str(g.get("status") or "")}
                      for g in r.get("route") or [] if isinstance(g, dict)],
            "more": {str(i): str(v) for i, v in (r.get("more") or {}).items()}
            if isinstance(r.get("more"), dict) else {}}
    w._tu_restore({"tool_usage": good}, tab_id)


def why_no_record(w, tab_id):
    tab = w._tab_by_id(tab_id) or {}
    return t("conv.tools_absent", who=tab.get("peer", "")) if tab.get("kind") == "shared" else t("tu.gone")


def shows_tools(ctx):
    return bool((getattr(ctx, "conv", None) or {}).get("tools"))


def set_shows_tools(w, tab_id, on):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None or not guests(ctx):
        return
    ctx.conv["tools"] = bool(on)
    _say(w, tab_id, t("conv.tools_on" if on else "conv.tools_off"))
    w._autosave_tab(tab_id)
    after_turn(w, tab_id)



def title_of(w, tab_id):
    tab, ctx = w._tab_by_id(tab_id) or {}, w._chat_ctxs.get(tab_id)
    title = tab.get("title", "")
    if getattr(ctx, "title_given", False) or not _is_a_label(title):
        return title
    return w._session_default_name(ctx) or ""


def _is_a_label(title):
    n = re.escape(t("chat.tab_local_n", n=0)).replace("0", r"\d+")
    return title == t("chat.tab_local") or bool(re.fullmatch(n, title or ""))


def send_copy(w, tab_id):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None:
        return
    people = contacts(w)
    if not people:
        _say(w, tab_id, t("conv.no_contacts"), "#f59e0b")
        return
    dlg = SendDialog(w, "copy", people, ctx.history)
    if not dlg.exec():
        return
    to, with_tools = dlg.values()
    hist = clean_history(w._flatten_pictures(ctx.history) if with_tools else ctx.history,
                         with_tools)
    body = {"to": to, "title": title_of(w, tab_id), "history": hist,
            "html": w._chat_view(tab_id).toHtml(), "canvas": w._canvas(tab_id).get("html", ""),
            "tools": tool_records(w, tab_id) if with_tools else {}}

    def done(r):
        r = r or {}
        _say(w, tab_id, t("conv.copy_sent", who=to) if r.get("ok")
             else t("conv.failed", e=r.get("error", "?")),
             "#a9b6b5" if r.get("ok") else "#f59e0b")
    _bg(w, lambda: _mcp(w, "/agent/conv/copy", body, timeout=120), done)


def invite(w, tab_id):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None:
        return
    people = contacts(w)
    if not people:
        _say(w, tab_id, t("conv.no_contacts"), "#f59e0b")
        return
    dlg = SendDialog(w, "invite", people, ctx.history)
    if not dlg.exec():
        return
    to, mode = dlg.values()
    if not getattr(ctx, "conv", None):
        ctx.conv = {"id": uuid.uuid4().hex, "guests": {}}
    ctx.conv["tools"] = dlg.tools.isChecked()
    body = {"conv": ctx.conv["id"], "to": to, "mode": mode,
            "title": title_of(w, tab_id),
            "history": clean_history(ctx.history),
            "tools": tool_records(w, tab_id) if shows_tools(ctx) else {},
            "html": w._chat_view(tab_id).toHtml(), "canvas": w._canvas(tab_id).get("html", "")}

    def done(r):
        r = r or {}
        if r.get("ok"):
            ctx.conv["guests"] = dict(r.get("guests") or {})
            _say(w, tab_id, t("conv.invited", who=to,
                              mode=t("conv.mode_write" if mode == "write" else "conv.mode_read")))
            w._render_chat_tabs()
            w._autosave_tab(tab_id)
        else:
            _say(w, tab_id, t("conv.failed", e=r.get("error", "?")), "#f59e0b")
    _bg(w, lambda: _mcp(w, "/agent/conv/invite", body, timeout=120), done)


def remove_guest(w, tab_id, handle):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None or not getattr(ctx, "conv", None):
        return
    ctx.conv.get("guests", {}).pop(handle, None)
    _bg(w, lambda: _mcp(w, "/agent/conv/remove", {"conv": ctx.conv["id"], "handle": handle}))
    _say(w, tab_id, t("conv.removed", who=handle))
    w._render_chat_tabs()
    w._autosave_tab(tab_id)


def guests(ctx):
    return dict(((getattr(ctx, "conv", None) or {}).get("guests")) or {})


def after_turn(w, tab_id):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None or not guests(ctx):
        return
    ctx.conv_author = ""
    body = {"conv": ctx.conv["id"], "html": w._chat_view(tab_id).toHtml(),
            "canvas": w._canvas(tab_id).get("html", ""),
            "history": clean_history(ctx.history),
            "tools": tool_records(w, tab_id) if shows_tools(ctx) else {},
            "title": title_of(w, tab_id)}
    _bg(w, lambda: _mcp(w, "/agent/conv/state", body, timeout=120))


def verify_hosted(w, tab_id):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None or not getattr(ctx, "conv", None):
        return
    conv = ctx.conv.get("id", "")

    def done(r):
        c = w._chat_ctxs.get(tab_id)
        if c is None or (getattr(c, "conv", None) or {}).get("id") != conv:
            return
        if (r or {}).get("ok") is not True:
            return
        g = dict(r.get("guests") or {})
        c.conv = {"id": conv, "guests": g} if g else None
        w._render_chat_tabs()
    _bg(w, lambda: _mcp(w, f"/agent/conv/hosted?conv={conv}", timeout=20), done)


def run_guest(w, tab_id, who, text):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None or not text:
        return
    if ctx.task_running:
        ctx.conv_waiting.append((who, text))
        return
    w._append_html_to_tab(tab_id, w._chat_frag(text, GUEST_COLOR, who))
    content = f"[{who}] {text}"
    ctx.history.append({"role": "user", "content": content})
    ctx.conv_author = who
    started = (w._spawn_turn(tab_id, w._handle_table_message, content, True)
               if w._table_active(tab_id)
               else w._spawn_turn(tab_id, w.call_normal_ai, content))
    if not started:
        ctx.history.pop()
        ctx.conv_waiting.insert(0, (who, text))


def drain_guest(w, tab_id):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None or ctx.task_running or not getattr(ctx, "conv_waiting", None):
        return False
    who, text = ctx.conv_waiting.pop(0)
    run_guest(w, tab_id, who, text)
    return True


def host_tab(w, conv):
    return next((k for k, c in w._chat_ctxs.items()
                 if (getattr(c, "conv", None) or {}).get("id") == conv), None)


def end_hosted(w, tab_id):
    ctx = w._chat_ctxs.get(tab_id)
    if ctx is None or not guests(ctx):
        return
    conv = ctx.conv["id"]
    ctx.conv = None
    w._autosave_tab(tab_id)
    threading.Thread(target=lambda: _mcp(w, "/agent/conv/end", {"conv": conv}),
                     daemon=True).start()



def shared_id(conv):
    return f"conv:{conv}"


def open_shared(w, conv, host, title, mode, html="", canvas="", switch=True, history=None,
                tools=None):
    tid = shared_id(conv)
    tab = w._tab_by_id(tid)
    if tab is None:
        w._chat_tabs.append({"id": tid, "kind": "shared", "peer": host,
                             "title": f"{title} · {host}" if title else host, "history_ref": False,
                             "conv": conv, "mode": mode})
    else:
        tab["mode"] = mode or tab.get("mode", "read")
        tab.pop("ended", None)
    if history is not None:
        w._tab_by_id(tid)["_history"] = list(history)
    if html:
        w._chat_view(tid).load_html(html)
    if canvas:
        w._canvas(tid)["html"] = canvas
    take_records(w, tid, tools)
    w._render_chat_tabs()
    if switch:
        w._switch_chat_tab(tid)
    return tid


def _said_in(history, msg):
    return sum(1 for m in history or [] if m.get("role") == "user"
               and msg in str(m.get("content") or ""))


def guest_send(w, tab, msg):
    tid = tab["id"]
    if msg.startswith("/"):
        _say(w, tid, t("conv.no_commands"), "#f59e0b")
        return
    if tab.get("ended"):
        _say(w, tid, t("conv.ended_here"), "#f59e0b")
        return
    if tab.get("mode") != "write":
        _say(w, tid, t("conv.watch_only"), "#f59e0b")
        return
    w._append_html_to_tab(tid, w._chat_frag(msg, GUEST_COLOR, t("label.user")))
    unheard = tab.setdefault("_unheard", [])
    mine = (msg, _said_in(tab.get("_history"), msg) + sum(1 for m, _n in unheard if m == msg))
    unheard.append(mine)
    w._session_waiting.add(tid)
    w._tabs_working_check()

    def done(r):
        r = r or {}
        if not r.get("ok"):
            if mine in unheard:
                unheard.remove(mine)
            w._session_waiting.discard(tid)
            w._tabs_working_check()
            _say(w, tid, t("conv.failed", e=r.get("error", "?")), "#f59e0b")
    _bg(w, lambda: _mcp(w, "/agent/conv/say", {"conv": tab["conv"], "text": msg}), done)


def leave(w, tab):
    conv = tab.get("conv")
    if conv and not tab.get("ended"):
        threading.Thread(target=lambda: _mcp(w, "/agent/conv/leave", {"conv": conv}),
                         daemon=True).start()



def _offer_line(of):
    who, title = str(of.get("from", "")), str(of.get("title", ""))
    key = "copy" if of.get("kind") == "copy" else (
        "invite_write" if of.get("mode") == "write" else "invite_read")
    return t("conv.offer_" + key, who=who, title=title) if title else t("conv.offer_untitled_" + key, who=who)


def announce_offer(w, of):
    seen = w.__dict__.setdefault("_conv_offers_said", set())
    oid = of.get("id")
    if oid in seen:
        return
    seen.add(oid)
    w.notices.put(("offer", str(oid)), _offer_line(of), (
        (t("conv.open"), "plain", lambda: take(w, oid, True)),
        (t("conv.decline"), "quiet", lambda: take(w, oid, False))))


def check_offers(w):
    def done(r):
        for of in (r or {}).get("offers") or []:
            announce_offer(w, of)
    _bg(w, lambda: _mcp(w, "/agent/conv/offers", timeout=30), done)


def take(w, offer_id, accept=True):
    def done(r):
        r = r or {}
        if not r.get("ok"):
            w.notices.put(("offer", str(offer_id)), t("conv.failed", e=r.get("error", "?")))
            return
        if r.get("declined"):
            return
        if r.get("kind") == "copy":
            _title = f'{r.get("title") or t("conv.copy")} · {r.get("from")}'
            new = w._make_local_tab(_title)
            ctx = w._chat_ctxs[new]
            ctx.history = list(r.get("history") or [])
            if r.get("html"):
                w._chat_view(new).load_html(r["html"])
            if r.get("canvas"):
                w._canvas(new)["html"] = r["canvas"]
            take_records(w, new, r.get("tools"))
            _say(w, new, t("conv.copy_opened", who=r.get("from")))
            w._persist_tab(new, _title, quiet=True)
        else:
            new = open_shared(w, r["conv"], r["host"], r.get("title", ""), r.get("mode", "read"),
                              r.get("html", ""), r.get("canvas", ""),
                              history=r.get("history") or [], tools=r.get("tools"))
            _say(w, new, t("conv.joined_write" if r.get("mode") == "write"
                           else "conv.joined_read", who=r.get("host")))
    _bg(w, lambda: _mcp(w, "/agent/conv/take", {"id": offer_id, "accept": accept},
                        timeout=60), done)



def on_event(w, peer, ev):
    et = ev.get("event")
    conv = ev.get("conv", "")
    if et == "conv_offer":
        announce_offer(w, ev)
    elif et == "conv_say":
        tid = host_tab(w, conv)
        if tid is not None and ev.get("from") in guests(w._chat_ctxs[tid]):
            run_guest(w, tid, ev.get("from"), ev.get("text", ""))
    elif et == "conv_state":
        tid = shared_id(conv)
        tab = w._tab_by_id(tid)
        if tab is None:
            open_shared(w, conv, peer, ev.get("title", ""), "read", switch=False)
            tab = w._tab_by_id(tid)
        take_records(w, tid, ev.get("tools"))
        if ev.get("html"):
            w._chat_view(tid).load_html(ev["html"])
            waiting = tab.get("_unheard") or []
            waiting[:] = [(m, n) for m, n in waiting if _said_in(ev.get("history"), m) <= n]
            for m, _n in waiting:
                w._append_html_to_tab(tid, w._chat_frag(m, GUEST_COLOR, t("label.user")))
        if ev.get("canvas"):
            w._canvas(tid)["html"] = ev["canvas"]
        if "history" in ev:
            tab["_history"] = list(ev.get("history") or [])
        w._session_waiting.discard(tid)
        w._tabs_working_check()
    elif et == "conv_event":
        tid = shared_id(conv)
        tab = w._tab_by_id(tid)
        if tab is None:
            return
        e = ev.get("ev") or {}
        k = e.get("event")
        host = tab.get("peer", "")
        if k == "turn_start":
            w._session_waiting.add(tid)
            w._tabs_working_check()
        elif k == "user_message":
            author = e.get("author") or host
            text = e.get("text", "")
            if author != host and text.startswith(f"[{author}] "):
                text = text[len(author) + 3:]
            if author != host and any(
                    text == m for m, _n in tab.get("_unheard") or []):
                return
            w._append_html_to_tab(tid, w._chat_frag(text, GUEST_COLOR, author))
        elif k == "council":
            c = e.get("council") or {}
            if c.get("phase") == "chat" and c.get("type") == "speak_done" \
                    and c.get("text") and not c.get("passed"):
                m = str(c.get("member") or "?")
                who = "🧒 " + m.split(":", 1)[1] if m.startswith("child:") else m
                w._append_html_to_tab(tid, w._chat_frag(str(c["text"]), "#5fd4c4", who,
                                                        rich=True))
        elif k == "tool_call":
            w._append_html_to_tab(tid, w._chat_frag(f"🔧 {e.get('tool', '')}", "#a9b6b5", host))
        elif k == "reply":
            w._append_html_to_tab(tid, w._chat_frag(e.get("reply", ""), "#5fd4c4", host, rich=True))
        elif k in ("error", "cancelled"):
            w._append_html_to_tab(tid, w._chat_frag(f"❌ {e.get('error', k)}", "#ef4444", host))
    elif et == "conv_end":
        tid = shared_id(conv)
        tab = w._tab_by_id(tid)
        if tab is not None and tab.get("peer") == ev.get("from"):
            tab["ended"] = True
            w._session_waiting.discard(tid)
            _say(w, tid, t("conv.ended_by_host" if ev.get("why") != "removed"
                           else "conv.removed_by_host", who=ev.get("from")), "#f59e0b")
            w._append_html_to_tab(tid, w._msg_html(
                t("label.system"), f'<span style="color:#e9efee">{t("conv.keep_offer")}'
                f' &nbsp;<a href="hoplita:conv:keep:{_h.escape(conv)}">{t("conv.keep")}</a></span>',
                "#eecb88"))
            w._render_chat_tabs()
            return
        hid = host_tab(w, conv)
        if hid is not None:
            w._chat_ctxs[hid].conv.get("guests", {}).pop(ev.get("from"), None)
            _say(w, hid, t("conv.guest_left", who=ev.get("from")))
            w._render_chat_tabs()
            w._autosave_tab(hid)


def keep_copy(w, tid):
    tab = w._tab_by_id(tid)
    if tab is None or tab.get("kind") != "shared":
        return None
    new = w._make_local_tab(f'{tab.get("title", "")}', switch=True)
    ctx = w._chat_ctxs[new]
    ctx.history = list(tab.get("_history") or [])
    w._chat_view(new).load_html(w._chat_view(tid).toHtml())
    for rec in w._tu_store().values():
        if rec.get("tab") == tid:
            rec["tab"] = new
    cv = w._canvas(tid).get("html", "")
    if cv:
        w._canvas(new)["html"] = cv
    _say(w, new, t("conv.kept", who=tab.get("peer", "")))
    w._persist_tab(new, tab.get("title", ""), quiet=True)
    return new
