#!/usr/bin/env python3

import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid

import fed_inbound as inbound
import hoplita_version

STORE = "child_versions"
TYPE = "child.version"
_KEY, _TOLD = "my_update", "my_version_told"
STARTED = time.time()
LOG, EXIT = "update.log", "update.exit"
TAIL_LINES, TAIL_CHARS = 14, 1500
NO_END_S = 1800
SETTLE_S = 180
SILENT_S = 900
FRESH_S = 86400
LOOK_S = 600
ASK_S, ASK_SOON_S = 1800, 30

_lock = threading.RLock()
_watching = [False]
_looked = [0.0]
_asked = {}
_kids = {"at": 0.0, "of": set()}


def _ft():
    import fed_tools
    return fed_tools


def _log(text):
    print(f"[VERSION] {text}", file=sys.stderr)


def _path(name):
    import hoplita_paths
    return os.path.join(hoplita_paths.hoplita_base(), name)


def _meta(key):
    try:
        return json.loads(_ft()._sql().meta_get(key) or "null") or {}
    except ValueError:
        return {}


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _tail(offset):
    try:
        with open(_path(LOG), "rb") as fh:
            fh.seek(offset)
            text = fh.read()[-20_000:].decode("utf-8", "replace")
    except OSError:
        return ""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)
    lines = [ln.rstrip().rsplit("\r", 1)[-1] for ln in text.split("\n")]
    return "\n".join([ln for ln in lines if ln.strip()][-TAIL_LINES:])[-TAIL_CHARS:]


def _exit_code():
    try:
        with open(_path(EXIT), encoding="utf-8") as fh:
            return int(fh.read().strip())
    except (OSError, ValueError):
        return None


def _keep(up):
    _ft()._sql().meta_set(_KEY, json.dumps(up, ensure_ascii=False))


def tell(force=False):
    ft = _ft()
    owner = ft.my_owner()
    if not owner:
        return False
    with _lock:
        up = _meta(_KEY)
        said = {"v": 1, "gen": hoplita_version.GENERATION, "build": hoplita_version.BUILD,
                "os": sys.platform, "started": STARTED}
        if up and (up.get("state") == "running" or up.get("build") == hoplita_version.BUILD):
            said["update"] = {k: up[k] for k in ("id", "state", "from", "at", "tail", "why") if up.get(k)}
        code = hashlib.sha256(json.dumps({k: v for k, v in said.items() if k != "started"},
                                         sort_keys=True).encode()).hexdigest()[:16]
        if not force and ft._sql().meta_get(_TOLD) == code:
            return False
        r = ft._send_resource(owner, TYPE, said)
        if r.get("error"):
            _log(f"my owner was not told my version: {r['error']}")
            return False
        ft._sql().meta_set(_TOLD, code)
        return True


def update_asked(order, cmd, run, why=""):
    up = {"id": str(order or "")[:40], "from": hoplita_version.BUILD, "at": time.time(),
          "build": hoplita_version.BUILD}
    if cmd is None:
        _keep(dict(up, state="by_hand", why=why))
        tell()
        return ""
    import shlex
    try:
        os.remove(_path(EXIT))
    except OSError:
        pass
    up["offset"] = _size(_path(LOG))
    _keep(dict(up, state="running"))
    tell()
    try:
        how = run(f"{{ {cmd}\n}} >> {shlex.quote(_path(LOG))} 2>&1; "
                  f"echo $? > {shlex.quote(_path(EXIT))}")
    except Exception as e:
        _keep(dict(up, state="failed", tail=f"{type(e).__name__}: {e}"[:TAIL_CHARS]))
        tell()
        raise
    _watch()
    return how


def settle():
    with _lock:
        up = _meta(_KEY)
        if up.get("state") != "running":
            return True
        code, now = _exit_code(), time.time()
        changed = hoplita_version.BUILD != up.get("from")
        if code is None:
            if now - (STARTED if changed else up["at"]) < (SETTLE_S if changed else NO_END_S):
                return False
        if changed:
            up["state"] = "done"
        elif code == 0 and STARTED > up["at"]:
            up["state"] = "same"
        else:
            up["state"] = "failed"
        up["build"] = hoplita_version.BUILD
        if up["state"] == "failed" or code:
            up["tail"] = _tail(int(up.get("offset") or 0))
        _keep(up)
        _log(f"the update ended: {up['state']} ({up.get('from')} -> {up['build']}, exit {code})")
    tell()
    return True


def _watch():
    with _lock:
        if _watching[0]:
            return
        _watching[0] = True

    def go():
        try:
            while not settle():
                time.sleep(3)
        except Exception as e:
            _log(f"the update is no longer followed: {type(e).__name__}: {e}")
        finally:
            _watching[0] = False
    threading.Thread(target=go, daemon=True, name="update-watch").start()


def _rows():
    sql = _ft()._sql()
    if sql is None:
        return {}
    try:
        return {r["key"]: r for r in sql.load(STORE) or [] if isinstance(r, dict) and r.get("key")}
    except Exception as e:
        _log(f"the versions could not be read: {e}")
        return {}


def _my_children(fresh=False):
    import fed_family
    if fresh or time.time() - _kids["at"] > 60:
        _st, server_url, token = _ft()._require_session()
        kids = fed_family._my_children(server_url, token)
        _kids.update(at=time.time(), of=set(kids), on={h for h, k in kids.items() if k.get("online")})
    return _kids["of"]


def new_order():
    return uuid.uuid4().hex[:12]


def ordered(handle, order):
    row = _rows().get(handle) or {"key": handle}
    row = {k: v for k, v in row.items() if k != "update"}
    _ft()._sql().upsert(STORE, handle, dict(
        row, order={"id": order, "at": time.time(), "from": row.get("build") or ""}))


def _heard(who, p):
    rows = _rows()
    row, now = dict(rows.get(who) or {"key": who}), time.time()
    was, build = row.get("build") or "", str(p.get("build") or "")[:20]
    up = p.get("update") if isinstance(p.get("update"), dict) else None
    before, order = row.get("update") or {}, row.get("order")
    row.update(gen=int(p.get("gen") or 0), build=build, os=str(p.get("os") or "")[:20], said_at=now)
    if up and up.get("state") in ("running", "done", "same", "failed", "by_hand"):
        up = {k: str(up.get(k) or "")[:TAIL_CHARS] for k in ("id", "state", "from", "tail", "why")}
        if order and up["id"] != order["id"]:
            up = None
        elif (before.get("id"), before.get("state")) == (up["id"], up["state"]):
            up = before
        else:
            up["at"] = now
    else:
        up = None
        moved = build != (order["from"] if order else was)
        if order and order["from"] == "" and float(p.get("started") or 0) < order["at"]:
            row["order"] = order = dict(order, **{"from": build})
            moved = False
        if moved and (order or was):
            up = {"id": (order or {}).get("id") or "", "state": "done", "at": now,
                  "from": (order or {}).get("from") or was, "tail": "", "why": ""}
        elif not order:
            up = before or None
    if up:
        row["update"] = up
        row.pop("order", None)
    _ft()._sql().upsert(STORE, who, row)
    if up and up is not before and up["state"] != "running":
        _ft()._push_session_event(who, "in", {
            "event": "child_version", "state": up["state"], "from": up["from"], "build": build,
            "tail": up["tail"], "why": up["why"]})


def view(row, online):
    out = {"gen": row.get("gen"), "build": row.get("build") or "",
           "older": bool(row.get("build")) and row["build"] < hoplita_version.BUILD}
    now, order, up = time.time(), row.get("order"), row.get("update")
    if order:
        late = now - max(order["at"], row.get("said_at") or 0) > SILENT_S
        out["update"] = {"at": order["at"], "from": order["from"],
                         "state": "waiting" if not online else "silent" if late else "asked"}
    elif up and up["state"] == "running":
        out["update"] = dict(up, state="silent" if now - up["at"] > SILENT_S else "running")
    elif up and (up["state"] == "failed" or now - up["at"] < FRESH_S):
        out["update"] = dict(up)
    return out


def views(online):
    rows = _rows()
    if any(on and not (rows.get(h) or {}).get("build") and time.time() > _asked.get(h, 0)
           for h, on in online.items()):
        _looked[0] = 0.0
        _ft().sync_ring()
    return {h: view(rows.get(h) or {}, on) for h, on in online.items()}


def _look():
    if time.time() - _looked[0] < LOOK_S:
        return
    _looked[0] = time.time()
    rows = _rows()
    kids = _my_children(fresh=True)
    for gone in set(rows) - set(kids):
        _ft()._sql().delete(STORE, gone)
    for h in kids:
        if h in _kids["on"] and time.time() > _asked.get(h, 0) and not (rows.get(h) or {}).get("build"):
            r = _ft()._send_resource(h, TYPE, {"v": 1, "ask": True})
            _asked[h] = time.time() + (ASK_SOON_S if r.get("error") else ASK_S)


def pass_(has):
    try:
        import fed_family
        owner = _ft().my_owner()
        got = fed_family._take(TYPE) if has(TYPE) else []
        if owner:
            if _meta(_KEY).get("state") == "running":
                _watch()
            tell(force=bool(got))
            return
        for who, p in got:
            _heard(who, p)
        _look()
    except Exception as e:
        _log(f"not this time: {type(e).__name__}: {e}")


@inbound.rule(TYPE)
def _rule(o):
    if not isinstance(o.payload, dict):
        return inbound.DROP
    owner = _ft().my_owner()
    if owner:
        return inbound.TAKE if o.sender == owner else inbound.DROP
    try:
        return inbound.TAKE if o.sender in _my_children() or o.sender in _my_children(fresh=True) \
            else inbound.DROP
    except Exception:
        return inbound.WAIT
