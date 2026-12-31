import threading

import requests

from hoplita_i18n import t

ALL = None


class Lane:

    def __init__(self, tab_ctx, seats, asked):
        self.__dict__.update(
            tab_ctx=tab_ctx, seats=set(seats), asked=asked, heard=[],
            turn_id=None, stop_turn_id=None, turn_resp=None,
            task_running=True, stop_requested=threading.Event(),
            injected_pending=[], turn_steps=[], turn_qa=[], turn_record="",
            turn_transcript=[], turn_last_user=None, turn_iter=None,
            intent=[], agents=[], agents_turn=None, ctx_measured=False)

    def __getattr__(self, name):
        return getattr(self.__dict__["tab_ctx"], name)

    def __setattr__(self, name, value):
        if name in self.__dict__:
            self.__dict__[name] = value
        else:
            setattr(self.__dict__["tab_ctx"], name, value)


def lanes(ctx):
    return list(getattr(ctx, "lanes", None) or [])


def turns(ctx):
    out = [(ln, ln.seats) for ln in lanes(ctx)]
    if getattr(ctx, "own_running", False) or getattr(ctx, "turn_live", False):
        out.append((ctx, getattr(ctx, "turn_seats", ALL)))
    return out


def working(ctx):
    return {s for _c, seats in turns(ctx) for s in (seats or ())}


def named(w, ctx, text):
    if ctx is None or not text or "@" not in text or len(w._seats_of(ctx)) < 2:
        return []
    from hoplita_council import addressed, engine_mentions
    who = {n: n for n in (*w._model_pool(), "base", *w._seats_of(ctx))}
    who.update({n.split(":", 1)[1]: n for n in w._seats_of(ctx) if n.startswith("child:")})
    who.update(engine_mentions(w._seats_of(ctx), w._model_pool()))
    own = w._own_seat(ctx)
    return [own if n == "base" else n for n in addressed(text, who)]


def in_the_way(ctx, seats):
    seats = set(seats or ())
    return [(c, s) for c, s in turns(ctx) if not seats or s is ALL or s & seats]


def shared(ctx):
    return bool((getattr(ctx, "conv", None) or {}).get("guests"))


def can_start(w, ctx, seats, before=None):
    if not seats or shared(ctx) or getattr(ctx, "compacting", False) or in_the_way(ctx, seats):
        return False
    for text, files in list(ctx.msg_queue)[:before]:
        theirs = [] if files else named(w, ctx, text)
        if not theirs or set(theirs) & set(seats):
            return False
    return True


def start(w, tab_id, ctx, seats, text, line=""):
    lock = w._turn_locks.setdefault(tab_id, threading.Lock())
    with lock:
        if in_the_way(ctx, seats):
            return False
        lane = Lane(ctx, seats, text)
        ctx.lanes.append(lane)

    def run():
        w._tls.lane = lane
        w._tu_begin(tab_id)
        try:
            if line:
                w.thread_msg(line, "system")
            w._handle_table_message(text)
        finally:
            w._tu_end()
            lane.task_running = False
            with lock:
                ctx.lanes.remove(lane)
            _left_unread(w, tab_id, ctx, lane)
            w._tls.lane = None
            w.signals.lane.emit(tab_id, False)
    w.signals.lane.emit(tab_id, True)
    w._run_in_tab(tab_id, run)
    return True


def _left_unread(w, tab_id, ctx, lane):
    left, lane.injected_pending = list(lane.injected_pending), []
    if left:
        ctx.msg_queue[:0] = [(m, []) for m in left]
        w.signals.message_tab.emit(t("queue.injected_missed", n=len(left)), "system", tab_id)


def keep(w, tab_id, ctx, lane, *messages):
    with w._turn_locks.setdefault(tab_id, threading.Lock()):
        tab = lane.tab_ctx
        (tab.lanes_kept if getattr(tab, "turn_live", False) else tab.history).extend(messages)


def settle(ctx):
    kept = getattr(ctx, "lanes_kept", None)
    if kept:
        ctx.history.extend(kept)
        kept.clear()


def as_it_stands(ctx):
    return (list(ctx.history) + list(getattr(ctx, "lanes_kept", None) or [])
            + [{"role": "user", "content": ln.asked} for ln in lanes(ctx)])


def others_at_work(w, ctx):
    me, tab = ctx, getattr(ctx, "tab_ctx", ctx)
    out = [{"who": ", ".join(w._seat_label(s) for s in sorted(ln.seats)), "text": ln.asked}
           for ln in lanes(tab) if ln is not me]
    if me is not tab and getattr(tab, "turn_live", False) and tab.turn_seats:
        said = next((m.get("content") for m in reversed(tab.history or [])
                     if m.get("role") == "user" and isinstance(m.get("content"), str)), "")
        out.append({"who": ", ".join(w._seat_label(s) for s in sorted(tab.turn_seats)), "text": said})
    return out



def _post(w, ctx, path, **body):
    try:
        r = requests.post(f"{w._tab_url(ctx)}{path}", json=body, timeout=15)
        return r.json() if r.ok else {}
    except Exception as e:
        print(f"[LANES] {path}: {e}", flush=True)
        return {}


def hand_over(w, ctx, seats, text, now=False):
    if len(seats) != 1:
        return False
    for c, _s in in_the_way(ctx, seats):
        if not c.turn_id:
            return False
        c.injected_pending.append(text)
        seat = "" if c is ctx and getattr(ctx, "turn_solo", False) else seats[0]
        if _post(w, ctx, "/agent/inject", turn_id=c.turn_id, message=text, seat=seat,
                 now=now).get("injected"):
            return True
        if text in c.injected_pending:
            c.injected_pending.remove(text)
            return False
        return True
    return False


def unread(ctx):
    return [(c, m) for c in (ctx, *lanes(ctx)) for m in (getattr(c, "injected_pending", None) or [])]


def waits_for(w, ctx, text, files):
    seats = [] if files else named(w, ctx, text)
    if not seats:
        return ""
    who = {s for _c, theirs in in_the_way(ctx, seats) for s in (theirs or ()) if s in seats}
    return ", ".join(w._seat_label(s) for s in sorted(who))


def next_ready(w, ctx):
    for i, (text, files) in enumerate(ctx.msg_queue):
        seats = [] if files else named(w, ctx, text)
        if seats and can_start(w, ctx, seats, before=i):
            return i
    return None



def stop(w, ctx, only=None, jobs=True):
    import time
    for c in ([only] if only is not None else [c for c, _s in turns(ctx)]):
        c.stop_requested.set()
        tid, resp = c.turn_id or getattr(c, "stop_turn_id", None), getattr(c, "turn_resp", None)

        def work(c=c, tid=tid, resp=resp):
            if tid:
                _post(w, ctx, "/agent/stop", turn_id=tid, jobs=jobs, own_jobs=True)
            time.sleep(2)
            if resp is not None and getattr(c, "turn_resp", None) is resp:
                try:
                    resp.close()
                except Exception:
                    pass
        threading.Thread(target=work, daemon=True, name="stop-now").start()


def lane_of(ctx, seat):
    return next((ln for ln in lanes(ctx) if seat in ln.seats), None)
