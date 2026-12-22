import ast
import datetime as _dt
import json
import re

_CALL = re.compile(r"^\s*(\d+)\. ([\w.\-]+)(.*?)\((.*)\)\s*$", re.S)
_BACK = re.compile(r"^\s*(✅|❌)\s*([\w.\-]+)\s*\[([\d.]+)s\]:\s?(.*)$", re.S)
_SUB_BACK = re.compile(r"^([\w.\-]+) → (.*)$", re.S)
_ASKED = re.compile(r"^\s*⏳ LLM \(MCP\) → (.+?) (msgs=.*)$", re.S)
_CAME = re.compile(r"^\s*(?:✓|⌛) .*?([\d.]+)\s?s\b")
_BADGE = re.compile(r"^[\s⚙⏳🔗🖥✓✔⚠️❌✅🛡⌛]+")


class Step:
    __slots__ = ("what", "at", "dur", "name", "args", "back", "ok", "text", "size", "meta", "ids")

    def __init__(self, what, at, **k):
        self.what, self.at, self.dur = what, at, None
        self.name = self.args = self.back = self.text = self.meta = ""
        self.ok, self.size, self.ids = True, 0, []
        for n, v in k.items():
            setattr(self, n, v)

    @property
    def running(self):
        return self.dur is None and self.what != "note"


class Reader:

    def __init__(self):
        self.steps = []
        self.seen = 0
        self._last = 0.0

    def feed(self, rec):
        lines = rec.get("lines") or []
        first = len(self.steps)
        for i in range(self.seen, len(lines)):
            first = min(first, self._line(rec, i, *lines[i]))
        self.seen = len(lines)
        if rec.get("done"):
            end = max(float(rec.get("secs") or 0), self._last)
            for n, s in enumerate(self.steps):
                if s.running:
                    s.dur = max(0.0, (self.steps[n + 1].at if n + 1 < len(self.steps) else end) - s.at)
                    first = min(first, n)
        return first

    def _when(self, rec, i, stamp):
        at = rec.get("at") or []
        if len(at) > i:
            s = float(at[i])
        else:
            try:
                t0 = _dt.datetime.fromtimestamp(float(rec.get("t0") or 0))
                h, m, x = (int(v) for v in str(stamp).split(":"))
                s = h * 3600 + m * 60 + x - (t0.hour * 3600 + t0.minute * 60 + t0.second)
                s += 86400 if s < -3600 else 0
            except (ValueError, OSError):
                s = self._last
        self._last = max(self._last, s)
        return self._last

    def _open(self, what, name=""):
        for n in range(len(self.steps) - 1, -1, -1):
            s = self.steps[n]
            if s.what == what and s.running and (not name or s.name == name):
                return n
        return -1

    def _new(self, step, i):
        step.ids.append(i)
        self.steps.append(step)
        return len(self.steps) - 1

    def _line(self, rec, i, stamp, kind, text):
        at, kind, text = self._when(rec, i, stamp), str(kind), str(text)
        more = (rec.get("more") or {}).get(i)
        if kind.startswith("thought"):
            try:
                size = int(kind.split("/", 1)[1])
            except (IndexError, ValueError):
                size = len(text)
            n = self._open("think")
            if n < 0 or self.steps[n].size:
                since = self.steps[-1].at + (self.steps[-1].dur or 0) if self.steps else 0.0
                n = self._new(Step("think", since, dur=max(0.0, at - since)), i)
            s = self.steps[n]
            s.text, s.size = text, size
            s.ids.append(i)
            return n
        m = _ASKED.match(text)
        if m:
            return self._new(Step("think", at, name=m[1], meta=m[2]), i)
        m = _CAME.match(text)
        n = self._open("think") if m else -1
        if n >= 0:
            s = self.steps[n]
            s.dur = float(m[1])
            s.at = min(s.at, max(0.0, at - s.dur))
            s.ids.append(i)
            return n
        m = _BACK.match(text)
        if m:
            n = self._open("tool", m[2])
            n = n if n >= 0 else self._open("tool")
            if n >= 0:
                return self._came(n, i, m[1] == "✅", more or m[4], float(m[3]))
        m = _SUB_BACK.match(text)
        n = self._open("tool", m[1]) if m else -1
        if n >= 0:
            return self._came(n, i, kind != "error", more or m[2], at - self.steps[n].at)
        m = _CALL.match(text)
        if m and kind != "error":
            return self._new(Step("tool", at, name=m[2], args=more or m[4], meta=m[3].strip()), i)
        n = self._open("tool")
        if n >= 0 and text.lstrip().startswith(("🔗", "🖥")):
            self.steps[n].ids.append(i)
            return n
        if n >= 0 and kind == "error" and self.steps[n].name in text:
            return self._came(n, i, False, more or _BADGE.sub("", text), at - self.steps[n].at)
        return self._new(Step("note", at, dur=0.0, ok=kind != "error",
                              text=_BADGE.sub("", text).strip()), i)

    def _came(self, n, i, ok, back, dur):
        s = self.steps[n]
        s.ok, s.back, s.dur = ok and not failed(back), back, max(0.0, dur)
        s.ids.append(i)
        return n


def failed(back):
    return back.lstrip().startswith(('{"error"', "{'error'", "❌"))


def _loads(text):
    for read in (json.loads, ast.literal_eval):
        try:
            return read(text)
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            pass
    return None


def pairs(args):
    args = args.strip().removesuffix("...")
    d = _loads(args) if args.startswith("{") else None
    if isinstance(d, dict):
        return [(str(k), v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
                for k, v in d.items()]
    if args.startswith("{"):
        out = [(k, v.strip("'\"")) for k, v in re.findall(
            r"""['"](\w+)['"]: (.*?)(?=, ['"]\w+['"]: |\}?$)""", args, re.S)]
    else:
        out = re.findall(r"(?:^|, )(\w+)=(.*?)(?=, \w+=|$)", args, re.S)
    return out or ([("", args.strip())] if args.strip() else [])


def short(args):
    ps = pairs(args)
    first = [v for k, v in ps if k in ("command", "query", "path", "url", "task", "question",
                                       "title", "file", "name", "pattern")]
    rest = [v for k, v in ps if v not in first and v not in ("", "null", "true", "false")]
    return " ".join("  ".join(first + rest).split())


def tidy(back):
    d = _loads(back.strip()) if back.strip()[:1] in ("{", "[") else None
    if isinstance(d, dict) and list(d) == ["error"]:
        return str(d["error"])
    if isinstance(d, (dict, list)):
        return json.dumps(d, ensure_ascii=False, indent=2)
    return back.replace("\\n", "\n") if "\n" not in back else back


def span(secs):
    if secs < 10:
        return f"{secs:.1f} s"
    m, s = divmod(round(secs), 60)
    if m >= 60:
        return f"{m // 60} h {m % 60:02d} min"
    return f"{m} min {s:02d} s" if m else f"{s} s"
