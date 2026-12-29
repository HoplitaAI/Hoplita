import os
import sys
import threading
import time

AFTER_S = 3.0
AGAIN_S = 10.0
_TICK_S = 0.5
_DEPTH = 10

_SEEN_WAITS = {"_chat_post", "_execute_tool", "_delegate", "run_tool",
               "_join_delegated", "_fed_consent"}


def _stack(ident):
    frame = sys._current_frames().get(ident)
    out = []
    while frame is not None:
        out.append((os.path.basename(frame.f_code.co_filename),
                    frame.f_lineno, frame.f_code.co_name))
        frame = frame.f_back
    return out


def watch(turn_id, ident=None, log=print):
    ident = ident or threading.get_ident()
    over = threading.Event()

    def _go():
        since, told = time.monotonic(), 0.0
        while not over.wait(_TICK_S):
            st = _stack(ident)
            now = time.monotonic()
            if not st or any(name in _SEEN_WAITS for _f, _l, name in st):
                if told:
                    log(f"[TURN] {turn_id} goes on after {told - since:.0f}s")
                since, told = now, 0.0
                continue
            if now - (told or since) >= (AGAIN_S if told else AFTER_S):
                told = now
                log(f"[TURN] {turn_id} has been {now - since:.0f}s without calling its "
                    f"model or a tool. It is at: "
                    + " < ".join(f"{name} ({f}:{ln})" for f, ln, name in st[:_DEPTH]))

    threading.Thread(target=_go, daemon=True, name=f"stall-{turn_id}").start()
    return over.set
