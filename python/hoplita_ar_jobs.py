#!/usr/bin/env python3
import json
import os
import re
import sys
import threading
import subprocess
import time

import hoplita_autoresearch as A
import hoplita_paths

PROPOSAL_TOOLS = ("code_index", "code_search", "code_symbols", "code_outline",
                  "code_definition", "code_references", "code_read_smart",
                  "code_read_range", "code_apply_patch", "code_write_file",
                  "list_dir", "read_file")
DESIGN_TOOLS = ("code_index", "code_search", "code_symbols", "code_outline",
                "code_definition", "code_read_smart", "code_read_range",
                "list_dir", "read_file")
DESIGN_MAX_ITER = 24
LOG_IN_PROMPT = 20
SERIES_POINTS = 1000
PROPOSAL_MAX_ITER = 30

SYNC_S = 30

_cfg = {"run_turn": None, "chat_for": None, "execute": None, "policy": None,
        "my_handle": None, "sign_keys": None, "call": None, "key_for": None,
        "endpoint_for": None, "chat_with": None}
_loops = {}
_lock = threading.RLock()
_tree_locks = {}
_due = {}
_sync = {"thread": None, "stop": threading.Event()}


def configure(run_turn, chat_for, execute, policy, my_handle, sign_keys,
              call=None, key_for=None, endpoint_for=None, chat_with=None):
    _cfg.update(run_turn=run_turn, chat_for=chat_for, execute=execute,
                policy=policy, my_handle=my_handle, sign_keys=sign_keys,
                call=call, key_for=key_for, endpoint_for=endpoint_for,
                chat_with=chat_with)


def _me():
    return ((_cfg["my_handle"] or (lambda: ""))() or "").lower()


def _federated():
    return bool(_cfg["call"] and _me())


def _call(method, path, payload=None):
    if not _federated():
        raise ArError("This node is not in the federation: join it first.")
    try:
        return _cfg["call"](method, path, payload)
    except ArError:
        raise
    except Exception as e:
        data = getattr(e, "data", None) or {}
        err = ArError(str(e))
        err.data = data
        raise err


def _key_for(handle, hint=""):
    fn = _cfg["key_for"]
    return fn(handle, hint) if fn else hint


def _tree_lock(key):
    with _lock:
        return _tree_locks.setdefault(key, threading.RLock())


class ArError(RuntimeError):
    data = {}


def _store():
    return A.store()


def root_of(key):
    cid, ver = key.split("@", 1)
    return os.path.join(hoplita_paths.hoplita_base(), "autoresearch", f"{cid}-v{ver}")


def _record(key):
    rec = _store().card(key)
    if not rec:
        raise ArError(f"no card {key} on this node")
    return rec


def _solo(card):
    return bool(card.get("solo"))


def _endpoint(card):
    name = (card.get("evaluator") or {}).get("model")
    if not name:
        return None
    ep = (_cfg["endpoint_for"] or (lambda n: None))(name)
    if not ep or not ep.get("base_url"):
        raise ArError(f"the card's evaluator measures with the model '{name}', "
                      "and this node has no model by that name")
    return ep


def _judge_endpoint(card):
    name = (card.get("judge") or {}).get("model")
    if not name:
        return None
    ep = (_cfg["endpoint_for"] or (lambda n: None))(name)
    if not ep or not ep.get("base_url"):
        raise ArError(f"the card is judged by the model '{name}', "
                      "and this node has no model by that name")
    return ep


def misses(card):
    out = A.platform_misses(card)
    for fn in (_endpoint, _judge_endpoint):
        try:
            fn(card)
        except ArError as e:
            out.append(str(e))
    if (card.get("evaluator") or {}).get("runner", "container") == "container" \
            and not A.container_runtime():
        out.append("needs docker or podman, the card's evaluator runs in a container")
    return out


def _evaluate_for(card):
    ep = _endpoint(card)
    jep = _judge_endpoint(card)

    def run(c, s, k, name=None, **kw):
        res = A.run_evaluator(c, s, k, name, model=ep, **kw)
        if jep:
            _judge_result(c, res, jep)
        return res
    return run


def _judge_chat(endpoint):
    fn = _cfg["chat_with"]
    if not fn:
        raise ArError("this node has no way to call a judge")
    return fn(endpoint)


def _judge_result(card, res, endpoint):
    import fed_agent
    jd = card["judge"]
    ev = res.get("evidence")
    if not ev:
        raise A.EvalError("the card is judged and its evaluator wrote no evidence.json "
                          "of what each version did")
    try:
        got = fed_agent.judge_compare(_judge_chat(endpoint), jd["criteria"], ev,
                                      repeat=int(jd.get("repeat", A.JUDGE_REPEAT)))
    except ValueError as e:
        err = A.EvalError(str(e))
        err.log = res.get("log") or ""
        raise err
    res["judged"] = [{"case": g["case"], "standard": round(g["standard"], 4),
                      "candidate": round(g["candidate"], 4), "why": g["why"]} for g in got]
    s = [g["standard"] for g in got]
    c = [g["candidate"] for g in got]
    if jd.get("use", "metric") == "metric":
        res["standard"], res["candidate"], res["paired"], res["scale"] = s, c, True, 1.0
    else:
        loss = sum(a - b for a, b in zip(s, c)) / len(got)
        res.setdefault("constraints", {})["judged no worse"] = loss <= A.JUDGE_NO_WORSE
    res.pop("evidence", None)


def judge(criteria, items, model="base", context=""):
    ep = (_cfg["endpoint_for"] or (lambda n: None))(model or "base")
    if not ep or not ep.get("base_url"):
        raise ArError(f"no model '{model}' in this node's pool")
    import fed_agent
    got = fed_agent.judge_group(_judge_chat(ep), criteria, items, context=context)
    if got is None:
        raise ArError("the judge gave no score for every attempt")
    return {"scores": got, "model": ep.get("model") or model}



def publish(card):
    errs = A.validate_card(card)
    if errs:
        raise ArError("; ".join(errs))
    if _solo(card):
        key = A.card_key(card)
        if _store().card(key):
            raise ArError(f"{key} exists; a change is a new version")
        priv, pub = (_cfg["sign_keys"] or (lambda: (None, None)))()
        _hold(key, card, A.sign_card(card, priv) if priv else None, pub, mine=True)
        return key
    me = _me()
    if (card.get("owner") or "").lower() != me:
        raise ArError(f"the card's owner must be this node ({me or 'no federated identity'})")
    priv, pub = (_cfg["sign_keys"] or (lambda: (None, None)))()
    if not priv:
        raise ArError("this node has no signing key; join the federation first")
    att = A.sign_card(card, priv)
    key = A.card_key(card)
    if _store().card(key):
        raise ArError(f"{key} exists; a change is a new version")
    if _cfg["call"]:
        _call("POST", "cards/publish", {"attestation": att})
    _hold(key, card, att, pub, mine=True)
    return key


def _hold(key, card, att, owner_pub, mine=False):
    _store().put_card(key, {"key": key, "card": card, "attestation": att,
                            "owner_sign_pub": owner_pub, "joined": True, "mine": mine,
                            "accepted": time.time()})
    if not _store().standards(key):
        _store().put_standard(key, 0, {"seq": 0, "commit": card["baseline"]["commit"],
                                       "what": "baseline"})



def explore(q=""):
    out = _call("GET", "cards", {"q": q or None}).get("cards") or []
    held = {r["key"] for r in _store().cards()}
    for c in out:
        c["held"] = c["key"] in held
    return out


def peek(key):
    d = _call("GET", "card", {"key": key})
    owner = (d.get("owner") or "").lower()
    pub = _key_for(owner, d.get("owner_sign_pub") or "")
    if not pub:
        raise ArError(f"no signing key for {owner}, the card's owner")
    card = A.open_card(d.get("attestation") or "", pub)
    if A.card_key(card) != key:
        raise ArError("the server handed a card that is not the one asked for")
    return {"key": key, "card": card, "owner": owner, "members": d.get("members", 0),
            "membership": d.get("membership"), "standards": d.get("standards", 0),
            "finished": d.get("finished", False), "finish_note": d.get("finish_note") or "",
            "held": bool(_store().card(key)),
            "platform_misses": A.platform_misses(card)}


def pin(repo="", image=""):
    if repo:
        p = subprocess.run(["git", "ls-remote", repo, "HEAD"], capture_output=True,
                           text=True, timeout=60)
        sha = (p.stdout.split() or [""])[0]
        if p.returncode != 0 or len(sha) != 40:
            raise ArError(f"no commit for {repo}: {(p.stderr or p.stdout).strip()[:300]}")
        return {"repo": repo, "commit": sha}
    if image:
        if "@sha256:" in image:
            return {"image": image}
        rt = A.container_runtime()
        if not rt:
            raise ArError("Neither docker nor podman is installed on this machine.")

        def digests():
            q = subprocess.run([rt, "image", "inspect", "--format", "{{json .RepoDigests}}", image],
                               capture_output=True, text=True, timeout=60)
            try:
                return json.loads(q.stdout.strip() or "[]") if q.returncode == 0 else []
            except ValueError:
                return []
        found = digests()
        if not found:
            q = subprocess.run([rt, "pull", image], capture_output=True, text=True, timeout=900)
            if q.returncode != 0:
                raise ArError(f"{rt} pull {image}: {(q.stderr or q.stdout).strip()[-300:]}")
            found = digests()
        if not found:
            raise ArError(f"{image} has no digest on this machine")
        return {"image": found[-1]}
    raise ArError("pin needs a repository or an image")


def join(key):
    r = _call("POST", "join", {"key": key})
    if r.get("status") == "joined":
        _adopt(key)
    return {"key": key, "status": r.get("status")}


def _adopt(key):
    d = _call("GET", "card", {"key": key})
    owner = (d.get("owner") or "").lower()
    pub = _key_for(owner, d.get("owner_sign_pub") or "")
    if not pub:
        raise ArError(f"no signing key for {owner}, the card's owner")
    card = A.open_card(d.get("attestation") or "", pub)
    if A.card_key(card) != key or (card.get("owner") or "").lower() != owner:
        raise ArError("the server handed a card that is not the one asked for")
    rec = _store().card(key)
    if rec:
        rec["joined"] = True
        _store().put_card(key, rec)
    else:
        _hold(key, card, d["attestation"], pub, mine=(owner == _me()))
    catch_up(key)
    return key


def leave(key):
    stop(key)
    _call("POST", "leave", {"key": key})
    rec = _record(key)
    rec["joined"] = False
    _store().put_card(key, rec)
    return {"key": key, "left": True}


def decide(key, handle, allow):
    return _call("POST", "members/decide", {"key": key, "handle": handle, "allow": bool(allow)})


def members(key):
    d = _call("GET", "card", {"key": key})
    return {"key": key, "members": d.get("members_list") or [],
            "joined": d.get("members", 0)}


def finish(key, note=""):
    if _solo(_record(key)["card"]):
        _mark_finished(key, note)
        return {"key": key, "finished": True}
    r = _call("POST", "card/finish", {"key": key, "note": note})
    _mark_finished(key, note)
    return r


def _mark_finished(key, note=""):
    rec = _store().card(key)
    if rec and not rec.get("finished"):
        rec["finished"] = True
        rec["finish_note"] = note
        _store().put_card(key, rec)
    if rec:
        stop(key, wait_s=0)



def _local_seq(key):
    st = _store().standards(key)
    return max((s.get("seq", 0) for s in st), default=0)


def catch_up(key):
    rec = _record(key)
    card = rec["card"]
    with _tree_lock(key):
        d = _call("GET", "card", {"key": key})
        top = int(d.get("standards") or 0)
        applied = []
        tree = A.Tree(card, root_of(key))
        for seq in range(_local_seq(key) + 1, top + 1):
            std = _call("GET", "standard", {"key": key, "seq": seq})
            try:
                ok = A.open_standard(card, std, _key_for)
            except A.ChainError as e:
                why = f"standard {seq} not applied: {e}"[:600]
                if (_store().meta(f"behind:{key}") or {}).get("why") != why:
                    _store().log_attempt(key, {"ts": time.time(), "status": "crash", "why": why})
                _store().set_meta(f"behind:{key}", {"seq": seq, "why": why})
                break
            survived = None
            if tree.ready():
                survived = tree.apply_standard(
                    ok["patch"], f"standard {seq}: {ok['explanation'] or 'verified'}"[:300])
            _store().put_standard(key, seq, {
                "seq": seq, "explanation": ok["explanation"], "gain_pct": ok["gain_pct"],
                "author": ok["author"], "verifiers": ok["verifiers"],
                "patch": ok["patch"], "line_survived": survived, "ts": time.time()})
            for c in _store().claims(key):
                if c.get("status") in ("ready", "sent") and c.get("base_seq", 0) < seq:
                    mine = ((ok.get("author") or "").lower() == _me()
                            and c.get("patch") == ok["patch"])
                    c["status"] = "standard" if mine else "superseded"
                    if mine:
                        c["seq"] = seq
                    _store().put_claim(c["id"], key, c)
            applied.append(seq)
        if _local_seq(key) >= top:
            _store().set_meta(f"behind:{key}", None)
        return {"key": key, "applied": applied, "at": _local_seq(key)}


def _ensure_tree(key):
    rec = _record(key)
    tree = A.Tree(rec["card"], root_of(key))
    with _tree_lock(key):
        fresh = not tree.ready()
        tree.prepare()
        if fresh:
            for s in _store().standards(key):
                if s.get("seq", 0) > 0 and s.get("patch"):
                    tree.apply_standard(s["patch"], f"standard {s['seq']}: "
                                        f"{s.get('explanation') or 'verified'}"[:300])
    return tree



def _send_claim(key, card, claim):
    priv, _pub = (_cfg["sign_keys"] or (lambda: (None, None)))()
    base = _local_seq(key)
    claim["base_seq"] = base
    if not (_federated() and priv):
        claim["status"] = "local"
        return claim
    payload = A.claim_payload(card, _me(), base, claim["patch"], claim, claim["verdict"],
                              claim.get("explanation") or "", claim.get("fingerprint"))
    import hoplita_crypto
    att = hoplita_crypto.sign_attestation(priv, payload)
    try:
        r = _call("POST", "claims", {"key": key, "patch": claim["patch"], "attestation": att})
        claim.update(status="sent", server_id=r.get("id"), k=r.get("k"), n=r.get("n"),
                     assigned=r.get("assigned"))
    except ArError as e:
        if (e.data or {}).get("error") == "stale":
            claim["status"] = "stale"
            _due.setdefault(key, {})["catch_up"] = True
        else:
            claim["status"] = "not sent"
        claim["why"] = str(e)[:300]
    return claim


def verify_once(key, loop=None):
    rec = _record(key)
    card = rec["card"]
    q = _call("GET", "queue", {"key": key, "active": 1}).get("queue") or []
    if not q:
        return None
    item = q[0]
    if item.get("base_seq") != _local_seq(key):
        catch_up(key)
        if item.get("base_seq") != _local_seq(key):
            return {"id": item["id"], "skipped": "on another standard than this node's"}
    cf = _call("GET", "claim", {"id": item["id"]})
    claim = A.open_claim(card, cf, _key_for)
    tree = _ensure_tree(key)
    lp = loop or A.Loop(card, tree, None, lambda e: None, evaluate=_evaluate_for(card),
                        measures=_store().measures(key))
    with _tree_lock(key):
        try:
            v, res = lp.reproduce(cf["patch"])
        except A.TreeError as e:
            v = {"improved": False, "why": str(e)[:300], "gain_pct": None, "ci95_pct": None}
            res = {"constraints": {}, "standard": [], "candidate": []}
        except Exception as e:
            if lp.stopped():
                return {"id": item["id"], "skipped": "stopped"}
            why = f"could not reproduce {item['author']}'s claim here: {e}"[:600]
            try:
                _call("POST", "decline", {"id": item["id"], "note": why[:500]})
            except ArError:
                pass
            entry = {"ts": time.time(), "status": "crash", "verify": item["id"],
                     "why": why + " (handed back)"}
            _store().log_attempt(key, entry)
            return entry
    if lp.stopped():
        return {"id": item["id"], "skipped": "stopped"}
    priv, _pub = (_cfg["sign_keys"] or (lambda: (None, None)))()
    import hoplita_crypto
    att = hoplita_crypto.sign_attestation(priv, A.check_payload(claim, _me(), res, v))
    r = _call("POST", "checks", {"id": item["id"], "attestation": att})
    entry = {"ts": time.time(), "status": "verify", "verify": item["id"],
             "author": item.get("author"), "improved": v["improved"],
             "gain_pct": v.get("gain_pct"), "why": v["why"],
             "claim_status": r.get("status"), "standard": r.get("standard"),
             "value": v.get("candidate_mean"), "base_value": v.get("standard_mean"),
             **({"scale": res["scale"]} if res.get("scale") else {})}
    _store().log_attempt(key, entry)
    if r.get("standard"):
        _due.setdefault(key, {})["catch_up"] = True
    return entry



def sync():
    if not _federated():
        return {"events": 0}
    since = _store().meta("feed", 0)
    seen = 0
    with _lock:
        running = [k for k, L in _loops.items()
                   if L["thread"].is_alive() and not _solo(L["loop"].card)]
    while True:
        d = _call("GET", "feed", {"since": since, "active": ",".join(running) or None})
        evs = d.get("events") or []
        for e in evs:
            seen += 1
            key, kind, data = e.get("key"), e.get("kind"), e.get("data") or {}
            try:
                _on_event(key, kind, data)
            except Exception as ex:
                if _store().card(key):
                    _store().log_attempt(key, {"ts": time.time(), "status": "crash",
                                               "why": f"{kind} from the server: {ex}"[:600]})
        since = d.get("last", since)
        _store().set_meta("feed", since)
        if len(evs) < 200:
            break
    for rec in _store().cards():
        key = rec["key"]
        if rec.get("joined") and _store().meta(f"behind:{key}"):
            try:
                _on_event(key, "standard", {})
            except Exception:
                pass
    return {"events": seen, "cursor": since}


def _on_event(key, kind, data):
    rec = _store().card(key)
    if kind == "standard" and rec and rec.get("joined"):
        if status(key)["state"] == "running":
            _due.setdefault(key, {})["catch_up"] = True
        else:
            catch_up(key)
    elif kind == "finish" and rec:
        _mark_finished(key, data.get("note") or "")
    elif kind == "membership" and (data.get("handle") or "").lower() == _me():
        if data.get("status") == "joined":
            _adopt(key)
        elif rec:
            stop(key, wait_s=0)
            rec["joined"] = False
            _store().put_card(key, rec)
    elif kind == "refused" and rec:
        for c in _store().claims(key):
            if c.get("server_id") == data.get("id"):
                c["status"] = "refused"
                _store().put_claim(c["id"], key, c)


def _sync_body():
    while not _sync["stop"].wait(SYNC_S):
        try:
            sync()
        except Exception:
            pass


def start_sync():
    with _lock:
        th = _sync["thread"]
        if th and th.is_alive():
            return
        _sync["stop"].clear()
        _sync["thread"] = threading.Thread(target=_sync_body, name="ar-sync", daemon=True)
        _sync["thread"].start()


SPARK_POINTS = 40


def _series(key, card):
    series = _store().attempts(key, last=SERIES_POINTS, light=True)
    better_max = card["metric"]["direction"] == "max"
    best = None
    for a in series:
        v = a.get("value")
        if not isinstance(v, (int, float)):
            continue
        if a.get("status") == "keep" or (
                a.get("status") == "verify" and a.get("improved") and a.get("standard")
                and (best is None or (v > best if better_max else v < best))):
            a["stands"] = True
            best = v
    return series


def _story(key, card):
    series = _series(key, card)
    better_max = card["metric"]["direction"] == "max"
    start = next((a.get("base_value") for a in series
                  if isinstance(a.get("base_value"), (int, float))), None)
    best, line, kept = start, [], 0
    for a in series:
        if a.get("stands"):
            kept += 1
            best = a["value"]
        if best is not None:
            line.append(best)
    step = max(1, len(line) // SPARK_POINTS)
    gain = None
    scale = _scale_of(card, series) or (abs(start) if start else None)
    if scale and kept:
        gain = round(100.0 * ((best - start) if better_max else (start - best)) / scale, 2)
    return {"start": start, "best": best, "gain_pct": gain, "spark": line[::step][-SPARK_POINTS:],
            "attempts": len(series), "kept": kept,
            "last_ts": series[-1].get("ts") if series else None}


def _scale_of(card, series):
    jd = card.get("judge") or {}
    if jd and jd.get("use", "metric") == "metric":
        return 1.0
    return next((a["scale"] for a in series if a.get("scale")), None)


def cards():
    out = []
    for rec in _store().cards():
        key = rec["key"]
        c = rec["card"]
        st = _store().standards(key)
        lp = status(key)
        out.append({"key": key, "objective": c["objective"], "owner": c["owner"],
                    "solo": _solo(c), "judged": bool(c.get("judge")),
                    "metric": c["metric"], "platform": c.get("platform") or {},
                    "standards": max(0, len(st) - 1), "joined": rec.get("joined", False),
                    "mine": rec.get("mine", False), "loop": lp["state"],
                    "phase": (lp.get("live") or {}).get("phase"),
                    "finished": rec.get("finished", False),
                    "story": _story(key, c),
                    "platform_misses": misses(c)})
    return out


def attempt(key, attempt_id):
    _record(key)
    a = _store().attempt(key, attempt_id)
    if a is None:
        raise ArError(f"no attempt {attempt_id} on {key}")
    return a


def show(key, last=10):
    rec = _record(key)
    stds = [{k: v for k, v in s.items() if k != "patch"} for s in _store().standards(key)]
    return {"key": key, "card": rec["card"], "joined": rec.get("joined", False),
            "mine": rec.get("mine", False), "finished": rec.get("finished", False),
            "solo": _solo(rec["card"]), "standards": stds, "claims": _store().claims(key),
            "attempts": _store().attempts(key, last=last, light=True),
            "series": _series(key, rec["card"]),
            "loop": status(key),
            "platform_misses": misses(rec["card"])}



DESIGN_IMAGE = "docker.io/library/python:3.12-slim"
DESIGN_HISTORY = 40
NETWORK_DAYS = 90

_DESIGN_CONTRACT = """\
An evaluator is a Python 3 script, standard library only, that compares two
versions of the project. It finds them in two directories named by its
environment: AR_STANDARD (the current version) and AR_CANDIDATE (the version
with a change). It must not write inside either; it has a working directory
of its own, and AR_OUT, where it writes its answer:

AR_OUT/result.json
  {"metric": {"standard": [numbers], "candidate": [numbers]},
   "constraints": {"name": true or false, ...}, "paired": true or false}
The lists hold the metric's samples on each version, measured the same way on
both: several when the measure varies from run to run or is taken case by
case, one when it is a single exact number. "paired": true when the two lists
are the same cases in the same order. "scale": the measure's whole range when
it has one (1 for a share from 0 to 1, 10 for a mark out of 10): gains are then
counted on that range, and the measure may start at zero. A constraint is something the candidate
must keep true (it still runs, its tests still pass); a false one refuses the
change whatever its metric.

AR_OUT/evidence.json, when the card has a judge:
  {"cases": [{"case": "name", "input": "what was asked, if anything",
              "standard": "what the current version did",
              "candidate": "what the changed version did"}]}
Each side is what a person would look at to tell which version did better:
an answer, an output, a message, a page of text. A judge model reads both,
case by case, against criteria written in words, and its scores become the
metric (judge use "metric": result.json may then leave "metric" out) or a
constraint that the candidate is not worse (judge use "constraint", next to a
measured metric). The evaluator of a judged card does not judge or call a model to
score: it only shows what each version did; the judge does the rest. Use a
judge when what makes a version better is a matter of reading: clearer, more
helpful, more correct in a way no exact check sees.
Use a measured metric when a number says it: a size, a time, a count, a share
of tests passed. Both, when the number must improve without the result
getting worse to read.

When what is measured is slow to get (a build, a long run), or the person
wants something faster or smaller without changing what it does, the
evaluator may measure one version per run instead ("sides": "each"): it finds
that version in AR_TREE, may build inside it (the loop keeps the directory,
so a build redoes only what a change reaches, when "keep_work" is true: the
file named by AR_TREE_CHANGED then lists the paths changed since the last run
there, one per line, and an evaluator whose build would not notice a change
(a build file such as a Makefile, flags, a header the rules miss) starts
that build afresh), and writes:

AR_OUT/result.json
  {"metric": number or [numbers], "constraints": {"name": true or false},
   "same": {"name": what this version produced}}
"same" holds what must not change between versions: outputs on fixed inputs,
answers, checksums, numbers (compared within "tolerance"). The loop compares
the candidate's with the current version's and refuses a change that alters
them. The loop keeps the current version's measure and runs only the
candidate, "rounds" times (1 for an exact measure such as a size; 3 to 5 for
one that varies, such as a speed), and confirms a win by running both again,
turn and turn about. A measure that varies should keep each run short and
steady: a fixed amount of work, timed, after a warm-up.

When the evaluator itself needs a model to produce what is measured (a
prompt's answers, an agent's work), it calls the OpenAI-compatible endpoint in
OPENAI_BASE_URL with the key in OPENAI_API_KEY and the model in AR_MODEL,
through urllib, with a timeout."""

_DESIGN_REPLY = (
    'Reply with ONE JSON object and nothing else: {"say": "your message to the '
    'person", "card": null or {"id": "short-slug", "objective": "one sentence", '
    '"metric": {"name": "...", "unit": "...", "direction": "min or max"}, '
    '"min_improvement": percent, "editable": ["paths or globs relative to the '
    'project"], "uses_model": true or false, "judge": null or {"criteria": '
    '"what makes a version better, in the person\'s words", "use": "metric or '
    'constraint"}, "sides": "both or each", "rounds": runs per version, '
    '"tolerance": number, "keep_work": true or false, "timeout_s": seconds, "explanation": "two plain sentences for '
    'the person: what is measured and how", "risk_notice": "what runs on a '
    'machine that joins, in plain words", "evaluator_py": "the whole script"}}')


def _design_prompt(repo, messages, draft, door):
    lines = [
        "You help a person set up an automatic improvement loop for their project: "
        "a model makes one change at a time in a few files, an evaluator compares the "
        "changed version with the current one, and the change is kept only when it "
        "is better. You talk with the person and you carry the whole design: they say "
        "what they want in their own words, you work out how it is measured, what may "
        "change and the evaluator, and you explain it simply. Never ask them for "
        "something you can find out by reading the project.",
        f"The project is at {repo}. Read what you need to understand what it does and "
        "where the thing to improve lives. You cannot run anything here; the person "
        "tries the evaluator with a button, and its result comes back to you below.",
        ("The loop runs on the person's machine, for them alone."
         if door != "network" else
         "The loop runs on the machines of other people who join it: the evaluator "
         "runs in a container on each of them, so it must not depend on anything "
         "outside the two versions and the standard library."),
        "",
        _DESIGN_CONTRACT,
        "",
        "Choose what is measured so that its value on the project as it is now is not "
        "zero, unless it has a scale (a judge's score always has one), and the files a "
        "change may touch: only those that hold what is improved, never the evaluator's "
        "own data or the tests the measure relies on.",
        "When what they want is still unclear, ask one short question and give no card. "
        "When you can, give the whole card; when they ask for a change, give the whole "
        "card again with it. When a try failed, fix the evaluator and say what you fixed.",
        "Write the message, the objective, the explanation, the criteria and the risk notice "
        "in the language the person writes in. Keep the message short and plain: no field "
        "names, no JSON, no jargon.",
    ]
    if draft:
        shown = {k: v for k, v in draft.items() if k != "evaluator_py"}
        lines += ["", "The card as it stands:", json.dumps(shown, ensure_ascii=False),
                  "Its evaluator:", str(draft.get("evaluator_py") or "")[:20000]]
    lines += ["", "The conversation so far, oldest first:"]
    for m in (messages or [])[-DESIGN_HISTORY:]:
        who = {"person": "Person", "model": "You", "try": "Try of the evaluator"}.get(
            m.get("role"), "Person")
        lines.append(f"{who}: {str(m.get('text') or '')[:6000]}")
    lines += ["", _DESIGN_REPLY]
    return "\n".join(lines)


def _json_reply(text):
    text = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    try:
        return json.loads(text)
    except ValueError:
        pass
    i, j = text.find("{"), text.rfind("}")
    if i >= 0 and j > i:
        try:
            return json.loads(text[i:j + 1])
        except ValueError:
            pass
    return None


def _num(v, default, kind=float):
    try:
        return kind(v)
    except (TypeError, ValueError):
        return default


def design(repo, messages, alias="base", draft=None, door="mine", cancelled=None):
    repo = os.path.abspath(os.path.expanduser((repo or "").strip()))
    if not any((m.get("role") == "person" and str(m.get("text") or "").strip())
               for m in (messages or [])):
        raise ArError("say what you want improved")
    if not os.path.isdir(repo):
        raise ArError(f"no folder {repo}")
    if door not in ("mine", "network"):
        raise ArError("the door is 'mine' or 'network'")
    if door == "network" and not _me():
        raise ArError("a card for the network needs this node in the federation; "
                      "join it first, or make it yours alone")
    p = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True,
                       text=True, timeout=60, **hoplita_paths.no_console())
    commit = p.stdout.strip()
    if p.returncode != 0 or len(commit) != 40:
        raise ArError(f"{repo} must be a git repository with a commit; the loop starts "
                      "from that commit and its result comes back as a branch")
    execute = _jailed(repo, "the project", "read")

    is_blocked, allowed = _cfg["policy"]()
    tools = set(DESIGN_TOOLS) & (set(allowed) if allowed is not None else set(DESIGN_TOOLS))
    res = _cfg["run_turn"](
        user_message=_design_prompt(repo, messages, draft, door), on_event=lambda e: None,
        llm_chat=_cfg["chat_for"](alias), cancel=cancelled or (lambda: False),
        turn_id=f"ar-design-{int(time.time())}", max_iterations=DESIGN_MAX_ITER,
        is_blocked=is_blocked, allowed_tools=tools, qa=False, delegate=execute,
        delegate_names=("*",))
    got = _json_reply(res.get("reply"))
    if not isinstance(got, dict) or not ("say" in got or "card" in got):
        raise ArError("the model did not answer: "
                      + str(res.get("error") or res.get("reply") or "")[:300])
    say = str(got.get("say") or "").strip()[:4000]
    c = got.get("card")
    if not isinstance(c, dict):
        if not say:
            raise ArError("the model answered with neither a message nor a card")
        return {"say": say, "card": None, "explanation": "", "evaluator_py": ""}
    m = c.get("metric") if isinstance(c.get("metric"), dict) else {}
    jd = c.get("judge") if isinstance(c.get("judge"), dict) else None
    if jd and not str(jd.get("criteria") or "").strip():
        jd = None
    direction = m.get("direction") if m.get("direction") in ("min", "max") else "min"
    use = (jd or {}).get("use") if (jd or {}).get("use") in A.JUDGE_USES else "metric"
    if jd and use == "metric":
        direction = "max"
        m = dict(m, unit="0-1")
    editable = [str(x).strip() for x in (c.get("editable") or []) if str(x).strip()]
    code = str(c.get("evaluator_py") or "")
    if not editable or not code.strip():
        raise ArError("the model's card has no editable paths or no evaluator")
    cid = re.sub(r"[^a-z0-9-]+", "-", str(c.get("id") or "").lower()).strip("-")[:40] or "challenge"
    card = {"id": cid, "version": 1, "owner": _me() or "local",
            "objective": str(c.get("objective") or say).strip()[:300],
            "metric": {"name": str(m.get("name") or ("judged score" if jd else "metric"))[:80],
                       "unit": str(m.get("unit") or "")[:40], "direction": direction},
            "min_improvement": max(0.01, _num(c.get("min_improvement"), 1.0)),
            "platform": {}, "baseline": {"repo": repo, "commit": commit},
            "editable": editable,
            "evaluator": {"script": code if code.endswith("\n") else code + "\n",
                          "timeout_s": max(10, min(_num(c.get("timeout_s"), 600, int), 86400))}}
    if c.get("sides") == "each" and not jd:
        card["evaluator"].update(
            sides="each", rounds=max(1, min(_num(c.get("rounds"), 1, int), A.MAX_ROUNDS)),
            tolerance=max(0.0, _num(c.get("tolerance"), 0.0)))
    run_model = alias
    if door == "network":
        ep = (_cfg["endpoint_for"] or (lambda n: None))(alias) or {}
        run_model = ep.get("model") or alias
        card["evaluator"].update(runner="container",
                                 image=pin(image=DESIGN_IMAGE)["image"])
        card["network"] = "open" if c.get("uses_model") else "loopback"
        card.update(risk_notice=str(c.get("risk_notice") or "").strip()[:600]
                    or "The card's evaluator runs in a container on your machine.",
                    verification={"k": 2}, joins={"mode": "open"}, visibility="contacts",
                    expires=time.strftime("%Y-%m-%d",
                                          time.gmtime(time.time() + NETWORK_DAYS * 86400)))
    else:
        card["solo"] = True
        card["evaluator"]["runner"] = "host"
        if c.get("keep_work") is True:
            card["evaluator"]["keep_work"] = True
    if c.get("uses_model"):
        card["evaluator"]["model"] = run_model
    if jd:
        card["judge"] = {"criteria": str(jd["criteria"]).strip()[:2000],
                         "model": run_model, "use": use}
    return {"say": say, "card": card,
            "explanation": str(c.get("explanation") or "").strip()[:1200],
            "evaluator_py": card["evaluator"]["script"]}


def ask(key, question, history=None, alias="base"):
    question = (question or "").strip()
    if not question:
        raise ArError("ask something")
    rec = _record(key)
    card = rec["card"]
    shown = {k: v for k, v in card.items() if k != "evaluator"}
    shown["evaluator"] = {k: v for k, v in card["evaluator"].items() if k != "script"}
    lines = [
        "A person asks about one of their improvement loops: a model makes one change "
        "at a time to a project, an evaluator compares it with the current version, and "
        "the change stays only when it is better. Answer from what is below, simply, "
        "in the person's language, without field names or jargon; say plainly when "
        "something below does not tell.",
        "The card:", json.dumps(shown, ensure_ascii=False)[:8000],
        "The loop now:", json.dumps(status(key), ensure_ascii=False)[:2000],
    ]
    stds = _store().standards(key)
    if stds:
        lines.append("Versions that became the best one, oldest first:")
        for st in stds[-30:]:
            lines.append(f"  {st.get('seq')}. {st.get('explanation') or ''} "
                         f"({st.get('gain_pct')}%)")
    atts = _store().attempts(key, last=60, light=True)
    if atts:
        lines.append("The last attempts, oldest first:")
        for a in atts:
            lines.append(f"  - {a.get('status')}: {a.get('description') or '-'}"
                         f" | value {a.get('value')} vs {a.get('base_value')}"
                         f" | {a.get('why') or ''}")
    msgs = [{"role": "system", "content": "\n".join(lines)}]
    for m in (history or [])[-DESIGN_HISTORY:]:
        msgs.append({"role": "assistant" if m.get("role") == "model" else "user",
                     "content": str(m.get("text") or "")[:4000]})
    msgs.append({"role": "user", "content": question})
    raw = _cfg["chat_for"](alias)(msgs, None)
    msg = (raw or {}).get("message") if isinstance(raw, dict) and "message" in raw else (raw or {})
    text = ((msg or {}).get("content") or "").strip()
    if not text:
        raise ArError("the model did not answer")
    return {"say": text}


def try_evaluator(card):
    errs = A.validate_card(card)
    if errs:
        raise ArError("; ".join(errs))
    lack = misses(card)
    if lack:
        raise ArError("this node cannot run the card: " + "; ".join(lack))
    import tempfile
    b = card["baseline"]
    with tempfile.TemporaryDirectory(prefix="hoplita-ar-try-") as tmp:
        d = os.path.join(tmp, "tree")
        p = subprocess.run(["git", "clone", "--quiet", "--no-checkout",
                            os.path.expanduser(b["repo"]), d],
                           capture_output=True, text=True, timeout=1800,
                           **hoplita_paths.no_console())
        if p.returncode != 0:
            raise ArError(f"could not clone {b['repo']}: {(p.stderr or '').strip()[:300]}")
        q = subprocess.run(["git", "-C", d, "checkout", "-q", b["commit"]],
                           capture_output=True, text=True, timeout=600,
                           **hoplita_paths.no_console())
        if q.returncode != 0:
            raise ArError(f"no commit {b['commit'][:12]} in {b['repo']}")
        t0 = time.time()
        try:
            res = _evaluate_for(card)(card, d, d, f"hoplita-ar-try-{int(t0)}")
        except A.EvalError as e:
            return {"ok": False, "error": str(e)[:1500],
                    "log": str(getattr(e, "log", "") or "")[-6000:],
                    "duration_s": round(time.time() - t0, 1)}
    m = card["metric"]
    v = A.verdict(res, m["direction"], card["min_improvement"])
    ci = v.get("ci95_pct") or [0, 0]
    spread = (ci[1] - ci[0]) / 2 if ci else 0
    return {"ok": True, "value": v["standard_mean"], "value_again": v["candidate_mean"],
            "samples": {"standard": res["standard"], "candidate": res["candidate"]},
            "constraints": res.get("constraints") or {},
            "failed": v.get("constraints_failed") or [],
            "judged": res.get("judged") or [],
            "spread_pct": round(spread, 3),
            "zero": v["standard_mean"] == 0 and not res.get("scale"),
            "noisy": spread >= card["min_improvement"],
            "log": str(res.get("log") or "")[-6000:],
            "duration_s": round(time.time() - t0, 1)}



def _proposal_prompt(card, tree, attempts, standards):
    m = card["metric"]
    better = "higher" if m["direction"] == "max" else "lower"
    lines = [
        "You are improving a project for a research card.",
        f"Objective: {card['objective']}",
        f"Metric: {m['name']} ({m['unit']}), better when {better}. A change is kept "
        f"only when the card's evaluator measures a gain of at least "
        f"{card['min_improvement']}% over the current state, with its 95% interval above zero, "
        "and every constraint of the evaluator still holds.",
        "You may change only: " + ", ".join(card["editable"]) + ". Any other change is undone.",
        f"The project is at {tree.repo}. Read what you need, then make ONE change you "
        "expect to improve the metric, and stop. You cannot build, run or measure here: "
        "the evaluator does that after you stop.",
    ]
    done = [s for s in standards if s.get("seq", 0) > 0]
    if done:
        lines.append("Standards already reached on this card, each built on the one before:")
        for s in done:
            lines.append(f"  {s['seq']}. {s.get('explanation') or ''} ({s.get('gain_pct')}%)")
    if attempts:
        lines.append("Your last attempts on this card, oldest first "
                     "(kept, discarded, refused or crashed, with the measured gain):")
        for a in attempts:
            g = a.get("gain_pct")
            lines.append(f"  - {a.get('status')}: {a.get('description') or '-'}"
                         + (f" ({g}%)" if g is not None else "")
                         + (f" [{a.get('why')}]" if a.get("status") in ("refused", "crash") else ""))
    lang = ("English (the language the objective is written in)"
            if str(card.get("objective") or "").isascii()
            else "the language the objective is written in")
    lines.append(f"When you stop, reply with ONE line, in {lang}: what you changed "
                 "and why you expect it to improve the metric.")
    return "\n".join(lines)


def _tracer(live):
    trace = {"thoughts": [], "tools": [], "prompt_tokens": 0, "model_calls": 0}

    def on_event(e):
        kind = e.get("event")
        if kind == "thought":
            trace["thoughts"].append(str(e.get("text") or "")[:4000])
            del trace["thoughts"][:-12]
        elif kind == "tool_call":
            trace["tools"].append({"tool": e.get("tool"),
                                   "args": str(e.get("args_preview") or "")[:300]})
            del trace["tools"][:-60]
            live["tool"] = e.get("tool")
        elif kind == "tokens":
            trace["prompt_tokens"] += int(e.get("prompt_tokens") or 0)
            trace["model_calls"] += 1
            live["tokens"] = trace["prompt_tokens"]
    return trace, on_event


_PATH_ARGS = ("path", "project_path", "file_path", "directory", "dir", "root")


def _jailed(root, what, verb):
    jail = os.path.realpath(root)

    def inside(p):
        p = os.path.expanduser(str(p or "").strip()) or jail
        if not os.path.isabs(p):
            p = os.path.join(jail, p)
        rp = os.path.realpath(p)
        return rp if rp == jail or rp.startswith(jail.rstrip(os.sep) + os.sep) else None

    def execute(call_id, name, args):
        args = dict(args or {})
        import fed_agent
        props = (fed_agent._spec_of(name) or {}).get("properties") or {}
        for k in _PATH_ARGS:
            if k in props or k in args:
                j = inside(args.get(k))
                if j is None:
                    return json.dumps({"error": f"outside {what}: {args.get(k)}. "
                                                f"Only {root} may be {verb}."})
                args[k] = j
        if isinstance(args.get("files"), list) and any(inside(f) is None for f in args["files"]):
            return json.dumps({"error": f"outside {what}. Only {root} may be {verb}."})
        return _cfg["execute"](name, args)
    return execute


def _make_propose(key, alias, cancelled, live=None):
    live = live if live is not None else {}

    def propose(tree, ctx):
        execute = _jailed(tree.repo, "the card's tree", "read or changed")

        is_blocked, allowed = _cfg["policy"]()
        tools = set(PROPOSAL_TOOLS) & (set(allowed) if allowed is not None else set(PROPOSAL_TOOLS))
        prompt = _proposal_prompt(tree.card, tree, ctx.get("attempts") or [],
                                  ctx.get("standards") or [])
        trace, on_event = _tracer(live)
        res = _cfg["run_turn"](
            user_message=prompt, on_event=on_event, llm_chat=_cfg["chat_for"](alias),
            cancel=cancelled, turn_id=f"ar-{key}-{int(time.time())}",
            max_iterations=PROPOSAL_MAX_ITER, is_blocked=is_blocked,
            allowed_tools=tools, qa=False, delegate=execute, delegate_names=("*",))
        if res.get("error") and not res.get("reply"):
            raise ArError(str(res.get("error"))[:300])
        return {"text": res.get("reply") or "", "trace": trace}
    return propose



def status(key):
    with _lock:
        L = _loops.get(key)
        running = bool(L and L["thread"].is_alive())
    try:
        wanted = _store().loop_state(key) == "running"
    except Exception:
        wanted = False
    return {"state": "running" if running else "stopped", "wanted": wanted,
            "model": L["model"] if L and running else None,
            "since": L["since"] if L and running else None,
            "live": dict(L["live"]) if L and running else None}


def start(key, alias="base"):
    rec = _record(key)
    if not rec.get("joined"):
        raise ArError(f"{key} is not joined on this node")
    if rec.get("finished"):
        raise ArError(f"{key} is finished")
    card = rec["card"]
    lack = misses(card)
    if lack:
        raise ArError("this node cannot run the card: " + "; ".join(lack))
    solo = _solo(card)
    evaluate = _evaluate_for(card)
    with _lock:
        L = _loops.get(key)
        if L and L["thread"].is_alive():
            return status(key)
        tree = A.Tree(card, root_of(key))
        stopper = {"loop": None}

        def cancelled():
            lp = stopper["loop"]
            return bool(lp and lp.stopped())

        def on_claim(claim):
            cid = f"{key}:{claim['head'][:12]}"
            claim.update(id=cid, status="ready", author=_me(), ts=time.time())
            if solo:
                claim = _standard_here(key, tree, claim)
            else:
                claim = _send_claim(key, card, claim)
            _store().put_claim(cid, key, claim)

        live = {"phase": "starting", "attempt": 0, "since": time.time()}

        def on_event(e):
            if e.get("event") == "ar_attempt_start":
                live.update(attempt=live.get("attempt", 0) + 1, tool=None, tokens=0)
            if e.get("phase"):
                live.update(phase=e["phase"], since=time.time())

        loop = A.Loop(card, tree, _make_propose(key, alias, cancelled, live),
                      lambda e: _store().log_attempt(key, e), on_claim=on_claim,
                      evaluate=evaluate, on_event=on_event,
                      measures=_store().measures(key))
        stopper["loop"] = loop

        def context():
            return {"attempts": _store().attempts(key, last=LOG_IN_PROMPT, light=True),
                    "standards": _store().standards(key)}

        def between():
            if solo or not _federated():
                return
            try:
                if _due.get(key, {}).pop("catch_up", False):
                    catch_up(key)
                if not loop.stopped():
                    live.update(phase="verifying", since=time.time())
                    verify_once(key, loop)
            except Exception as e:
                _store().log_attempt(key, {"ts": time.time(), "status": "crash",
                                           "why": f"the network's work: {e}"[:600]})

        def body():
            try:
                _ensure_tree(key)
                if _federated() and not solo:
                    catch_up(key)
                loop.run(context_fn=context, between=between)
            except Exception as e:
                _store().log_attempt(key, {"ts": time.time(), "status": "crash",
                                           "why": f"the loop stopped: {e}"[:600]})
                _store().set_loop(key, "stopped")

        th = threading.Thread(target=body, name=f"ar-loop-{key}", daemon=True)
        _loops[key] = {"loop": loop, "thread": th, "model": alias, "since": time.time(),
                       "live": live}
        _store().set_loop(key, "running", alias)
        th.start()
    return status(key)


def _standard_here(key, tree, claim):
    seq = _local_seq(key) + 1
    explanation = claim.get("explanation") or "kept"
    with _tree_lock(key):
        tree.apply_standard(claim["patch"], f"standard {seq}: {explanation}"[:300])
    _store().put_standard(key, seq, {
        "seq": seq, "explanation": explanation, "gain_pct": claim.get("gain_pct"),
        "author": claim.get("author") or "", "verifiers": [], "patch": claim["patch"],
        "line_survived": False, "ts": time.time()})
    claim.update(status="standard", seq=seq, base_seq=seq - 1)
    return claim


def export(key):
    rec = _record(key)
    card = rec["card"]
    tree = _ensure_tree(key)
    base = card["baseline"]["commit"]
    patch = A._git(tree.repo, "diff", "--binary", base, "ar/standard")
    n = _local_seq(key)
    out = {"key": key, "standards": n, "patch": patch, "branch": None,
           "repo": card["baseline"]["repo"]}
    if not n:
        return out
    repo = os.path.expanduser(card["baseline"]["repo"])
    if os.path.isdir(os.path.join(repo, ".git")) or os.path.isfile(os.path.join(repo, "HEAD")):
        cid, ver = key.split("@", 1)
        branch = f"ar/{cid}-v{ver}"
        p = subprocess.run(["git", "-C", repo, "fetch", "--quiet", os.path.abspath(tree.repo),
                            f"+ar/standard:refs/heads/{branch}"],
                           capture_output=True, text=True, timeout=600,
                           **hoplita_paths.no_console())
        if p.returncode != 0:
            raise ArError(f"could not make the branch {branch} in {repo}: "
                          f"{(p.stderr or p.stdout).strip()[:300]}")
        out["branch"] = branch
    return out


def stop(key, wait_s=60):
    _store().set_loop(key, "stopped", _store().loop_model(key))
    with _lock:
        L = _loops.get(key)
    if L:
        L["loop"].stop()
        L["thread"].join(wait_s)
    return status(key)


def resume_all():
    start_sync()
    out = []
    for rec in _store().cards():
        key = rec["key"]
        if _store().loop_state(key) == "running":
            try:
                start(key, _store().loop_model(key) or "base")
                out.append(key)
            except Exception as e:
                _store().log_attempt(key, {"ts": time.time(), "status": "crash",
                                           "why": f"not resumed: {e}"[:600]})
                _store().set_loop(key, "stopped")
    return out


def stop_all():
    _sync["stop"].set()
    for key in list(_loops):
        L = _loops.get(key)
        if L:
            L["loop"].stop()



def _safe(fn):
    def call(a):
        try:
            return fn(a)
        except (ArError, A.StoreError, A.CardError) as e:
            return {"error": str(e)}
    return call


def tools():
    return {
        "ar_cards": {"desc": "The research cards this node holds (distributed autoresearch): "
                             "objective, owner, metric, platform, how many standards were reached, "
                             "whether this node joined, whether its loop runs, and what this machine "
                             "lacks for the card's platform.",
                     "fn": _safe(lambda a: {"cards": cards()})},
        "ar_card_show": {"desc": "One research card whole: the card, its standards (each with its "
                                 "gain and explanation), this node's claims, its last attempts "
                                 "(kept, discarded, refused, crashed, with the measured gain) and "
                                 "its loop. `card` is the key ar_cards gives, id@version.",
                         "fn": _safe(lambda a: show(a["card"], int(a.get("last") or 10)))},
    }


def tool_params():
    return {
        "ar_cards": {"properties": {}},
        "ar_card_show": {"properties": {
            "card": {"type": "string", "description": "The card's key, id@version."},
            "last": {"type": "integer", "description": "How many of the last attempts (default 10)."}},
            "required": ["card"]},
    }
