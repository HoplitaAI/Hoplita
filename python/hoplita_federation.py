
import hashlib
import io
import json
import random
import re
import threading
import time
import uuid

import requests
try:
    import websocket
except ImportError:
    websocket = None

import hoplita_crypto as crypto



def build_identity_store(base_storage_cls):
    class FederationIdentityStore(base_storage_cls):
        DEFAULT_FILENAME = "fed_identity.json"
        DEFAULT_DATA = {
            "private_key_b64": None,
            "public_key_b64": None,
            "sign_priv_b64": None,
            "sign_pub_b64": None,
            "handle": None,
            "fingerprint": None,
            "server_url": None,
            "token": None,
            "pinned_keys": {},
        }
        LOG_LABEL = "FedIdentity"

        def has_identity(self):
            return bool(self.data.get("private_key_b64"))

        def load_data(self):
            super().load_data()
            self._canon_handle()

        def _canon_handle(self):
            h = self.data.get("handle")
            if isinstance(h, str) and h != h.strip().lower():
                self.data["handle_typed"] = h
                self.data["handle"] = h.strip().lower()
            pins = self.data.get("pinned_keys")
            if isinstance(pins, dict) and any(k != (k or "").strip().lower() for k in pins):
                low = {}
                for k, v in pins.items():
                    low.setdefault((k or "").strip().lower(), v)
                self.data["pinned_keys"] = low

        def set_identity(self, priv_b64, pub_b64, handle, server_url):
            self.data["private_key_b64"] = priv_b64
            self.data["public_key_b64"] = pub_b64
            self.data["handle"] = (handle or "").strip().lower()
            self.data["fingerprint"] = crypto.fingerprint(pub_b64)
            self.data["server_url"] = server_url
            self.save_data()

        def ensure_signing_keys(self):
            if not self.data.get("sign_priv_b64"):
                priv, pub = crypto.generate_signing_identity()
                self.data["sign_priv_b64"] = priv
                self.data["sign_pub_b64"] = pub
                self.save_data()
            return self.data["sign_priv_b64"], self.data["sign_pub_b64"]

        def set_token(self, token):
            self.data["token"] = token
            self.save_data()

        def clear_identity(self):
            import copy
            self.data = copy.deepcopy(self.DEFAULT_DATA)
            self.save_data()

    return FederationIdentityStore



class FedServerError(Exception):
    def __init__(self, message, status=None, data=None):
        super().__init__(message)
        self.status = status
        self.data = data or {}
        self.retry_after = None


def _api(server_url):
    return server_url.rstrip("/") + "/api/fed"


PROTO = 4
CAPS = ("live", "sync_parts")


def _proto_headers(token=None):
    headers = {"X-Hoplita-Proto": str(PROTO)}
    if token:
        headers["Authorization"] = f"Token {token}"
    return headers


SERVER_TOO_OLD = "server_too_old"


def _server_proto_ok(r):
    try:
        theirs = int(r.headers.get("X-Hoplita-Proto") or 0)
    except (TypeError, ValueError):
        theirs = 0
    if theirs < PROTO:
        raise FedServerError(
            f"The federation server speaks protocol {theirs or 'unknown'}, "
            f"older than this HOPLITA's {PROTO}: it has to be updated before "
            f"this machine talks to it.",
            data={"error": SERVER_TOO_OLD, "server_proto": theirs, "proto": PROTO})


_HTTP_LOCAL = threading.local()
_HTTP_IDLE_S = 30


def _http():
    s = getattr(_HTTP_LOCAL, "session", None)
    now = time.monotonic()
    if s is not None and now - getattr(_HTTP_LOCAL, "used", 0.0) > _HTTP_IDLE_S:
        s.close()
        s = None
    if s is None:
        import http.cookiejar
        s = requests.Session()
        s.cookies.set_policy(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))
        _HTTP_LOCAL.session = s
    _HTTP_LOCAL.used = now
    return s


def _post(server_url, path, payload, token=None, timeout=15):
    headers = dict(_proto_headers(token), **{"Content-Type": "application/json"})
    body = io.BytesIO(json.dumps(payload).encode("utf-8"))
    try:
        r = _http().post(f"{_api(server_url)}/{path}", data=body,
                          headers=headers, timeout=timeout)
    except requests.exceptions.RequestException as e:
        raise FedServerError(f"Could not connect to server: {e}",
                             data={"error": "offline"})
    _server_proto_ok(r)
    if r.status_code not in (200, 201):
        _raise_from(r)
    return r.json()


def _get(server_url, path, token=None, timeout=15):
    headers = _proto_headers(token)
    try:
        r = _http().get(f"{_api(server_url)}/{path}", headers=headers,
                         timeout=timeout)
    except requests.exceptions.RequestException as e:
        raise FedServerError(f"Could not connect to server: {e}",
                             data={"error": "offline"})
    _server_proto_ok(r)
    if r.status_code not in (200, 201):
        _raise_from(r)
    return r.json()


def _raise_from(r):
    data = {}
    try:
        data = r.json()
        msg = (data.get("message") or data.get("error")
               or data.get("detail") or json.dumps(data))
    except Exception:
        body = (r.text or "").strip()
        if body[:1] == "<" or "<html" in body[:300].lower():
            msg = ("the server broke while handling this and did not say why. "
                   "Nothing you did caused it and nothing was lost: try again "
                   "in a moment, and if it keeps happening, whoever runs the "
                   "server has to look at it")
        else:
            msg = body[:200]
    retry = None
    if r.status_code == 429:
        try:
            retry = float(r.headers.get("Retry-After", "") or 0) or None
        except (TypeError, ValueError):
            retry = None
        if retry is None:
            m = re.search(r"(\d+)\s*second", str(msg))
            retry = float(m.group(1)) if m else None
    err = FedServerError(f"[{r.status_code}] {msg}",
                         status=r.status_code, data=data)
    err.retry_after = retry
    raise err




class FedWS:

    HEARTBEAT_S = 60
    CORPSE_S = 210

    def _heartbeat(self, ws):
        while not self._stop.wait(self.HEARTBEAT_S):
            with self._lock:
                if self._ws is not ws:
                    return
            if time.monotonic() - self._last_rx > self.CORPSE_S:
                try:
                    ws.close()
                except Exception:
                    pass
                return
            try:
                ws.send(json.dumps({"op": "ping", "req_id": uuid.uuid4().hex}))
            except Exception:
                return

    def __init__(self):
        self._ws = None
        self._last_rx = 0.0
        self._lock = threading.Lock()
        self._pending = {}
        self._on_event = None
        import queue as _queue
        self._events = _queue.Queue()
        self._events_thread = None
        self._url = None
        self._token = None
        self._stop = threading.Event()
        self._thread = None
        self.authenticated = False
        self.state = {"phase": "idle", "error": "", "since": 0.0}
        self._said = ""
        self.server = {}

    def _emit(self, event, data):
        if not self._on_event:
            return
        if self._events_thread is None or not self._events_thread.is_alive():
            self._events_thread = threading.Thread(target=self._drain_events,
                                                   daemon=True, name="fed-ws-events")
            self._events_thread.start()
        self._events.put((event, data))

    def _drain_events(self):
        while True:
            event, data = self._events.get()
            try:
                if self._on_event:
                    self._on_event(event, data)
            except Exception:
                pass

    def _set_state(self, phase, error=""):
        import sys as _s
        self.state = {"phase": phase, "error": str(error or ""),
                      "since": time.time()}
        key = f"{phase}|{error}"
        if phase in ("no_lib", "auth_failed", "down", "too_old") and key != self._said:
            self._said = key
            print(f"[FED-WS] socket {phase}"
                  + (f": {error}" if error else "")
                  + " — operations fall back to REST; contacts see you "
                    "OFFLINE until it is back", file=_s.stderr)

    def configure(self, server_url, token, on_event=None):
        new_url = server_url.rstrip("/")
        changed = (new_url != self._url) or (token != self._token)
        self._url = new_url
        self._token = token
        if on_event is not None:
            self._on_event = on_event
        self._stop.clear()
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, daemon=True,
                                            name="fed-ws")
            self._thread.start()
        elif changed:
            self.authenticated = False
            with self._lock:
                ws = self._ws
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass

    def stop(self):
        self._stop.set()
        with self._lock:
            ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def is_up(self):
        return self.authenticated and self._ws is not None

    def live_ok(self):
        return self.is_up() and "live" in (self.server.get("caps") or [])

    def live_max(self):
        try:
            return int(self.server.get("live_max_bytes") or 0)
        except (TypeError, ValueError):
            return 0

    def live(self, to, data):
        if not self.live_ok():
            return False
        msg = json.dumps({"op": "live", "params": {"to": to, "data": data}},
                         separators=(",", ":"))
        limit = self.live_max()
        if limit and len(msg) > limit + 200:
            return False
        with self._lock:
            ws = self._ws
        if ws is None:
            return False
        try:
            ws.send(msg)
            return True
        except Exception:
            return False

    def _run(self):
        if websocket is None:
            self._set_state("no_lib",
                            "python package 'websocket-client' is not "
                            "installed (pip install websocket-client)")
            return
        backoff = 1.0
        while not self._stop.is_set():
            up_at = 0.0
            try:
                ws_url = self._url.replace("https://", "wss://").replace(
                    "http://", "ws://") + "/ws/fed/"
                ws = websocket.create_connection(ws_url, timeout=10)
                ws.settimeout(70)
                with self._lock:
                    self._ws = ws
                rid = uuid.uuid4().hex
                ws.send(json.dumps({"op": "auth", "token": self._token,
                                    "req_id": rid, "proto": PROTO,
                                    "caps": list(CAPS)}))
                first = json.loads(ws.recv())
                if not first.get("ok"):
                    if first.get("error") == "client_too_old":
                        self._set_state("too_old", str(first.get("message")
                                                       or first)[:300])
                    else:
                        self._set_state("auth_failed",
                                        str(first.get("error") or first)[:200])
                    self.authenticated = False
                    try:
                        ws.close()
                    except Exception:
                        pass
                    with self._lock:
                        self._ws = None
                    time.sleep(_jittered(backoff)); backoff = min(backoff * 2, 30)
                    continue
                _hello = first.get("data") or {}
                if int(_hello.get("proto") or 0) < PROTO:
                    self._set_state(SERVER_TOO_OLD,
                                    f"the server speaks protocol "
                                    f"{_hello.get('proto') or 'unknown'}, older "
                                    f"than this HOPLITA's {PROTO}")
                    self.authenticated = False
                    try:
                        ws.close()
                    except Exception:
                        pass
                    with self._lock:
                        self._ws = None
                    time.sleep(_jittered(backoff)); backoff = min(backoff * 2, 30)
                    continue
                self.server = {k: _hello[k] for k in
                               ("proto", "min_proto", "caps", "live_max_bytes")
                               if k in _hello}
                self.authenticated = True
                self._set_state("up")
                up_at = time.monotonic()
                self._emit("ws.connected", {})
                self._last_rx = time.monotonic()
                threading.Thread(target=self._heartbeat, args=(ws,),
                                 daemon=True, name="fed-ws-heartbeat").start()
                while not self._stop.is_set():
                    try:
                        raw = ws.recv()
                        self._last_rx = time.monotonic()
                    except websocket.WebSocketTimeoutException:
                        if time.monotonic() - self._last_rx > self.CORPSE_S:
                            break
                        continue
                    if not raw:
                        break
                    msg = json.loads(raw)
                    if "req_id" in msg and msg["req_id"] in self._pending:
                        slot = self._pending[msg["req_id"]]
                        slot["resp"] = msg
                        slot["event"].set()
                    elif "event" in msg and self._on_event:
                        self._emit(msg["event"], msg.get("data") or {})
            except Exception as e:
                if self.state.get("phase") not in ("auth_failed",):
                    self._set_state("down", repr(e)[:200])
            else:
                if self.state.get("phase") == "up":
                    self._set_state("down", "connection closed")
            finally:
                self.authenticated = False
                with self._lock:
                    self._ws = None
            if not self._stop.is_set():
                if up_at and time.monotonic() - up_at >= 60:
                    backoff = 1.0
                time.sleep(_jittered(backoff))
                backoff = min(backoff * 2, 30)

    def request(self, op, params=None, timeout=15):
        with self._lock:
            ws = self._ws
        if ws is None or not self.authenticated:
            raise FedServerError("[WS] socket unavailable")
        rid = uuid.uuid4().hex
        slot = {"event": threading.Event(), "resp": None}
        self._pending[rid] = slot
        try:
            try:
                ws.send(json.dumps({"op": op, "req_id": rid,
                                    "params": params or {}}))
            except Exception as e:
                self.authenticated = False
                with self._lock:
                    if self._ws is ws:
                        self._ws = None
                try:
                    ws.close()
                except Exception:
                    pass
                raise FedServerError(f"[WS] send failed: {e}")
            if not slot["event"].wait(timeout):
                raise FedServerError("[WS] timeout waiting for response")
            resp = slot["resp"]
        finally:
            self._pending.pop(rid, None)
        if not resp.get("ok"):
            status = resp.get("status", 500)
            msg = resp.get("message") or resp.get("error", "error")
            err = FedServerError(f"[{status}] {msg}", status=status, data=resp)
            try:
                ra = resp.get("retry_after")
                err.retry_after = int(ra) if ra else None
            except (TypeError, ValueError):
                err.retry_after = None
            raise err
        data = resp.get("data") or {}
        if isinstance(data, dict) and data.get("use_rest"):
            raise FedServerError("[WS] response too large: use REST")
        return data


def _jittered(backoff):
    return min(backoff, 30) * random.uniform(0.5, 1.0)


_WS = FedWS()


def ws_configure(server_url, token, on_event=None):
    _WS.configure(server_url, token, on_event)


def ws_stop():
    _WS.stop()


def ws_state():
    s = dict(_WS.state)
    s["up"] = _WS.is_up()
    s["protocol"] = PROTO
    s["server"] = dict(_WS.server)
    return s


def ws_is_up():
    return _WS.is_up()


def ws_live_ok():
    return _WS.live_ok()


def ws_live_max():
    return _WS.live_max() if _WS.live_ok() else 0


def ws_live(to, data):
    return _WS.live(to, data)


def ws_server_info():
    return dict(_WS.server)


def _op(server_url, token, op, params, rest_fn, timeout=15):
    if _WS.is_up() and not _too_big_for_ws(params):
        try:
            return _WS.request(op, params, timeout=timeout)
        except FedServerError as e:
            if "[WS]" not in str(e):
                raise
    return rest_fn()


_WS_MAX_PARAMS = 500_000


def _too_big_for_ws(params):
    try:
        total = 0
        for v in (params or {}).values():
            if isinstance(v, str):
                total += len(v)
            elif isinstance(v, (list, dict)):
                total += len(json.dumps(v, default=str))
            if total > _WS_MAX_PARAMS:
                return True
        return False
    except Exception:
        return False


def server_register(server_url, handle, email, public_key, fingerprint,
                    invite="", sign_pub=""):
    body = {"handle": handle, "email": email,
            "public_key": public_key, "fingerprint": fingerprint}
    if invite:
        body["invite"] = invite
    if sign_pub:
        body["sign_pub"] = sign_pub
    return _post(server_url, "register", body)


def server_publish_sign_key(server_url, token, sign_pub):
    params = {"sign_pub": sign_pub}
    return _op(server_url, token, "publish_sign_key", params,
               lambda: _post(server_url, "signkey", params, token=token))


def server_attest_contact(server_url, token, handle, attestation):
    params = {"handle": handle, "attestation": attestation}
    return _op(server_url, token, "attest_contact", params,
               lambda: _post(server_url, "contacts/attest", params,
                             token=token))


def server_grant_folder(server_url, token, folder_id, peer_handle, grant):
    params = {"folder_id": folder_id, "peer_handle": peer_handle,
              "grant": grant}
    return _op(server_url, token, "grant_folder", params,
               lambda: _post(server_url, "folders/grant", params,
                             token=token))


def server_verify(server_url, handle, pin):
    return _post(server_url, "verify", {"handle": handle, "pin": pin})


def server_login(server_url, handle, priv_b64):
    import hoplita_crypto as crypto
    ch = _post(server_url, "login/challenge", {"handle": handle})
    blob = ch.get("challenge")
    if not blob:
        raise FedServerError("The server did not return a login challenge")
    try:
        opened = crypto.unseal(priv_b64, blob)
        nonce = opened.get("nonce")
    except Exception as e:
        raise FedServerError(f"Could not decrypt the challenge (wrong key?): {e}")
    return _post(server_url, "login/verify", {"handle": handle, "nonce": nonce})


def server_heartbeat(server_url, token):
    return _post(server_url, "heartbeat", {}, token=token)



def server_add_contact(server_url, token, handle, trust_level="accept",
                       attestation=""):
    payload = {"handle": handle, "trust_level": trust_level}
    if attestation:
        payload["attestation"] = attestation
    return _op(server_url, token, "add_contact", payload,
               lambda: _post(server_url, "contacts/add", payload,
                             token=token))


def server_accept_contact(server_url, token, handle, trust_level=None,
                          attestation=""):
    payload = {"handle": handle}
    if trust_level:
        payload["trust_level"] = trust_level
    if attestation:
        payload["attestation"] = attestation
    return _op(server_url, token, "accept_contact", payload,
               lambda: _post(server_url, "contacts/accept", payload,
                             token=token))


def server_list_contacts(server_url, token):
    return _op(server_url, token, "list_contacts", {},
               lambda: _get(server_url, "contacts", token=token))


def server_set_permissions(server_url, token, handle, resource_type, perms):
    params = {"handle": handle, "resource_type": resource_type, "perms": perms}
    return _op(server_url, token, "set_permissions", params,
               lambda: _post(server_url, "contacts/permissions", params,
                             token=token))


def server_get_key(server_url, token, handle):
    return _op(server_url, token, "get_key", {"handle": handle},
               lambda: _get(server_url, f"key/{handle}", token=token))



def server_create_spawn_token(server_url, token, label=""):
    return _post(server_url, "spawn/create", {"label": label}, token=token)


def server_set_spawn_kit(server_url, token, spawn_id, kit):
    return _post(server_url, "spawn/kit", {"spawn_id": spawn_id, "kit": kit},
                 token=token)


def server_redeem_spawn_token(server_url, spawn_token, handle, public_key,
                              fingerprint=""):
    return _post(server_url, "spawn/redeem", {
        "token": spawn_token, "handle": handle, "public_key": public_key,
        "fingerprint": fingerprint})


def server_list_children(server_url, token):
    return _get(server_url, "children", token=token)


def server_remove_contact(server_url, token, handle):
    return _op(server_url, token, "remove_contact", {"handle": handle},
               lambda: _post(server_url, "contacts/remove",
                             {"handle": handle}, token=token))


def server_revoke_child(server_url, token, handle):
    return _post(server_url, "children/revoke", {"handle": handle}, token=token)


def server_deregister(server_url, token):
    return _post(server_url, "deregister", {}, token=token)



def server_send_envelope(server_url, token, recipient, resource_type, ciphertext,
                         meta=None):
    payload = {"recipient": recipient, "resource_type": resource_type,
               "ciphertext": ciphertext}
    if meta:
        payload["meta"] = meta
    return _op(server_url, token, "send_envelope", payload,
               lambda: _post(server_url, "envelope/send", payload,
                             token=token))


_INBOX_MAX_PAGES = 64

_BODY_CACHE = {}
_BODY_ORDER = []
_BODY_BYTES = [0]
_BODY_CACHE_MAX = 64 * 1024 * 1024
_BODY_LOCK = threading.Lock()


def _body_cache_put(server_url, env):
    key = (server_url, env.get("id"))
    size = len(env.get("ciphertext") or "")
    with _BODY_LOCK:
        if key in _BODY_CACHE or size > _BODY_CACHE_MAX // 4:
            return
        _BODY_CACHE[key] = env
        _BODY_ORDER.append(key)
        _BODY_BYTES[0] += size
        while _BODY_BYTES[0] > _BODY_CACHE_MAX and _BODY_ORDER:
            old = _BODY_ORDER.pop(0)
            gone = _BODY_CACHE.pop(old, None)
            if gone is not None:
                _BODY_BYTES[0] -= len(gone.get("ciphertext") or "")


def _body_cache_get(server_url, env_id):
    with _BODY_LOCK:
        return _BODY_CACHE.get((server_url, env_id))


_HEADS_SUPPORTED = {}


def invalidate_inbox():
    m = _memo()
    if m is not None:
        for k in [k for k in m if k[0] == "heads"]:
            m.pop(k, None)


def pass_inbox_look(server_url, token):
    if _memo() is None or _HEADS_SUPPORTED.get(server_url) is False:
        return None
    try:
        _inbox_heads(server_url, token)
    except Exception:
        return None
    return pass_inbox_types(server_url, token)


def pass_inbox_types(server_url, token):
    m = _memo()
    snap = m.get(("heads", server_url, token, "")) if m is not None else None
    if not snap or snap.get("truncated"):
        return None
    return {h.get("resource_type") for h in snap["heads"]}


def _inbox_heads(server_url, token, prefer_rest=False):
    m = _memo()
    key = ("heads", server_url, token, "")
    if m is not None and key in m:
        return m[key]

    def _page(after):
        params = {"types": [], "peek": "1", "bodies": "0", "paged": "1"}
        url = "inbox?peek=1&bodies=0&paged=1"
        if after:
            params["after"] = after
            url += f"&after={after}"
        if prefer_rest:
            return _get(server_url, url, token=token)
        return _op(server_url, token, "fetch_inbox", params,
                   lambda: _get(server_url, url, token=token))

    resp = _page(0)
    if resp.get("bodies") is not False:
        _HEADS_SUPPORTED[server_url] = False
        return None
    heads = list(resp.get("envelopes") or [])
    pages = 1
    while resp.get("more") and resp.get("next_after") and pages < _INBOX_MAX_PAGES:
        resp = _page(resp["next_after"])
        heads.extend(resp.get("envelopes") or [])
        pages += 1
    snap = {"heads": heads,
            "truncated": bool(resp.get("more") and pages >= _INBOX_MAX_PAGES)}
    if m is not None:
        m[key] = snap
    return snap


def server_fetch_inbox_types(server_url, token, types, peek=False, prefer_rest=False):
    def _page(after, extra=None):
        params = {"types": list(types), "peek": "1" if peek else "",
                  "paged": "1"}
        params.update(extra or {})
        if after:
            params["after"] = after

        def _rest():
            url = f"inbox?types={','.join(types)}&paged=1"
            if peek:
                url += "&peek=1"
            for k, v in (extra or {}).items():
                url += f"&{k}={v}"
            if after:
                url += f"&after={after}"
            return _get(server_url, url, token=token)
        if prefer_rest:
            return _rest()
        return _op(server_url, token, "fetch_inbox", params, _rest)

    def _walk(extra=None):
        resp = _page(0, extra)
        envs = list(resp.get("envelopes") or [])
        pages = 1
        while resp.get("more") and resp.get("next_after") and pages < _INBOX_MAX_PAGES:
            resp = _page(resp["next_after"], extra)
            envs.extend(resp.get("envelopes") or [])
            pages += 1
        truncated = bool(resp.get("more") and pages >= _INBOX_MAX_PAGES)
        return resp, envs, truncated

    if not peek:
        _last, envelopes, truncated = _walk()
        invalidate_inbox()
        return {"envelopes": envelopes, "count": len(envelopes),
                "more": truncated}

    snap = None
    if _HEADS_SUPPORTED.get(server_url) is not False:
        snap = _inbox_heads(server_url, token, prefer_rest)
    if snap is None:
        _last, heads, truncated = _walk()
        for e in heads:
            if e.get("ciphertext") is not None:
                _body_cache_put(server_url, e)
        return {"envelopes": heads, "count": len(heads), "more": truncated}
    want = set(types)
    heads = [h for h in snap["heads"] if h.get("resource_type") in want]
    truncated = snap["truncated"]
    if not heads:
        return {"envelopes": [], "count": 0, "more": truncated}
    missing = [h["id"] for h in heads
               if _body_cache_get(server_url, h.get("id")) is None]
    fresh = {}
    for i in range(0, len(missing), 200):
        chunk = missing[i:i + 200]
        _r, got, _t = _walk({"ids": ",".join(str(x) for x in chunk)})
        for e in got:
            fresh[e.get("id")] = e
            _body_cache_put(server_url, e)
    out = []
    for h in heads:
        e = fresh.get(h.get("id")) or _body_cache_get(server_url, h.get("id"))
        if e is not None:
            out.append(e)
    return {"envelopes": out, "count": len(out), "more": truncated}



def server_publish_folder(server_url, token, folder_id, folder_name,
                          kind="folder", attestation=""):
    params = {"folder_id": folder_id, "folder_name": folder_name,
              "kind": kind}
    if attestation:
        params["attestation"] = attestation
    return _op(server_url, token, "publish_folder", params,
               lambda: _post(server_url, "folders/publish", params,
                             token=token))


def server_unpublish_folder(server_url, token, folder_id):
    params = {"folder_id": folder_id}
    return _op(server_url, token, "unpublish_folder", params,
               lambda: _post(server_url, "folders/unpublish", params,
                             token=token))


def server_public_folders(server_url, token, handle):
    params = {"handle": handle}
    return _op(server_url, token, "public_folders", params,
               lambda: _get(server_url,
                            f"public-folders?handle={handle}", token=token))


def server_subscribe_folder(server_url, token, handle, folder_id):
    params = {"handle": handle, "folder_id": folder_id}
    return _op(server_url, token, "subscribe_folder", params,
               lambda: _post(server_url, "folders/subscribe", params,
                             token=token))


def server_unsubscribe_folder(server_url, token, handle, folder_id):
    params = {"handle": handle, "folder_id": folder_id}
    return _op(server_url, token, "unsubscribe_folder", params,
               lambda: _post(server_url, "folders/unsubscribe", params,
                             token=token))



def server_unshare_folder(server_url, token, folder_id, peer_handle=None):
    params = {"folder_id": folder_id}
    if peer_handle:
        params["peer_handle"] = peer_handle
    return _op(server_url, token, "unshare_folder", params,
               lambda: _post(server_url, "folders/unshare", params,
                             token=token))


def server_ack_envelopes(server_url, token, ids):
    return _op(server_url, token, "ack_envelopes", {"ids": list(ids)},
               lambda: _post(server_url, "inbox/ack", {"ids": list(ids)},
                             token=token))


def server_share_folder(server_url, token, handle, folder_id, folder_name,
                        kind="folder", grant=""):
    params = {"handle": handle, "folder_id": folder_id,
              "folder_name": folder_name, "kind": kind}
    if grant:
        params["grant"] = grant
    return _op(server_url, token, "share_folder", params,
               lambda: _post(server_url, "folders/share", params,
                             token=token))


def server_accept_folder(server_url, token, handle, folder_id):
    params = {"handle": handle, "folder_id": folder_id}
    return _op(server_url, token, "accept_folder", params,
               lambda: _post(server_url, "folders/accept", params,
                             token=token))


def server_list_folders(server_url, token):
    return _op(server_url, token, "list_folders", {},
               lambda: _get(server_url, "folders", token=token))

def server_sync_pull(server_url, token, have_version=None):
    if not _sync_parts_info(server_url):
        return _op(server_url, token, "sync_pull", {},
                   lambda: _get(server_url, "sync/pull", token=token))
    head = _get(server_url, "sync/pull?parts=1", token=token)
    n = int(head.get("parts") or 0)
    if not n:
        return head
    version = int(head["version"])
    try:
        if have_version is not None and int(have_version) == version:
            return dict(head, ciphertext=None, unchanged=True)
    except (TypeError, ValueError):
        pass
    pieces = [_retrying(lambda i=i: _get(
        server_url, f"sync/pull/part?idx={i}&version={version}",
        token=token, timeout=_SYNC_PART_TIMEOUT))["data"] for i in range(n)]
    blob = "".join(pieces)
    if hashlib.sha256(blob.encode("utf-8")).hexdigest() != head.get("sha256"):
        raise FedServerError("the snapshot's parts do not add up to the one "
                             "that was uploaded", data={"error": "hash_mismatch"})
    return dict(head, ciphertext=blob)


def server_sync_push(server_url, token, ciphertext, base_version):
    info = _sync_parts_info(server_url)
    if not info:
        params = {"ciphertext": ciphertext, "base_version": int(base_version)}
        return _op(server_url, token, "sync_push", params,
                   lambda: _post(server_url, "sync/push", params, token=token))
    step = int(info["sync_part_bytes"])
    pieces = [ciphertext[i:i + step] for i in range(0, len(ciphertext), step)] or [""]
    begin = _post(server_url, "sync/push/begin",
                  {"parts": len(pieces), "size": len(ciphertext),
                   "sha256": hashlib.sha256(ciphertext.encode("utf-8")).hexdigest(),
                   "base_version": int(base_version)}, token=token)
    up = begin["upload_id"]
    for i, piece in enumerate(pieces):
        _retrying(lambda i=i, piece=piece: _post(
            server_url, "sync/push/part", {"upload_id": up, "idx": i, "data": piece},
            token=token, timeout=_SYNC_PART_TIMEOUT))
    return _post(server_url, "sync/push/commit", {"upload_id": up},
                 token=token, timeout=_SYNC_PART_TIMEOUT)


_SYNC_PART_TIMEOUT = 60
_proto_cache = {}


def server_protocol(server_url, max_age=300):
    hit = _proto_cache.get(server_url)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    try:
        info = _get(server_url, "protocol", timeout=10)
    except FedServerError:
        return {}
    _proto_cache[server_url] = (time.time(), info)
    return info


def _sync_parts_info(server_url):
    info = server_protocol(server_url)
    if ("sync_parts" in (info.get("caps") or []) and "sync_parts" in CAPS
            and int(info.get("sync_part_bytes") or 0) > 0):
        return info
    return None


def _retrying(fn, tries=3):
    for n in range(tries):
        try:
            return fn()
        except FedServerError as e:
            if (getattr(e, "data", {}) or {}).get("error") != "offline" or n == tries - 1:
                raise
            time.sleep(1 + 2 * n)


def server_motd(server_url, token):
    return _op(server_url, token, "motd", {},
               lambda: _get(server_url, "motd", token=token))


def server_notices(server_url, token):
    return _op(server_url, token, "notices", {},
               lambda: _get(server_url, "notices", token=token))


def server_withdraw(server_url, token, ids=None, resource_type="",
                    recipient=""):
    body = {}
    if ids:
        body["ids"] = list(ids)
    if resource_type:
        body["resource_type"] = resource_type
    if recipient:
        body["recipient"] = recipient
    return _post(server_url, "outbox/withdraw", body, token=token)


def server_quota(server_url, token):
    return _op(server_url, token, "quota", {},
               lambda: _get(server_url, "quota", token=token))


_PASS = threading.local()


class sync_pass:

    def __enter__(self):
        _PASS.depth = getattr(_PASS, "depth", 0) + 1
        if _PASS.depth == 1:
            _PASS.memo = {}
        return self

    def __exit__(self, *exc):
        _PASS.depth -= 1
        if _PASS.depth == 0:
            _PASS.memo = {}
        return False


def _memo():
    return _PASS.memo if getattr(_PASS, "depth", 0) > 0 else None


def invalidate_folders():
    m = _memo()
    if m is not None:
        for k in [k for k in m if k[0] == "folders"]:
            m.pop(k, None)


def invalidate_keys():
    m = _memo()
    if m is not None:
        for k in [k for k in m if k[0] == "key"]:
            m.pop(k, None)


_list_folders_uncached = server_list_folders
_get_key_uncached = server_get_key


def server_list_folders(server_url, token):
    m = _memo()
    key = ("folders", server_url, token, "")
    if m is not None and key in m:
        return json.loads(m[key])
    resp = _list_folders_uncached(server_url, token)
    if m is not None and isinstance(resp, dict) and "folders" in resp:
        m[key] = json.dumps(resp)
    return resp


def server_get_key(server_url, token, handle):
    m = _memo()
    key = ("key", server_url, token, handle)
    if m is not None and key in m:
        return json.loads(m[key])
    resp = _get_key_uncached(server_url, token, handle)
    if m is not None and isinstance(resp, dict) and resp.get("public_key"):
        m[key] = json.dumps(resp)
    return resp


def _clears(fn, *kinds):
    def wrapped(*a, **kw):
        try:
            return fn(*a, **kw)
        finally:
            if "folders" in kinds:
                invalidate_folders()
            if "keys" in kinds:
                invalidate_keys()
    wrapped.__name__ = fn.__name__
    wrapped.__doc__ = fn.__doc__
    return wrapped


for _name, _kinds in (
        ("server_share_folder", ("folders",)),
        ("server_accept_folder", ("folders",)),
        ("server_unshare_folder", ("folders",)),
        ("server_grant_folder", ("folders",)),
        ("server_publish_folder", ("folders",)),
        ("server_unpublish_folder", ("folders",)),
        ("server_subscribe_folder", ("folders",)),
        ("server_unsubscribe_folder", ("folders",)),
        ("server_add_contact", ("keys",)),
        ("server_accept_contact", ("keys",)),
        ("server_attest_contact", ("keys",)),
        ("server_remove_contact", ("folders", "keys")),
        ("server_revoke_child", ("folders", "keys")),
        ("server_deregister", ("folders", "keys")),
        ("server_login", ("folders", "keys"))):
    globals()[_name] = _clears(globals()[_name], *_kinds)


_ack_uncached = server_ack_envelopes


def server_ack_envelopes(server_url, token, ids):
    resp = _ack_uncached(server_url, token, ids)
    invalidate_inbox()
    with _BODY_LOCK:
        for i in ids or []:
            gone = _BODY_CACHE.pop((server_url, i), None)
            if gone is not None:
                _BODY_BYTES[0] -= len(gone.get("ciphertext") or "")
                try:
                    _BODY_ORDER.remove((server_url, i))
                except ValueError:
                    pass
    return resp




def server_ar(server_url, token, method, path, payload=None, timeout=60):
    if method == "GET":
        from urllib.parse import urlencode
        q = urlencode({k: v for k, v in (payload or {}).items() if v is not None})
        return _get(server_url, f"ar/{path}" + (f"?{q}" if q else ""), token=token,
                    timeout=timeout)
    return _post(server_url, f"ar/{path}", payload or {}, token=token, timeout=timeout)
