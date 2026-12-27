#!/usr/bin/env python3

import hashlib
import json
import sys
import threading
import time
from datetime import datetime

import fed_inbound as inbound
from hoplita_i18n import t

STORE = "child_cards"
ROSTER_TYPE, HAVE_TYPE, ERRAND_TYPE = "child.family", "child.family.ok", "child.errand"
_KEY = "my_family"
MAX_CARD = 600
TOLD_CHARS = 1500
WHOLE_CHARS = 20_000
LOOK_S, AGAIN_S = 60, 600

_lock = threading.RLock()
_sent = {}
_looked = [0.0]
_tries = [0]
_chains = {}
_from = {}
_words = {}
_words_of = None
_on_errand = None
_log_said = None


def _ft():
    import fed_tools
    return fed_tools


def _log(text):
    print(f"[FAMILY] {text}", file=sys.stderr)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def configure(on_errand, words_of, log_said):
    global _on_errand, _words_of, _log_said
    _on_errand, _words_of, _log_said = on_errand, words_of, log_said


def is_mine(handle):
    ft = _ft()
    handle = str(handle or "").strip().lower()
    if not handle:
        return False
    try:
        data = ft._store().data
        if handle in [str(data.get(k) or "").strip().lower() for k in ("handle", "owner")] \
                or handle in siblings() or handle in cards():
            return True
        _st, server_url, token = ft._require_session()
        return handle in _my_children(server_url, token)
    except Exception as e:
        _log(f"whose {handle} is could not be read: {e}")
        return False


def _record(there, who, to, state, words):
    if words and _log_said is not None:
        if state == "asked":
            _log_said(there, "user", f"[{who} asks {to}] {words}")
        else:
            _log_said(there, "assistant", f"[{to} answers {who}] {words}")


def _rows():
    sql = _ft()._sql()
    if sql is None:
        return {}
    try:
        return {r["key"]: r for r in sql.load(STORE) or [] if isinstance(r, dict) and r.get("key")}
    except Exception as e:
        _log(f"the cards could not be read: {e}")
        return {}


def cards():
    return {k: r["card"] for k, r in _rows().items() if r.get("card")}


def card_rows():
    rows = _rows()
    out = {}
    for h, r in rows.items():
        if ":" in h or not r.get("card"):
            continue
        out[h] = {"card": r["card"], "tools": r.get("tools"),
                  "known": bool(r.get("sent")) and (rows.get("have:" + h) or {}).get("hash") == r.get("sent")}
    return out


def _my_children(server_url, token):
    import hoplita_federation as fed
    return {k["handle"]: k for k in fed.server_list_children(server_url, token).get("children") or []
            if isinstance(k, dict) and k.get("handle")}


def set_card(handle, card="", tools=None):
    ft = _ft()
    try:
        _st, server_url, token = ft._require_session()
        kids = _my_children(server_url, token)
    except Exception as e:
        return {"error": f"Could not list children: {e}"}
    handle = ft.hoplita_children.normalize_target(handle).lower()
    if handle not in kids:
        return {"error": f"'{handle}' is not one of your children on another machine "
                         "(fed_list_children)."}
    card = " ".join(str(card or "").split())
    if len(card) > MAX_CARD:
        return {"error": f"A card is at most {MAX_CARD} characters; this one has {len(card)}. "
                         "Nothing was changed."}
    if tools is not None and not isinstance(tools, list):
        return {"error": "tools is a list of tool names, or null for what the child's "
                         "firewall allows. Nothing was changed."}
    old = _rows().get(handle) or {}
    ft._sql().upsert(STORE, handle, dict(
        old, key=handle, card=card, updated_at=_now(),
        tools=sorted({str(x) for x in tools if x}) if tools is not None else None))
    tick(force=True)
    others = [h for h in cards() if h != handle and h in kids]
    return {"ok": True, "child": handle, "card": card, "siblings": others if card else [],
            "message": (f"'{handle}' and your other children with a card know each other: they "
                        "can ask each other for work." if card and others else
                        f"'{handle}' has its card. It has nobody to know yet: give another "
                        "child one." if card else
                        f"'{handle}' has no card: it knows only you again.")
            + ("" if kids[handle].get("online") else " It is offline: it learns it when it comes back.")}


def _roster(handle, rows, kids, keys):
    me = rows.get(handle) or {}
    out = {"v": 1, "me": me.get("card") or "", "tools": me.get("tools"), "siblings": []}
    if out["me"]:
        for h in sorted(kids):
            r = rows.get(h) or {}
            if h != handle and r.get("card") and keys(h):
                pub, sign = keys(h)
                out["siblings"].append({"handle": h, "card": r["card"], "pub": pub, "sign_pub": sign})
    out["hash"] = hashlib.sha256(json.dumps(out, sort_keys=True).encode()).hexdigest()[:16]
    return out


def _key_reader(st, server_url, token):
    ft, seen = _ft(), {}

    def keys(h):
        if h not in seen:
            pub, err = ft._trusted_pub(server_url, token, h)
            pin = ((st.data.get("pinned_keys") or {}).get(h) or {}).get("att") or ""
            att = ft._open_contact_att(st, h, pin) or {}
            if err:
                _log(f"{h} is left out of the roster: {err}")
            seen[h] = (pub, att.get("peer_sign_pub") or "") if pub else None
        return seen[h]
    return keys


def tick(force=False):
    now = time.time()
    with _lock:
        if not force and now - _looked[0] < LOOK_S:
            return 0
        _looked[0] = now
        rows = _rows()
        mine = {h for h in rows if ":" not in h}
        if not mine:
            return 0
        ft = _ft()
        try:
            st, server_url, token = ft._require_session()
            kids = _my_children(server_url, token)
        except Exception:
            return 0
        sql = ft._sql()
        for gone in mine - set(kids):
            sql.delete(STORE, gone)
            sql.delete(STORE, "have:" + gone)
        keys, n = _key_reader(st, server_url, token), 0
        for h in sorted(mine & set(kids)):
            roster = _roster(h, rows, kids, keys)
            code = roster["hash"]
            if rows[h].get("sent") != code:
                sql.upsert(STORE, h, dict(rows[h], sent=code))
            if (rows.get("have:" + h) or {}).get("hash") == code:
                continue
            was, at = _sent.get(h, ("", 0))
            if was == code and (now - at < AGAIN_S or not kids[h].get("online")):
                continue
            r = ft._send_resource(h, ROSTER_TYPE, roster)
            if r.get("error"):
                _log(f"the roster did not leave for {h}: {r['error']}")
                continue
            _sent[h] = (code, now)
            n += 1
        return n


def _take(kind):
    ft = _ft()
    items = ft.tool_fed_inbox(kind).get("items") or []
    ids = [e.get("envelope_id") for e in items if e.get("envelope_id")]
    if ids:
        inbound.ack(ids)
    return [(str(e.get("from") or "").strip(), e["payload"]) for e in items
            if isinstance(e.get("payload"), dict)]


def collect_have():
    for who, p in _take(HAVE_TYPE):
        _ft()._sql().upsert(STORE, "have:" + who, {"key": "have:" + who, "hash": str(p.get("hash") or ""),
                                                     "updated_at": _now()})


def collect_errands():
    ft = _ft()
    for who, p in _take(ERRAND_TYPE):
        e = {"id": str(p.get("id") or "")[:40], "from": str(p.get("from") or "")[:80], "to": who,
             **{k: str(p.get(k) or "")[:80] for k in ("from_turn", "to_turn", "case")},
             "why": str(p.get("why") or "")[:TOLD_CHARS],
             "state": p.get("state") if p.get("state") in ("asked", "answered", "failed") else "failed",
             "text": str(p.get("text") or "")[:TOLD_CHARS], "t": float(p.get("t") or time.time())}
        if e["id"] and e["state"] != "failed":
            _record(e["id"], e["from"], who, e["state"], str(p.get("whole") or p.get("text") or "")[:WHOLE_CHARS])
        ft._activity_record(who, "errand_" + e["state"], e["from"], title=e["text"][:300])
        if _on_errand is not None:
            _on_errand(e)


def _family():
    sql = _ft()._sql()
    try:
        return json.loads(sql.meta_get(_KEY) or "null") or {} if sql is not None else {}
    except ValueError:
        return {}


def _keep(fam):
    _ft()._sql().meta_set(_KEY, json.dumps(fam, ensure_ascii=False))


def siblings():
    return {s["handle"]: s["card"] for s in _family().get("siblings") or []}


def collect_roster():
    got = [p for _who, p in _take(ROSTER_TYPE)]
    if got:
        fam = _family()
        new = got[-1]
        _keep({"me": str(new.get("me") or "")[:MAX_CARD], "hash": str(new.get("hash") or ""),
               "tools": new.get("tools") if isinstance(new.get("tools"), list) else None,
               "siblings": [{k: str(s.get(k) or "") for k in ("handle", "card", "pub", "sign_pub")}
                            for s in new.get("siblings") or [] if isinstance(s, dict) and s.get("handle") and s.get("pub")],
               "made": fam.get("made") or [], "before": fam.get("before") or {}, "settled": False})
        _tries[0] = 0
    settle()


def settle():
    fam = _family()
    if not fam or fam.get("settled"):
        return
    ft = _ft()
    import hoplita_federation as fed
    st, server_url, token = ft._require_session()
    rows = {c.get("handle"): c for c in fed.server_list_contacts(server_url, token).get("contacts") or []}
    want = {s["handle"]: s for s in fam["siblings"]}
    made, before, done = set(fam["made"]), dict(fam["before"]), True
    for h in [h for h in made if h not in want]:
        r = ft.tool_fed_remove_contact(h) if h in rows else {}
        if r.get("error"):
            done = False
            _log(f"{h} could not be let go: {r['error']}")
            continue
        made.discard(h)
    for h in [h for h in before if h not in want]:
        ft._resign_trust(st, server_url, token, h, before.pop(h))
    door = {"level": "auto"}
    if fam["tools"] is not None:
        door["tools"] = fam["tools"]
    for h, s in want.items():
        row = rows.get(h)
        joined = bool(row) and row.get("status") == "accepted"
        if joined and h not in made and h not in before:
            payload, _att = ft._my_contact_att(st, h, row)
            before[h] = (payload or {}).get("trust") or dict(ft._TRUST_DEFAULT)
        trust = json.loads(json.dumps(before.get(h) or {"level": "accept", "permissions": {}}))
        trust.setdefault("permissions", {})["sesiones"] = door
        att = ft._sign_contact(st, h, s["pub"], s["sign_pub"], trust=trust)
        if not att:
            done = False
            continue
        ft._pin_contact(st, h, s["pub"], att)
        try:
            if joined:
                fed.server_attest_contact(server_url, token, h, att)
            else:
                made.add(h)
                fed.server_add_contact(server_url, token, h, "accept", attestation=att)
                done = False
        except fed.FedServerError as e:
            done = False
            if e.status != 409:
                _log(f"{h} is not joined yet: {e}")
    code = fam["hash"]
    fam.update(made=sorted(made), before=before, settled=done)
    _keep(fam)
    _tries[0] = 0 if done else _tries[0] + 1
    if not done:
        again = threading.Timer(min(300, 2 ** _tries[0]), ft.sync_ring)
        again.daemon = True
        again.start()
    if done:
        _log(f"I know {len(want)} sibling(s): {', '.join(want) or 'nobody'}")
        ft._send_resource(ft.my_owner(), HAVE_TYPE, {"hash": code})


def pass_(has):
    try:
        if _ft().my_owner():
            if has(ROSTER_TYPE) or _family().get("settled") is False:
                collect_roster()
            return
        if has(HAVE_TYPE):
            collect_have()
        if has(ERRAND_TYPE):
            collect_errands()
        tick()
    except Exception as e:
        _log(f"not this time: {type(e).__name__}: {e}")


def chain_for(turn_id, handle):
    root = str(turn_id or "").split("~", 1)[0]
    if handle not in siblings():
        return (_origin(root) if root and handle in cards() else {}), None
    me = (_ft()._store().data.get("handle") or "").lower()
    via = _chains.get(root, [])
    if handle in via:
        return {}, (f"'{handle}' is waiting for the answer of this very task: it, or somebody it "
                    f"asked, asked you. Say in your answer what you need from it.")
    return dict(_origin(root), via=via + [me]), None


def asked_with(turn, words):
    if turn and words:
        _words[turn] = str(words)[:TOLD_CHARS]
        while len(_words) > 100:
            _words.pop(next(iter(_words)), None)


def _origin(turn):
    import siblings as here
    if turn in _from:
        return {"turn": turn, "case": _from[turn], "why": ""}
    why = here.opening(turn) if here.is_in(turn) else _words.get(turn) or (_words_of(turn) if _words_of else "")
    return {"turn": turn, "case": here.case_of(turn), "why": str(why or "")[:TOLD_CHARS]}


def owner_asks(handle, turn, message, there):
    import siblings as here
    root = str(turn or "").split("~", 1)[0]
    noted = here.is_in(root) and is_mine(handle)
    me = str(_ft()._store().data.get("handle") or "")
    if noted:
        _record(there, me, handle, "asked", str(message or "")[:WHOLE_CHARS])
    if _on_errand is None or not turn or handle not in cards():
        return lambda end: _record(there, me, handle, "answered", str((end or {}).get("reply") or "")[:WHOLE_CHARS]
                                   ) if noted else None
    e = {"id": there, "turn": turn.split("~", 1)[0], "from": "", "to": handle, "to_turn": there}
    _on_errand(dict(e, state="asked", text=str(message or "")[:TOLD_CHARS], t=time.time()))

    def end(terminal):
        said = (terminal or {}).get("reply")
        if noted:
            _record(there, me, handle, "answered", str(said or "")[:WHOLE_CHARS])
        _on_errand(dict(e, state="answered" if said else "failed", t=time.time(),
                        text=str(said or (terminal or {}).get("error") or "")[:TOLD_CHARS]))
    return end


class errand:

    def __init__(self, sender, turn_id, message, payload=None):
        self.on = sender in siblings()
        self.sender, self.turn, self.message = sender, turn_id, message
        said = payload or {}
        self.via = [str(x) for x in said.get("via") or [] if isinstance(x, str)][:50]
        self.said = {k: str(said.get(k) or "")[:80 if k != "why" else TOLD_CHARS] for k in ("turn", "case", "why")}
        self.result = None
        self.mine = self.on or is_mine(sender)
        self.me = str(_ft()._store().data.get("handle") or "") if self.mine else ""

    def _tell(self, state, text):
        def go():
            try:
                _ft()._send_resource(_ft().my_owner(), ERRAND_TYPE, {
                    "id": self.turn, "from": self.sender, "state": state, "to_turn": self.turn,
                    "from_turn": self.said["turn"], "case": self.said["case"], "why": self.said["why"],
                    "text": str(text or "")[:TOLD_CHARS], "whole": str(text or "")[:WHOLE_CHARS],
                    "t": time.time()})
            except Exception as e:
                _log(f"my owner was not told: {e}")
        threading.Thread(target=go, daemon=True, name="family-tell").start()

    def __enter__(self):
        if self.said["case"] and (self.on or self.sender == _ft().my_owner()):
            _from[self.turn] = self.said["case"]
        if self.mine:
            _record(self.turn, self.sender, self.me, "asked", str(self.message or "")[:WHOLE_CHARS])
        if self.on:
            _chains[self.turn] = self.via if self.sender in self.via else self.via + [self.sender]
            self._tell("asked", self.message)
        return self

    def __exit__(self, kind, exc, _tb):
        _from.pop(self.turn, None)
        r = self.result if isinstance(self.result, dict) else {}
        if self.mine:
            _record(self.turn, self.sender, self.me, "answered", str(r.get("reply") or "")[:WHOLE_CHARS])
            if r.get("turn_record") and _log_said is not None:
                _log_said(self.turn, "tool", str(r["turn_record"]))
        if self.on:
            _chains.pop(self.turn, None)
            said = r.get("reply")
            self._tell("answered" if said and not exc else "failed", said or exc or r.get("error") or "")
        return False


def others():
    return siblings() if _ft().my_owner() else cards()


def block():
    try:
        if not others():
            return ""
        if _ft().my_owner():
            return t("prompts.family_child", card=_family().get("me") or "")
        return t("prompts.family_owner")
    except Exception as e:
        _log(f"the agents are left out of this turn: {e}")
        return ""


def passed_with(handle, query, k=5):
    sql = _ft()._sql()
    if sql is None:
        return []
    named = (f"asks {handle}] ", f"[{handle} asks ", f"[{handle} answers ", f"answers {handle}] ")
    return [{"when": h["ts"], "text": h["text"]} for h in sql.search_messages(query, limit=200)
            if h["text"].startswith("[") and any(n in h["text"][:200] for n in named)][:k]


def asked_by(sender):
    c = siblings().get(sender or "")
    return t("prompts.family_errand", who=sender, card=c) if c is not None else ""


@inbound.rule(ROSTER_TYPE)
def _roster_rule(o):
    owner = _ft().my_owner()
    return inbound.TAKE if owner and o.sender == owner else inbound.DROP


@inbound.rule(HAVE_TYPE, ERRAND_TYPE)
def _from_a_child_rule(o):
    return inbound.TAKE if o.sender in _rows() else inbound.DROP
