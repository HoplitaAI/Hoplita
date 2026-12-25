#!/usr/bin/env python3

import os
import re
import shlex
import threading
import time
from collections import deque

MAX_TELLS = 6
MAX_TEXT = 2000
_KEEP_STEPS = 12
_KEEP_FILES = 60
_KEEP_IDLE = 40
_KEEP_MAIL = 10

_WRITES = {"edit_file", "code_apply_patch", "code_write_file", "code_undo",
           "code_reject_hunk"}
_RUNS = {"run_command", "exec_command", "background_run", "terminal_type"}
_PATH_KEYS = ("path", "file", "file_path", "filepath", "filename")

_LOCK = threading.RLock()
_LIVE = {}
_IDLE = {}
_MAIL = {}
_MET = set()
_STORY = deque(maxlen=500)
_SEQ = [0]


def _note(kind, **facts):
    _SEQ[0] += 1
    _STORY.append(dict(facts, n=_SEQ[0], kind=kind, t=time.time()))


def join(turn_id, conv, title, parent="", cwd="", remap=None):
    with _LOCK:
        a = {"id": turn_id, "conv": conv, "title": " ".join(str(title or "").split())[:80],
             "parent": parent, "cwd": cwd, "remap": remap, "t0": time.time(),
             "intent": [], "files": {}, "steps": deque(maxlen=_KEEP_STEPS),
             "said": "", "tells": 0, "live": True}
        _LIVE[turn_id] = a
        if not parent:
            _IDLE.pop(conv, None)


def waiting(turn_id):
    with _LOCK:
        a = _LIVE.get(turn_id)
        return _MAIL.pop(a["conv"], []) if a and a["conv"] and not a["parent"] else []


def leave(turn_id, unread=()):
    with _LOCK:
        a = _LIVE.pop(turn_id, None)
        if a is None:
            return
        a.update(live=False, t1=time.time())
        keep(a["conv"], list(unread))
        for m in [m for m in _MET if turn_id in m[:2]]:
            _MET.discard(m)
        if a["conv"] and not a["parent"]:
            _IDLE.pop(a["conv"], None)
            _IDLE[a["conv"]] = a
            while len(_IDLE) > _KEEP_IDLE:
                _IDLE.pop(next(iter(_IDLE)))


def hear(turn_id, ev):
    with _LOCK:
        a = _LIVE.get(turn_id)
        if a is None:
            return
        et = ev.get("event")
        if et == "intent":
            new = [dict(i) for i in ev.get("items") or [] if isinstance(i, dict)]
            if a.get("told_by") and new != a["intent"]:
                _note("changed", who=turn_id, title=a["title"],
                      after=a.pop("told_by"), doing=_doing(new))
            a["intent"] = new
        elif et == "said" and ev.get("text"):
            a["said"] = str(ev["text"])[:1500]
        elif et == "reply" and ev.get("reply"):
            a["said"] = str(ev["reply"])[:1500]


def _doing(items):
    return next((str(i.get("goal") or "") for i in items
                 if str(i.get("status") or "").lower() == "doing"), "")


def _real(a, path):
    p = os.path.expanduser(str(path))
    if not os.path.isabs(p):
        p = os.path.join(a["cwd"] or os.getcwd(), p)
    p = os.path.realpath(p)
    if a["remap"]:
        root, where = (os.path.realpath(x) for x in a["remap"])
        if p == where or p.startswith(where + os.sep):
            p = root + p[len(where):]
    return p


def _files_of(a, name, args):
    out = {}
    if name in _RUNS:
        line = str(args.get("command") or args.get("text") or "")[:4000]
        here = str(args.get("cwd") or a["cwd"] or os.getcwd())
        try:
            words = shlex.split(line)
        except ValueError:
            words = line.split()
        for w in words[:200]:
            w = w.strip("();&|<>")
            if not re.search(r"[\w-]\.\w{1,8}$", w):
                continue
            p = os.path.join(os.path.expanduser(here), os.path.expanduser(w))
            if os.path.isfile(p):
                out[_real(a, p)] = True
        return out
    for k in _PATH_KEYS:
        v = args.get(k)
        if isinstance(v, str) and v.strip() and os.path.isfile(_real_disk(a, v)):
            out[_real(a, v)] = name in _WRITES
    return out


def _real_disk(a, path):
    p = os.path.expanduser(path)
    return p if os.path.isabs(p) else os.path.join(a["cwd"] or os.getcwd(), p)


def touched(turn_id, name, args):
    args = args if isinstance(args, dict) else {}
    with _LOCK:
        a = _LIVE.get(turn_id)
        if a is None:
            return []
        a["steps"].append({"tool": name, "t": time.time(),
                           "what": " ".join(str(args.get("command") or args.get("path")
                                                or args.get("query") or "").split())[:160]})
        met = []
        for f, works in _files_of(a, name, args).items():
            a["files"][f] = a["files"].pop(f, False) or works
            while len(a["files"]) > _KEEP_FILES:
                a["files"].pop(next(iter(a["files"])))
            for b in _LIVE.values():
                if b is a or f not in b["files"] or not (a["files"][f] or b["files"][f]):
                    continue
                key = (*sorted((a["id"], b["id"])), f)
                if key in _MET:
                    continue
                _MET.add(key)
                met.append((b["id"], b["title"], f))
                _note("met", who=a["id"], title=a["title"], other=b["id"],
                      other_title=b["title"], file=f)
        return met


def _shared(a, b):
    return [f for f in a["files"] if f in b["files"]]


def _find(me, who):
    who = str(who or "").strip()
    pool = [x for x in (*_LIVE.values(), *_IDLE.values())
            if x["id"] != me and not (not x["live"] and x["conv"] == _LIVE[me]["conv"])]
    hit = [x for x in pool if x["id"] == who]
    if not hit and who:
        low = who.lower()
        hit = [x for x in pool if x["title"].lower() == low] or \
              [x for x in pool if low in x["title"].lower()]
    return hit[0] if len(hit) == 1 else None


def _line(me, x):
    now = time.time()
    out = {"id": x["id"], "title": x["title"],
           "state": "working" if x["live"] else "idle",
           "for_s" if x["live"] else "idle_s": int(now - (x["t0"] if x["live"] else x["t1"]))}
    if _doing(x["intent"]) and x["live"]:
        out["doing"] = _doing(x["intent"])
    if x["parent"]:
        out["part_of"] = x["parent"]
    both = _shared(me, x)
    if both:
        out["shares_with_you"] = both[:8]
    return out


def others(turn_id):
    with _LOCK:
        me = _LIVE.get(turn_id)
        if me is None:
            return {"error": "this turn does not see other agents"}
        rows = [_line(me, x) for x in (*_LIVE.values(), *_IDLE.values())
                if x is not me and (x["live"] or x["conv"] != me["conv"])]
        rows.sort(key=lambda r: ("shares_with_you" not in r, r["state"] != "working"))
        return {"agents": rows}


def look(turn_id, who):
    with _LOCK:
        me = _LIVE.get(turn_id)
        x = _find(turn_id, who) if me else None
        if x is None:
            return {"error": "no single agent by that name; list them for their ids"}
        return dict(_line(me, x), intent=x["intent"], files=list(x["files"])[-20:],
                    steps=[{"tool": s["tool"], "what": s["what"]} for s in x["steps"]],
                    last_said=x["said"])


def behind(turn_id, who):
    with _LOCK:
        x = _find(turn_id, who) if turn_id in _LIVE else None
        return {k: x[k] for k in ("id", "conv", "title", "said")} if x else None


def tell(turn_id, who, text, deliver):
    text = str(text or "").strip()
    if not text:
        return {"error": "nothing to say"}
    with _LOCK:
        me = _LIVE.get(turn_id)
        x = _find(turn_id, who) if me else None
        if x is None:
            return {"error": "no single agent by that name; list them for their ids"}
        if me["tells"] >= MAX_TELLS:
            return {"error": f"this turn has already sent {MAX_TELLS} messages; go on with your own work"}
        if len(text) > MAX_TEXT:
            return {"error": f"too long: {len(text)} characters, at most {MAX_TEXT}"}
        me["tells"] += 1
        msg = f"{me['title']} (agent {me['id']}): {text}"
        now = bool(x["live"] and deliver(x["id"], msg))
        if now:
            x["told_by"] = me["title"]
        elif x["conv"] and not x["parent"]:
            keep(x["conv"], [msg])
        else:
            return {"error": "that agent has just finished and will not read it"}
        _note("told", who=me["id"], title=me["title"], other=x["id"],
              other_title=x["title"], text=text, read_now=now)
        return {"ok": True, "to": x["title"],
                "read": "now" if now else "when its next turn starts"}


def keep(conv, msgs):
    if conv and msgs:
        with _LOCK:
            box = _MAIL.setdefault(conv, [])
            box.extend(msgs)
            del box[:-_KEEP_MAIL]


def drop(turn_id):
    with _LOCK:
        a = _LIVE.pop(turn_id, None)
        if a:
            _IDLE.pop(a["conv"], None)
            _MAIL.pop(a["conv"], None)


def is_in(turn_id):
    with _LOCK:
        return turn_id in _LIVE


def picture(since=0):
    with _LOCK:
        return {"agents": [{"id": x["id"], "conv": x["conv"], "title": x["title"],
                            "parent": x["parent"], "live": x["live"], "t0": x["t0"],
                            "doing": _doing(x["intent"]), "intent": x["intent"],
                            "files": dict(x["files"])}
                           for x in (*_LIVE.values(), *_IDLE.values())],
                "story": [dict(s) for s in _STORY if s["n"] > since], "n": _SEQ[0]}
