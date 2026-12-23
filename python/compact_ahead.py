import hashlib
import json
import sys
import threading
import uuid

import requests

import fed_agent

AHEAD = 0.15
TRIES = 3


def due(ratio, threshold):
    return threshold - AHEAD <= ratio < threshold


def _mark(messages):
    return hashlib.sha256(json.dumps(messages, sort_keys=True, default=str).encode()).hexdigest()


def usable(reply):
    reply = (reply or "").strip()
    return "" if len(reply) < 40 or any(s in reply for s in fed_agent.RECORD_SENTINELS) else reply


class Ahead:
    def __init__(self, run=None):
        self.lock = threading.Lock()
        self.turns = 0
        self.job = None
        self.run = run or (lambda job: threading.Thread(target=self._write, args=(job,), daemon=True,
                                                        name="compact-ahead").start())

    def turn_in(self):
        with self.lock:
            self.turns += 1
        self.stop()

    def turn_out(self):
        with self.lock:
            self.turns = max(0, self.turns - 1)

    def stop(self, ctx=None):
        with self.lock:
            job = self.job
        if job is None or (ctx is not None and job["ctx"] is not ctx):
            return
        job["stop"].set()
        try:
            requests.post(f"{job['url']}/agent/stop", json={"turn_id": job["payload"]["turn_id"], "jobs": False},
                          timeout=5)
        except requests.exceptions.RequestException:
            pass
        job["done"].wait(5)

    def write(self, ctx, history, keep, payload, url, headers=None):
        n = len(history)
        if n <= keep + 2 or getattr(ctx, "ahead_tries", 0) >= TRIES or self.ready(ctx, history):
            return False
        if not any(m.get("role") == "user" and fed_agent.user_said(m) for m in history[max(1, n - 4 * keep):n]):
            return False
        job = {"ctx": ctx, "n": n, "mark": _mark(history), "keep": keep, "url": url, "headers": headers or {},
               "payload": dict(payload, turn_id=uuid.uuid4().hex[:12]),
               "stop": threading.Event(), "done": threading.Event()}
        with self.lock:
            if self.turns or self.job is not None:
                return False
            self.job = job
        ctx.ahead_tries = getattr(ctx, "ahead_tries", 0) + 1
        self.run(job)
        return True

    def _write(self, job):
        reply = ""
        try:
            with requests.post(f"{job['url']}/agent/turn", json=job["payload"], headers=job["headers"],
                               stream=True, timeout=(10, None)) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if job["stop"].is_set():
                        break
                    ev = json.loads(line) if line else {}
                    if ev.get("event") == "reply":
                        reply = usable(ev.get("reply"))
                        break
                    if ev.get("event") in ("error", "cancelled", "context_overflow", "iteration_limit"):
                        break
        except Exception as e:
            print(f"[COMPACT] the summary ahead failed: {e}", file=sys.stderr)
        finally:
            if reply and not job["stop"].is_set():
                job["ctx"].ahead = {k: job[k] for k in ("n", "mark", "keep")} | {"summary": reply}
                print(f"[COMPACT] the summary of the first {job['n']} messages is ready", file=sys.stderr)
            with self.lock:
                self.job = None
            job["done"].set()

    @staticmethod
    def ready(ctx, history):
        a = getattr(ctx, "ahead", None)
        if not a or len(history) < a["n"] or _mark(history[:a["n"]]) != a["mark"]:
            return None
        return a["summary"], a["keep"] + len(history) - a["n"]

    @staticmethod
    def used(ctx):
        ctx.ahead, ctx.ahead_tries = None, 0
