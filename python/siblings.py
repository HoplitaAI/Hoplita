#!/usr/bin/env python3

import os
import re
import shlex
import sys
import threading
import time
import uuid
from collections import deque

import outcome

MAX_TELLS = 6
MAX_TEXT = 2000
_KEEP_STEPS = 12
_KEEP_FILES = 60
_KEEP_IDLE = 40
_KEEP_MAIL = 10
_KEEP_TEXT = 800
KEEP_LINES, KEEP_S = 2000, 30 * 86400

_WRITES = {"edit_file", "Edit", "MultiEdit", "Write", "NotebookEdit", "code_apply_patch", "code_write_file", "code_undo",
           "code_reject_hunk"}
_RUNS = {"run_command", "exec_command", "background_run", "terminal_type", "Bash"}
_PATH_KEYS = ("path", "file", "file_path", "filepath", "filename", "notebook_path")

_LOCK = threading.RLock()
_LIVE = {}
_IDLE = {}
_MAIL = {}
_MAIL_CASE = {}
_MET = set()
_STORY = deque(maxlen=KEEP_LINES)
_SEQ = [0]
_FAR = {}
_CASE = {}
_INTO = {}
_TOLD_IN = set()
_ROWS = {"load": None, "save": None, "seen": set()}


def remember(load, save):
    with _LOCK:
        _ROWS.update(load=load, save=save)
        absorb()


def absorb():
    if _ROWS["load"] is None:
        return
    since = time.time() - KEEP_S
    with _LOCK:
        new = [s for s in _ROWS["load"]() or [] if isinstance(s, dict) and s.get("kind") and s.get("key")
               and s["key"] not in _ROWS["seen"] and (s.get("t") or 0) > since]
        for s in sorted(new, key=lambda s: s["t"]):
            _SEQ[0] += 1
            _STORY.append(dict(s, n=_SEQ[0]))
            _ROWS["seen"].add(s["key"])
            _learn(s)


def _learn(s):
    if s["kind"] == "joined":
        _INTO[s["case"]] = s["into"]
        return
    _TOLD_IN.add(_root(s.get("case") or ""))
    for k in ("wt", "ot"):
        if s.get(k):
            _CASE.setdefault(s[k], s.get("case") or "")
    if s.get("ot"):
        _TOLD_IN.add(s["ot"])


def _root(case):
    for _hop in range(50):
        if case not in _INTO:
            break
        case = _INTO[case]
    return case


def case_of(turn):
    with _LOCK:
        return _root(_CASE.setdefault(turn, turn))


def opening(turn):
    with _LOCK:
        a = _LIVE.get(turn)
        return a["asked"] if a and turn not in _TOLD_IN else ""


def errands_of(case):
    with _LOCK:
        case = _root(case)
        return {(s[who][4:], s[turn]) for s in _STORY if _root(s.get("case") or "") == case
                for who, turn in (("who", "wt"), ("other", "ot"))
                if str(s.get(who) or "").startswith("far:") and s.get(turn)}


def forget(case):
    with _LOCK:
        case = _root(case)
        gone = [s for s in _STORY if _root(s.get("case") or "") == case]
        for s in gone:
            _STORY.remove(s)
        return [s["key"] for s in gone if s.get("key")]


def _write(s):
    _SEQ[0] += 1
    s = dict(s, n=_SEQ[0], key=f"{s['t']:.3f}|{uuid.uuid4().hex[:8]}")
    _STORY.append(s)
    _ROWS["seen"].add(s["key"])
    _learn(s)
    save = _ROWS["save"]
    if save:
        def work():
            try:
                save({k: v for k, v in s.items() if k != "n"})
            except Exception as e:
                print(f"[SIBLINGS] the story was not kept: {e}", file=sys.stderr)
        threading.Thread(target=work, daemon=True, name="story-save").start()


def _note(kind, **facts):
    s = dict({"t": time.time(), "why": ""}, **facts, kind=kind)
    s.setdefault("wt", s["who"])
    if s.get("other"):
        s.setdefault("ot", s["other"])
    for k in ("wt", "ot"):
        if s.get(k):
            a = _LIVE.get(s[k]) or next((x for x in _IDLE.values() if x["id"] == s[k]), None)
            s[{"wt": "wk", "ot": "ok"}[k]] = (a["key"] if a else "") or s[k]
    if kind != "answered" and not s["why"]:
        s["why"] = opening(s["wt"])
    if s.get("text"):
        s["text"] = s["text"][:_KEEP_TEXT]
    s["why"] = s["why"][:_KEEP_TEXT]
    case = case_of(s["wt"])
    if s.get("ot"):
        other = case_of(s["ot"])
        if other != case:
            if other in _TOLD_IN and case in _TOLD_IN:
                _write({"kind": "joined", "case": other, "into": case, "t": s["t"]})
            elif other in _TOLD_IN:
                _CASE[s["wt"]] = case = other
            else:
                _CASE[s["ot"]] = case
    _write(dict(s, case=case))


def far(rows):
    with _LOCK:
        for h in [h for h in _FAR if h not in rows]:
            _FAR.pop(h)
        for h, r in rows.items():
            _FAR.setdefault(h, {"asked": {}}).update(card=r.get("card") or "", online=bool(r.get("online")))


def errand(e):
    with _LOCK:
        if e.get("turn"):
            a = _LIVE.get(e["turn"])
            if a is None or a["kind"]:
                return
            who, title, wt = a["id"], a["title"], a["id"]
        else:
            who, title, wt = "far:" + e["from"], e["from"], e["from_turn"]
            for k in (wt, e["to_turn"]):
                _CASE.setdefault(k, e["case"] or k)
        x = _FAR.setdefault(e["to"], {"card": "", "online": True, "asked": {}})
        if e["state"] == "asked":
            x["asked"][e["id"]] = " ".join(e["text"].split())[:160]
            x["online"] = True
        else:
            x["asked"].pop(e["id"], None)
        ends = [(who, title, wt), ("far:" + e["to"], e["to"], e["to_turn"])]
        if e["state"] != "asked":
            ends.reverse()
        _note(e["state"], who=ends[0][0], title=ends[0][1], other=ends[1][0], other_title=ends[1][1],
              wt=ends[0][2], ot=ends[1][2], text=e["text"], t=e["t"], why=e.get("why") or "")


def _far_picture():
    return [{"id": "far:" + h, "conv": "far:" + h, "key": "far:" + h, "title": h, "parent": "", "kind": "far",
             "live": bool(x["asked"]), "online": x["online"], "t0": 0, "intent": [], "files": {},
             "doing": next(reversed(x["asked"].values()), ""), "card": x["card"]}
            for h, x in _FAR.items()]


def join(turn_id, conv, title, parent="", cwd="", remap=None, kind="", holds=False,
         asked="", talks=False):
    with _LOCK:
        title = " ".join(str(title or "").split())[:80]
        before = None if parent or kind else _IDLE.pop(conv, None)
        a = {"id": turn_id, "conv": conv, "title": title, "kind": kind,
             "key": (turn_id if kind == "council" else f"{parent}/{title}" if kind == "seat"
                     else turn_id if parent else conv or turn_id),
             "box": [] if holds else None,
             "talks": bool(talks), "parent": parent, "cwd": cwd, "remap": remap, "t0": time.time(),
             "intent": [], "files": {}, "steps": deque(maxlen=_KEEP_STEPS),
             "made": dict(before["made"]) if before else {},
             "said": "", "tells": 0, "live": True, "asked": str(asked or title).strip()[:_KEEP_TEXT]}
        _LIVE[turn_id] = a
        if parent:
            _CASE.setdefault(turn_id, case_of(parent))


def waiting(turn_id):
    with _LOCK:
        a = _LIVE.get(turn_id)
        if not a or not a["conv"] or a["parent"] or a["kind"]:
            return []
        if a["conv"] in _MAIL_CASE:
            _CASE[turn_id] = _MAIL_CASE.pop(a["conv"])
            _TOLD_IN.add(turn_id)
        return _MAIL.pop(a["conv"], [])


def unread(turn_id):
    with _LOCK:
        a = _LIVE.get(turn_id)
        out = list(a["box"] or []) if a else []
        if out:
            a["box"] = []
        return out


def conclude(turn_id, text):
    with _LOCK:
        a = _LIVE.get(turn_id)
        if a and str(text or "").strip():
            a["said"], a["concluded"] = str(text).strip()[:8000], True
            _note("concluded", who=turn_id, title=a["title"], text=a["said"][:MAX_TEXT])


def leave(turn_id, unread=()):
    with _LOCK:
        a = _LIVE.pop(turn_id, None)
        if a is None:
            return
        a.update(live=False, t1=time.time())
        if not (a["parent"] or a["kind"]) and _root(case_of(turn_id)) in _TOLD_IN:
            _note("ended", who=turn_id, title=a["title"], text=a["said"],
                  made=outcome.things(a["made"])[:6], left=outcome.left(a))
        keep(a["conv"], list(unread) + list(a["box"] or []))
        for m in [m for m in _MET if turn_id in m[:2]]:
            _MET.discard(m)
        slot = a["id"] if a.get("concluded") else a["conv"]
        if slot and (a.get("concluded") or not (a["parent"] or a["kind"])):
            _IDLE.pop(slot, None)
            _IDLE[slot] = a
            while len(_IDLE) > _KEEP_IDLE:
                _IDLE.pop(next(iter(_IDLE)))


def hear(turn_id, ev):
    with _LOCK:
        a = _LIVE.get(turn_id)
        if a is None:
            return
        et = ev.get("event")
        outcome.hear(a, ev)
        if et == "intent":
            new = [dict(i) for i in ev.get("items") or [] if isinstance(i, dict)]
            if a.get("told_by") and new != a["intent"]:
                _note("changed", who=turn_id, title=a["title"],
                      after=a.pop("told_by"), doing=_doing(new))
            a["intent"] = new
        elif et == "said" and ev.get("text"):
            a["said"] = str(ev["text"])[:1500]
        elif et == "reply" and ev.get("reply") and not a["kind"]:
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


def _on_disk(a, f):
    if a["remap"]:
        root, where = (os.path.realpath(x) for x in a["remap"])
        if f.startswith(root + os.sep):
            return where + f[len(root):]
    return f


def _files_of(a, name, args):
    out = {}
    if name in _RUNS:
        line = str(args.get("command") or args.get("text") or "")[:4000]
        here = str(args.get("cwd") or a["cwd"] or os.getcwd())
        try:
            words = shlex.split(line)
        except ValueError:
            words = line.split()
        for before, w in zip(["", *words], words[:200]):
            wrote = w[:1] == ">" or before in (">", ">>", "tee", "-o", "--output")
            w = w.strip("();&|<>")
            if not re.search(r"[\w-]\.\w{1,8}$", w):
                continue
            p = os.path.join(os.path.expanduser(here), os.path.expanduser(w))
            if os.path.isfile(p):
                out[_real(a, p)] = "wrote" if wrote else True
        return out
    for k in _PATH_KEYS:
        v = args.get(k)
        if isinstance(v, str) and v.strip() and os.path.isfile(_real_disk(a, v)):
            out[_real(a, v)] = name in _WRITES
    return out


def _real_disk(a, path):
    p = os.path.expanduser(path)
    return p if os.path.isabs(p) else os.path.join(a["cwd"] or os.getcwd(), p)


def touched(turn_id, name, args, result=None):
    args = args if isinstance(args, dict) else {}
    with _LOCK:
        a = _LIVE.get(turn_id)
        if a is None:
            return []
        files = _files_of(a, name, args)
        outcome.note(a["made"], name, files, result, a["steps"][-1]["t"] if a["steps"] else a["t0"],
                     name in _RUNS, lambda f: _on_disk(a, f))
        a["steps"].append({"tool": name, "t": time.time(),
                           "what": " ".join(str(args.get("command") or args.get("path")
                                                or args.get("query") or "").split())[:160]})
        met = []
        alone = _apart(a)
        for f, works in files.items():
            a["files"][f] = a["files"].pop(f, False) or bool(works)
            while len(a["files"]) > _KEEP_FILES:
                a["files"].pop(next(iter(a["files"])))
            for b in _LIVE.values():
                if alone or _apart(b) or b is a or f not in b["files"] or not (a["files"][f] or b["files"][f]):
                    continue
                key = (*sorted((a["id"], b["id"])), f)
                if key in _MET:
                    continue
                _MET.add(key)
                met.append((b["id"], b["title"], f))
                _note("met", who=a["id"], title=a["title"], other=b["id"],
                      other_title=b["title"], file=f)
        return met


def _apart(a):
    return bool(a["kind"]) and not (a["kind"] == "seat" and a.get("talks"))


def _listed(x):
    return not _a_table(x) and (x["kind"] != "seat" or bool(x.get("talks")))


def _a_table(x):
    return x["kind"] == "council" and bool(x.get("talks"))


def _me(turn_id):
    a = _LIVE.get(turn_id)
    return a if a and not _apart(a) else None


def _shared(a, b):
    return [f for f in a["files"] if f in b["files"]]


def _find(me, who):
    who = str(who or "").strip()
    pool = [x for x in (*_LIVE.values(), *_IDLE.values())
            if x["id"] != me and _listed(x) and not (not x["live"] and x["conv"] == _LIVE[me]["conv"])]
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
    if x["kind"] == "council":
        out["council"] = "deliberating" if x["live"] and not x.get("concluded") else "concluded"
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
        me = _me(turn_id)
        if me is None:
            return {"error": "this turn does not see other agents"}
        rows = [_line(me, x) for x in (*_LIVE.values(), *_IDLE.values())
                if x is not me and _listed(x) and (x["live"] or x["conv"] != me["conv"])]
        rows.sort(key=lambda r: ("shares_with_you" not in r, r["state"] != "working"))
        return {"agents": rows}


def look(turn_id, who):
    with _LOCK:
        me = _me(turn_id)
        x = _find(turn_id, who) if me else None
        if x is None:
            return {"error": "no single agent by that name; list them for their ids"}
        return dict(_line(me, x), intent=x["intent"], files=list(x["files"])[-20:],
                    steps=[{"tool": s["tool"], "what": s["what"]} for s in x["steps"]],
                    last_said=x["said"])


def behind(turn_id, who):
    with _LOCK:
        x = _find(turn_id, who) if _me(turn_id) else None
        return {k: x[k] for k in ("id", "conv", "title", "said")} if x else None


def tell(turn_id, who, text, deliver):
    text = str(text or "").strip()
    if not text:
        return {"error": "nothing to say"}
    with _LOCK:
        me = _me(turn_id)
        x = _find(turn_id, who) if me else None
        if x is None:
            return {"error": "no single agent by that name; list them for their ids"}
        if _apart(x):
            return {"error": "a council hears nobody while it deliberates, so each seat thinks on "
                             "its own; its conclusion is there to read once it ends"}
        if me["tells"] >= MAX_TELLS:
            return {"error": f"this turn has already sent {MAX_TELLS} messages; go on with your own work"}
        if len(text) > MAX_TEXT:
            return {"error": f"too long: {len(text)} characters, at most {MAX_TEXT}"}
        me["tells"] += 1
        msg = f"{me['title']} (agent {me['id']}): {text}"
        if x["live"] and x["box"] is not None:
            x["box"].append(msg)
            now = True
        else:
            now = bool(x["live"] and deliver(x["id"], msg))
        if now:
            x["told_by"] = me["title"]
        elif x["conv"] and not x["parent"]:
            keep(x["conv"], [msg])
            _MAIL_CASE[x["conv"]] = case_of(me["id"])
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


def kind_of(turn_id):
    with _LOCK:
        return (_LIVE.get(turn_id) or {}).get("kind", "")


def is_in(turn_id):
    with _LOCK:
        return turn_id in _LIVE


def picture(since=0):
    with _LOCK:
        return {"agents": [{"id": x["id"], "conv": x["conv"], "title": x["title"],
                            "parent": x["parent"], "live": x["live"],
                            "kind": x["kind"], "key": x["key"], "t0": x["t0"],
                            "doing": _doing(x["intent"]), "intent": x["intent"],
                            "said": x["said"][:_KEEP_TEXT], "made": outcome.things(x["made"])[:8],
                            "left": {} if x["live"] else outcome.left(x),
                            "files": dict(x["files"])}
                           for x in (*_LIVE.values(), *_IDLE.values())] + _far_picture(),
                "story": [dict(s) for s in _STORY if s["n"] > since], "n": _SEQ[0]}
