import hashlib
import json
import os
import signal
import subprocess
import threading
import time
import uuid as _uuid

EVENT_PREFIX = "[BACKGROUND EVENT]"

MIN_EVERY_S = 5
DEFAULT_EVERY_S = 30
PROBE_TIMEOUT_S = 120
FAILS_ROUNDS = 3
FAILS_S = 300
TERMINAL_WAIT_S = 15
RESULT_CHARS = 4000
PREVIEW_CHARS = 400
OUTPUT_TAIL = 5000
KEEP_DONE_S = 24 * 3600
KEEP_OUTPUT_S = 7 * 24 * 3600
EVENTS_MAX = 200
WAKES = ("change", "always")
PROBES = ("file", "command", "tool", "terminal")
NOT_IN_BACKGROUND = frozenset({
    "background_run", "background_watch", "background_stop",
    "background_list", "use_tool", "intent", "load_tools",
    "plan_and_orchestrate", "call_council", "sticky_note"})
_VOLATILE = ("duration_s", "elapsed_s", "timestamp", "at", "now")
WINDOW_TOOLS = frozenset({"terminal_tabs", "terminal_open", "terminal_type",
                          "terminal_screen"})
DANGEROUS = ("rm -rf /", "format c:", "mkfs", "dd if=/dev/zero")

_LOCK = threading.RLock()
_JOBS = {}
_EVENTS = []
_PROCS = {}
_HOME = ""
_RUN = None
_DELIVER = None
_MAX = None
_WINDOW = None
_STARTED = False
_WAKE = threading.Event()
CURRENT = threading.local()


def configure(home, run_fn=None, deliver_fn=None, max_fn=None, window_fn=None,
              fence_fn=None, may_fn=None, sql_fn=None):
    global _HOME, _RUN, _DELIVER, _MAX, _WINDOW, _FENCE, _MAY, _SQL
    _HOME = home or ""
    _RUN = run_fn
    _DELIVER = deliver_fn
    _MAX = max_fn
    _WINDOW = window_fn
    _FENCE = fence_fn
    _MAY = may_fn
    _SQL = sql_fn


_FENCE = None
_MAY = None
_SQL = None
_KEPT = "background_jobs"
_PROBE_DOOR = {"command": "exec_command", "terminal": "terminal_screen"}


def _fence_of(where):
    try:
        return _FENCE(*(where or ("", ""))) if _FENCE else None
    except Exception:
        return None


def _out_dir():
    import tempfile
    d = os.path.join(_HOME or tempfile.gettempdir(), "background")
    os.makedirs(d, exist_ok=True)
    return d


def output_path(stem):
    return os.path.join(_out_dir(), f"{stem}.out")


def _new_id():
    return _uuid.uuid4().hex[:8]


def _now():
    return time.time()


def current_job():
    return getattr(CURRENT, "job", "") or ""


def register_process(job_id, proc):
    if job_id:
        with _LOCK:
            _PROCS[job_id] = proc


def _unregister_process(job_id):
    with _LOCK:
        _PROCS.pop(job_id, None)


def ceiling():
    try:
        n = int(_MAX()) if _MAX else 8
    except Exception:
        n = 8
    return max(1, n)


def _live():
    return [j for j in _JOBS.values() if j["state"] == "live"]


def _public(j):
    keys = ("id", "kind", "label", "conv", "tab", "turn", "tool", "state",
            "created", "ended", "every_s", "wake", "until_s", "fires",
            "rounds", "last_preview", "result", "delegated", "output_path",
            "probe")
    out = {k: j.get(k) for k in keys if k in j}
    if j.get("state") == "live":
        out["age_s"] = int(_now() - j.get("created", _now()))
    return out


def _vault():
    try:
        return _SQL() if _SQL else None
    except Exception:
        return None


def _private():
    return ""


def private_of(job_id):
    return str((_JOBS.get(job_id) or {}).get("private") or "")


PRIVATE = _private


def forget(conv):
    if not conv:
        return 0
    with _LOCK:
        ids = [k for k, j in _JOBS.items() if j.get("private") and conv in (j.get("conv"), j.get("tab"))]
        for k in ids:
            _JOBS.pop(k, None)
    return len(ids)


def _save():
    sql = _vault()
    if sql is None:
        return
    with _LOCK:
        jobs = [{k: v for k, v in j.items() if k not in ("busy",)}
                for j in _JOBS.values() if not j.get("private")]
    try:
        sql.meta_set(_KEPT, json.dumps(jobs, ensure_ascii=False, default=str))
    except Exception as e:
        print(f"[BACKGROUND] the jobs could not be kept: {e}")


def _load():
    sql = _vault()
    if sql is None:
        return []
    try:
        return json.loads(sql.meta_get(_KEPT) or "[]") or []
    except Exception as e:
        print(f"[BACKGROUND] the jobs of last time could not be read: {e}")
        return []


def start():
    global _STARTED
    if _STARTED:
        return
    _STARTED = True
    now = _now()
    for j in _load():
        if not isinstance(j, dict) or not j.get("id"):
            continue
        j.setdefault("fires", 0)
        j.setdefault("rounds", 0)
        j["busy"] = False
        if j.get("state") == "live":
            j["state"] = "lost" if j.get("kind") == "run" else "stopped"
            j["why"] = "HOPLITA was closed"
            j["ended"] = now
        if j.get("state") != "live" and now - float(j.get("ended") or 0) > KEEP_DONE_S:
            continue
        with _LOCK:
            _JOBS[j["id"]] = j
    _save()
    try:
        for name in os.listdir(_out_dir()):
            fp = os.path.join(_out_dir(), name)
            if now - os.path.getmtime(fp) > KEEP_OUTPUT_S:
                os.remove(fp)
    except Exception:
        pass
    threading.Thread(target=_scheduler, daemon=True,
                     name="background-watch").start()


def new_run(conv, tab, turn, tool, arguments, label="", delegated=False):
    tool = (tool or "").strip()
    if not tool:
        import fed_agent
        return fed_agent.bad_arguments(
            "background_run", "`tool` must be the exact name of the tool to run")
    if tool in NOT_IN_BACKGROUND:
        return {"error": f"'{tool}' cannot run in the background: call it "
                         "directly."}
    with _LOCK:
        if len(_live()) >= ceiling():
            return {"error": f"the ceiling of live background jobs "
                             f"({ceiling()}, [CHAT] max_threads) is reached. "
                             "Stop one you no longer need with "
                             "background_stop, or wait for one to end."}
        j = {"id": _new_id(), "kind": "run", "label": (label or tool)[:80],
             "conv": conv or "", "tab": tab or "", "turn": turn or "",
             "tool": tool, "arguments": arguments if isinstance(arguments, dict) else {},
             "state": "live", "created": _now(), "delegated": bool(delegated),
             "fires": 0, "rounds": 0, "busy": False}
        if PRIVATE():
            j["private"] = PRIVATE()
        _JOBS[j["id"]] = j
    _save()
    return j


def start_run(job, work):
    def _go():
        CURRENT.job = job["id"]
        try:
            import hoplita_kill
            _scope = hoplita_kill.enter("")
        except Exception:
            import contextlib
            _scope = contextlib.nullcontext()
        try:
            with _scope:
                res = work()
        except Exception as e:
            finish(job["id"], None, error=str(e))
        else:
            finish(job["id"], res)
        finally:
            CURRENT.job = ""
    threading.Thread(target=_go, daemon=True,
                     name=f"background-{job['id']}").start()


def finish(job_id, result, error=None):
    with _LOCK:
        j = _JOBS.get(job_id)
        if j is None or j["state"] != "live":
            return None
        j["state"] = "failed" if error else "done"
        j["ended"] = _now()
        text = _result_text(result, error)
        j["result"] = text[:PREVIEW_CHARS]
        if j.get("output_path") is None:
            j["output_path"] = _output_of(result)
    _unregister_process(job_id)
    _save()
    _emit(j, "failed" if error else "finished", _text_finished(j, text))
    return j


def _output_of(result):
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except Exception:
            return ""
    return str((result or {}).get("output_path") or "") if isinstance(result, dict) else ""


def _result_text(result, error=None):
    if error:
        return f"error: {error}"
    if isinstance(result, str):
        return result
    try:
        return json.dumps(result, ensure_ascii=False)
    except Exception:
        return str(result)


def new_watch(conv, tab, turn, label, probe, every_s=DEFAULT_EVERY_S,
              wake="change", until_s=0, job_id="", blocked=None):
    try:
        every_s = max(MIN_EVERY_S, int(every_s or DEFAULT_EVERY_S))
    except Exception:
        every_s = DEFAULT_EVERY_S
    try:
        until_s = max(0, int(until_s or 0))
    except Exception:
        until_s = 0
    wake = (wake or "change").strip().lower()
    if wake not in WAKES:
        return {"error": f"`wake` is one of {list(WAKES)}."}
    if job_id:
        with _LOCK:
            j = _JOBS.get(job_id)
            if j is None or j.get("kind") != "watch" or j["state"] != "live":
                return {"error": f"no live watch '{job_id}'. background_list "
                                 "shows what is live."}
            j["every_s"], j["wake"], j["until_s"] = every_s, wake, until_s
            if label:
                j["label"] = label[:80]
            j["next_at"] = min(float(j.get("next_at") or 0), _now() + every_s)
        _save()
        return {"job": j, "updated": True}
    err = _check_probe(probe, blocked)
    if err:
        return {"error": err}
    with _LOCK:
        if len(_live()) >= ceiling():
            return {"error": f"the ceiling of live background jobs "
                             f"({ceiling()}, [CHAT] max_threads) is reached. "
                             "Stop one you no longer need with "
                             "background_stop, or wait for one to end."}
    if probe.get("kind") == "terminal" and probe.get("text") \
            and not isinstance(probe.get("text_from"), int):
        with _LOCK:
            _at = [int(o["probe"]["fired_at"]) for o in _JOBS.values()
                   if o.get("kind") == "watch" and (o.get("conv") or "") == (conv or "")
                   and (o.get("probe") or {}).get("kind") == "terminal"
                   and str(o["probe"].get("terminal")) == str(probe.get("terminal"))
                   and o["probe"].get("text") == probe.get("text")
                   and isinstance(o["probe"].get("fired_at"), int)]
        if _at:
            probe = dict(probe, text_from=max(_at))
    h, pv, _full = _probe(probe, where=(conv or "", tab or ""))
    with _LOCK:
        j = {"id": _new_id(), "kind": "watch",
             "label": (label or _probe_label(probe))[:80],
             "conv": conv or "", "tab": tab or "", "turn": turn or "",
             "tool": probe.get("tool", "") if probe.get("kind") == "tool" else "",
             "probe": dict(probe), "every_s": every_s, "wake": wake,
             "until_s": until_s, "state": "live", "created": _now(),
             "fires": 0, "rounds": 0, "busy": False,
             "last_hash": h, "last_preview": pv,
             "next_at": _now() + (0 if probe.get("kind") == "terminal" else every_s)}
        if isinstance(_full, dict) and isinstance(_full.get("printed"), int):
            j["printed"] = _full["printed"]
        if PRIVATE():
            j["private"] = PRIVATE()
        _JOBS[j["id"]] = j
    _save()
    return {"job": j, "baseline": pv}


def _check_probe(probe, blocked):
    if not isinstance(probe, dict) or probe.get("kind") not in PROBES:
        return ("a watch needs ONE of: `file` (a path), `command` (a shell "
                "command) or `tool` + `arguments`.")
    k = probe["kind"]
    if k == "file" and not (probe.get("path") or "").strip():
        return "`file` needs a path."
    if k == "command":
        c = (probe.get("command") or "").strip()
        if not c:
            return "`command` is empty."
        if any(d in c.lower() for d in DANGEROUS):
            return "Blocked"
        if callable(blocked) and blocked("exec_command"):
            return "a `command` probe needs exec_command, which is not available to this agent."
    if k == "tool":
        t = (probe.get("tool") or "").strip()
        if not t:
            return "`tool` needs the tool's exact name."
        if t in NOT_IN_BACKGROUND:
            return f"'{t}' cannot be a probe."
        if t in WINDOW_TOOLS:
            return ("a terminal is watched with `terminal` (its number or "
                    "name), not by calling a terminal tool each round.")
        if callable(blocked) and blocked(t):
            return f"'{t}' is not available to this agent."
    if k == "terminal":
        if not str(probe.get("terminal") or "").strip():
            return "`terminal` needs the terminal's number or name (terminal_tabs)."
        if callable(blocked) and blocked("terminal_screen"):
            return "'terminal_screen' is not available to this agent."
    return ""


def _probe_label(probe):
    k = probe.get("kind")
    if k == "file":
        return os.path.basename(probe.get("path", "")) or "file"
    if k == "command":
        return (probe.get("command") or "")[:40]
    if k == "terminal":
        return f"terminal {probe.get('terminal')}"
    return probe.get("tool") or "tool"


def _hash(obj):
    if isinstance(obj, dict):
        obj = {k: v for k, v in obj.items() if k not in _VOLATILE}
    try:
        s = json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        s = str(obj)
    return hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()


def _probe(probe, where=("", ""), still_s=0, wait_s=0, since=None):
    k = (probe or {}).get("kind")
    door = _PROBE_DOOR.get(k)
    try:
        if door and _MAY and not _MAY(door):
            st = {"error": f"'{door}' is not available here", "refused": True}
            return _hash(st), f"error: {st['error']}", st
        if k == "terminal":
            return _probe_terminal(probe, where, still_s, wait_s, since)
        if k == "file":
            p = os.path.expanduser(probe.get("path") or "")
            if not os.path.exists(p):
                st = {"exists": False}
                pv = f"{p}: missing"
            else:
                s = os.stat(p)
                st = {"exists": True, "size": s.st_size, "mtime": int(s.st_mtime),
                      "dir": os.path.isdir(p)}
                pv = (f"{p}: {'folder' if st['dir'] else 'file'}, {s.st_size} bytes, "
                      f"modified {time.strftime('%H:%M:%S', time.localtime(s.st_mtime))}")
            return _hash(st), pv, st
        if k == "command":
            r = run_shell(probe.get("command") or "", probe.get("cwd") or None,
                          timeout=PROBE_TIMEOUT_S, capture_only=True,
                          fence=_fence_of(where))
            st = {"exit_code": r.get("exit_code"), "output": r.get("output", "")}
            if r.get("error"):
                st["error"] = r["error"]
            pv = f"exit {st.get('exit_code')}: {(st.get('output') or st.get('error') or '')[:PREVIEW_CHARS]}"
            return _hash(st), pv, st
        if k == "tool":
            if _RUN is None:
                st = {"error": "no tool runner here"}
            else:
                st = _RUN(probe.get("tool") or "", probe.get("arguments") or {})
            if isinstance(st, str):
                try:
                    st = json.loads(st)
                except Exception:
                    pass
            pv = _result_text(st)[:PREVIEW_CHARS]
            return _hash(st), pv, st
    except Exception as e:
        st = {"error": str(e)}
        return _hash(st), f"error: {e}"[:PREVIEW_CHARS], st
    st = {"error": "unknown probe"}
    return _hash(st), "unknown probe", st


def _probe_terminal(probe, where, still_s, wait_s, since=None):
    if _WINDOW is None:
        st = {"error": "no window here: terminals live in the HOPLITA window"}
        return _hash(st), st["error"], st
    text = str(probe.get("text") or "")
    speaks = bool(probe.get("output")) and not text
    args = {"tab": str(probe.get("terminal") or "")}
    if speaks:
        args["_since"] = since if isinstance(since, int) else -1
    if text:
        args["_text_from"] = probe.get("text_from") if isinstance(
            probe.get("text_from"), int) else -1
    if wait_s:
        args["wait"] = wait_s
        if text:
            args["until_text"] = text
        elif speaks:
            args["until_output"] = True
        else:
            args["until_still"] = still_s
    r = _WINDOW(where[0], where[1], "terminal_screen", args)
    if isinstance(r, str):
        try:
            r = json.loads(r)
        except Exception:
            r = {"error": r}
    if not isinstance(r, dict) or r.get("screen") is None:
        st = {"error": str((r or {}).get("error") if isinstance(r, dict) else r)}
        return _hash(st), f"error: {st['error']}"[:PREVIEW_CHARS], st
    screen = str(r.get("screen") or "")
    if text and isinstance(r.get("text_from"), int):
        probe["text_from"] = r["text_from"]
    ended = bool(text and r.get("ended") and not r.get("met"))
    if text:
        probe["ended"] = ended
    hit = bool(r.get("met")) or ended
    st = ({"shows": bool(r.get("met")), "ended": ended} if text
          else {"spoke": hit} if speaks else {"still": hit})
    tail = "\n".join(ln for ln in screen.split("\n") if ln.strip())[-PREVIEW_CHARS:]
    return _hash(st), tail, {**st, "hit": hit, "printed": r.get("printed"),
                             "met_at": r.get("met_at")}


def _scheduler():
    while True:
        _WAKE.wait(1.0)
        _WAKE.clear()
        now = _now()
        due = []
        with _LOCK:
            for j in _live():
                if j.get("kind") != "watch" or j.get("busy"):
                    continue
                if float(j.get("next_at") or 0) <= now:
                    j["busy"] = True
                    j["next_at"] = now + float(j.get("every_s") or DEFAULT_EVERY_S)
                    due.append(j)
        for j in due:
            threading.Thread(target=_round, args=(j,), daemon=True,
                             name=f"watch-{j['id']}").start()


def _failed(st):
    if not isinstance(st, dict) or st.get("refused"):
        return False
    code = st.get("status")
    return bool(st.get("error")) or (isinstance(code, int) and code >= 400)


def _round(j):
    CURRENT.job = j["id"]
    try:
        _term = (j.get("probe") or {}).get("kind") == "terminal"
        h, pv, _full = _probe(j.get("probe") or {}, where=(j.get("conv") or "",
                              j.get("tab") or ""), still_s=j.get("every_s"),
                              wait_s=TERMINAL_WAIT_S if _term else 0,
                              since=j.get("printed"))
        with _LOCK:
            if j["state"] != "live":
                return
            j["rounds"] = int(j.get("rounds") or 0) + 1
            changed = h != j.get("last_hash")
            before = j.get("last_preview") or ""
            failing = (j.get("wake") != "always" and (j.get("probe") or {}).get("kind") in ("tool", "command")
                       and changed and _failed(_full))
            if failing and j.get("told_failing"):
                changed = False
            elif failing:
                j["failing"] = int(j.get("failing") or 0) + 1
                j.setdefault("failing_since", _now())
                changed = (j["failing"] >= FAILS_ROUNDS and _now() - j["failing_since"] >= FAILS_S)
                j["told_failing"] = changed
            else:
                changed = changed or bool(j.get("told_failing"))
                if j.get("told_failing"):
                    before = "it was failing"
                for k in ("failing", "failing_since", "told_failing"):
                    j.pop(k, None)
                j["last_hash"], j["last_preview"] = h, pv
            fire = changed or j.get("wake") == "always"
            if _term:
                _full = _full if isinstance(_full, dict) else {}
                _hit = bool(_full.get("hit"))
                if isinstance(_full.get("printed"), int):
                    j["printed"] = _full["printed"]
                fire = fire and _hit
                if not _hit and not (_full or {}).get("error"):
                    j["next_at"] = _now()
                    _WAKE.set()
            if fire:
                j["fires"] = int(j.get("fires") or 0) + 1
                if _term and isinstance(_full.get("met_at"), int):
                    j["probe"]["fired_at"] = _full["met_at"]
            over = (j.get("until_s") and
                    _now() - float(j.get("created") or 0) >= float(j["until_s"]))
            if over:
                j["state"] = "done"
                j["ended"] = _now()
        if fire:
            _emit(j, "fired", _text_fired(j, before, pv, changed))
            _save()
        if over:
            _emit(j, "ended", _text_ended(j, "its time limit passed"))
            _save()
    finally:
        with _LOCK:
            j["busy"] = False


def stop(job_id, why="stopped"):
    with _LOCK:
        j = _JOBS.get(job_id)
        if j is None:
            return None
        was_live = j["state"] == "live"
        if was_live:
            j["state"] = "stopped"
            j["ended"] = _now()
            j["why"] = why
        proc = _PROCS.pop(job_id, None)
    if proc is not None:
        _kill(proc)
    if was_live:
        _save()
    return j


def stop_conv(conv="", tab="", why="conversation closed"):
    out = []
    with _LOCK:
        ids = [j["id"] for j in _live()
               if (conv and j.get("conv") == conv) or (tab and j.get("tab") == tab)]
    for i in ids:
        j = stop(i, why)
        if j is not None:
            out.append(j["id"])
    return out


def get(job_id):
    with _LOCK:
        j = _JOBS.get(job_id)
    return _public(j) if j else None


def list_jobs(conv="", tab="", live_only=False):
    with _LOCK:
        js = list(_JOBS.values())
    if conv or tab:
        js = [j for j in js if (conv and j.get("conv") == conv)
              or (tab and j.get("tab") == tab)]
    if live_only:
        js = [j for j in js if j["state"] == "live"]
    js.sort(key=lambda j: j.get("created", 0))
    return [_public(j) for j in js]


def live_for_turn(turn_id):
    if not turn_id:
        return []
    with _LOCK:
        return [_public(j) for j in _live()
                if j.get("turn") == turn_id
                or (j.get("turn") or "").startswith(turn_id + "~")]


def live_for_conv(conv="", tab=""):
    with _LOCK:
        return [_public(j) for j in _live()
                if (conv and j.get("conv") == conv) or (tab and j.get("tab") == tab)]


def live_counts():
    acc = {}
    now = _now()
    with _LOCK:
        for j in _live():
            k = (j.get("conv") or "", j.get("tab") or "")
            e = acc.setdefault(k, {"conv": k[0], "tab": k[1], "n": 0, "labels": [],
                                   "jobs": []})
            e["n"] += 1
            if len(e["labels"]) < 6:
                e["labels"].append(j.get("label") or j.get("tool") or j["id"])
            if len(e["jobs"]) < 8:
                e["jobs"].append({
                    "id": j["id"], "kind": j.get("kind"), "label": j.get("label"),
                    "tool": j.get("tool"), "every_s": j.get("every_s"),
                    "fires": j.get("fires", 0), "rounds": j.get("rounds", 0),
                    "age_s": int(now - float(j.get("created") or now)),
                    "last_preview": str(j.get("last_preview") or "")[:80]})
    return list(acc.values())


CLAIM_S = 30
_CLAIMS = {}


def drain_events(conv="", tab=""):
    now = _now()
    with _LOCK:
        if conv or tab:
            _CLAIMS[(conv, tab)] = now
            keep, out = [], []
            for e in _EVENTS:
                if (conv and e.get("conv") == conv) or (tab and e.get("tab") == tab):
                    out.append(e)
                else:
                    keep.append(e)
            _EVENTS[:] = keep
            return out
        claimed = {k for k, t0 in _CLAIMS.items() if now - t0 < CLAIM_S}
        for k in list(_CLAIMS):
            if now - _CLAIMS[k] >= CLAIM_S:
                _CLAIMS.pop(k, None)
        keep, out = [], []
        for e in _EVENTS:
            mine = any((c and e.get("conv") == c) or (t and e.get("tab") == t)
                       for c, t in claimed)
            (keep if mine else out).append(e)
        _EVENTS[:] = keep
    return out


def hand_back(conv, tab, turn, text):
    ev = {"job_id": "", "kind": "", "what": "report", "label": "", "tool": "",
          "conv": conv, "tab": tab, "turn": turn, "at": _now(), "text": text,
          "message": frame_new_turn(text), "fires": 0, "elapsed_s": 0}
    with _LOCK:
        _EVENTS.append(ev)
        del _EVENTS[:-EVENTS_MAX]


def peek_events():
    with _LOCK:
        return list(_EVENTS)


def _emit(j, what, text):
    ev = {"job_id": j["id"], "kind": j.get("kind"), "what": what,
          "label": j.get("label"), "tool": j.get("tool"), "conv": j.get("conv"),
          "tab": j.get("tab"), "turn": j.get("turn"), "at": _now(),
          "text": text, "message": frame_new_turn(text),
          "fires": j.get("fires", 0), "elapsed_s": int(_now() - float(j.get("created") or _now()))}
    taken = False
    if _DELIVER is not None:
        try:
            taken = bool(_DELIVER(j.get("conv") or "", j.get("tab") or "", text,
                                  j.get("turn") or ""))
        except Exception:
            taken = False
    with _LOCK:
        j["delivered"] = "turn" if taken else "face"
        if not taken:
            _EVENTS.append(ev)
            del _EVENTS[:-EVENTS_MAX]
    return ev


def frame_new_turn(text):
    return (f"{EVENT_PREFIX} A job this conversation started earlier "
            "reports:\n" + text + "\n"
            "Nobody typed anything: this arrived on its own. Act on it as "
            "part of the work this conversation was doing — go on with that "
            "work if this is what it waited for, or take note and answer "
            "briefly.")


def frame_reports(texts):
    texts = [x for x in (texts or []) if x]
    if len(texts) == 1:
        return frame_new_turn(texts[0])
    return (f"{EVENT_PREFIX} {len(texts)} jobs this conversation started "
            "earlier report:\n" + "\n\n".join(texts) + "\n"
            "Nobody typed anything: these arrived on their own. Act on them as "
            "part of the work this conversation was doing — go on with that "
            "work if this is what it waited for, or take note and answer "
            "briefly.")


def _text_finished(j, text):
    out = text if len(text) <= RESULT_CHARS else (
        text[:RESULT_CHARS] + f"\n... ({len(text) - RESULT_CHARS} more characters cut"
        + (f"; the whole output is in {j.get('output_path')}" if j.get("output_path") else "")
        + ")")
    el = int(float(j.get("ended") or _now()) - float(j.get("created") or _now()))
    return (f"[BACKGROUND RESULT] job {j['id']} ('{j.get('label')}'): "
            f"{j.get('tool')} {'failed' if j.get('state') == 'failed' else 'finished'} "
            f"after {el} s.\n{out}")


def _text_fired(j, before, now, changed):
    probe = j.get("probe") or {}
    if probe.get("kind") == "terminal":
        what = ("the command running in it ended (its shell holds it again) "
                f"without printing {probe['text']!r}" if probe.get("text") and probe.get("ended")
                else f"it printed {probe['text']!r}" if probe.get("text")
                else "it spoke: it printed something after being silent" if probe.get("output")
                else f"it has come to rest (it printed nothing for {j.get('every_s')} s)")
        return (f"[BACKGROUND WATCH] '{j.get('label')}' (job {j['id']}) fired: {what}."
                f"\nThe screen ends on: {now}"
                f"\nIt keeps watching and reports again the next time. "
                f"background_stop(\"{j['id']}\") ends it.")
    head = (f"[BACKGROUND WATCH] '{j.get('label')}' (job {j['id']}) "
            f"{'fired: it changed' if changed else 'reports its round'}"
            f" (round {j.get('rounds')}, every {j.get('every_s')} s).")
    body = (f"\nBefore: {before}\nNow: {now}" if changed
            else f"\nNow: {now}")
    tail = (f"\nIt keeps watching. background_stop(\"{j['id']}\") ends it; "
            f"background_watch(job_id=\"{j['id']}\", every_s=N) changes its pace.")
    return head + body + tail


def _text_ended(j, why):
    return (f"[BACKGROUND WATCH] '{j.get('label')}' (job {j['id']}) ended: {why}, "
            f"after {j.get('rounds')} rounds and {j.get('fires')} changes. "
            "Start it again if you still need it.")


def _text_lost(j):
    return (f"[BACKGROUND RESULT] job {j['id']} ('{j.get('label')}'): {j.get('tool')} "
            "was LOST: HOPLITA restarted while it ran and its result is gone. "
            "Start it again if you still need it.")


def run_shell(command, cwd=None, timeout=600, capture_only=False, fence=None):
    command = (command or "").strip()
    if not command:
        return {"error": "empty command"}
    if any(d in command.lower() for d in DANGEROUS):
        return {"error": "Blocked"}
    try:
        timeout = max(1, int(timeout or 600))
    except Exception:
        timeout = 600
    job = current_job()
    stem = job or _new_id()
    out_path = "" if capture_only else output_path(stem)
    private = bool(PRIVATE() or _JOBS.get(job, {}).get("private"))
    t0 = _now()
    kw = {}
    import hoplita_paths
    kw.update(hoplita_paths.no_console())
    import hoplita_fence
    why = hoplita_fence.refusal(fence)
    if why:
        return {"error": why}
    what, how = hoplita_fence.shell_start(fence, command)
    kw.update(how)
    proc = None
    try:
        if capture_only:
            proc = subprocess.Popen(what, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, cwd=cwd or None, **kw)
        else:
            fh = open(out_path, "wb")
            proc = subprocess.Popen(what, stdout=fh,
                                    stderr=subprocess.STDOUT, cwd=cwd or None, **kw)
        if os.name != "posix":
            try:
                proc._hoplita_job = _win_job_for(proc)
            except Exception:
                proc._hoplita_job = None
        if job:
            register_process(job, proc)
        try:
            if capture_only:
                data, _ = proc.communicate(timeout=timeout)
                text = hoplita_paths.command_text(data)
            else:
                proc.wait(timeout=timeout)
                fh.close()
                text = _tail(out_path)
        except subprocess.TimeoutExpired:
            _kill(proc)
            if not capture_only:
                fh.close()
                text = _tail(out_path)
            else:
                text = ""
            return {"error": f"Timeout ({timeout}s)", "exit_code": -1,
                    "output": text, **({} if private else {"output_path": out_path}),
                    "duration_s": round(_now() - t0, 1)}
        rc = proc.returncode
        out = {"exit_code": rc, "output": text[-OUTPUT_TAIL:],
               "duration_s": round(_now() - t0, 1)}
        if fence:
            out["fence"] = hoplita_fence.describe(fence)
        if not capture_only:
            if not private:
                out["output_path"] = out_path
            if len(text) > OUTPUT_TAIL:
                out["truncated"] = True
                out["note"] = ("the tail is shown, and the rest is not kept" if private else
                               f"the tail is shown; the whole output is in {out_path}")
        if job and _JOBS.get(job, {}).get("state") == "stopped":
            out["stopped"] = True
        return out
    except Exception as e:
        return {"error": str(e)}
    finally:
        if job:
            _unregister_process(job)
        if private and out_path:
            try:
                os.remove(out_path)
            except OSError:
                pass


def _tail(path, n=OUTPUT_TAIL * 4):
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - n))
            import hoplita_paths
            return hoplita_paths.command_text(fh.read(), cut=size > n)
    except Exception:
        return ""


def _win_job_for(proc):
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32

    class _Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class _Io(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", _Io),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    job = k32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _Extended()
    info.BasicLimitInformation.LimitFlags = 0x2000
    if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) \
            or not k32.AssignProcessToJobObject(job, wintypes.HANDLE(int(proc._handle))):
        k32.CloseHandle(job)
        return None
    return job


def _kill(proc):
    try:
        if proc.poll() is not None:
            return
        if os.name == "posix":
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except Exception:
                proc.terminate()
        else:
            _job = getattr(proc, "_hoplita_job", None)
            _done = False
            if _job:
                try:
                    import ctypes
                    _done = bool(ctypes.windll.kernel32.TerminateJobObject(_job, 1))
                except Exception:
                    _done = False
            if not _done:
                try:
                    import hoplita_paths
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                                   capture_output=True, timeout=10,
                                   **hoplita_paths.no_console())
                except Exception:
                    proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            if os.name == "posix":
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except Exception:
                    proc.kill()
            else:
                proc.kill()
    except Exception:
        pass


def _reset_for_tests():
    with _LOCK:
        _JOBS.clear()
        _EVENTS.clear()
        _PROCS.clear()
