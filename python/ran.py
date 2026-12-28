import json
import re
from bisect import bisect_left
from collections import Counter

import turn_steps as TS
from tool_families import tool_category

SHELL = "shell"
BACK_KEPT = 1500


class Call:
    __slots__ = ("tool", "args", "command", "back", "ok", "at", "dur", "who", "asked", "cut",
                 "key", "rid", "n", "family", "groups", "_said")

    def __init__(self, tool, args, **k):
        self.tool, self.args = tool, args
        self.command = command_of(tool, args)
        self.back = self.who = self.asked = self.key = ""
        self.ok, self.at, self.dur, self.cut, self.rid, self.n = True, None, None, False, 0, 0
        for n, v in k.items():
            setattr(self, n, v)
        self._said = None
        self.family = SHELL if self.command else tool_category(tool)
        self.groups = programs(self.command) if self.command else [tool]

    @property
    def said(self):
        if self._said is None:
            self._said = statements(self.command) if self.command else []
        return self._said

    def whole(self):
        if self.command:
            rest = [(k, v) for k, v in self.args.items() if k not in ("command", "cmd", "text")
                    and v not in ("", None, [], {})]
            head = "  ".join(f"{k}: {_text(v)}" for k, v in rest)
            return self.command + (f"\n\n{head}" if head else "")
        return "\n".join(f"{k}: {_text(v)}" for k, v in self.args.items() if v not in ("", None))

    def line(self):
        return " ".join((self.command or "  ".join(_text(v) for v in self.args.values()
                                                   if v not in ("", None))).split())


def _text(v):
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)


def command_of(tool, args):
    if not isinstance(args, dict):
        return ""
    for k in ("command", "cmd"):
        v = args.get(k)
        if isinstance(v, str) and v.strip():
            return v
        if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            return " ".join(v)
    if tool == "terminal_type":
        keys = args.get("keys") or []
        keys = [keys] if isinstance(keys, str) else [str(k) for k in keys]
        return "\n".join(x for x in (str(args.get("text") or ""), " ".join(f"<{k}>" for k in keys)) if x)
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
    out, by_id, asked = [], {}, ""
    for m in history or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "user":
            asked = said(m) or asked
        elif role == "assistant":
            for tc in m.get("tool_calls") or []:
                fn = (tc or {}).get("function") or {}
                raw = fn.get("arguments")
                args = raw if isinstance(raw, dict) else TS._loads(str(raw or "")) or {}
                if not isinstance(args, dict):
                    args = {"": str(raw)}
                c = Call(*_unwrap(str(fn.get("name") or "?"), args), asked=asked)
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


def gather(history, records, said):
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
    asked, times = "", Counter()
    for i, c in enumerate(out):
        c.asked = asked = c.asked or of.get(c.rid) or (asked if c.who else "") or (
            newest if i > ended and (whole or not c.cut) else "")
        k = (c.tool, c.command or json.dumps(c.args, sort_keys=True, default=str)[:400], c.who)
        times[k] += 1
        c.key, c.n = f"{hash(k)}:{times[k]}", i + 1
    return out


_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([\w.]+)\1")
_ASSIGN = re.compile(r"^[A-Za-z_]\w*\+?=")
_WORDS_OF_THE_SHELL = {"if", "then", "else", "elif", "fi", "for", "while", "until", "do", "done", "case", "esac",
                       "in", "!", "{", "}", "function", "select", "[[", "[", "]]", "]"}
_CARRIES = {"sudo", "doas", "env", "nohup", "nice", "time", "timeout", "xargs", "exec", "command", "builtin",
            "stdbuf", "setsid", "watch", "eval"}
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish"}
_REDIR = re.compile(r"^(\d*|&)(>>?|>\||<)(&?)(.*)$")


class Part:
    __slots__ = ("join", "words", "writes", "inner")

    def __init__(self, join):
        self.join, self.words, self.writes, self.inner = join, [], [], []


def split(cmd):
    parts, cur, word, has = [], Part(""), [], False
    i, n, docs, redir = 0, len(cmd), [], None
    paren = 0

    def end_word():
        nonlocal word, has, redir
        if has:
            w = "".join(word)
            if redir is not None:
                if redir and w not in ("/dev/null", "NUL", "$null"):
                    cur.writes.append(w)
                redir = None
            else:
                cur.words.append(w)
        word, has = [], False

    def end_part(join):
        nonlocal cur
        end_word()
        if cur.words or cur.writes or cur.inner:
            parts.append(cur)
            cur = Part(join)
        else:
            cur.join = cur.join if not parts else join

    def inside(j):
        depth, q = 1, ""
        while j < n and depth:
            ch = cmd[j]
            if ch == "\\" and q != "'":
                j += 1
            elif q:
                q = "" if ch == q else q
            elif ch in "'\"":
                q = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            j += 1
        return j

    while i < n:
        ch = cmd[i]
        two = cmd[i:i + 2]
        if ch == "\\" and i + 1 < n:
            if cmd[i + 1] != "\n":
                word.append(cmd[i:i + 2] if cmd[i + 1].isalnum() else cmd[i + 1])
                has = True
            i += 2
        elif ch == "'":
            j = cmd.find("'", i + 1)
            j = n if j < 0 else j
            word.append(cmd[i + 1:j])
            has, i = True, j + 1
        elif ch == '"':
            j, has = i + 1, True
            while j < n and cmd[j] != '"':
                if cmd[j] == "\\" and j + 1 < n:
                    word.append(cmd[j + 1])
                    j += 2
                elif cmd[j:j + 2] == "$(" and cmd[j:j + 3] != "$((":
                    k = inside(j + 2)
                    cur.inner.append(cmd[j + 2:k - 1])
                    word.append(cmd[j:k])
                    j = k
                elif cmd[j] == "`":
                    k = cmd.find("`", j + 1)
                    k = n if k < 0 else k
                    cur.inner.append(cmd[j + 1:k])
                    word.append(cmd[j:k + 1])
                    j = k + 1
                else:
                    word.append(cmd[j])
                    j += 1
            i = j + 1
        elif two in ("$(", "<(", ">(") and cmd[i:i + 3] != "$((":
            k = inside(i + 2)
            cur.inner.append(cmd[i + 2:k - 1])
            word.append(cmd[i:k])
            has, i = True, k
        elif cmd[i:i + 3] == "$((":
            k = cmd.find("))", i)
            k = n if k < 0 else k + 2
            word.append(cmd[i:k])
            has, i = True, k
        elif ch == "`":
            k = cmd.find("`", i + 1)
            k = n if k < 0 else k
            cur.inner.append(cmd[i + 1:k])
            word.append(cmd[i:k + 1])
            has, i = True, k + 1
        elif two == "<<" and cmd[i:i + 3] != "<<<" and _HEREDOC.match(cmd, i):
            end_word()
            m = _HEREDOC.match(cmd, i)
            docs.append(m[2])
            i = m.end()
        elif cmd[i:i + 3] == "<<<":
            end_word()
            i += 3
        elif ch in "<>":
            fd = "".join(word) if has and "".join(word).isdigit() else None
            if fd is not None:
                word, has = [], False
            else:
                end_word()
            i += 1
            if ch == ">" and i < n and cmd[i] in ">|":
                i += 1
            if i < n and cmd[i] == "&":
                i += 1
                while i < n and (cmd[i].isdigit() or cmd[i] == "-"):
                    i += 1
            else:
                redir = ch == ">"
        elif two == "&>":
            end_word()
            i += 3 if cmd[i:i + 3] == "&>>" else 2
            redir = True
        elif two in ("&&", "||"):
            end_part(two)
            i += 2
        elif ch == "|":
            end_part("|")
            i += 2 if two == "|&" else 1
        elif ch == "\n":
            end_part(";")
            i += 1
            for tag in docs:
                while i < n:
                    j = cmd.find("\n", i)
                    j = n if j < 0 else j
                    row = cmd[i:j]
                    i = j + 1
                    if row.strip() == tag:
                        break
            docs = []
        elif ch in ";&":
            end_part(";")
            i += 1
        elif ch == "#" and not has:
            j = cmd.find("\n", i)
            i = n if j < 0 else j
        elif ch in "()" and not has:
            end_word()
            paren += 1 if ch == "(" else -1
            i += 1
        elif ch == ")":
            end_word()
            i += 1
        elif ch.isspace():
            end_word()
            i += 1
        else:
            word.append(ch)
            has = True
            i += 1
    end_part("")
    return parts


def _name(word):
    w = re.split(r"[/\\]", word)[-1] if not word.endswith(("/", "\\")) else word
    return w.removesuffix(".exe")


def _runs(part, deep=0):
    out, ws, i = [], part.words, 0
    while i < len(ws):
        w = ws[i]
        if w in ("for", "case", "select", "function", "[", "[[", "test"):
            break
        if w in _WORDS_OF_THE_SHELL or _ASSIGN.match(w):
            i += 1
            continue
        name = _name(w)
        rest = ws[i + 1:]
        plain = [x for x in rest if not x.startswith("-")][:3]
        while len(plain) > 1 and re.search(r"[/\\=:]", plain[0]):
            plain.pop(0)
        out.append((name, plain[0] if plain else ""))
        for n, x in enumerate(rest[:-1]):
            if x in ("-exec", "-execdir", "-ok"):
                out.append((_name(rest[n + 1]), ""))
        if deep < 4 and name in _SHELLS:
            code = next((rest[n + 1] for n, x in enumerate(rest[:-1])
                         if re.fullmatch(r"-[a-z]*c", x)), "")
            out += [r for p in split(code) for r in _runs(p, deep + 1)]
        elif deep < 4 and name == "ssh":
            far = [x for x in rest if " " in x.strip()]
            out += [r for x in far[-1:] for p in split(x) for r in _runs(p, deep + 1)]
        if name not in _CARRIES:
            break
        i += 1
        while i < len(ws) and (ws[i].startswith("-") or _ASSIGN.match(ws[i]) or re.match(r"^[\d.]+[smhd]?$", ws[i])):
            i += 1
    if deep < 4:
        for code in part.inner:
            out += [r for p in split(code) for r in _runs(p, deep + 1)]
    return out


_QUIET = {"[", "[[", "test", "echo", "printf", "cd", "true", ":", "set", "pwd", "sleep", "export", "pushd", "popd", "Write-Host",
          "Write-Output", "Set-Location"}


def programs(cmd):
    names = list(dict.fromkeys(n for p in split(cmd) for n, _w in _runs(p)))
    telling = [n for n in names if n not in _QUIET]
    return telling or names or [cmd.strip().split("\n")[0][:24] or "?"]


def verbs(calls, program):
    out = {}
    for c in calls:
        for w in dict.fromkeys(w for p in split(c.command) for n, w in _runs(p) if n == program):
            if re.fullmatch(r"[a-z][a-z\-]{1,24}", w):
                out.setdefault(w, []).append(c)
    named = {id(c) for cs in out.values() for c in cs}
    repeats = sum(len(cs) for cs in out.values() if len(cs) > 1)
    if len(calls) < 3 or len(named) < 0.6 * len(calls) or repeats < 0.5 * len(named):
        return {}
    return dict(sorted(out.items(), key=lambda kv: -len(kv[1])))


class Said:
    __slots__ = ("bits", "quiet")

    def __init__(self, bits, quiet):
        self.bits, self.quiet = bits, quiet

    def plain(self):
        return " ".join(t for _k, t in self.bits)


def _is_quiet(part):
    if part.writes or part.inner:
        return False
    ws = [w for w in part.words if w not in _WORDS_OF_THE_SHELL - {"for", "case", "select", "function", "[", "[["}]
    return not ws or _name(ws[0]) in _QUIET


def statements(cmd):
    out, bits, quiet = [], [], True
    for p in split(cmd):
        if p.join != "|" and bits:
            out.append(Said(bits, quiet))
            bits, quiet = [], True
        if bits:
            bits.append(("join", "│"))
        elif p.join == "||":
            bits.append(("join", "or else"))
        named = False
        for w in p.words:
            show = " ".join(w.split())
            if w in ("for", "case", "select"):
                named = True
            if not named and w not in _WORDS_OF_THE_SHELL and not _ASSIGN.match(w):
                bits.append(("do", show))
                named = _name(w) not in _CARRIES
            else:
                bits.append(("word", show if show and (" " not in show or "$(" in show or "`" in show) else f"'{show}'"))
        for w in p.writes:
            bits.append(("write", "→ " + w))
        quiet = quiet and _is_quiet(p)
    if bits:
        out.append(Said(bits, quiet))
    return out


def tree(calls):
    fams = {}
    for c in calls:
        fams.setdefault(c.family, []).append(c)
    out = []
    for fam, cs in sorted(fams.items(), key=lambda kv: (kv[0] != SHELL, -len(kv[1]))):
        groups, start = {}, {c.groups[0] for c in cs}
        for c in cs:
            if c.command:
                start.update(_name(w) for s in c.said for k, w in s.bits[:3] if k == "do")
            for g in c.groups:
                groups.setdefault(g, []).append(c)
        out.append((fam, cs, [(g, gs, verbs(gs, g) if fam == SHELL else {})
                              for g, gs in sorted(groups.items(), key=lambda kv: (kv[0] not in start, -len(kv[1]), kv[0]))]))
    return out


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
