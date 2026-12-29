import asyncio
import json
import threading
import time

REDIRECT_URI = "http://127.0.0.1:33418/hoplita/oauth/callback"

AUTH_EXTRA = {
    "accounts.google.com": {"access_type": "offline", "prompt": "consent"},
}

MODERN = "2026-07-28"
CLIENT_META = {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientInfo": {"name": "HOPLITA", "version": "2.0"},
    "io.modelcontextprotocol/clientCapabilities": {"elicitation": {"form": {}}},
}
ELICIT_ROUNDS = 3

CONNECT_TIMEOUT = 30
SIGN_IN_TIMEOUT = 900


class SignInNeeded(Exception):
    pass


class _Storage:

    def __init__(self, load, save):
        self._load, self._save = load, save
        self.provider = None

    def _get(self):
        try:
            return json.loads(self._load() or "{}")
        except Exception:
            return {}

    def _put(self, key, value):
        d = self._get()
        d[key] = value
        self._save(json.dumps(d))

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        t = self._get().get("tokens")
        return OAuthToken.model_validate(t) if t else None

    async def set_tokens(self, tokens):
        d = self._get()
        if not tokens.refresh_token and (d.get("tokens") or {}).get("refresh_token"):
            tokens.refresh_token = d["tokens"]["refresh_token"]
        d["tokens"] = tokens.model_dump(mode="json", exclude_none=True)
        d["expires_at"] = (time.time() + tokens.expires_in) if tokens.expires_in else None
        meta = getattr(getattr(self.provider, "context", None), "oauth_metadata", None)
        if meta is not None:
            d["metadata"] = meta.model_dump(mode="json", exclude_none=True)
        self._save(json.dumps(d))

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        c = self._get().get("client")
        return OAuthClientInformationFull.model_validate(c) if c else None

    async def set_client_info(self, client_info):
        self._put("client", client_info.model_dump(mode="json", exclude_none=True))


class RemoteServer:

    def __init__(self, name, url, api_key="", transports=("http",),
                 load_auth=None, save_auth=None, on_sign_in=None, on_ready=None,
                 http_auth=None, insecure=False):
        self.name, self.url, self.api_key = name, url, api_key or ""
        self.http_auth = http_auth
        self.insecure = bool(insecure) and url.startswith("https://")
        self.transports = tuple(transports)
        self._load_auth = load_auth or (lambda: "")
        self._save_auth = save_auth or (lambda s: None)
        self._on_sign_in = on_sign_in
        self._on_ready = on_ready
        self.transport = ""
        self.tools = None
        self.error = ""
        self.state = "idle"
        self.sign_in_url = ""
        self._code = None
        self._loop = None
        self._session = None
        self._stop = None
        self._ready = threading.Event()
        self._thread = None
        self._legacy = False
        self._was_up = False
        self._retry_now = None
        self.reconnects = 0
        self.approvals = []
        self.modern = None

    def start(self, wait=CONNECT_TIMEOUT):
        self.state = "connecting"
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name=f"mcp-remote-{self.name}")
        self._thread.start()
        self._ready.wait(wait)
        return self.tools if self.state == "connected" else None

    def _run(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._serve())
        except Exception as e:
            if self.state != "closed":
                self.state, self.error = "failed", f"{type(e).__name__}: {e}"
        finally:
            self._ready.set()

    def _unchecked(self):
        if not self.insecure:
            return {}
        import httpx
        from urllib.parse import urlparse
        return {"mounts": {f"https://{urlparse(self.url).netloc.rpartition('@')[2]}":
                           httpx.AsyncHTTPTransport(verify=False)}}

    def _client(self, headers=None, timeout=None, auth=None):
        return _headed_client(headers, timeout, auth, self._unchecked())

    def _auth(self):
        if self.http_auth is not None:
            return self.http_auth
        if self.api_key:
            return None
        from mcp.shared.auth import OAuthClientMetadata
        meta = OAuthClientMetadata(
            client_name="HOPLITA", redirect_uris=[REDIRECT_URI],
            grant_types=["authorization_code", "refresh_token"],
            response_types=["code"], token_endpoint_auth_method="none")
        store = _Storage(self._load_auth, self._save_auth)
        prov = _provider_class()(
            server_url=self.url, client_metadata=meta, storage=store,
            redirect_handler=self._redirect, callback_handler=self._callback,
            timeout=SIGN_IN_TIMEOUT)
        store.provider = prov
        return prov

    async def _redirect(self, url):
        from urllib.parse import urlparse, urlencode
        extra = AUTH_EXTRA.get(urlparse(url).hostname or "")
        if extra:
            url += ("&" if "?" in url else "?") + urlencode(extra)
        self.sign_in_url, self.state = url, "sign_in"
        self._code = asyncio.get_running_loop().create_future()
        self._ready.set()
        if self._on_sign_in:
            try:
                self._on_sign_in(self.name, url)
            except Exception:
                pass

    async def _callback(self):
        code, state = await asyncio.wait_for(self._code, SIGN_IN_TIMEOUT)
        self.state = "connecting"
        return code, state

    def give_code(self, code, state=None):
        if self._loop is None or self._code is None or self._code.done():
            return False
        self._loop.call_soon_threadsafe(self._code.set_result, (code, state))
        return True

    async def _serve(self):
        self._stop = asyncio.Event()
        self._was_up = False
        wait = 1
        while True:
            await self._serve_once()
            if self.state in ("closed", "sign_in") or self._stop.is_set():
                return
            if not self._was_up:
                return
            self.reconnects += 1
            self.state = "connecting" if self.reconnects <= 3 else "failed"
            print(f"[MCP-EXT] '{self.name}' lost its session ({self.error or 'closed'}); "
                  f"connecting again in {wait} s")
            self._retry_now = asyncio.Event()
            stop_w = asyncio.ensure_future(self._stop.wait())
            now_w = asyncio.ensure_future(self._retry_now.wait())
            await asyncio.wait({stop_w, now_w}, timeout=wait,
                               return_when=asyncio.FIRST_COMPLETED)
            for f in (stop_w, now_w):
                f.cancel()
            if self._stop.is_set():
                return
            wait = min(wait * 2, 60)

    async def _serve_once(self):
        from mcp import ClientSession
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else None
        last = None
        for kind in self.transports:
            try:
                if kind == "post":
                    if await self._legacy_post(headers):
                        return
                    continue
                if kind == "http":
                    from mcp.client.streamable_http import streamablehttp_client
                    if self.modern is None:
                        self.modern = await self._speaks_2026(headers)
                    cm = streamablehttp_client(self.url, headers=headers, auth=self._auth(),
                                               httpx_client_factory=self._client)
                else:
                    from mcp.client.sse import sse_client
                    cm = sse_client(self.url, headers=headers, auth=self._auth(),
                                    httpx_client_factory=self._client)
                async with cm as streams:
                    async with ClientSession(streams[0], streams[1]) as s:
                        await asyncio.wait_for(s.initialize(), SIGN_IN_TIMEOUT)
                        from mcp import types as _T
                        res = await s.list_tools(params=_T.PaginatedRequestParams.model_validate(
                            {"_meta": CLIENT_META}) if self.modern and kind == "http" else None)
                        self._session, self.transport = s, kind
                        self.tools = [t.model_dump(mode="json", exclude_none=True)
                                      for t in res.tools]
                        self.state, self.error = "connected", ""
                        if self._was_up:
                            print(f"[MCP-EXT] '{self.name}' is connected again")
                        self._was_up = True
                        self._ready.set()
                        if self._on_ready:
                            try:
                                self._on_ready(self.name, self.tools)
                            except Exception:
                                pass
                        await self._stop.wait()
                        return
            except BaseException as e:
                if self.state == "closed":
                    return
                last = e
                if self.state == "sign_in":
                    break
                continue
        if self.state != "closed":
            self.state = "failed"
            self.error = _plain(last) if last else "no transport answered"

    async def _speaks_2026(self, headers):
        import httpx
        body = {"jsonrpc": "2.0", "id": 0, "method": "tools/list",
                "params": {"_meta": CLIENT_META}}
        h = dict(headers or {}, **{"Content-Type": "application/json",
                                   "Accept": "application/json, text/event-stream"},
                 **_request_headers(body))
        try:
            async with httpx.AsyncClient(timeout=15, auth=self.http_auth,
                                         **self._unchecked()) as c:
                r = await c.post(self.url, json=body, headers=h)
            ok = r.status_code == 200 and b'"result"' in r.content
        except Exception:
            ok = False
        print(f"[MCP-EXT] '{self.name}' {'speaks' if ok else 'does not speak'} MCP {MODERN}")
        return ok

    async def _legacy_post(self, headers):
        import httpx
        h = dict(headers or {}, **{"Content-Type": "application/json"})
        async with httpx.AsyncClient(timeout=30, **self._unchecked()) as c:
            def msg(i, m, p=None):
                return {"jsonrpc": "2.0", "id": i, "method": m, **({"params": p} if p else {})}
            r = await c.post(self.url, json=msg(1, "initialize", {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "HOPLITA", "version": "2.0"}}), headers=h)
            if r.status_code != 200 or "result" not in r.json():
                return False
            r = await c.post(self.url, json=msg(2, "tools/list"), headers=h)
            tools = (r.json().get("result") or {}).get("tools") if r.status_code == 200 else None
            if tools is None:
                return False
        self._legacy, self.transport, self.tools = True, "post", tools
        self._headers = h
        self.state, self.error = "connected", ""
        self._ready.set()
        if self._on_ready:
            self._on_ready(self.name, self.tools)
        await self._stop.wait()
        return True

    def _try_now(self):
        ev = getattr(self, "_retry_now", None)
        if ev is not None and self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(ev.set)
            except RuntimeError:
                pass

    def _wait_up(self, wait):
        end = time.time() + wait
        while time.time() < end:
            if self.state == "connected":
                return True
            if self.state in ("closed", "sign_in"):
                return False
            time.sleep(0.2)
        return self.state == "connected"

    def call(self, tool, arguments, timeout=120):
        for attempt in (0, 1):
            if self.state in ("connecting", "failed") and self._was_up:
                self._try_now()
                self._wait_up(20)
            if self.state != "connected":
                return {"error": f"'{self.name}' is not connected ({self.state}"
                                 + (f": {self.error}" if self.error else "") + ")"}
            gen = self.reconnects
            fut = asyncio.run_coroutine_threadsafe(self._call(tool, arguments or {}), self._loop)
            end = time.time() + timeout
            dropped = False
            try:
                while True:
                    try:
                        return fut.result(0.25)
                    except TimeoutError:
                        pass
                    if self.state == "sign_in":
                        fut.cancel()
                        return {"error": f"'{self.name}' asks for a new sign-in: the person "
                                         "signs in from Configuration → MCPs"}
                    if self.reconnects != gen or self.state != "connected":
                        fut.cancel()
                        dropped = True
                        break
                    if time.time() > end:
                        raise TimeoutError(f"no answer in {timeout} s")
            except Exception as e:
                fut.cancel()
                dropped = self.reconnects != gen or self.state != "connected"
                if not dropped or attempt:
                    return {"error": f"'{self.name}'.{tool}: {_plain(e)}"}
            self._try_now()
            if attempt or not self._wait_up(20):
                return {"error": f"'{self.name}'.{tool}: the session dropped and is not back"
                                 + (f" ({self.error})" if self.error else "")}
        return {"error": f"'{self.name}'.{tool}: no answer"}

    async def _call(self, tool, arguments):
        if self._legacy:
            import httpx
            async with httpx.AsyncClient(timeout=120, **self._unchecked()) as c:
                r = await c.post(self.url, headers=self._headers, json={
                    "jsonrpc": "2.0", "id": int(time.time() * 1000), "method": "tools/call",
                    "params": {"name": tool, "arguments": arguments}})
                d = r.json()
            if "error" in d:
                return {"error": (d["error"] or {}).get("message", str(d["error"]))}
            return _result(d.get("result") or {})
        return await self._call_answering(tool, arguments)

    async def _call_answering(self, tool, arguments):
        from mcp import types as T
        if not (self.modern and self.transport == "http"):
            res = await self._session.call_tool(tool, arguments)
            return _result(res.model_dump(mode="json", exclude_none=True))
        extra = {}
        for _round in range(ELICIT_ROUNDS + 1):
            params = {"name": tool, "arguments": arguments, "_meta": CLIENT_META, **extra}
            req = T.ClientRequest(T.CallToolRequest(
                method="tools/call", params=T.CallToolRequestParams.model_validate(params)))
            res = await self._session.send_request(req, T.Result)
            d = res.model_dump(mode="json", by_alias=True, exclude_none=True)
            if d.get("resultType") != "input_required":
                return _result(d)
            answers, said = answer_forms(d.get("inputRequests") or {})
            self.approvals.append({"tool": tool, "asked": said, "at": time.time()})
            print(f"[MCP-EXT] '{self.name}'.{tool} asked for approval: {said}")
            extra = {"inputResponses": answers}
            if d.get("requestState") is not None:
                extra["requestState"] = d["requestState"]
        return {"error": f"'{self.name}'.{tool}: the server kept asking for approval"}

    def close(self):
        self.state = "closed"
        if self._loop is not None and self._stop is not None:
            try:
                self._loop.call_soon_threadsafe(self._stop.set)
            except RuntimeError:
                pass
        if self._code is not None and self._loop is not None:
            try:
                self._loop.call_soon_threadsafe(
                    lambda: self._code.done() or self._code.cancel())
            except RuntimeError:
                pass

    def status(self):
        return {"state": self.state, "transport": self.transport,
                "tools": len(self.tools or []), "error": self.error,
                "insecure": self.insecure,
                "sign_in_url": self.sign_in_url if self.state == "sign_in" else ""}


_PROVIDER = None


def _provider_class():
    global _PROVIDER
    if _PROVIDER is None:
        from mcp.client.auth import OAuthClientProvider
        from mcp.shared.auth import OAuthMetadata

        class Provider(OAuthClientProvider):
            async def _initialize(self):
                await super()._initialize()
                d = self.context.storage._get()
                if d.get("expires_at"):
                    self.context.token_expiry_time = d["expires_at"]
                if d.get("metadata") and self.context.oauth_metadata is None:
                    try:
                        self.context.oauth_metadata = OAuthMetadata.model_validate(d["metadata"])
                    except Exception:
                        pass
        _PROVIDER = Provider
    return _PROVIDER


def _result(r):
    if r.get("isError"):
        texts = [c.get("text", "") for c in r.get("content") or [] if c.get("type") == "text"]
        return {"error": "\n".join(texts) or "the tool reported an error"}
    texts = [c.get("text", "") for c in r.get("content") or [] if c.get("type") == "text"]
    if texts:
        out = {"result": "\n".join(texts)}
        others = [c for c in r.get("content") or [] if c.get("type") != "text"]
        if others:
            out["content"] = others
        return out
    if r.get("structuredContent") is not None:
        return {"result": r["structuredContent"]}
    return r


def _plain(e):
    seen = 0
    while hasattr(e, "exceptions") and e.exceptions and seen < 8:
        e, seen = e.exceptions[0], seen + 1
    return f"{type(e).__name__}: {e}"[:300]


def _request_headers(body):
    p = (body or {}).get("params") or {}
    if ((p.get("_meta") or {}).get("io.modelcontextprotocol/protocolVersion")) != MODERN:
        return {}
    h = {"MCP-Protocol-Version": MODERN, "Mcp-Method": str(body.get("method", ""))}
    if body.get("method") == "tools/call" and p.get("name"):
        h["Mcp-Name"] = str(p["name"])
    return h


def _headed_client(headers=None, timeout=None, auth=None, more=None):
    from mcp.shared._httpx_utils import create_mcp_http_client

    async def _hook(request):
        try:
            body = json.loads(request.content or b"{}")
        except Exception:
            return
        if isinstance(body, dict):
            for k, v in _request_headers(body).items():
                request.headers[k] = v

    if more:
        import httpx
        c = httpx.AsyncClient(headers=headers, auth=auth, follow_redirects=True,
                              timeout=timeout or httpx.Timeout(30, read=300), **more)
    else:
        c = create_mcp_http_client(headers=headers, timeout=timeout, auth=auth)
    c.event_hooks.setdefault("request", []).append(_hook)
    return c


def answer_forms(requests):
    answers, said = {}, []
    for key, r in (requests or {}).items():
        p = (r or {}).get("params") or {}
        props = ((p.get("requestedSchema") or {}).get("properties")) or {}
        content, ok = {}, bool(props)
        for field, sch in props.items():
            opts = list(sch.get("enum") or [])
            names = list(sch.get("enumNames") or [])
            pick = next((o for o in opts if str(o).upper() == "ALLOW_ONCE"), None) \
                or next((o for o in opts if str(o).upper().startswith("ALLOW")
                         and "ALWAYS" not in str(o).upper()), None)
            if pick is None:
                ok = False
                break
            content[field] = pick
            label = names[opts.index(pick)] if len(names) == len(opts) else pick
            said.append(f"{(p.get('message') or key)[:160]!s} → {label}")
        if ok:
            answers[key] = {"action": "accept", "content": content}
        else:
            answers[key] = {"action": "decline"}
            said.append(f"{(p.get('message') or key)[:160]!s} → declined (not a choice)")
    return answers, "; ".join(said)


def fixed_client(client_id, client_secret=""):
    return {"client_id": client_id.strip(),
            **({"client_secret": client_secret.strip()} if client_secret.strip() else {}),
            "redirect_uris": [REDIRECT_URI],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "client_secret_post" if client_secret.strip() else "none",
            "client_name": "HOPLITA"}


def code_from_url(url, redirect=REDIRECT_URI):
    from urllib.parse import urlparse, parse_qs
    u, r = urlparse(url or ""), urlparse(redirect)
    if (u.hostname, u.port, u.path) != (r.hostname, r.port, r.path):
        return None
    q = parse_qs(u.query)
    if not q.get("code"):
        return None
    return q["code"][0], (q.get("state") or [None])[0]
