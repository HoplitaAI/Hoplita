import json
import re
import time
from bisect import bisect_left
from collections import Counter

import turn_steps as TS

BACK_KEPT = 1500


class Call:
    __slots__ = ("tool", "args", "command", "back", "ok", "at", "dur", "who", "asked", "cut",
                 "key", "rid", "n", "family", "rest", "turn")

    def __init__(self, tool, args, **k):
        self.tool, self.args = tool, args
        k0 = command_key(tool, args)
        self.command = _text(args[k0]) if k0 else ""
        self.rest = {k: v for k, v in args.items() if k != k0 and v not in ("", None, [], {})}
        self.back = self.who = self.asked = self.key = ""
        self.ok, self.at, self.dur, self.cut, self.rid, self.n, self.turn = True, None, None, False, 0, 0, 0
        for n, v in k.items():
            setattr(self, n, v)
        self.family = family_of(tool)

    def whole(self):
        return self.command + ("\n\n" if self.command and self.rest else "") + "\n".join(
            f"{k}: {_text(v)}" for k, v in self.rest.items())

    def others(self):
        return "  ·  ".join(" ".join(f"{k}: {_text(v)}".split()) for k, v in self.rest.items())


def family_of(tool):
    m = re.match(r"([^._]+)[._]", tool)
    return m[0] + "*" if m else tool


def _text(v):
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)


def command_key(tool, args):
    for k in ("command", "cmd") + (("text",) if tool == "terminal_type" else ()):
        v = args.get(k)
        if v and (isinstance(v, str) and v.strip() or isinstance(v, list)):
            return k
    return ""


def _unwrap(tool, args):
    for _ in range(3):
        inner = args.get("arguments") if isinstance(args, dict) else None
        if isinstance(inner, str):
            inner = TS._loads(inner)
        name = args.get({"use_tool": "name", "background_run": "tool"}.get(tool, "")) if isinstance(args, dict) else None
        if name and isinstance(inner, (dict, type(None))):
            tool, args = str(name), inner or {}
        else:
            break
    return tool, args


def _from_history(history, said):
    out, by_id, asked, turn = [], {}, "", 0
    for m in history or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "user":
            new = said(m)
            asked, turn = new or asked, turn - bool(new)
        elif role == "assistant":
            for tc in m.get("tool_calls") or []:
                fn = (tc or {}).get("function") or {}
                raw = fn.get("arguments")
                args = raw if isinstance(raw, dict) else TS._loads(str(raw or "")) or {}
                if not isinstance(args, dict):
                    args = {"": str(raw)}
                c = Call(*_unwrap(str(fn.get("name") or "?"), args), asked=asked, turn=turn)
                out.append(c)
                by_id[tc.get("id")] = c
        elif role == "tool":
            c = by_id.get(m.get("tool_call_id"))
            if c is not None:
                b = m.get("content")
                c.back = "\n".join(str(p.get("text", "")) for p in b if isinstance(p, dict)) \
                    if isinstance(b, list) else str(b or "")
                c.ok = not TS.failed(c.back) and not _exit_failed(c.back)
    return out


_EXIT = re.compile(r'"exit_code":\s*(-?\d+)')


def _exit_failed(back):
    m = _EXIT.search(back)
    return bool(m) and m[1] != "0"


_ENDS = ("…", "...")


def _from_record(rec):
    r = TS.Reader()
    r.feed(rec)
    t0 = float(rec.get("t0") or 0)
    sub = rec.get("sub", next((not str(x[2]).startswith(" ") for x in rec.get("lines") or []
                               if TS._CALL.match(str(x[2]))), False))
    who = ", ".join(rec.get("who") or []) if sub else ""
    out = []
    for s in r.steps:
        if s.what != "tool" or s.name == "intent":
            continue
        raw = s.args.strip()
        args = TS._loads(raw.removesuffix("..."))
        cut = False
        if not isinstance(args, dict):
            cut = "…" in raw or raw.endswith("...")
            args = {k: _unquoted(v) for k, v in TS.pairs(raw)}
        tool, args = _unwrap(s.name, args)
        c = Call(tool, args, at=t0 + s.at if t0 else None, dur=s.dur, who=who, cut=cut, back=s.back)
        c.ok = s.ok and not _exit_failed(s.back)
        out.append(c)
    return out


def _unquoted(v):
    got = TS._loads(v)
    if isinstance(got, str):
        return got
    return v[1:].rstrip("'\"") if v[:1] in ("'", '"') else v


def _bare(s):
    for e in _ENDS:
        s = s.removesuffix(e)
    return re.sub(r"[\W_]+", "", s.replace("\\n", " ").replace("\\t", " "))


HEAD = 10


def _same(cut, whole, a, b):
    if not cut.cut:
        return cut.args == whole.args or (bool(a) and a == b)
    if a or b:
        return bool(a) and b.startswith(a[:-1] if len(a) > HEAD else a)
    for k, v in cut.args.items():
        part, w = _bare(str(v)), _bare(_text(whole.args.get(k, "")))
        if part and w and part not in w:
            return False
    return True


def gather(history, records, said, log=None):
    old = _gathered(history, records, said)
    new = _from_log(log)
    if not new:
        return old
    first = min(t["ts"] for t in log["turns"].values()) - 0.5
    cut = next((i for i, c in enumerate(old) if c.at and c.at >= first), None)
    if cut is None:
        cut = len(old)
        while cut and not old[cut - 1].at:
            cut -= 1
    out = old[:cut] + new
    for i, c in enumerate(out):
        c.n = i + 1
    return out


def _from_log(log):
    out, turns = [], (log or {}).get("turns") or {}
    for r in (log or {}).get("rows") or []:
        if r["kind"] != "call" or r["tool"] == "intent":
            continue
        args = TS._loads(r["args"] or "{}")
        tool, args = _unwrap(r["tool"], args if isinstance(args, dict) else {"": r["args"]})
        of = turns.get(r["turn"]) or {}
        back = r["back"] or ""
        line = of.get("line") or -int(of.get("ts") or 1)
        out.append(Call(tool, args, at=r["ts"], dur=r["dur"], who=r["who"].lstrip("@"), back=back, rid=line, turn=line,
                        asked=of.get("asked") or "", key=f"log:{r['id']}",
                        ok=not TS.failed(back) and not _exit_failed(back)))
    return out


def fill_lines(lines, more, rows):
    left, out, more = list(rows), [], dict(more or {})
    opened = []

    def take(fits):
        i = next((i for i, r in enumerate(left) if fits(r)), None)
        return None if i is None else left.pop(i)
    for i, (ts, kind, text) in enumerate(lines):
        text, call, back = str(text), TS._CALL.match(str(text)), TS._BACK.match(str(text))
        if str(kind).startswith("thought"):
            r = take(lambda r: r["kind"] == "thought" and str(len(r["args"])) == str(kind).partition("/")[2])
            text = r["args"] if r else text
        elif call:
            r = take(lambda r: r["kind"] == "call" and r["tool"] == call[2])
            if r:
                more[i] = r["args"]
                opened.append(r)
        elif back:
            r = next((r for r in opened if r["tool"] == back[2]), None)
            if r:
                opened.remove(r)
                more[i] = r["back"] or more.get(i, "")
        out.append((ts, kind, text))
    return out, more


def record_lines(rows, t0):
    lines, more, at, n = [], {}, [], 0

    def put(when, kind, text, whole=""):
        if whole:
            more[len(lines)] = whole
        at.append(round(max(0.0, when - t0), 2))
        lines.append((time.strftime("%H:%M:%S", time.localtime(when)), kind, text))
    for r in rows:
        if r["kind"] == "thought":
            put(r["ts"], f"thought/{len(r['args'])}", r["args"])
        elif r["kind"] == "said":
            put(r["ts"], "system", "💬 " + r["args"])
        else:
            n += 1
            put(r["ts"], "system", f"  {n}. {r['tool']}{' · ' + r['who'][1:] if r['who'][:1] == '@' else ''}({' '.join(r['args'].split())[:120]})", r["args"])
            if r["back"] is not None:
                bad = TS.failed(r["back"])
                put(r["ts"] + (r["dur"] or 0), "error" if bad else "system",
                    f"  {'❌' if bad else '✅'} {r['tool']} [{r['dur'] or 0:.2f}s]: {' '.join(r['back'].split())[:200]}", r["back"])
    return lines, more, at


def _gathered(history, records, said):
    whole = _from_history(history, said)
    seen = []
    for rid, rec in sorted(records.items()):
        for c in _from_record(rec):
            c.rid = rid
            seen.append(c)
    seen.sort(key=lambda c: c.at or 0)
    n, alone, places, bare = 0, [], {}, []
    for i, w in enumerate(whole):
        bare.append(_bare(w.command))
        places.setdefault((w.tool, bare[i][:HEAD]), []).append(i)
        places.setdefault((w.tool, None), []).append(i)
    for c in seen:
        a = _bare(c.command)
        spots = () if c.who else places.get((c.tool, a[:HEAD] if len(a) > HEAD else None), ())
        hit = next((i for i in spots[bisect_left(spots, n):] if _same(c, whole[i], a, bare[i])), None)
        if hit is None:
            alone.append(c)
            continue
        w = whole[hit]
        w.at, w.dur, w.rid, n = c.at, c.dur, c.rid, hit + 1
        w.back = w.back or c.back
        w.ok = w.ok and c.ok
    out, last = [], 0.0
    for w in whole:
        last = w.at or last
        if w.at:
            while alone and (alone[0].at or 0) <= w.at:
                out.append(alone.pop(0))
        out.append(w)
    out += alone
    of = {c.rid: c.asked for c in whole if c.rid}
    newest = next((x for x in (said(m) for m in reversed(history or [])
                               if isinstance(m, dict) and m.get("role") == "user") if x), "")
    ended = max((i for i, c in enumerate(out) if c.asked), default=-1)
    own = {}
    for c in whole:
        if c.rid:
            own.setdefault(c.turn, c.rid)
    now = min((c.turn for c in whole), default=0) - 1
    asked, turn, times = "", 0, Counter()
    for i, c in enumerate(out):
        c.asked = asked = c.asked or of.get(c.rid) or (asked if c.who else "") or (
            newest if i > ended and (whole or not c.cut) else "")
        if c.turn:
            h, c.turn = c.turn, c.rid or own.get(c.turn, c.turn)
            if c.rid:
                own[h] = c.rid
        elif c.who and turn:
            c.turn = turn
        else:
            c.turn = c.rid or now
        turn = c.turn
        k = (c.tool, c.command or json.dumps(c.args, sort_keys=True, default=str)[:400], c.who)
        times[k] += 1
        c.key, c.n = f"{hash(k)}:{times[k]}", i + 1
    return out


def turns(calls):
    out = {}
    for c in calls:
        out.setdefault(c.turn, []).append(c)
    return list(out.items())


def tree(calls):
    fams = {}
    for c in calls:
        fams.setdefault(c.family, {}).setdefault(c.tool, []).append(c)
    out = []
    for fam, tools in fams.items():
        if len(tools) == 1:
            out.append((*next(iter(tools.items())), []))
        else:
            ids = {id(c) for cs in tools.values() for c in cs}
            out.append((fam, [c for c in calls if id(c) in ids],
                        sorted(tools.items(), key=lambda kv: (-len(kv[1]), kv[0]))))
    return sorted(out, key=lambda x: (-len(x[1]), x[0]))


def as_text(calls, clock, heads, outputs=False):
    out, asked = [], None
    for c in calls:
        if c.asked != asked:
            asked = c.asked
            if asked:
                out.append(f"\n## {heads['asked']}: {' '.join(asked.split())[:600]}\n")
        marks = [f"[{c.n}]", c.tool]
        marks += [clock(c.at)] if c.at else []
        marks += [f"{heads['by']} {c.who}"] if c.who else []
        marks += [heads["failed"]] if not c.ok else []
        marks += [heads["cut"]] if c.cut else []
        out.append(" · ".join(marks))
        out.append(c.whole())
        if outputs and c.back:
            b = TS.tidy(c.back)
            if len(b) > BACK_KEPT:
                b = b[:BACK_KEPT] + "\n" + heads["more"].format(n=len(b) - BACK_KEPT)
            out.append(f"{heads['came']}:\n" + "\n".join("  | " + ln for ln in b.splitlines()))
        out.append("")
    return "\n".join(out).strip() + "\n"
