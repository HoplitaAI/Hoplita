import datetime as dt
import json
import re
import sys
import threading
import time
import uuid

import hoplita_kill
import pictures_sent
from hoplita_i18n import t

FOLLOW_S = 600
KEEP_TURNS = 400
KEEP_CHARS = 2_500_000
TURN_CHARS = 200_000
RESULT_CHARS = 2_000
PAGE_CHARS = 900_000
STRETCH_STEPS = 200
WAIT_MAX_S = 7 * 86400
RETRY_S = (60, 300, 900, 1800, 3600)
IDLE_ASKS = 3
_LAST_LINE = re.compile(
    r"\s*\[\s*(DONE|CONTINUE|ASK|WAIT)(?:\s+(\d+(?:[.,]\d+)?)\s*([smhd])[a-z]*)?\s*\]\s*$", re.I)
_UNIT = {"s": 1, "m": 60, "h": 3600, "d": 86400}
CANVAS_CHARS = 8_000_000
_JOURNAL = ("turn_start", "tool_call", "user_message")

_io = {}
_lock = threading.RLock()
_talk = None
_context = None
_now = {"events": [], "id": "", "cancel": None, "told": []}
_followers = {}
_bell = threading.Event()
_loop = None


def configure(get, put, run, stop_turn, withdraw, compact, owner, turn_lock, follower, log, unlog):
    _io.update(get=get, put=put, run=run, stop_turn=stop_turn, withdraw=withdraw, compact=compact,
               owner=owner, turn_lock=turn_lock, follower=follower, log=log, unlog=unlog)


def _blank(conv):
    return {"conv": conv, "n": 0, "first": 1, "closed": False, "running": None, "keep": None,
            "turns": [], "at": time.time(), "canvas": 0}


def _begin(conv, context):
    global _talk, _context
    for e in (_talk or {}).get("turns") or []:
        _io["put"](f"talk_turn:{e['n']}", "")
    _io["put"]("talk_canvas", "")
    _talk, _context = _blank(conv), context
    return _talk


def _load():
    global _talk, _context
    if _talk is None:
        try:
            _talk = json.loads(_io["get"]("talk") or "null")
            _context = json.loads(_io["get"]("talk_context") or "[]")
        except ValueError as e:
            print(f"[TALK] unreadable, started again: {e}", file=sys.stderr)
            _talk, _context = None, []
    return _talk


def _save(context=False):
    _io["put"]("talk", json.dumps(_talk, ensure_ascii=False))
    if context:
        _io["put"]("talk_context", json.dumps(_context, ensure_ascii=False, default=str))


def _slim(messages):
    out, size = [], 0
    for m in messages:
        m = dict(m)
        c = m.get("content")
        if isinstance(c, list):
            c = m["content"] = " ".join(str(p.get("text") or "") for p in c if isinstance(p, dict)).strip()
        if m.get("role") == "tool" and isinstance(c, str) and len(c) > RESULT_CHARS:
            m["content"] = c[:RESULT_CHARS] + f"\n[... {len(c) - RESULT_CHARS} more characters on the child]"
        size += len(json.dumps(m, ensure_ascii=False, default=str))
        out.append(m)
    if size > TURN_CHARS:
        tail, left = [], TURN_CHARS
        for m in reversed(out[1:]):
            left -= len(json.dumps(m, ensure_ascii=False, default=str))
            if left < 0:
                break
            tail.insert(0, m)
        while tail and tail[0].get("role") == "tool":
            tail.pop(0)
        out = out[:1] + tail
    return out


def _write_turn(entry, messages):
    text = json.dumps(messages, ensure_ascii=False, default=str)
    _io["put"](f"talk_turn:{entry['n']}", text)
    entry["size"] = len(text)
    turns = _talk["turns"]
    turns.append(entry)
    while len(turns) > 1 and (len(turns) > KEEP_TURNS or sum(x["size"] for x in turns) > KEEP_CHARS):
        _io["put"](f"talk_turn:{turns.pop(0)['n']}", "")


def view():
    with _lock:
        tk = _load()
        if not tk:
            return None
        run, k = tk.get("running"), tk.get("keep")
        last = tk["turns"][-1] if tk["turns"] else {}
        return {"conv": tk["conv"], "n": tk["n"], "closed": tk["closed"], "at": tk["at"],
                "canvas": tk.get("canvas", 0), "running": dict(run) if run else None, "keep": dict(k) if k else None,
                "last": {x: last.get(x) for x in ("n", "by", "at", "end_at", "end", "said", "canvas")} if last else None}


def read(after=0, conv=""):
    with _lock:
        v = view()
        if v is None:
            return {"talk": None, "turns": []}
        if conv and conv != v["conv"]:
            after = 0
        out, size, more = [], 0, False
        for e in _talk["turns"]:
            if e["n"] <= after:
                continue
            if out and size + e["size"] > PAGE_CHARS:
                more = True
                break
            size += e["size"]
            out.append(dict(e, messages=json.loads(_io["get"](f"talk_turn:{e['n']}") or "[]")))
        return {"talk": v, "turns": out, "more": more, "events": [] if more else list(_now["events"])}


def _painted(ev):
    with _lock:
        page = str(ev.get("html") or "")
        if ev.get("append"):
            page = (_io["get"]("talk_canvas") or "") + page
        if len(page) > CANVAS_CHARS:
            print(f"[TALK] a canvas of {len(page)} characters is not kept", file=sys.stderr)
            return ev
        _io["put"]("talk_canvas", page)
        _talk["canvas"] = _talk.get("canvas", 0) + 1
        _save()
        return dict(ev, conv=_talk["conv"], v=_talk["canvas"])


def canvas(conv, start=0):
    with _lock:
        tk = _load()
        if not tk or tk["conv"] != conv or not tk.get("canvas"):
            return {"v": 0, "html": "", "more": False}
        page = _io["get"]("talk_canvas") or ""
        end = start + PAGE_CHARS
        return {"v": tk["canvas"], "html": page[start:end], "more": end < len(page)}


def follow(sid):
    with _lock:
        f = _followers.get(sid)
        if f is None:
            f = _followers[sid] = _io["follower"](sid)
        f.at = time.time()


def unfollow(sid):
    with _lock:
        f = _followers.pop(sid, None)
    if f is not None:
        f.close()


def _tell(ev, but=""):
    now = time.time()
    with _lock:
        for sid in [s for s, f in _followers.items() if now - f.at > FOLLOW_S]:
            _followers.pop(sid).close()
        there = [f for s, f in _followers.items() if s != but]
    for f in there:
        try:
            f.send(ev)
        except Exception as e:
            print(f"[TALK] a window was not told: {e}", file=sys.stderr)


def _tell_state():
    _tell({"event": "talk_state", "talk": view()})


def _spent(ev):
    fresh = int(ev.get("prompt_tokens") or 0) - int(ev.get("cached_tokens") or 0)
    return max(0, fresh) + int(ev.get("completion_tokens") or 0)


def _turn(by, text, run, turn_id, said_to="", pictures=()):
    global _context
    with _lock:
        tk = _load()
        tk["n"] += 1
        entry = {"n": tk["n"], "by": by, "at": time.time(), "text": text[:4000]}
        tk["running"] = dict(entry, id=turn_id)
        tk["at"] = entry["at"]
        _now.update(events=[], id=turn_id, told=[])
        history = list(_context)
        _save()
    if by == "you":
        _io["log"](tk["conv"], "user", text)
    box = {"end": "", "said": "", "transcript": [], "tools": 0, "tokens": 0, "did": ""}

    def on_event(ev):
        et = ev.get("event")
        if et in _JOURNAL:
            with _lock:
                _now["events"].append(dict(ev, t_exec=time.time()))
                del _now["events"][:-400]
        if et == "canvas":
            ev = _painted(ev)
            entry["canvas"] = True
        elif et == "tool_call":
            box["tools"] += 1
        elif et == "tokens":
            box["tokens"] += _spent(ev)
        elif et in ("reply", "error", "cancelled", "iteration_limit"):
            box["end"] = et
            box["said"] = str(ev.get("reply") or ev.get("error") or "")
            box["did"] = str(ev.get("turn_record") or "")
            box["transcript"] = [m for m in ev.get("transcript") or [] if isinstance(m, dict) and m.get("role")]
            with _lock:
                ev = dict(ev, talk={"conv": tk["conv"], "n": tk["n"]})
                ev.pop("transcript", None)
        if by == "self" and et == "reply":
            ev = dict(ev, reply=_LAST_LINE.sub("", box["said"]).rstrip())
        _tell(ev, but=said_to)
        return ev

    _tell({"event": "user_message", "from": _io["owner"](), "text": text} if by == "you"
          else {"event": "talk_stretch", "n": (tk.get("keep") or {}).get("stretch", 0)}, but=said_to)
    _tell_state()
    try:
        run(history, on_event)
    except Exception as e:
        print(f"[TALK] turn {turn_id}: {e}", file=sys.stderr)
        on_event({"event": "error", "error": f"{type(e).__name__}: {e}"})
    end = box["end"] or "cancelled"
    said = {"reply": box["said"], "cancelled": "[Turn stopped]",
            "iteration_limit": "[The steps of this turn ran out before it was finished]"}.get(
                end, f"[Turn FAILED: {box['said'][:300]}]")
    msgs = [{"role": "user", "content": pictures_sent.content(text, pictures)}] + box["transcript"] + [{"role": "assistant", "content": said}]
    with _lock:
        shown = [{"role": "user", "content": text}] + msgs[1:]
        if by == "self":
            shown[-1] = {"role": "assistant", "content": _LAST_LINE.sub("", said).rstrip()}
        if end == "reply":
            _io["log"](tk["conv"], "assistant", shown[-1]["content"])
        _io["log"](tk["conv"], "tool", box["did"])
        entry.update(end=end, end_at=time.time(), said=shown[-1]["content"][:600], tools=box["tools"])
        _context = _context + msgs
        _write_turn(entry, _slim(shown))
        tk["running"], tk["at"] = None, entry["end_at"]
        _now.update(events=[], id="", cancel=None)
        told, _now["told"] = _now["told"], []
        _save(context=True)
    try:
        folded = _io["compact"](list(_context))
        if folded is not None:
            with _lock:
                _context = folded
                _save(context=True)
    except Exception as e:
        print(f"[TALK] not compacted: {e}", file=sys.stderr)
    return dict(box, end=end, unread=[m for m in told if _io["withdraw"](turn_id, m)])


def owner_turn(conv, message, history, run, turn_id, pictures=()):
    with _lock:
        tk = _load()
        if not tk or tk["conv"] != conv:
            if tk and (tk.get("keep") or {}).get("state") in ("on", "asks"):
                return False
            tk = _begin(conv, [m for m in history or [] if isinstance(m, dict)])
        tk["closed"] = False
    _turn("you", message, run, turn_id, said_to=turn_id, pictures=pictures)
    with _lock:
        k = tk.get("keep")
        if k and k["state"] == "asks":
            k.update(state="on", next_at=0, idle=0, why="")
            _save()
    _bell.set()
    _tell_state()
    return True


def say(message, said_from="", pictures=()):
    import fed_agent
    with _lock:
        tk = _load()
        run = (tk or {}).get("running")
        if not run or run["by"] != "self" or not fed_agent.inject(run["id"], pictures_sent.named(message, pictures)):
            return False
        _now["told"].append(pictures_sent.named(message, pictures))
        ev = {"event": "user_message", "from": _io["owner"](), "text": message, "t_exec": time.time()}
        _now["events"].append(ev)
    _tell(ev, but=said_from)
    return True


def keep(text, hours=0, tokens=0):
    text = (text or "").strip()
    if not text:
        return {"error": "it needs an objective"}
    with _lock:
        tk = _load()
        if tk is None:
            tk = _begin(uuid.uuid4().hex, [])
        now = time.time()
        tk["closed"] = False
        tk["keep"] = {"text": text, "since": now, "until": now + hours * 3600 if hours else 0,
                      "max_tokens": int(tokens or 0), "tokens": 0, "stretch": 0, "state": "on",
                      "next_at": 0, "why": "", "errors": 0, "idle": 0, "check": False, "cut": False}
        _save()
        _io["log"](tk["conv"], "user", text)
    _wake_loop()
    _tell_state()
    return {"ok": True, "talk": view()}


def stop():
    with _lock:
        tk = _load()
        k = (tk or {}).get("keep")
        if k and k["state"] in ("on", "asks"):
            k.update(state="stopped", next_at=0)
            _save()
        run = (tk or {}).get("running")
    if run:
        _io["stop_turn"](run["id"])
    _bell.set()
    _tell_state()
    return {"ok": True, "stopped": bool(run), "talk": view()}


def end():
    with _lock:
        tk = _load()
        if not tk:
            return {"ok": True}
        if (tk.get("keep") or {}).get("state") in ("on", "asks"):
            return {"ok": True, "still": True, "state": tk["keep"]["state"]}
        tk["closed"] = True
        _save()
        run = tk.get("running")
    if run:
        _io["stop_turn"](run["id"])
    return {"ok": True}


def forget(convs):
    global _talk, _context
    for conv in convs:
        _io["unlog"](conv)
    with _lock:
        tk = _load()
        if tk and tk["conv"] in convs and tk["closed"] and not tk.get("running"):
            for e in tk["turns"]:
                _io["put"](f"talk_turn:{e['n']}", "")
            _talk, _context = None, []
            _io["put"]("talk", "")
            _io["put"]("talk_context", "")
            _io["put"]("talk_canvas", "")
    return {"ok": True}


def how_it_stands(reply):
    m = _LAST_LINE.search(reply or "")
    if not m:
        return "", 0
    word = m.group(1).upper()
    secs = float((m.group(2) or "0").replace(",", ".")) * _UNIT.get((m.group(3) or "m").lower(), 60)
    return word, int(max(0, min(WAIT_MAX_S, secs)))


def _brief(k):
    from fed_agent import HARNESS_TAG
    left = t("talk.no_limit") if not k["until"] else _span(k["until"] - time.time())
    body = t("talk.p_check" if k["check"] else "talk.p_first" if k["stretch"] <= 1 else "talk.p_go_on",
             objective=k["text"], n=k["stretch"], left=left, now=dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    if k["cut"]:
        body = t("talk.p_cut") + "\n\n" + body
    return HARNESS_TAG + "\n" + body + "\n\n" + t("talk.p_last_line")


def _span(secs):
    secs = max(0, int(secs))
    d, h, m = secs // 86400, secs % 86400 // 3600, secs % 3600 // 60
    return f"{d} d {h} h" if d else f"{h} h {m} min" if h else f"{m} min"


def _stretch(k):
    with _lock:
        k["stretch"] += 1
        text, checking = _brief(k), k["check"]
        k["cut"] = False
        cancel = threading.Event()
        _now["cancel"] = cancel
        _save()
    turn_id = f"talk-{uuid.uuid4().hex[:10]}"

    def run(history, on_event):
        with hoplita_kill.enter(turn_id):
            try:
                _io["run"](text, history, on_event, cancel, turn_id, STRETCH_STEPS, k["text"] if checking else "")
            finally:
                hoplita_kill.release(turn_id)
    r = _turn("self", text, run, turn_id)
    word, wait = how_it_stands(r["said"])
    with _lock:
        k["tokens"] += r["tokens"]
        if k["state"] != "on":
            pass
        elif r["end"] == "error":
            k["why"] = r["said"][:300]
            k["next_at"] = time.time() + RETRY_S[min(k["errors"], len(RETRY_S) - 1)]
            k["errors"] += 1
        else:
            k.update(errors=0, why="", next_at=0)
            k["idle"] = 0 if r["tools"] or word == "WAIT" else k["idle"] + 1
            if word == "DONE" and checking:
                k["state"] = "done"
            elif word == "DONE":
                k["check"] = True
            elif word == "ASK" or k["idle"] >= IDLE_ASKS:
                k.update(state="asks", check=False)
            else:
                k["check"] = False
                if word == "WAIT":
                    k["next_at"] = time.time() + max(60, wait)
        _save()
    return r["unread"]


def _due():
    with _lock:
        tk = _load()
        k = (tk or {}).get("keep")
        if not k or k["state"] != "on":
            return None, 3600
        now = time.time()
        over = ("time" if k["until"] and now >= k["until"]
                else "tokens" if k["max_tokens"] and k["tokens"] >= k["max_tokens"] else "")
        if over:
            k.update(state="spent", why=over, next_at=0)
            _save()
            return None, 0
        if now < k["next_at"]:
            return None, min([k["next_at"] - now] + ([k["until"] - now] if k["until"] else []))
        return k, 0


def _run_loop():
    while True:
        try:
            k, wait = _due()
            if k is None:
                if not wait:
                    _tell_state()
                    continue
                _bell.wait(wait)
                _bell.clear()
                continue
            with _io["turn_lock"](_io["owner"]()):
                if _due()[0] is not k:
                    continue
                _tell_state()
                unread = _stretch(k)
            for m in unread:
                _answer(m)
            _tell_state()
        except Exception as e:
            print(f"[TALK] {type(e).__name__}: {e}", file=sys.stderr)
            time.sleep(30)


def _answer(message):
    cancel, turn_id = threading.Event(), f"talk-{uuid.uuid4().hex[:10]}"
    _now["cancel"] = cancel

    def run(history, on_event):
        with hoplita_kill.enter(turn_id):
            try:
                _io["run"](message, history, on_event, cancel, turn_id, None, "")
            finally:
                hoplita_kill.release(turn_id)
    with _io["turn_lock"](_io["owner"]()):
        _turn("you", message, run, turn_id)


def cancel_running(turn_id):
    with _lock:
        c = _now["cancel"] if _now["id"] == turn_id else None
    if c is None:
        return False
    c.set()
    hoplita_kill.kill(turn_id)
    return True


def _wake_loop():
    global _loop
    with _lock:
        if _loop is None or not _loop.is_alive():
            _loop = threading.Thread(target=_run_loop, daemon=True, name="talk-keep")
            _loop.start()
    _bell.set()


def resume():
    global _context
    with _lock:
        tk = _load()
        if not tk:
            return
        run = tk.get("running")
        if run:
            said = t("talk.cut")
            msgs = [{"role": "user", "content": run["text"]}, {"role": "assistant", "content": f"[{said}]"}]
            _context = _context + msgs
            _write_turn({"n": run["n"], "by": run["by"], "at": run["at"], "text": run["text"], "end": "cut",
                         "end_at": time.time(), "said": said, "tools": 0}, msgs)
            tk["running"] = None
            if tk.get("keep"):
                tk["keep"]["cut"] = True
            _save(context=True)
        going = (tk.get("keep") or {}).get("state") == "on"
    if going:
        _wake_loop()
