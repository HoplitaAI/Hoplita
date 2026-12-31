
import re
import threading
from concurrent.futures import ThreadPoolExecutor

try:
    from hoplita_i18n import t as _t
except Exception:
    def _t(key, **kwargs):
        return key


PHASE_ANSWER = "answer"
PHASE_CRITIQUE = "critique"
PHASE_REFORM = "reform"
PHASE_VOTE = "vote"
PHASE_CHAT = "chat"

PASS_MARK = "[PASS]"
_PASS = re.compile(r"^[\s*_`>]*\[\s*pass\s*\]", re.I)
_PASS_MAX = 160
_MENTION = re.compile(r"(?<![\w.@])@([\w][\w.\-]*)")
_EVERYONE = {"all", "todos", "todas", "everyone", "everybody"}

ENGINE_SEAT = "claude-code"
ENGINE_NAME = "Claude Code"

_VOTE_WORD = re.compile(r"pl[aá]c[eé]t", re.I)
_VOTE_LINE = re.compile(r"^[\s>*_#-]*(?:voto|vote)\s*[*_]*\s*[:：]\s*(.+?)"
                        r"[\s*_.]*$", re.I)
_NEGATION = re.compile(r"\b(?:no|non|not|niego|rechazo|rechaza|deny|denied|"
                       r"refuse|refused|reject|rejected)\b", re.I)
_NEG_WINDOW = 20


def read_vote(text):
    if not text:
        return "", ""
    lines = str(text).splitlines()
    for tier in (1, 2):
        for i in range(len(lines) - 1, -1, -1):
            ln = lines[i]
            if tier == 1:
                m = _VOTE_LINE.match(ln)
                if not m:
                    continue
                tail = m.group(1)
                if not _VOTE_WORD.search(tail):
                    continue
                verdict = "no" if _NEGATION.search(tail) else "placet"
            else:
                w = _VOTE_WORD.search(ln)
                if not w:
                    continue
                before = ln[max(0, w.start() - _NEG_WINDOW):w.start()]
                verdict = "no" if _NEGATION.search(before) else "placet"
            rest = "\n".join(lines[:i] + lines[i + 1:]).strip()
            return verdict, (rest or ln.strip())
    return "", str(text).strip()


class Council:

    def __init__(self, speak_fn, progress_fn=None, gate_fn=None, cancel_fn=None,
                 max_parallel=4, max_rounds=4):
        self.speak = speak_fn
        self.progress = progress_fn or (lambda ev: None)
        self.gate = gate_fn
        self.cancel = cancel_fn or (lambda: False)
        self.max_parallel = max(1, int(max_parallel or 1))
        self.max_rounds = max(1, int(max_rounds or 1))
        self._lock = threading.Lock()
        self.names = {}
        self.failed = {}

    def _emit(self, **ev):
        try:
            self.progress(ev)
        except Exception:
            pass

    def _one(self, member, phase, prompt, rnd, extra_of=None):
        self._emit(type="speak_start", phase=phase, member=member, round=rnd)
        try:
            res = self.speak(member, phase, prompt, rnd)
        except Exception as e:
            text = self.failed[member] = _t("council.member_failed", member=self.names.get(member, member),
                                                 e=str(e)[:300])
            self._emit(type="speak_failed", phase=phase, member=member,
                       round=rnd, error=str(e)[:200], text=text)
            return text, False
        text, produced = self._spoken(res)
        if not produced:
            try:
                text2, ok2 = self._spoken(self.speak(
                    member, phase,
                    prompt + "\n\n" + _t("prompts.council_retry"), rnd))
                if ok2:
                    text, produced = text2, True
            except Exception:
                pass
        extra = {}
        if extra_of is not None:
            try:
                extra = dict(extra_of(text, produced) or {})
            except Exception:
                extra = {}
        self._emit(type="speak_done", phase=phase, member=member, round=rnd,
                   text=text, produced=produced, **extra)
        return text, produced

    @staticmethod
    def _spoken(res):
        if isinstance(res, dict):
            text = str(res.get("text") or "")
            return text, bool(res.get("ok", True)) and bool(text.strip())
        text = str(res or "")
        return text, bool(text.strip())

    def _fanout(self, members, phase, prompt_of, rnd):
        if not members:
            return []
        if len(members) == 1 or self.max_parallel == 1:
            return [(m, self._one(m, phase, prompt_of(m), rnd)[0])
                    for m in members if not self.cancel()]
        out = {}
        with ThreadPoolExecutor(max_workers=min(self.max_parallel,
                                                len(members))) as pool:
            futs = {pool.submit(self._one, m, phase, prompt_of(m), rnd): m
                    for m in members if not self.cancel()}
            for f, m in futs.items():
                try:
                    out[m] = f.result()[0]
                except Exception as e:
                    out[m] = _t("council.member_failed", member=m,
                                e=str(e)[:160])
        return [(m, out[m]) for m in members if m in out]

    def deliberate(self, topic, members, first, context="", where=None,
                   asked_by=""):
        res = self._deliberate(topic, members, first, context, where, asked_by)
        if asked_by and not res.get("error"):
            res["asked_by"] = asked_by
        return res

    def _deliberate(self, topic, members, first, context, where, asked_by):
        members = [m for m in (members or []) if m]
        if not members:
            return {"error": _t("council.err_no_members")}
        first = first if first in members else members[0]
        others = [m for m in members if m != first]
        topic = (topic or "").strip()
        if not topic:
            return {"error": _t("council.err_no_topic")}

        ctx_block = ""
        if (context or "").strip():
            ctx_block = "\n\n" + _t("prompts.council_context",
                                    context=str(context).strip())

        self._emit(type="convene", members=list(members), first=first,
                   others=list(others), topic=topic,
                   where=dict(where or {}))
        if asked_by:
            self._emit(type="note", key="council.asker_out",
                       args={"member": asked_by})

        answer, got = self._one(first, PHASE_ANSWER,
                                _t("prompts.council_answer_user", topic=topic)
                                + ctx_block, 1)
        if self.cancel():
            return self._cancelled(first, answer, members)
        if not got:
            self._emit(type="note", key="council.first_silent",
                       args={"member": first})
            self._emit(type="done", placet=False, rounds=0)
            return {"error": _t("council.err_first_silent", member=first,
                                detail=" ".join(str(answer).split())[:300])}

        if not others:
            self._emit(type="note", key="council.alone", args={"member": first})
            self._emit(type="done", placet=True, rounds=1)
            return {"answer": answer, "placet": True, "dissent": [],
                    "rounds": [{"n": 1, "answer": answer, "critiques": [],
                                "reform": "", "votes": []}],
                    "stopped": False, "cancelled": False, "members": members,
                    "first": first}

        rounds, rnd, stopped = [], 1, False
        while True:
            crit_prompt = _t("prompts.council_critique_user", topic=topic,
                             answer=answer) + ctx_block
            critiques = self._fanout(others, PHASE_CRITIQUE,
                                     lambda _m: crit_prompt, rnd)
            if self.cancel():
                return self._cancelled(first, answer, members, rounds)

            fb = "\n\n".join(
                _t("prompts.council_feedback_item", member=m, text=txt)
                for m, txt in critiques)
            prev = answer
            reform, got = self._one(
                first, PHASE_REFORM,
                _t("prompts.council_reform_user", topic=topic, answer=answer,
                   feedback=fb) + ctx_block, rnd)
            if self.cancel():
                return self._cancelled(first, (reform if got else answer),
                                       members, rounds)
            if got:
                answer = reform.strip()
            else:
                self._emit(type="note", key="council.reform_silent",
                           args={"member": first})
                answer = prev

            vote_prompt = _t("prompts.council_vote_user", topic=topic,
                             answer=answer) + ctx_block
            spoken = self._fanout(others, PHASE_VOTE,
                                  lambda _m: vote_prompt, rnd)
            votes = []
            for m, txt in spoken:
                verdict, why = read_vote(txt)
                votes.append({"member": m, "verdict": verdict, "why": why,
                              "text": txt})
                self._emit(type="vote", member=m, round=rnd, verdict=verdict,
                           why=why[:400])

            dissent = [v for v in votes if v["verdict"] != "placet"]
            placet = bool(votes) and not dissent
            rounds.append({"n": rnd, "answer": answer,
                           "critiques": [{"member": m, "text": txt}
                                         for m, txt in critiques],
                           "reform": reform, "votes": votes})
            self._emit(type="round_done", round=rnd, placet=placet,
                       dissent=[{"member": v["member"],
                                 "verdict": v["verdict"],
                                 "why": v["why"][:400]} for v in dissent])
            if self.cancel():
                return self._cancelled(first, answer, members, rounds)
            if placet:
                break

            if rnd >= self.max_rounds:
                self._emit(type="note", key="council.rounds_ceiling",
                           args={"n": rnd})
                stopped = True
                break
            decision = "stop"
            if self.gate is not None:
                try:
                    decision = self.gate({"round": rnd, "answer": answer,
                                          "dissent": dissent,
                                          "members": members, "first": first,
                                          "topic": topic}) or "stop"
                except Exception:
                    decision = "stop"
            if decision != "again":
                stopped = True
                break
            rnd += 1
            self._emit(type="note", key="council.another_round",
                       args={"n": rnd})

        self._emit(type="done", placet=placet, rounds=len(rounds))
        return {"answer": answer, "placet": placet,
                "dissent": [{"member": v["member"], "verdict": v["verdict"],
                             "why": v["why"]} for v in dissent],
                "rounds": rounds, "stopped": stopped, "cancelled": False,
                "members": members, "first": first}

    def converse(self, message, thread, members, first, context="",
                 where=None, named=None, names=None, working=None, known=None):
        names = self.names = dict(names or {})
        members = [m for m in (members or []) if m]
        named = [m for m in (named or []) if m]
        if not members and not named:
            return {"error": _t("council.err_no_members")}
        message = (message or "").strip()
        if not message:
            return {"error": _t("council.err_no_message")}
        first = first if first in members else (members[0] if members else "")
        order = named or ([first] + [m for m in members if m != first])
        table = list(members) + [m for m in named if m not in members]
        self._emit(type="chat_open", members=table, first=first,
                   message=message, named=list(named),
                   where=dict(where or {}), names=names)
        replies = []
        for m in order:
            if self.cancel():
                self._emit(type="chat_cancelled")
                return {"replies": replies, "members": table, "first": first,
                        "message": message, "cancelled": True}
            may_pass = m not in named
            prompt = _chat_prompt(m, table, thread, message, replies,
                                  context, may_pass, names, working,
                                  known=(known or {}).get(m))

            def _extra(text, produced, _may=may_pass):
                return {"passed": bool(_may and produced and is_pass(text))}

            self.failed.pop(m, None)
            text, produced = self._one(m, PHASE_CHAT, prompt, 1,
                                       extra_of=_extra)
            passed = bool(may_pass and produced and is_pass(text))
            replies.append({"member": m, "name": names.get(m, m),
                            "text": "" if passed else text,
                            "produced": produced, "passed": passed,
                            "failed": bool(self.failed.get(m))})
        self._emit(type="chat_done",
                   spoke=[r["member"] for r in replies
                          if r["produced"] and not r["passed"]])
        return {"replies": replies, "members": table, "first": first,
                "message": message, "cancelled": False}

    def _cancelled(self, first, answer, members, rounds=None):
        self._emit(type="cancelled")
        return {"answer": answer or "", "placet": False, "dissent": [],
                "rounds": rounds or [], "stopped": True, "cancelled": True,
                "members": members, "first": first}


def engine_seat(name, pool=()):
    s = str(name or "").strip()
    head, _, model = s.partition(":")
    mine = {str(p).lower() for p in pool or ()}
    if s.lower() in mine or not (head.lower() == ENGINE_SEAT
                                 or (head.lower() == "claude" and "claude" not in mine)):
        return ""
    return ENGINE_SEAT + (f":{model.strip()}" if model.strip() else "")


def engine_label(seat):
    model = str(seat).partition(":")[2]
    return ENGINE_NAME + (f" · {model}" if model else "")


def engine_mentions(seats, pool=()):
    out, mine = {}, {str(p).lower() for p in pool or ()}
    for s in seats or ():
        if engine_seat(s, pool) != s:
            continue
        for w in ("claude", ENGINE_SEAT, s.partition(":")[2]):
            if w and w.lower() not in mine:
                out.setdefault(w, s)
    return out


def is_pass(text):
    s = str(text or "").strip()
    return bool(s) and len(s) <= _PASS_MAX and bool(_PASS.match(s))


def addressed(message, names):
    known = ({str(k).lower(): v for k, v in names.items()} if isinstance(names, dict)
             else {str(n).lower(): n for n in (names or [])})
    out = []
    for w in _MENTION.findall(str(message or "")):
        w = w.rstrip(".-")
        if w.lower() in _EVERYONE:
            return []
        n = known.get(w.lower())
        if n and n not in out:
            out.append(n)
    return out


def _chat_prompt(member, table, thread, message, replies, context, may_pass,
                 names=None, working=None, known=None):
    person = _t("prompts.council_chat_person")
    names = names or {}

    def line(who, text):
        if not who:
            return str(text).strip()
        return f"{person if who == 'person' else names.get(who, who)}: {str(text).strip()}"

    others = [names.get(m, m) for m in table if m != member]
    parts = [_t("prompts.council_chat_user", member=names.get(member, member),
                others=", ".join(others) or "—")]
    if (context or "").strip():
        parts.append(_t("prompts.council_context", context=str(context).strip()))
    said = [line(e.get("who"), e.get("text")) for e in (thread or [])[known or 0:]
            if isinstance(e, dict) and str(e.get("text") or "").strip()]
    if said:
        parts.append(_t("prompts.council_chat_since" if known is not None else "prompts.council_chat_thread",
                        thread="\n\n".join(said)))
    busy = [f"{e.get('who')}: {str(e.get('text') or '').strip()}" for e in (working or [])
            if isinstance(e, dict) and e.get("who")]
    if busy:
        parts.append(_t("prompts.council_chat_working", working="\n\n".join(busy)))
    parts.append(_t("prompts.council_chat_message", message=message))
    now = [line(r["member"], r["text"]) for r in replies
           if r.get("produced") and not r.get("passed")
           and str(r.get("text") or "").strip()]
    if now:
        parts.append(_t("prompts.council_chat_so_far", said="\n\n".join(now)))
    parts.append(_t("prompts.council_chat_open", mark=PASS_MARK) if may_pass
                 else _t("prompts.council_chat_named"))
    return "\n\n".join(parts)


_SIGNED = re.compile(r"\*\*([^*\n]{1,60}):\*\* ")


def _signed_by(block, known):
    m = _SIGNED.match(block)
    name = m.group(1) if m else ""
    return name if name and (name in known or name.startswith("🧒 ")
                             or name.split(" · ")[0] == ENGINE_NAME) else ""


def credit(messages, known, own=""):
    known = set(known) | ({own} if own else set())
    out = []
    for m in messages or []:
        c = m.get("content") if isinstance(m, dict) else None
        if not (isinstance(c, str) and m.get("role") == "assistant"):
            out.append(m)
            continue
        blocks = c.split("\n\n")
        if not _signed_by(blocks[0], known):
            out.append(m)
            continue
        runs = []
        for b in blocks:
            who = _signed_by(b, known)
            mine = (who == own) if who else (runs[-1][0] if runs else True)
            if runs and runs[-1][0] == mine:
                runs[-1][1].append(b)
            else:
                runs.append([mine, [b]])
        if all(mine for mine, _ in runs):
            out.append(m)
            continue
        for mine, bs in runs:
            text = "\n\n".join(bs)
            out.append(dict(m, content=text) if mine else
                       {"role": "user",
                        "content": _t("prompts.council_chat_theirs") + "\n" + text})
    return out


def render_chat(res):
    if not isinstance(res, dict):
        return str(res or "")
    if res.get("error"):
        return str(res["error"])
    out = []
    for r in res.get("replies") or []:
        m = r.get("name") or r.get("member", "?")
        if r.get("passed"):
            out.append(_t("council.chat_passed", member=m))
        elif r.get("failed"):
            out.append(r["text"])
        elif not r.get("produced"):
            out.append(_t("council.chat_silent", member=m))
        else:
            out.append(_t("council.chat_line", member=m,
                          text=str(r.get("text") or "").strip()))
    if res.get("cancelled"):
        out.append(_t("council.cancelled"))
    return "\n\n".join(out).strip()


_RECORD_CHARS = 1400

RECORD_MARKS = ("[Deliberación del consejo", "[Deliberation of the council")


def strip_record(text):
    s = str(text or "")
    cut = min([i for i in (s.find(m) for m in RECORD_MARKS) if i >= 0],
              default=-1)
    return (s[:cut] if cut >= 0 else s).rstrip()


def render_record(res):
    if not isinstance(res, dict) or not res.get("rounds"):
        return ""

    def cut(txt):
        one = " ".join(str(txt or "").split())
        return (one[:_RECORD_CHARS] + _t("council.record_cut")
                if len(one) > _RECORD_CHARS else one)

    lines, rounds = [], res["rounds"]
    for r in rounds:
        if len(rounds) > 1:
            lines.append(_t("council.record_round", n=r.get("n", "?")))
        for c in r.get("critiques") or []:
            if str(c.get("text") or "").strip():
                lines.append(_t("council.record_critique",
                                member=c.get("member", "?"),
                                text=cut(c.get("text"))))
        for v in r.get("votes") or []:
            key = ("council.record_vote_placet" if v.get("verdict") == "placet"
                   else "council.record_vote_no" if v.get("verdict") == "no"
                   else "council.record_vote_unread")
            lines.append(_t(key, member=v.get("member", "?"),
                            why=cut(v.get("why")) or "—"))
    if not lines:
        return ""
    return _t("council.record", who=", ".join(res.get("members") or []),
              first=res.get("first", "?"), body="\n".join(lines))


def format_result(res):
    if not isinstance(res, dict):
        return str(res or "")
    if res.get("error"):
        return str(res["error"])
    out = [str(res.get("answer") or "").strip()]
    dissent = res.get("dissent") or []
    if dissent:
        out.append("\n" + _t("council.dissent_header", n=len(dissent)))
        for d in dissent:
            why = " ".join(str(d.get("why") or "").split())[:600]
            out.append(_t("council.dissent_item", member=d.get("member", "?"),
                          why=why or _t("council.dissent_no_reason")))
    elif res.get("rounds"):
        voters = [m for m in (res.get("members") or [])
                  if m != res.get("first")]
        if voters:
            out.append("\n" + _t("council.placet_footer",
                                 who=", ".join(voters), r=len(res["rounds"])))
    return "\n".join(x for x in out if x).strip()
