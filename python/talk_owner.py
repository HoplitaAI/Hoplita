import json
import sys
import threading
import time

RENEW_S = 240
_ask = None
_seen = {}
_locks = {}
_guard = threading.Lock()
_loop = None


def configure(ask):
    global _ask
    _ask = ask


def _ft():
    import fed_tools
    return fed_tools


def _mark(peer, value=None):
    raw = _ft()._code_meta(f"talk:{peer}", None if value is None else json.dumps(value))
    if value is not None:
        return value
    try:
        return json.loads(raw or "{}")
    except ValueError:
        return {}


def _lock_of(peer):
    with _guard:
        return _locks.setdefault(peer, threading.Lock())


def conv_for(peer):
    import uuid
    ft = _ft()
    with ft._SESSION_CHATS_LOCK:
        c = ft._session_chat(peer)
        if not c["uuid"]:
            c["uuid"] = uuid.uuid4().hex
            ft._code_meta(f"session_chat:{peer}", c["uuid"])
        return c["uuid"]


def view(peer):
    return _seen.get(peer)


def sync(peer):
    ft = _ft()
    with _lock_of(peer):
        mine, new, talk = _mark(peer), [], None
        while True:
            r = _ask("GET", peer, f"talk/state?after={int(mine.get('n') or 0)}&conv={mine.get('conv') or ''}", None)
            if not isinstance(r, dict) or r.get("error") or not r.get("talk"):
                return None, []
            talk, turns = r["talk"], r.get("turns") or []
            save = ft._SESSION_CHAT_IO["save"]
            with ft._SESSION_CHATS_LOCK:
                c = ft._session_chat(peer)
                if c["uuid"] != talk["conv"]:
                    old = ft._SESSION_CHAT_IO["load"](talk["conv"]) if ft._SESSION_CHAT_IO["load"] else None
                    if talk["closed"]:
                        c = {}
                    else:
                        ft._code_meta(f"session_chat:{peer}", talk["conv"])
                    c.update(uuid=talk["conv"], history=list(old or []), pending=None)
                if mine.get("conv") != talk["conv"]:
                    mine = {"conv": talk["conv"], "n": 0}
                    mine["n"] = max([int(m.get("talk_n") or 0) for m in c["history"]] or [0])
                    turns = [e for e in turns if e["n"] > mine["n"]]
                for e in turns:
                    c["history"].extend(dict(m, talk_n=e["n"]) for m in e.get("messages") or [])
                    mine["n"] = e["n"]
                    new.append(e)
                c["pending"] = None
                history = list(c["history"])
            if turns and save:
                save(talk["conv"], peer, history)
            _mark(peer, mine)
            if not r.get("more"):
                break
        _seen[peer] = dict(talk, events=r.get("events") or [])
        return _seen[peer], new


def canvas(peer, conv):
    ft = _ft()
    with _lock_of(peer):
        try:
            mine = json.loads(ft._code_meta(f"talk_canvas:{peer}") or "{}")
        except ValueError:
            mine = {}
        if mine.get("conv") != conv:
            mine = {"conv": conv, "v": 0, "html": ""}
        page, v = "", None
        while ft.contact_online(peer, fresh=True):
            r = _ask("GET", peer, f"talk/canvas?conv={conv}&start={len(page)}", None)
            if not isinstance(r, dict) or r.get("error") or "v" not in r:
                break
            if v is not None and r["v"] != v:
                page, v = "", None
                continue
            if r["v"] in (0, mine["v"]):
                break
            page, v = page + r["html"], r["v"]
            if not r.get("more"):
                mine = {"conv": conv, "v": v, "html": page}
                ft._code_meta(f"talk_canvas:{peer}", json.dumps(mine, ensure_ascii=False))
                break
        return {"v": mine["v"], "html": mine["html"]}


def heard(peer, ev):
    if ev.get("event") == "talk_state" and ev.get("talk"):
        _seen[peer] = ev["talk"]
    if ev.get("talk") and ev.get("event") in ("reply", "error", "cancelled", "iteration_limit"):
        threading.Thread(target=_after_turn, args=(peer, int(ev["talk"].get("n") or 0)), daemon=True,
                         name=f"talk-sync-{peer}").start()


def _after_turn(peer, n):
    try:
        for wait in (0.4, 1, 2, 4, 8):
            time.sleep(wait)
            talk, _new = sync(peer)
            if not talk or talk["n"] > n or (talk["n"] == n and not talk.get("running")):
                break
        if talk:
            _ft()._push_session_event(peer, "out", {"event": "talk_state", "talk": talk})
            if talk.get("canvas"):
                canvas(peer, talk["conv"])
        _listen(peer)
    except Exception as e:
        print(f"[TALK] {peer}: {e}", file=sys.stderr)


def _listen(peer):
    import fed_session
    ft = _ft()
    with ft._OUTBOUND_LOCK:
        o = ft._OUTBOUND_ORIGINATORS.get(peer)
    if o is None or not o.is_alive():
        o = fed_session.SessionOriginator(
            peer, on_event=lambda ev, _p=peer: ft._push_outbound_session_event(_p, ev))
        o._opened = True
        ft._register_outbound_originator(peer, o)

        def work(orig=o):
            try:
                orig.start(None, persistent=True)
            except Exception as e:
                print(f"[TALK] not listening to {peer!r}: {e}", file=sys.stderr)
            finally:
                with ft._OUTBOUND_LOCK:
                    if ft._OUTBOUND_ORIGINATORS.get(peer) is orig:
                        del ft._OUTBOUND_ORIGINATORS[peer]
        threading.Thread(target=work, daemon=True, name=f"talk-listen-{peer}").start()
    r = _ask("POST", peer, "talk/follow", {"sid": o.session_id})
    there = r.get("talk") if isinstance(r, dict) else None
    if there and _how(there) != _how(_seen.get(peer)):
        talk, _new = sync(peer)
        if talk:
            ft._push_session_event(peer, "out", {"event": "talk_state", "talk": talk})


def _how(v):
    v = v or {}
    return v.get("n"), bool(v.get("running")), (v.get("keep") or {}).get("state")


def _children():
    r = _ft().tool_fed_list_children()
    return [str(c.get("handle") or "") for c in r.get("children") or [] if c.get("online") and c.get("handle")]


def _open(peer, asked=False):
    try:
        talk, new = sync(peer)
        if not talk or talk["closed"]:
            if asked and "talk" in (_ask("GET", peer, "talk/state?after=0", None) or {}):
                _ft()._push_session_event(peer, "out", {"event": "talk_ready"})
            return
        with _lock_of(peer):
            mark = _mark(peer)
            if not asked and mark.get("hidden") and mark["hidden"] == (talk.get("keep") or {}).get("state"):
                return
            if mark.pop("hidden", None):
                _mark(peer, mark)
        _ft()._push_session_event(peer, "out", {
            "event": "talk_open", "talk": talk, "uuid": talk["conv"],
            "news": [{"n": e["n"], "by": e["by"], "at": e["at"], "end": e["end"], "end_at": e.get("end_at"),
                      "text": e["text"][:300], "said": e.get("said") or "",
                      "canvas": bool(e.get("canvas"))} for e in new]})
        _listen(peer)
    except Exception as e:
        print(f"[TALK] {peer}: {type(e).__name__}: {e}", file=sys.stderr)


def forget(peer, convs):
    with _guard:
        left = _to_forget()
        left += [[peer, c] for c in convs if c and [peer, c] not in left]
        _ft()._code_meta("talk_forget", json.dumps(left))
        if any(c and c in (_ft()._code_meta(f"talk_canvas:{peer}") or "")[:80] for c in convs):
            _ft()._code_meta(f"talk_canvas:{peer}", "")
    if left:
        threading.Thread(target=_forgetting, daemon=True, name="talk-forget").start()


def _to_forget():
    try:
        return json.loads(_ft()._code_meta("talk_forget") or "[]")
    except ValueError:
        return []


def _forgetting():
    for peer in sorted({p for p, _c in _to_forget()}):
        convs = [c for p, c in _to_forget() if p == peer]
        r = _ask("POST", peer, "talk/forget", {"convs": convs})
        if r.get("ok") or r.get("error") in (403, 404, 405):
            with _guard:
                _ft()._code_meta("talk_forget", json.dumps(
                    [x for x in _to_forget() if x[0] != peer or x[1] not in convs]))


def scan(only=""):
    peers = [only] if only else _children()
    for p in peers:
        threading.Thread(target=_open, args=(p, bool(only)), daemon=True, name=f"talk-scan-{p}").start()
    if _to_forget():
        threading.Thread(target=_forgetting, daemon=True, name="talk-forget").start()
    _renewing()
    return {"ok": True, "asked": peers}


def _renewing():
    global _loop
    with _guard:
        if _loop is None:
            _loop = threading.Thread(target=_renew, daemon=True, name="talk-renew")
            _loop.start()


def _renew():
    while True:
        time.sleep(RENEW_S)
        try:
            _forgetting()
        except Exception as e:
            print(f"[TALK] what was deleted is still there: {e}", file=sys.stderr)
        for peer in [p for p, v in list(_seen.items()) if v and not v.get("closed")]:
            try:
                if _mark(peer).get("hidden"):
                    _open(peer)
                    continue
                talk, new = sync(peer)
                if talk and new:
                    _ft()._push_session_event(peer, "out", {"event": "talk_open", "talk": talk, "uuid": talk["conv"],
                                                            "news": [], "missed": True})
                if talk:
                    _listen(peer)
            except Exception as e:
                print(f"[TALK] {peer}: {e}", file=sys.stderr)


def keep(peer, text, hours, tokens):
    r = _ask("POST", peer, "talk/keep", {"text": text, "hours": hours, "tokens": tokens})
    if r.get("ok"):
        _seen[peer] = r["talk"]
        _listen(peer)
        _renewing()
    return r


def stop(peer):
    r = _ask("POST", peer, "talk/stop", {})
    if r.get("ok") and r.get("talk"):
        _seen[peer] = r["talk"]
    return r


def close(peer):
    v = _seen.get(peer)
    if v is None:
        return False
    keep_ = (v.get("keep") or {}).get("state")
    r = _ask("POST", peer, "talk/end", {})
    still = bool(isinstance(r, dict) and r.get("still"))
    if still:
        with _lock_of(peer):
            _mark(peer, dict(_mark(peer), hidden=r.get("state") or keep_ or "on"))
    else:
        _seen.pop(peer, None)
    return still
