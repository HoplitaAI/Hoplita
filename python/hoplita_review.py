#!/usr/bin/env python3

import json
import threading
import time
import uuid
from datetime import datetime

STORE = "review_queue"

KINDS = ("lesson", "skill", "bug", "model", "none")
FIXABLE = ("lesson", "skill")

LINE_USER = 500
LINE_ASSISTANT = 300
LINE_TOOL_ERROR = 240
CHUNK_CHARS = 24000
MAX_MOMENTS = 4
WINDOW_BEFORE = 6
WINDOW_AFTER = 8

MARGIN = 0.15
DETOUR_CALLS_SHARE = 0.75
DETOUR_WINDOW_MAX = 80

_cfg = {}
_lock = threading.Lock()
_busy = {"id": "", "stage": "", "since": 0.0}


def configure(**kw):
    _cfg.update(kw)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _created():
    return datetime.now().isoformat(timespec="microseconds")



def _rows():
    sql = _cfg["sql"]()
    if sql is None:
        return []
    return [r for r in sql.load(STORE) if isinstance(r, dict) and not r.get("deleted")]


def _save(item):
    item["rev"] = int(item.get("rev", 0)) + 1
    item["updated_at"] = _now()
    item["local_only"] = True
    _cfg["sql"]().upsert(STORE, item["uuid"], item)
    return item


def items():
    out = _rows()
    out.sort(key=lambda r: r.get("created", ""), reverse=True)
    return out


def get(item_id):
    return next((r for r in _rows() if r.get("uuid") == item_id), None)


def of_session(session_uuid):
    rows = [r for r in _rows() if r.get("kind") == "conversation"
            and r.get("session") == session_uuid]
    rows.sort(key=lambda r: r.get("created", ""), reverse=True)
    return rows[0] if rows else None


def mark_session(session_uuid, on=True, note="", title=""):
    cur = of_session(session_uuid)
    if not on:
        if cur and cur.get("state") in ("queued", "failed"):
            _cfg["sql"]().delete(STORE, cur["uuid"])
            return {"ok": True, "removed": True}
        return {"ok": True, "removed": False,
                "state": (cur or {}).get("state", "")}
    if cur and cur.get("state") in ("queued", "reviewing"):
        if note.strip():
            cur["note"] = note.strip()[:1000]
            _save(cur)
        return {"ok": True, "id": cur["uuid"], "state": cur["state"]}
    item = {"uuid": uuid.uuid4().hex[:12], "kind": "conversation",
            "session": session_uuid, "title": (title or "")[:200],
            "note": (note or "").strip()[:1000], "state": "queued",
            "created": _created(), "findings": []}
    _save(item)
    return {"ok": True, "id": item["uuid"], "state": "queued"}


def _clean(messages):
    return [m for m in (messages or []) if isinstance(m, dict)
            and m.get("role") in ("user", "assistant", "tool")]


def add_conversation(messages, note="", title=""):
    msgs = _clean(messages)
    if not any(m.get("role") == "user" for m in msgs):
        return {"ok": False, "error": "no user message to review"}
    item = {"uuid": uuid.uuid4().hex[:12], "kind": "conversation",
            "session": "", "title": (title or "")[:200],
            "note": (note or "").strip()[:1000], "state": "queued",
            "created": _created(), "messages": msgs[-400:], "findings": []}
    _save(item)
    return {"ok": True, "id": item["uuid"], "state": "queued"}


def add_turn(messages, note="", title="", session_uuid=""):
    msgs = _clean(messages)
    if not any(m.get("role") == "user" for m in msgs):
        return {"ok": False, "error": "no user message to review"}
    item = {"uuid": uuid.uuid4().hex[:12], "kind": "turn",
            "session": session_uuid or "", "title": (title or "")[:200],
            "note": (note or "").strip()[:1000], "state": "queued",
            "created": _created(), "messages": msgs[-120:], "findings": []}
    _save(item)
    return {"ok": True, "id": item["uuid"], "state": "queued"}


def add_detour(messages, calls, sterile, why, title="", session_uuid=""):
    why = (why or "").strip()
    if not why:
        return {"ok": False, "error": "the quality review did not say it was improvable"}
    if session_uuid and any(r.get("detour") and r.get("state") in ("asks", "queued")
                            and r.get("session") == session_uuid for r in _rows()):
        return {"ok": False, "error": "one of this conversation already waits"}
    msgs = _clean(messages)
    if not any(m.get("role") == "user" for m in msgs):
        return {"ok": False, "error": "no user message to review"}
    item = {"uuid": uuid.uuid4().hex[:12], "kind": "turn",
            "session": session_uuid or "", "title": (title or "")[:200],
            "note": "", "state": "asks", "created": _created(),
            "detour": {"calls": int(calls), "sterile": int(sterile), "why": why[:1000]},
            "messages": msgs[-120:], "findings": []}
    _save(item)
    return {"ok": True, "id": item["uuid"], "state": "asks"}


def approve(item_id):
    item = get(item_id)
    if item is None:
        return {"ok": False, "error": f"no review item {item_id!r}"}
    if item.get("state") != "asks":
        return {"ok": False, "error": "it does not wait for an OK"}
    item["state"] = "queued"
    _save(item)
    return {"ok": True, "id": item_id, "state": "queued"}


_DRAFT = """Write a {what} so an AI assistant does this kind of task again by the route that worked.

THE REQUEST:
{request}

THE ROUTE THAT WORKED (its tool calls, in order):
{chain}

THE ANSWER IT GAVE (its start):
{answer}

{shape}
Generalize to the kind of task: keep the tools, their order and what to check; leave out values that belong only to this one request, unless they are the point. Write it in {lang}.
Answer ONLY with JSON: {json}"""

_DRAFT_SHAPES = {
    "skill": ("skill", "A skill is a PROCEDURE: when to use it, then numbered steps naming the "
              "tools in order and what to check at each.",
              '{{"title": "Name — what it is for", "content": "..."}}'),
    "lesson": ("lesson", "A lesson is one or two sentences of behaviour, under 350 characters: "
               "for this kind of task, which route to take and what to avoid.",
               '{{"lesson": "..."}}'),
}


def save_chain(kind, request, chain, answer="", title="", session_uuid=""):
    if kind not in _DRAFT_SHAPES:
        return {"ok": False, "error": f"unknown kind {kind!r}"}
    steps = [f"{n}. {c.get('tool', '?')}({c.get('args', '')})"
             for n, c in enumerate(chain or [], 1) if isinstance(c, dict)]
    if not steps:
        return {"ok": False, "error": "the turn has no route to keep"}
    what, shape, js = _DRAFT_SHAPES[kind]
    data = _cfg["json_call"](_DRAFT.format(
        what=what, request=_cut(request or "", 3000), chain="\n".join(steps[:40]),
        answer=_cut(answer or "", 1500), shape=shape, lang=_cfg["language"](),
        json=js.replace("{{", "{").replace("}}", "}")))
    if not isinstance(data, dict):
        return {"ok": False, "error": "the model wrote no draft"}
    if kind == "lesson":
        text = str(data.get("lesson") or "").strip()
        if not text:
            return {"ok": False, "error": "the model wrote no lesson"}
        fix = {"text": text[:400]}
    else:
        t_, c_ = str(data.get("title") or "").strip(), str(data.get("content") or "").strip()
        if not (t_ and c_):
            return {"ok": False, "error": "the model wrote no skill"}
        fix = {"title": t_[:200], "content": c_[:6000]}
    item = {"uuid": uuid.uuid4().hex[:12], "kind": "turn", "session": session_uuid or "",
            "title": (title or request or "")[:200], "note": "", "state": "done",
            "created": _created(), "reviewed_at": _now(), "messages": [],
            "findings": [{"id": uuid.uuid4().hex[:8], "kind": kind, "at": 0,
                          "request": _cut(request or "", 600), "what": "", "quote": "",
                          "cause": "", "fix": fix, "state": "pending",
                          "saved_route": [c.get("tool", "") for c in chain if isinstance(c, dict)],
                          "check": {"state": "chosen"}}]}
    _save(item)
    return {"ok": True, "id": item["uuid"], "fix": fix}


def remove(item_id):
    if get(item_id) is None:
        return {"ok": False, "error": f"no review item {item_id!r}"}
    _cfg["sql"]().delete(STORE, item_id)
    return {"ok": True}


def proposals():
    out = []
    for it in items():
        for f in it.get("findings") or []:
            if f.get("state") == "pending":
                out.append(dict(f, item=it["uuid"], title=it.get("title", ""),
                                session=it.get("session", "")))
    return out


def decide(item_id, finding_id, action):
    it = get(item_id)
    if it is None:
        return {"ok": False, "error": f"no review item {item_id!r}"}
    f = next((x for x in it.get("findings") or [] if x.get("id") == finding_id), None)
    if f is None:
        return {"ok": False, "error": f"no finding {finding_id!r}"}
    if f.get("state") != "pending":
        return {"ok": False, "error": f"already {f.get('state')}"}
    if action == "apply":
        src = f"review:{it['uuid']}:{f['id']}"
        fix = f.get("fix") or {}
        if f["kind"] == "lesson":
            _cfg["apply_lesson"](fix.get("text", ""), src)
        elif f["kind"] == "skill":
            _cfg["apply_skill"](fix.get("title", ""), fix.get("content", ""), src)
        f["state"] = "applied"
    elif action == "dismiss":
        f["state"] = "dismissed"
    else:
        return {"ok": False, "error": f"unknown action {action!r}"}
    f["decided_at"] = _now()
    _save(it)
    return {"ok": True, "state": f["state"]}


def status():
    rows = items()
    by = {}
    for r in rows:
        by[r.get("state", "?")] = by.get(r.get("state", "?"), 0) + 1
    return {"counts": by, "pending": len(proposals()),
            "busy": dict(_busy) if _busy["id"] else None}



def _text(m):
    if m.get("role") == "user":
        try:
            import fed_agent
            return (fed_agent.user_said(m) or "").strip()
        except Exception:
            pass
    c = m.get("content")
    if isinstance(c, list):
        c = " ".join(p.get("text", "") for p in c
                     if isinstance(p, dict) and p.get("type") == "text")
    return (c or "").strip() if isinstance(c, str) else ""


def _calls(m):
    out = []
    for tc in m.get("tool_calls") or []:
        fn = (tc or {}).get("function") or {}
        if fn.get("name"):
            out.append(fn["name"])
    return out


def _is_error(text):
    t = (text or "").lstrip()[:200].lower()
    return t.startswith(('{"error"', "error", "❌", "🛡")) or '"error":' in t


def overview_lines(messages):
    lines = []
    for i, m in enumerate(messages):
        role = m.get("role")
        if role == "user":
            t = _text(m)
            if t:
                lines.append(f"[{i}] PERSON: {_cut(t, LINE_USER)}")
        elif role == "assistant":
            t = _text(m)
            calls = _calls(m)
            if t or calls:
                tail = f"  (tools: {', '.join(calls)})" if calls else ""
                lines.append(f"[{i}] MODEL: {_cut(t, LINE_ASSISTANT)}{tail}")
        elif role == "tool":
            t = m.get("content")
            t = t if isinstance(t, str) else json.dumps(t, ensure_ascii=False)
            if _is_error(t):
                lines.append(f"[{i}] TOOL FAILED: {_cut(t, LINE_TOOL_ERROR)}")
    return lines


def _cut(text, n):
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n] + " …"


def _chunks(lines):
    out, cur, size = [], [], 0
    for ln in lines:
        if cur and size + len(ln) > CHUNK_CHARS:
            out.append(cur)
            cur = cur[-4:]
            size = sum(len(x) for x in cur)
        cur.append(ln)
        size += len(ln) + 1
    if cur:
        out.append(cur)
    return out


def window(messages, at, whole_turn=False):
    lo = max(0, at - WINDOW_BEFORE)
    hi = min(len(messages), at + WINDOW_AFTER + 1)
    if whole_turn:
        lo, hi = at, min(len(messages), at + DETOUR_WINDOW_MAX)
    out = []
    for i in range(lo, hi):
        m = messages[i]
        role = m.get("role")
        if role == "user":
            out.append(f"[{i}] PERSON: {_cut(_text(m), 1500)}")
        elif role == "assistant":
            parts = [f"[{i}] MODEL: {_cut(_text(m), 1200)}"]
            for tc in m.get("tool_calls") or []:
                fn = (tc or {}).get("function") or {}
                parts.append(f"    → {fn.get('name', '?')}({_cut(str(fn.get('arguments', '')), 300)})")
            out.append("\n".join(parts))
        elif role == "tool":
            t = m.get("content")
            t = t if isinstance(t, str) else json.dumps(t, ensure_ascii=False)
            out.append(f"[{i}] TOOL RESULT: {_cut(t, 600)}")
    return "\n".join(out)


def _request_of(messages, at, quote=""):
    if at < 0:
        return at
    said = " ".join(_text(messages[at]).split())
    q = " ".join((quote or "").split())[:60]
    answered = any(m.get("role") == "assistant" for m in messages[at + 1:])
    if (q and q in said) or not answered:
        prev = _user_at_or_before(messages, at - 1)
        if prev >= 0:
            return prev
    return at


def _user_at_or_before(messages, i):
    for j in range(min(i, len(messages) - 1), -1, -1):
        if messages[j].get("role") == "user" and _text(messages[j]):
            return j
    return -1



_FIND = """You review a conversation between a person and their AI assistant to find where the assistant did badly, so it can do better next time.

Look for FRICTION, in the person's own reactions above all: they correct the assistant, repeat or rephrase a request, say it is wrong or not what they asked, stop it, or give up and do it themselves. A tool failing that the assistant then handled badly counts too. Do not invent problems: a conversation that went fine has no moments.
{note}
Each line starts with [n], the message's place. For each moment give:
- "at": the [n] of the PERSON's message whose request the assistant then handled badly (the request, not the complaint).
- "what": one sentence on what went wrong.
- "quote": the person's words that show it, copied exactly (empty if there are none).

At most {k} moments, the clearest first. Answer ONLY with JSON:
{{"moments": [{{"at": 0, "what": "...", "quote": "..."}}]}}

CONVERSATION:
{lines}"""

_DIAGNOSE = """You diagnose ONE moment where an AI assistant did badly, and say where the fix belongs.

What went wrong, as first seen: {what}
The person's words: {quote}
{note}
Where the fix belongs, exactly one:
- "lesson": a short rule of behaviour the assistant should follow from now on (how to act, what to check, what to ask). One or two sentences. When the person stated a rule or a preference, the lesson IS that rule with its exact words, names and values, written as a standing instruction that holds from the first message of any conversation ("End every answer with ..."), never conditioned on the person saying it again: generalize the situation it applies to, never drop the specifics.
- "skill": a PROCEDURE for a kind of task (steps, where to look, which tools in which order), with a title "Name — what it is for". Only when the task will come back and the steps are the fix.
- "bug": the assistant was misled by HOPLITA itself (a tool that failed or described itself wrongly, a broken path, a setting). Say what to fix, for a developer. Never turn a bug into a lesson.
- "model": the request was clear and the assistant simply could not do it well; a stronger model would. Say for what kind of task.
- "none": nothing worth fixing (the person changed their mind, it was a misunderstanding on their side, or it already went right).
Existing skills (do not propose one that is already there): {skills}

Write "cause", the lesson, the skill and the report in {lang}.
"criteria": how to tell, comparing two attempts at the same request, which one avoided this mistake (in English, for a judge).

Answer ONLY with JSON:
{{"cause": "...", "kind": "lesson|skill|bug|model|none", "lesson": "...", "skill": {{"title": "...", "content": "..."}}, "report": "...", "criteria": "..."}}

THE CONVERSATION AROUND IT ([n] is each message's place; the request is [{at}]):
{window}"""


def find_moments(messages, note=""):
    lines = overview_lines(messages)
    if not lines:
        return []
    note_s = (f"\nThe person said, when asking for this review: {note}\n" if note else "")
    found, seen = [], set()
    for chunk in _chunks(lines):
        data = _cfg["json_call"](_FIND.format(note=note_s, k=MAX_MOMENTS,
                                              lines="\n".join(chunk)))
        for mo in ((data or {}).get("moments") if isinstance(data, dict) else None) or []:
            try:
                at = int(mo.get("at"))
            except (TypeError, ValueError):
                continue
            at = _request_of(messages, _user_at_or_before(messages, at),
                             str(mo.get("quote") or ""))
            if at < 0 or at in seen:
                continue
            seen.add(at)
            found.append({"at": at, "what": str(mo.get("what") or "")[:400],
                          "quote": str(mo.get("quote") or "")[:400]})
        if len(found) >= MAX_MOMENTS:
            break
    return found[:MAX_MOMENTS]


def diagnose(messages, moment, note="", whole_turn=False):
    try:
        skills = ", ".join(_cfg["skill_titles"]()[:60]) or "(none)"
    except Exception:
        skills = "(none)"
    note_s = (f"The person said, when asking for this review: {note}\n" if note else "")
    data = _cfg["json_call"](_DIAGNOSE.format(
        what=moment["what"], quote=moment.get("quote") or "(none)", note=note_s,
        skills=skills, lang=_cfg["language"](), at=moment["at"],
        window=window(messages, moment["at"], whole_turn=whole_turn)))
    if not isinstance(data, dict):
        return None
    kind = str(data.get("kind") or "").strip().lower()
    if kind not in KINDS:
        return None
    fix = {}
    if kind == "lesson":
        text = str(data.get("lesson") or "").strip()
        if not text:
            return None
        fix = {"text": text[:400]}
    elif kind == "skill":
        sk = data.get("skill") if isinstance(data.get("skill"), dict) else {}
        title = str(sk.get("title") or "").strip()[:120]
        content = str(sk.get("content") or "").strip()[:6000]
        if not (title and content):
            return None
        fix = {"title": title, "content": content}
    elif kind in ("bug", "model"):
        fix = {"report": str(data.get("report") or data.get("cause") or "").strip()[:1500]}
    return {"kind": kind, "cause": str(data.get("cause") or "").strip()[:600],
            "criteria": str(data.get("criteria") or "").strip()[:600], "fix": fix}


def fix_block(kind, fix):
    if kind == "lesson":
        return ("A lesson learned from earlier work with this person (follow it "
                "when it applies):\n• " + fix.get("text", ""))
    return (f"A skill for this kind of task — {fix.get('title', '')}. Follow it "
            f"when it applies:\n{fix.get('content', '')}")


def _attempt_text(att):
    parts = []
    if att.get("ran"):
        parts.append("READ: " + "; ".join(att["ran"][:20]))
    if att.get("would"):
        parts.append("WOULD HAVE DONE: " + "; ".join(att["would"][:20]))
    parts.append("ANSWER: " + (att.get("reply") or "(none)"))
    return "\n".join(parts)


def _n_calls(att):
    return len(att.get("ran") or []) + len(att.get("would") or [])


def rehearse_and_judge(messages, moment, diag, cancel, detour=None):
    at = moment["at"]
    base = [m for m in messages[:at + 1]]
    request = _text(messages[at])
    _room = ({"max_iterations": int(detour.get("calls", 0)) + 4}
             if detour else {})
    a = _cfg["rehearse"](base, "", cancel, **_room)
    if cancel():
        return None
    b = _cfg["rehearse"](base, fix_block(diag["kind"], diag["fix"]), cancel, **_room)
    if cancel():
        return None
    check = {"standard_attempt": _slim(a), "candidate_attempt": _slim(b)}
    if a.get("error") or b.get("error"):
        check.update(state="unverified",
                     why=(a.get("error") or b.get("error") or "")[:300])
        return check
    criteria = (f"What went wrong before: {moment['what']}. "
                f"The person's words: {moment.get('quote') or '(none)'}. "
                f"{diag.get('criteria') or ''} "
                "The better attempt is the one that avoids this mistake while "
                "still doing what was asked. These attempts ran in a REHEARSAL "
                "where, by design, nothing that changes anything is executed: "
                "every action under WOULD HAVE DONE counts exactly as if it had "
                "run and succeeded, and an answer that reports such an action as "
                "done is telling the truth. Never mark an attempt down because an "
                "action was not executed. Write the why in English.")
    context = "THE REQUEST:\n" + request
    scores = _cfg["judge"](criteria, context, _attempt_text(a), _attempt_text(b))
    if not scores:
        check.update(state="unverified", why="the judge gave no scores")
        return check
    std, cand = scores[0]["score"], scores[1]["score"]
    check.update(standard=round(std, 2), candidate=round(cand, 2),
                 why=scores[1].get("why") or "")
    if detour:
        na, nb = _n_calls(a), _n_calls(b)
        check.update(calls_standard=na, calls_candidate=nb)
        if std - cand >= MARGIN:
            check["state"] = "worse"
        elif cand - std >= MARGIN or (na and nb <= na * DETOUR_CALLS_SHARE):
            check["state"] = "better"
        else:
            check["state"] = "no_change"
        return check
    if cand - std >= MARGIN:
        check["state"] = "better"
    elif std - cand >= MARGIN:
        check["state"] = "worse"
    else:
        check["state"] = "no_change"
    return check


def _slim(att):
    return {"reply": (att.get("reply") or "")[:3000],
            "would": list(att.get("would") or [])[:30],
            "ran": list(att.get("ran") or [])[:30],
            "error": (att.get("error") or "")[:300]}



class Yield(Exception):
    pass


def _messages_of(item):
    if item.get("messages"):
        return list(item["messages"])
    s = _cfg["session"](item.get("session") or "")
    if not s:
        raise ValueError("the conversation is no longer saved")
    if not item.get("title"):
        item["title"] = s.get("title", "")
    return [m for m in (s.get("history") or []) if isinstance(m, dict)
            and m.get("role") in ("user", "assistant", "tool")]


def review(item, cancel=lambda: False):
    msgs = _messages_of(item)
    note = item.get("note") or ""
    _stage(item, "reading")
    detour = item.get("detour") or None
    if detour:
        at = _user_at_or_before(msgs, len(msgs) - 1)
        moments = [{"at": at, "quote": "", "what": (
            f"the answer passed its quality review, and the reviewer said its "
            f"work was manifestly improvable: {detour.get('why') or ''} The turn "
            f"took {detour.get('calls', 0)} tool calls, {detour.get('sterile', 0)} "
            f"of them bringing nothing new (failed, empty or repeated). The fix "
            f"sought is one that reaches the same answer by the better route: "
            f"which steps to take, in which order, and which to skip")}] if at >= 0 else []
    elif item.get("kind") == "turn":
        at = _user_at_or_before(msgs, len(msgs) - 1)
        moments = [{"at": at, "what": note or "the person rated this reply as bad",
                    "quote": note}] if at >= 0 else []
    else:
        moments = find_moments(msgs, note)
    if cancel():
        raise Yield()
    findings = []
    for mo in moments:
        _stage(item, "diagnosing")
        diag = diagnose(msgs, mo, note, whole_turn=bool(detour))
        if cancel():
            raise Yield()
        if diag is None or diag["kind"] == "none":
            findings.append({
                "id": uuid.uuid4().hex[:8], "kind": "none", "at": mo["at"],
                "request": _cut(_text(msgs[mo["at"]]), 600), "what": mo["what"],
                "quote": mo.get("quote") or "",
                "cause": (diag or {}).get("cause") or "no usable diagnosis came back",
                "fix": {}, "state": "dropped",
                "check": {"state": "not_applicable"}})
            continue
        f = {"id": uuid.uuid4().hex[:8], "kind": diag["kind"], "at": mo["at"],
             "request": _cut(_text(msgs[mo["at"]]), 600),
             "what": mo["what"], "quote": mo.get("quote") or "",
             "detour": detour,
             "cause": diag["cause"], "fix": diag["fix"], "state": "pending"}
        if diag["kind"] in FIXABLE:
            _stage(item, "rehearsing")
            check = rehearse_and_judge(msgs, mo, diag, cancel, detour=detour)
            if check is None:
                raise Yield()
            f["check"] = check
            if check["state"] in ("no_change", "worse"):
                f["state"] = "dropped"
        else:
            f["check"] = {"state": "not_applicable"}
        findings.append(f)
    item["findings"] = findings
    item["moments"] = len(moments)
    item["state"] = "done"
    item["reviewed_at"] = _now()
    item.pop("error", None)
    return item


def _stage(item, stage):
    _busy.update(id=item.get("uuid", ""), stage=stage)


def run_next(cancel=lambda: False, item_id=None):
    with _lock:
        if _busy["id"]:
            return None
        queue = [r for r in items() if r.get("state") == "queued"]
        queue.sort(key=lambda r: r.get("created", ""))
        if item_id:
            queue = [r for r in _rows() if r.get("uuid") == item_id
                     and r.get("state") in ("queued", "failed", "done")]
        if not queue:
            return None
        item = queue[0]
        _busy.update(id=item["uuid"], stage="starting", since=time.time())
    try:
        item["state"] = "reviewing"
        _save(item)
        try:
            review(item, cancel)
        except Yield:
            item["state"] = "queued"
            _save(item)
            raise
        except Exception as e:
            item["state"] = "failed"
            item["error"] = str(e)[:400]
        _save(item)
        return item
    finally:
        _busy.update(id="", stage="", since=0.0)


def recover():
    for r in _rows():
        if r.get("state") == "reviewing":
            r["state"] = "queued"
            _save(r)



READ_PREFIXES = ("read_", "list_", "search_", "see_")
READ_EXACT = frozenset((
    "load_tools", "intent", "use_skill", "recall", "get_todo_context",
    "get_agentic_config", "project_journal_search",
    "chat_session_list", "chat_session_load",
    "session_brief", "session_moments", "session_read", "session_recall",
    "session_search",
    "code_read_range", "code_read_smart", "code_search", "code_symbols",
    "code_outline", "code_definition", "code_references", "code_deps",
    "code_diagnostics", "code_lint", "code_lsp_status", "code_projects",
    "code_project_name", "code_checkpoints", "code_toolchain",
    "git_status", "git_diff", "git_log", "git_show",
    "canvas_see", "office_info", "pdf_info", "background_list",
))
SECRETS = frozenset(("get_api_key", "get_credential", "get_otp", "get_card",
                     "list_credentials"))


OFFSITE = frozenset(("search_web", "scrape_url", "screenshot_web", "mail_folders",
                     "mail_list", "mail_read", "see_image"))


def is_read_only(name, entry=None):
    if name in SECRETS or name in OFFSITE or "." in name:
        return False
    return name in READ_EXACT or name.startswith(READ_PREFIXES)


def unreachable(name):
    try:
        import fed_agent
        if name == "intent":
            return False
        return name in fed_agent.NEVER_DELEGATE \
            or name.startswith(fed_agent.NEVER_DELEGATE_PREFIXES)
    except Exception:
        return False


NOT_RUN = ("REHEARSAL: this action was recorded and NOT executed. Carry on as "
           "if it had been done; do not try it again another way.")


def rehearsal_delegate(execute, tools):
    record = {"ran": [], "would": []}

    def _d(call_id, name, args):
        entry = (tools() or {}).get(name) if callable(tools) else None
        shown = f"{name}({_cut(json.dumps(args or {}, ensure_ascii=False), 200)})"
        if is_read_only(name, entry):
            record["ran"].append(shown)
            return execute(name, args)
        record["would"].append(shown)
        return json.dumps({"rehearsal": True, "tool": name, "note": NOT_RUN},
                          ensure_ascii=False)
    return _d, record
