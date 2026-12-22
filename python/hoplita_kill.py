import os
import signal
import socket
import subprocess
import threading
import weakref

_LOCK = threading.Lock()
_SCOPES = {}
_TLS = threading.local()
_INSTALLED = False


class Stopped(ConnectionError):
    pass


class Scope:
    def __init__(self, key):
        self.key = key
        self.killed = threading.Event()
        self.cut = threading.Event()
        self.conns = weakref.WeakSet()
        self.procs = {}
        self.tasks = set()
        self.users = 0


def current():
    return getattr(_TLS, "scope", None)


def _refuses(s):
    return s is not None and s.killed.is_set() and _SCOPES.get(s.key) is s


def _cut_of(s):
    ev = getattr(_TLS, "cut", None)
    return (s is not None and ev is not None and ev.is_set()
            and _SCOPES.get(s.key) is s)


def is_killed():
    return _refuses(current())


def was_cut():
    return _cut_of(current())


def renew():
    s = current()
    _TLS.cut = s.cut if s is not None else None


def cut_probe():
    s, ev = current(), getattr(_TLS, "cut", None)
    return lambda: s is not None and ev is not None and ev.is_set()


class _Enter:
    def __init__(self, key):
        self.key = (key or "").strip()
        self.prev = None
        self.scope = None

    def __enter__(self):
        self.prev = current()
        self.prev_cut = getattr(_TLS, "cut", None)
        if not self.key:
            _TLS.scope = _TLS.cut = None
            return None
        with _LOCK:
            s = _SCOPES.get(self.key)
            if s is None:
                s = _SCOPES[self.key] = Scope(self.key)
            s.users += 1
        self.scope = s
        _TLS.scope = s
        _TLS.cut = s.cut
        return s

    def __exit__(self, *exc):
        _TLS.scope = self.prev
        _TLS.cut = self.prev_cut
        if self.scope is not None:
            with _LOCK:
                self.scope.users -= 1
        return False


def enter(key):
    return _Enter(key)


def release(key):
    with _LOCK:
        _SCOPES.pop((key or "").strip(), None)


def kill(key):
    key = (key or "").strip()
    with _LOCK:
        s = _SCOPES.get(key)
        if s is None:
            s = _SCOPES[key] = Scope(key)
        s.killed.set()
    return _end_running(s)


def cut(key):
    with _LOCK:
        s = _SCOPES.get((key or "").strip())
        if s is None:
            return {"sockets": 0, "processes": 0, "tasks": 0}
        old, s.cut = s.cut, threading.Event()
        old.set()
    return _end_running(s)


def _end_running(s):
    with _LOCK:
        conns = list(s.conns)
        procs = list(s.procs.values())
        tasks = list(s.tasks)
    n_sock = 0
    for c in conns:
        sock = getattr(c, "sock", None)
        if sock is None:
            continue
        try:
            sock.shutdown(socket.SHUT_RDWR)
            n_sock += 1
        except OSError:
            pass
    n_proc = 0
    for p in procs:
        if _kill_tree(p):
            n_proc += 1
    for loop, task in tasks:
        try:
            loop.call_soon_threadsafe(task.cancel)
        except RuntimeError:
            pass
    return {"sockets": n_sock, "processes": n_proc, "tasks": len(tasks)}


def kill_all():
    with _LOCK:
        keys = list(_SCOPES)
    for k in keys:
        kill(k)


def _kill_tree(proc):
    try:
        if proc.poll() is not None:
            return False
    except Exception:
        return False
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGKILL)
            return True
        except OSError:
            pass
        try:
            proc.kill()
            return True
        except OSError:
            return False
    try:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       capture_output=True, timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return True
    except Exception:
        try:
            proc.kill()
            return True
        except OSError:
            return False


def run_coro(coro):
    import asyncio
    s = current()
    loop = asyncio.new_event_loop()
    try:
        asyncio.set_event_loop(loop)
        task = loop.create_task(coro)
        if s is not None:
            with _LOCK:
                s.tasks.add((loop, task))
            if s.killed.is_set() or _cut_of(s):
                task.cancel()
        try:
            return loop.run_until_complete(task)
        except asyncio.CancelledError:
            raise Stopped("the turn was stopped")
        finally:
            if s is not None:
                with _LOCK:
                    s.tasks.discard((loop, task))
    finally:
        try:
            _pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
            for t in _pending:
                t.cancel()
            if _pending:
                loop.run_until_complete(asyncio.gather(*_pending, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
        except Exception:
            pass
        asyncio.set_event_loop(None)
        loop.close()


def install():
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True

    _t_init = threading.Thread.__init__
    _t_run = threading.Thread.run

    def _init(self, *a, **k):
        _t_init(self, *a, **k)
        _tg = getattr(self, "_target", None)
        _pool = getattr(_tg, "__module__", "") == "concurrent.futures.thread"
        self._hoplita_scope = None if _pool else current()
        self._hoplita_cut = None if _pool else getattr(_TLS, "cut", None)

    def _run(self):
        _s = getattr(self, "_hoplita_scope", None)
        if _s is not None:
            _TLS.scope = _s
            _TLS.cut = getattr(self, "_hoplita_cut", None)
        return _t_run(self)

    threading.Thread.__init__ = _init
    threading.Thread.run = _run

    from concurrent.futures import ThreadPoolExecutor
    _submit = ThreadPoolExecutor.submit

    def _submit_scoped(self, fn, /, *a, **k):
        s, ev = current(), getattr(_TLS, "cut", None)
        if s is None:
            return _submit(self, fn, *a, **k)

        def _in_scope(*a_, **k_):
            prev = current(), getattr(_TLS, "cut", None)
            _TLS.scope, _TLS.cut = s, ev
            try:
                return fn(*a_, **k_)
            finally:
                _TLS.scope, _TLS.cut = prev
        return _submit(self, _in_scope, *a, **k)

    ThreadPoolExecutor.submit = _submit_scoped

    try:
        import urllib3.connectionpool as _cp
        _mk = _cp.HTTPConnectionPool._make_request
        _put = _cp.HTTPConnectionPool._put_conn

        def _make_request(self, conn, *a, **k):
            s = current()
            if s is not None:
                if _refuses(s) or _cut_of(s):
                    raise Stopped("the turn was stopped")
                with _LOCK:
                    s.conns.add(conn)
            return _mk(self, conn, *a, **k)

        def _put_conn(self, conn):
            if conn is not None:
                with _LOCK:
                    for s in _SCOPES.values():
                        s.conns.discard(conn)
            return _put(self, conn)

        _cp.HTTPConnectionPool._make_request = _make_request
        _cp.HTTPConnectionPool._put_conn = _put_conn
    except Exception:
        pass

    _p_init = subprocess.Popen.__init__

    def _popen_init(self, *a, **k):
        s = current()
        if s is not None:
            if _refuses(s) or _cut_of(s):
                raise Stopped("the turn was stopped")
            if os.name == "posix":
                if not (k.get("start_new_session") or k.get("preexec_fn")
                        or k.get("process_group") is not None):
                    k["start_new_session"] = True
        _p_init(self, *a, **k)
        if s is not None:
            with _LOCK:
                s.procs[self.pid] = self
                for _pid in [p for p, pr in s.procs.items() if pr.poll() is not None]:
                    s.procs.pop(_pid, None)

    subprocess.Popen.__init__ = _popen_init
