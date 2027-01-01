import json
import os
import sys
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS call_turns (
    turn TEXT PRIMARY KEY, conv TEXT NOT NULL, alt TEXT NOT NULL DEFAULT '',
    line INTEGER NOT NULL DEFAULT 0, ts REAL NOT NULL, asked TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_call_turns_conv ON call_turns(conv);
CREATE INDEX IF NOT EXISTS ix_call_turns_alt  ON call_turns(alt);
CREATE TABLE IF NOT EXISTS calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT, turn TEXT NOT NULL, who TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '', ts REAL NOT NULL, dur REAL, kind TEXT NOT NULL,
    tool TEXT NOT NULL DEFAULT '', args TEXT NOT NULL DEFAULT '', back TEXT, job TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS ix_calls_turn ON calls(turn);
CREATE INDEX IF NOT EXISTS ix_calls_job  ON calls(job) WHERE job != '';
"""
FIELDS = ("id", "turn", "who", "model", "ts", "dur", "kind", "tool", "args", "back")

_sql = None
_kept = set()
_names = {}
_lock = threading.Lock()


def configure(sql):
    global _sql
    _sql = sql


def _do(work, default=None):
    try:
        s = _sql() if _sql else None
        if s is None:
            return default
        with s._lock:
            out = work(s._conn)
            s._conn.commit()
        return out
    except Exception as e:
        print(f"[CALLS] not written: {type(e).__name__}: {e}", file=sys.stderr)
        return default


def _text(v):
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)


OUTPUT_KEPT = 50_000_000


def _whole_output(back):
    if '"truncated"' not in back or '"output_path"' not in back:
        return back
    try:
        import hoplita_background as bg
        import hoplita_paths
        d = json.loads(back)
        path = str(d["output_path"])
        if os.path.dirname(os.path.realpath(path)) != os.path.realpath(bg._out_dir()):
            return back
        with open(path, "rb") as fh:
            size = fh.seek(0, 2)
            fh.seek(max(0, size - OUTPUT_KEPT))
            d["output"] = hoplita_paths.command_text(fh.read(), cut=size > OUTPUT_KEPT)
        if size <= OUTPUT_KEPT:
            d.pop("truncated", None)
            d.pop("note", None)
        return json.dumps(d, ensure_ascii=False)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return back


def turn(turn_id, conv, alt="", line=0, asked=""):
    with _lock:
        _kept.add(turn_id)
    _do(lambda c: c.execute("INSERT OR REPLACE INTO call_turns VALUES (?,?,?,?,?,?)",
                            (turn_id, conv or alt or "", alt or "", int(line or 0), time.time(), asked or "")))


def name(turn_id, card="", seat=""):
    _names[turn_id] = card or (f"@{seat}" if seat else "")


class Trace(list):

    def __init__(self, turn_id):
        super().__init__()
        self.turn, _, self.who = str(turn_id or "").partition("~")
        self.who = _names.pop(turn_id, "") or self.who
        self.on = self.turn in _kept
        self.model, self.whole, self.open = "", None, []

    def _put(self, kind, tool="", args="", back=None, dur=None, job=""):
        return _do(lambda c: c.execute(
            "INSERT INTO calls(turn, who, model, ts, dur, kind, tool, args, back, job) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (self.turn, self.who, self.model, time.time(), dur, kind, tool, args, back, job)).lastrowid)

    def hear(self, ev):
        args = ev.pop("_args", None)
        if not self.on:
            return
        kind = ev.get("event")
        if kind == "llm_call":
            self.model = str(ev.get("model") or self.model)
        elif kind in ("thought", "said") and ev.get("text"):
            self._put(kind, args=str(ev["text"]), dur=0.0)
        elif kind == "client_tool_call" or (kind == "tool_call" and args is not None):
            a = _text(ev.get("args") if args is None else args)
            self.open.append((self._put("call", str(ev.get("tool") or "?"), a), str(ev.get("tool") or "?"), a, time.time()))

    def append(self, step):
        super().append(step)
        whole, self.whole = self.whole, None
        if not self.on:
            return
        tool, args = str(step.get("tool") or "?"), _text(step.get("args") or {})
        back = _text(whole if whole is not None else step.get("result") or "")
        back = _whole_output(back)
        job = ""
        if step.get("background"):
            try:
                job = str(json.loads(back).get("job_id") or "")
            except (ValueError, AttributeError):
                pass
        hit = next((o for o in self.open if o[1:3] == (tool, args)), None) or next(
            (o for o in self.open if o[1] == tool), None)
        if hit is None:
            self._put("call", tool, args, back, 0.0, job)
            return
        self.open.remove(hit)
        _do(lambda c: c.execute("UPDATE calls SET back = ?, dur = ?, job = ? WHERE id = ?",
                                (back, round(time.time() - hit[3], 2), job, hit[0])))


def engine_ear(turn_id, emit):
    log, open_ = Trace(turn_id), {}

    def ear(ev):
        args, back, cid = ev.get("_args"), ev.pop("_back", None), ev.pop("_call", "")
        if ev.get("event") == "tool_call" and log.on:
            ev.pop("_args", None)
            open_[cid] = (log._put("call", str(ev.get("tool") or "?"), _text(args or {})), time.time())
        elif ev.get("event") == "tool_result" and cid in open_:
            rid, t0 = open_.pop(cid)
            _do(lambda c: c.execute("UPDATE calls SET back = ?, dur = ? WHERE id = ?",
                                    (_text(back or ""), round(time.time() - t0, 2), rid)))
        else:
            log.hear(ev)
        return emit(ev)
    return ear


def landed(job, text):
    if job:
        _do(lambda c: c.execute("UPDATE calls SET back = coalesce(back, '') || ? WHERE job = ?",
                                ("\n\n" + _whole_output(_text(text or "")), str(job))))


def read(ids=(), turn="", line=0, after=0, also=()):
    def work(c):
        if turn or line:
            q, a = ("turn = ?", [turn]) if turn else ("line = ?", [int(line)])
        else:
            want = [i for i in ids if i]
            if not want:
                return {"turns": {}, "rows": []}
            m = ",".join("?" * len(want))
            q, a = f"conv IN ({m}) OR alt IN ({m})", want + want
        turns = {r[0]: {"line": r[1], "ts": r[2], "asked": r[3]} for r in
                 c.execute(f"SELECT turn, line, ts, asked FROM call_turns WHERE {q}", a)}
        more = [int(i) for i in also][:500]
        rows = c.execute(
            f"SELECT {', '.join(FIELDS)} FROM calls WHERE turn IN (SELECT turn FROM call_turns WHERE {q})"
            f" AND (id > ? OR id IN ({','.join('?' * len(more)) or 'NULL'})) ORDER BY id", a + [int(after)] + more)
        return {"turns": turns, "rows": [dict(zip(FIELDS, r)) for r in rows]}
    return _do(work, {"turns": {}, "rows": []})


def forget(ids=None):
    def work(c):
        if ids is None:
            c.execute("DELETE FROM calls")
            return c.execute("DELETE FROM call_turns").rowcount
        want = [i for i in ids if i]
        m = ",".join("?" * len(want))
        q = f"conv IN ({m}) OR alt IN ({m})"
        c.execute(f"DELETE FROM calls WHERE turn IN (SELECT turn FROM call_turns WHERE {q})", want + want)
        return c.execute(f"DELETE FROM call_turns WHERE {q}", want + want).rowcount
    return _do(work, 0)
