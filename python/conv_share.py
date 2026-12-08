import html as _h
import threading
import uuid

import requests
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QLabel,
                             QRadioButton, QVBoxLayout)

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


def _say(w, tab_id, text, color="#94a3b8"):
    w._append_html_to_tab(tab_id, w._chat_frag(text, color, t("label.system")))



def contacts(w):
    c = (getattr(w, "_fed_cache", {}) or {}).get("contacts") or []
    out = []
    for x in c:
        if not isinstance(x, dict):
            continue
        st = str(x.get("status") or "accepted")
        if st == "accepted" and x.get("handle"):
            out.append(str(x["handle"]))
    return sorted(set(out))


class SendDialog(QDialog):

    def __init__(self, parent, kind, people, history):
        super().__init__(parent)
        self.kind = kind
        self.setWindowTitle(t("conv.copy_title" if kind == "copy" else "conv.invite_title"))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(t("conv.to")))
        self.who = QComboBox()
        self.who.addItems(people)
        lay.addWidget(self.who)
        if kind == "copy":
            n_tools = sum(1 for m in history or [] if m.get("role") == "tool")
            self.tools = QCheckBox(t("conv.with_tools", n=n_tools))
            self.tools.setChecked(False)
            lay.addWidget(self.tools)
            note = QLabel(t("conv.copy_note", n=len(history or [])))
        else:
            self.write = QRadioButton(t("conv.mode_write"))
            self.read = QRadioButton(t("conv.mode_read"))
            self.write.setChecked(True)
            lay.addWidget(self.write)
            lay.addWidget(self.read)
            note = QLabel(t("conv.invite_note"))
        note.setWordWrap(True)
        lay.addWidget(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                              | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def values(self):
        if self.kind == "copy":
            return self.who.currentText(), self.tools.isChecked()
        return self.who.currentText(), "write" if self.write.isChecked() else "read"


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
    body = {"to": to, "title": w._tab_by_id(tab_id).get("title", ""), "history": hist,
            "html": w._chat_view(tab_id).toHtml(), "canvas": w._canvas(tab_id).get("html", "")}

    def done(r):
        r = r or {}
        _say(w, tab_id, t("conv.copy_sent", who=to) if r.get("ok")
             else t("conv.failed", e=r.get("error", "?")),
             "#94a3b8" if r.get("ok") else "#f59e0b")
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
    body = {"conv": ctx.conv["id"], "to": to, "mode": mode,
            "title": w._tab_by_id(tab_id).get("title", ""),
            "history": clean_history(ctx.history),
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
            "title": (w._tab_by_id(tab_id) or {}).get("title", "")}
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
    if not w._spawn_turn(tab_id, w.call_normal_ai, content):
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


def open_shared(w, conv, host, title, mode, html="", canvas="", switch=True, history=None):
    tid = shared_id(conv)
    tab = w._tab_by_id(tid)
    if tab is None:
        w._chat_tabs.append({"id": tid, "kind": "shared", "peer": host,
                             "title": f"{title} · {host}", "history_ref": False,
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
    w._render_chat_tabs()
    if switch:
        w._switch_chat_tab(tid)
    return tid


def guest_send(w, tab, msg):
    tid = tab["id"]
    if tab.get("ended"):
        _say(w, tid, t("conv.ended_here"), "#f59e0b")
        return
    if tab.get("mode") != "write":
        _say(w, tid, t("conv.watch_only"), "#f59e0b")
        return
    w._append_html_to_tab(tid, w._chat_frag(msg, GUEST_COLOR, t("label.user")))
    tab["_said"] = msg
    w._session_waiting.add(tid)
    w._tabs_working_check()

    def done(r):
        r = r or {}
        if not r.get("ok"):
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
    oid = of.get("id")
    who, title = _h.escape(str(of.get("from", ""))), _h.escape(str(of.get("title", "")))
    key = "conv.offer_copy" if of.get("kind") == "copy" else (
        "conv.offer_invite_write" if of.get("mode") == "write" else "conv.offer_invite_read")
    return (t(key, who=who, title=title)
            + f' &nbsp;<a href="hoplita:conv:open:{oid}">{t("conv.open")}</a>'
            + f' &nbsp;·&nbsp; <a href="hoplita:conv:decline:{oid}">{t("conv.decline")}</a>')


def announce_offer(w, of):
    seen = w.__dict__.setdefault("_conv_offers_said", set())
    if of.get("id") in seen:
        return
    seen.add(of.get("id"))
    tid = w._active_tab_id or "local"
    w._append_html_to_tab(tid, w._msg_html(
        t("label.system"), f'<span style="color:#e9efee">{_offer_line(of)}</span>', "#eecb88"))


def check_offers(w):
    def done(r):
        for of in (r or {}).get("offers") or []:
            announce_offer(w, of)
    _bg(w, lambda: _mcp(w, "/agent/conv/offers", timeout=30), done)


def take(w, offer_id, accept=True):
    def done(r):
        r = r or {}
        tid = w._active_tab_id or "local"
        if not r.get("ok"):
            _say(w, tid, t("conv.failed", e=r.get("error", "?")), "#f59e0b")
            return
        if r.get("declined"):
            _say(w, tid, t("conv.declined"))
            return
        if r.get("kind") == "copy":
            new = w._make_local_tab(f'{r.get("title") or t("conv.copy")} · {r.get("from")}')
            ctx = w._chat_ctxs[new]
            ctx.history = list(r.get("history") or [])
            if r.get("html"):
                w._chat_view(new).load_html(r["html"])
            if r.get("canvas"):
                w._canvas(new)["html"] = r["canvas"]
            _say(w, new, t("conv.copy_opened", who=r.get("from")))
            w._autosave_tab(new)
        else:
            new = open_shared(w, r["conv"], r["host"], r.get("title", ""), r.get("mode", "read"),
                              r.get("html", ""), r.get("canvas", ""),
                              history=r.get("history") or [])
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
        if ev.get("html"):
            w._chat_view(tid).load_html(ev["html"])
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
            if author == tab.get("_me") or (author != host and e.get("text") == tab.get("_said")):
                return
            w._append_html_to_tab(tid, w._chat_frag(e.get("text", ""), GUEST_COLOR, author))
        elif k == "tool_call":
            w._append_html_to_tab(tid, w._chat_frag(f"🔧 {e.get('tool', '')}", "#94a3b8", host))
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
    cv = w._canvas(tid).get("html", "")
    if cv:
        w._canvas(new)["html"] = cv
    _say(w, new, t("conv.kept", who=tab.get("peer", "")))
    w._autosave_tab(new)
    return new
