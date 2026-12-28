#!/usr/bin/env python3

import json
import os
import time

CANVAS = "canvas"
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg")
_DRAWS = {"render_html", "dashboard_render"}
_SEES = {"canvas_see", "canvas_eval"}
_KEEP = 20
_SLACK = .05


def is_picture(path):
    return str(path).lower().endswith(PICTURES)


def _named(result):
    if isinstance(result, str):
        result = result.lstrip()
        if not result.startswith("{") or len(result) > 200_000:
            return []
        try:
            result = json.JSONDecoder().raw_decode(result)[0]
        except ValueError:
            return []
    if not isinstance(result, dict) or result.get("error"):
        return []
    pics = result.get("images")
    rows = [result, *(r for r in (pics if isinstance(pics, list) else []) if isinstance(r, dict))]
    return [v for r in rows for v in r.values()
            if isinstance(v, str) and len(v) < 1000 and os.path.isabs(v) and os.path.isfile(v)]


def _mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0


def note(made, name, files, result, since, runs, disk=lambda f: f):
    now = time.time()
    if name in _DRAWS:
        made.pop(CANVAS, None)
        made[CANVAS] = {"t": now, "m": 0, "seen": False}
    elif name in _SEES and CANVAS in made:
        made[CANVAS]["seen"] = True
    new = set()
    for f in {*files, *_named(result)}:
        m = _mtime(disk(f))
        works = files.get(f) == "wrote" or is_picture(f) if runs else files.get(f, True)
        if works and m >= since - _SLACK and (made.get(f) or {}).get("m") != m:
            new.add(f)
            made.pop(f, None)
            made[f] = {"t": now, "m": m, "seen": False}
        elif f in made and (not runs or not is_picture(f)):
            made[f]["seen"] = True
    if runs:
        for f, r in made.items():
            if f not in new and f != CANVAS and not is_picture(f):
                r["seen"] = True
    while len(made) > _KEEP:
        made.pop(next(iter(made)))


def things(made):
    return [{"what": f, "t": r["t"], "m": r["m"]} for f, r in reversed(list(made.items()))]


def left(agent):
    out = {"open": [str(i.get("goal") or "") for i in agent["intent"]
                    if str(i.get("status") or "").lower() != "done" and i.get("goal")][:6],
           "unseen": [f for f, r in agent["made"].items() if not r["seen"]][-6:],
           "objection": agent.get("objection") or "",
           "ended": agent.get("ended") or ""}
    return {k: v for k, v in out.items() if v}


def hear(agent, ev):
    et = ev.get("event")
    if et == "qa_result":
        agent["objection"] = " ".join(str(ev.get("why") or "").split())[:300] if ev.get("ok") is False else ""
    elif et == "error":
        agent["ended"] = " ".join(str(ev.get("error") or "?").split())[:300]
    elif et == "cancelled":
        agent["ended"] = "stopped"
    elif et == "reply":
        agent["ended"] = ""
