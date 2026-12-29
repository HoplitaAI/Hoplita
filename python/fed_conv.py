import base64
import json
import sys
import threading
import time
import uuid
import zlib

import fed_inbound as inbound

COPY, INVITE, STATE, EVENT, SAY, END = (
    "conv.copy", "conv.invite", "conv.state", "conv.event", "conv.say", "conv.end")
MAILBOX_KINDS = [COPY, INVITE, STATE, SAY, END]
OFFER_KINDS = [COPY, INVITE]
LIVE_EVENTS = {"user_message", "tool_call", "reply", "error", "cancelled", "turn_start",
               "council"}
MAX_PACKED = 3_400_000

_lock = threading.RLock()
_sink = None


def configure(sink):
    global _sink
    _sink = sink



def _ctx():
    import fed_session
    return fed_session._session_ctx()


def _reg():
    store = _ctx()[0]
    r = store.data.setdefault("convs", {})
    r.setdefault("hosted", {})
    r.setdefault("joined", {})
    return store, r


def hosted(conv):
    try:
        return dict(_reg()[1]["hosted"].get(conv) or {})
    except Exception:
        return {}


def joined(conv):
    try:
        return dict(_reg()[1]["joined"].get(conv) or {})
    except Exception:
        return {}


def _me():
    try:
        return str(_ctx()[0].data.get("handle") or "").lower()
    except Exception:
        return ""



def pack(obj):
    raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    return base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


def unpack(s):
    try:
        return json.loads(zlib.decompress(base64.b64decode(s or "")).decode("utf-8"))
    except Exception:
        return {}


def _fit(body):
    if not body.get("tools"):
        body = {k: v for k, v in body.items() if k != "tools"}
    for drop in ((), ("tools",), ("tools", "canvas"), ("tools", "canvas", "history")):
        b = {k: v for k, v in body.items() if k not in drop}
        p = pack(b)
        if len(p) <= MAX_PACKED:
            return p, [k for k in drop if k in body]
    return None, ["canvas", "history", "html"]


def _send(to, kind, payload, conv):
    import fed_session
    store, url, tok, priv, _pub = _ctx()
    pub = fed_session._peer_pubkey(url, tok, to)
    fed_session._send(url, tok, priv, to, pub, kind, payload, conv)



def send_copy(to, title, history, html, canvas="", tools=None):
    body, dropped = _fit({"history": history or [], "html": html or "",
                          "canvas": canvas or "", "tools": tools})
    if body is None:
        return {"ok": False, "error": "the conversation is too big to send in one piece"}
    _send(to, COPY, {"title": title, "body": body}, "copy-" + uuid.uuid4().hex[:12])
    return {"ok": True, "dropped": dropped}


def invite(conv, to, mode, title, html, canvas="", history=None, tools=None):
    mode = "write" if mode == "write" else "read"
    body, dropped = _fit({"html": html or "", "canvas": canvas or "",
                          "history": history or [], "tools": tools})
    if body is None:
        return {"ok": False, "error": "the conversation is too big to send in one piece"}
    with _lock:
        store, r = _reg()
        h = r["hosted"].setdefault(conv, {"title": title, "guests": {}})
        h["title"] = title
        h["guests"][to.lower()] = mode
        store.save_data()
    _send(to, INVITE, {"conv": conv, "title": title, "mode": mode, "body": body}, conv)
    return {"ok": True, "conv": conv, "guests": hosted(conv).get("guests", {}),
            "dropped": dropped}


def push_state(conv, html, canvas="", title="", history=None, tools=None):
    h = hosted(conv)
    if not h.get("guests"):
        return {"ok": True, "sent": 0}
    body, _d = _fit({"html": html or "", "canvas": canvas or "",
                     "history": history or [], "tools": tools})
    if body is None:
        return {"ok": False, "error": "too big"}
    sent = 0
    for g in list(h["guests"]):
        try:
            _send(g, STATE, {"conv": conv, "title": title or h.get("title", ""),
                             "body": body}, conv)
            sent += 1
        except Exception as e:
            print(f"[CONV] state to {g} failed: {e}", file=sys.stderr)
    return {"ok": True, "sent": sent}


def tee(conv, ev):
    if not conv or ev.get("event") not in LIVE_EVENTS:
        return
    h = hosted(conv)
    if not h.get("guests"):
        return
    import hoplita_federation as fed
    if not fed.ws_live_ok():
        return
    import fed_session
    try:
        store, url, tok, priv, _pub = _ctx()
    except Exception:
        return
    small = {k: v for k, v in ev.items()
             if k in ("event", "text", "author", "tool", "reply", "error", "model")}
    if ev.get("event") == "council":
        c = ev.get("council") or {}
        if c.get("phase") != "chat" or c.get("type") != "speak_done":
            return
        small["council"] = {k: c.get(k) for k in ("type", "phase", "member", "passed", "text")}
    for g in list(h["guests"]):
        try:
            pub = fed_session._peer_pubkey(url, tok, g)
            blob = inbound.seal(g, pub, EVENT, {"conv": conv, "ev": small}, rid=conv)
            limit = fed.ws_live_max()
            if limit and len(blob) + 120 <= limit:
                fed.ws_live(g, {"k": EVENT, "sid": conv, "box": blob})
        except Exception:
            continue


def say(conv, text):
    j = joined(conv)
    if not j:
        return {"ok": False, "error": "not a conversation you are in"}
    if j.get("mode") != "write":
        return {"ok": False, "error": "you were invited to watch this conversation"}
    _send(j["host"], SAY, {"conv": conv, "text": str(text)[:20000]}, conv)
    return {"ok": True}


def remove_guest(conv, handle):
    handle = (handle or "").lower()
    with _lock:
        store, r = _reg()
        h = r["hosted"].get(conv) or {}
        had = h.get("guests", {}).pop(handle, None)
        store.save_data()
    if had:
        try:
            _send(handle, END, {"conv": conv, "why": "removed"}, conv)
        except Exception:
            pass
    return {"ok": True, "removed": bool(had)}


def leave(conv):
    with _lock:
        store, r = _reg()
        j = r["joined"].pop(conv, None)
        store.save_data()
    if j:
        try:
            _send(j["host"], END, {"conv": conv, "why": "left"}, conv)
        except Exception:
            pass
    return {"ok": True}


def end_hosted(conv):
    with _lock:
        store, r = _reg()
        h = r["hosted"].pop(conv, None) or {}
        store.save_data()
    for g in (h.get("guests") or {}):
        try:
            _send(g, END, {"conv": conv, "why": "ended"}, conv)
        except Exception:
            pass
    return {"ok": True}



def _fetch(kinds):
    import hoplita_federation as fed
    store, url, tok, _p, _pub = _ctx()
    resp = fed.server_fetch_inbox_types(url, tok, kinds, peek=True, prefer_rest=True)
    taken, dropped, _w = inbound.open_batch(resp.get("envelopes", []), kinds)
    if dropped:
        inbound.ack(dropped)
    return taken


def offers():
    out = []
    for o in _fetch(OFFER_KINDS):
        p = o.payload or {}
        out.append({"id": o.id, "kind": "copy" if o.type == COPY else "invite",
                    "from": o.sender, "title": p.get("title", ""),
                    "mode": p.get("mode", ""), "conv": p.get("conv", ""), "ts": o.ts})
    return out


def take_offer(offer_id, accept=True):
    for o in _fetch(OFFER_KINDS):
        if str(o.id) != str(offer_id):
            continue
        inbound.ack([o.id])
        if not accept:
            return {"ok": True, "declined": True}
        p = o.payload or {}
        body = unpack(p.get("body"))
        out = {"ok": True, "kind": "copy" if o.type == COPY else "invite",
               "from": o.sender, "title": p.get("title", ""), **body}
        if o.type == INVITE:
            conv = p.get("conv", "")
            with _lock:
                store, r = _reg()
                r["joined"][conv] = {"host": o.sender.lower(), "title": p.get("title", ""),
                                     "mode": p.get("mode", "read")}
                store.save_data()
            out.update(conv=conv, mode=p.get("mode", "read"), host=o.sender.lower())
        return out
    return {"ok": False, "error": "that offer is no longer in the mailbox"}



def _emit(peer, ev):
    if _sink is not None:
        try:
            _sink(peer, ev)
        except Exception as e:
            print(f"[CONV] could not hand an event to the window: {e}", file=sys.stderr)


def collect():
    try:
        taken = _fetch([STATE, SAY, END])
    except Exception as e:
        print(f"[CONV] collect failed: {e}", file=sys.stderr)
        return
    for o in taken:
        p = o.payload or {}
        conv = p.get("conv", "")
        if o.type == STATE:
            _emit(o.sender, {**unpack(p.get("body")), "event": "conv_state", "conv": conv,
                             "title": p.get("title", "")})
        elif o.type == SAY:
            _emit(o.sender, {"event": "conv_say", "conv": conv, "from": o.sender,
                             "text": p.get("text", "")})
        elif o.type == END:
            with _lock:
                store, r = _reg()
                if conv in r["joined"] and r["joined"][conv].get("host") == o.sender.lower():
                    r["joined"].pop(conv, None)
                elif conv in r["hosted"]:
                    r["hosted"][conv].get("guests", {}).pop(o.sender.lower(), None)
                store.save_data()
            _emit(o.sender, {"event": "conv_end", "conv": conv, "from": o.sender,
                             "why": p.get("why", "")})
        inbound.ack([o.id])


def on_push(rtype):
    if rtype in OFFER_KINDS:
        try:
            for of in offers():
                _emit(of["from"], dict(of, event="conv_offer"))
        except Exception as e:
            print(f"[CONV] offers: {e}", file=sys.stderr)
        return
    threading.Thread(target=collect, daemon=True, name="conv-collect").start()


def on_live(sender, d):
    o = inbound.open_live(sender, EVENT, d.get("box", ""))
    if o is None or not isinstance(o.payload, dict):
        return
    conv = o.rid
    j = joined(conv)
    if not j or j.get("host") != sender.lower() or o.payload.get("conv") != conv:
        return
    _emit(sender, {"event": "conv_event", "conv": conv, "ev": o.payload.get("ev") or {}})



@inbound.rule(COPY, INVITE)
def _offer_rule(o):
    return inbound.TAKE if o.sender and o.sender.lower() != _me() else inbound.DROP


@inbound.rule(STATE)
def _state_rule(o):
    j = joined((o.payload or {}).get("conv", ""))
    return inbound.TAKE if j and j.get("host") == o.sender.lower() else inbound.DROP


@inbound.rule(EVENT, max_age=inbound.LIVE_MAX_AGE_S, consume_on_open=True)
def _event_rule(o):
    j = joined(o.rid)
    return inbound.TAKE if j and j.get("host") == o.sender.lower() else inbound.DROP


@inbound.rule(SAY)
def _say_rule(o):
    h = hosted((o.payload or {}).get("conv", ""))
    return (inbound.TAKE if (h.get("guests") or {}).get(o.sender.lower()) == "write"
            else inbound.DROP)


@inbound.rule(END)
def _end_rule(o):
    conv = (o.payload or {}).get("conv", "")
    j, h = joined(conv), hosted(conv)
    ok = (j and j.get("host") == o.sender.lower()) or \
         (o.sender.lower() in (h.get("guests") or {}))
    return inbound.TAKE if ok else inbound.DROP
