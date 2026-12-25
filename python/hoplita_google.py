import base64
import hashlib
import json
import os
import secrets
import threading
import time
from urllib.parse import urlencode, urlparse

import hoplita_mcp_remote as _rm

PRODUCTS = {
    "gmail": "Gmail", "calendar": "Calendar", "drive": "Drive", "docs": "Docs",
    "sheets": "Sheets", "slides": "Slides", "tasks": "Tasks", "chat": "Chat",
}
_BASE = {"url": None, "issuer": "https://accounts.google.com"}


def set_base(server_url=None, issuer=None):
    _BASE["url"] = server_url
    _BASE["issuer"] = issuer or "https://accounts.google.com"


if os.environ.get("HOPLITA_GOOGLE_BASE"):
    set_base(os.environ["HOPLITA_GOOGLE_BASE"].rstrip("/") + "/mcp",
             os.environ["HOPLITA_GOOGLE_BASE"])


def product_url(p):
    return _BASE["url"] or f"https://{p}mcp.googleapis.com/mcp/v1"


def _get_json(url, timeout=15):
    import httpx
    r = httpx.get(url, timeout=timeout, follow_redirects=True)
    r.raise_for_status()
    return r.json()


def _prm_url(server_url):
    u = urlparse(server_url)
    return f"{u.scheme}://{u.netloc}/.well-known/oauth-protected-resource{u.path}"


_AS_META = {}


def _as_meta():
    iss = _BASE["issuer"].rstrip("/")
    if iss not in _AS_META:
        last = None
        for path in ("/.well-known/openid-configuration",
                     "/.well-known/oauth-authorization-server"):
            try:
                _AS_META[iss] = _get_json(iss + path)
                break
            except Exception as e:
                last = e
        else:
            raise RuntimeError(f"no authorization server metadata at {iss}: {last}")
    return _AS_META[iss]


def product_scopes(p):
    try:
        return list(_get_json(_prm_url(product_url(p))).get("scopes_supported") or [])
    except Exception:
        return []


def _jwt_claims(tok):
    try:
        part = tok.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:
        return {}


class Google:

    def __init__(self, load, save):
        self._load, self._save = load, save
        self._lock = threading.Lock()
        self._pending = {}

    def _get(self, key, default):
        try:
            v = self._load(key)
            return json.loads(v) if v else default
        except Exception:
            return default

    def client(self):
        c = self._get("google:client", {})
        return c if c.get("client_id") else None

    def set_client(self, client_id, client_secret):
        self._save("google:client", json.dumps(
            {"client_id": client_id.strip(), "client_secret": client_secret.strip()}))

    def accounts(self):
        return list(self._get("google:accounts", []))

    def _account(self, email):
        return self._get(f"google:account:{email}", {})

    def _put_account(self, email, rec):
        self._save(f"google:account:{email}", json.dumps(rec))

    def portable(self, email):
        rec = self._account(email)
        return {"refresh_token": rec.get("refresh_token", ""), "scopes": rec.get("scopes") or [],
                "client": rec.get("client") or self.client()}

    def take(self, email, rec):
        with self._lock:
            self._put_account(email, dict(rec, access_token="", expires_at=0))
        acc = self.accounts()
        if email not in acc:
            self._save("google:accounts", json.dumps(acc + [email]))

    def set_order(self, order):
        acc = self.accounts()
        new = [e for e in order if e in acc] + [e for e in acc if e not in order]
        if new == acc:
            return False
        self._save("google:accounts", json.dumps(new))
        return True

    def set_default(self, email):
        acc = self.accounts()
        if email in acc:
            acc.remove(email)
            self._save("google:accounts", json.dumps([email] + acc))

    def remove(self, email):
        acc = [a for a in self.accounts() if a != email]
        self._save("google:accounts", json.dumps(acc))
        self._save(f"google:account:{email}", "")

    def granted(self, email):
        return set(self._account(email).get("scopes") or [])

    def needs_consent(self, email, product):
        want = set(product_scopes(product))
        return bool(want) and not (want & self.granted(email))

    def sign_in_url(self, products):
        c = self.client()
        if not c:
            raise RuntimeError("no Google client: give its ID and secret first")
        meta = _as_meta()
        scopes = []
        for p in products:
            for s in product_scopes(p):
                if s not in scopes:
                    scopes.append(s)
        for s in ("openid", "email"):
            if s in (meta.get("scopes_supported") or []) and s not in scopes:
                scopes.append(s)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(24)
        self._pending[state] = (verifier, scopes)
        q = {"response_type": "code", "client_id": c["client_id"],
             "redirect_uri": _rm.REDIRECT_URI, "scope": " ".join(scopes),
             "state": state, "code_challenge": challenge,
             "code_challenge_method": "S256",
             "access_type": "offline", "prompt": "consent select_account"}
        return meta["authorization_endpoint"] + "?" + urlencode(q)

    def finish(self, url):
        import httpx
        got = _rm.code_from_url(url)
        if not got:
            raise RuntimeError("that address carries no sign-in code")
        code, state = got
        if state not in self._pending:
            raise RuntimeError("this sign-in was not started here (or was already used)")
        verifier, scopes = self._pending.pop(state)
        c, meta = self.client(), _as_meta()
        r = httpx.post(meta["token_endpoint"], timeout=30, data={
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": _rm.REDIRECT_URI, "code_verifier": verifier,
            "client_id": c["client_id"], "client_secret": c.get("client_secret", "")})
        if r.status_code != 200:
            raise RuntimeError(f"Google refused the code: {r.text[:200]}")
        tok = r.json()
        email = _jwt_claims(tok.get("id_token", "")).get("email")
        if not email and meta.get("userinfo_endpoint"):
            try:
                email = httpx.get(meta["userinfo_endpoint"], timeout=15, headers={
                    "Authorization": f"Bearer {tok['access_token']}"}).json().get("email")
            except Exception:
                email = None
        if not email:
            raise RuntimeError("signed in, but Google did not say which account")
        old = self._account(email)
        rec = {"access_token": tok["access_token"],
               "refresh_token": tok.get("refresh_token") or old.get("refresh_token", ""),
               "expires_at": time.time() + float(tok.get("expires_in") or 3600),
               "scopes": (tok.get("scope") or " ".join(scopes)).split(),
               "client": c}
        self._put_account(email, rec)
        acc = self.accounts()
        if email not in acc:
            self._save("google:accounts", json.dumps(acc + [email]))
        return email

    def token(self, email, force=False):
        import httpx
        with self._lock:
            rec = self._account(email)
            if not rec.get("access_token") and not rec.get("refresh_token"):
                raise RuntimeError(f"{email} is not signed in")
            if not force and rec.get("expires_at", 0) > time.time() + 60:
                return rec["access_token"]
            if not rec.get("refresh_token"):
                raise RuntimeError(f"{email} has to sign in again")
            c, meta = rec.get("client") or self.client(), _as_meta()
            r = httpx.post(meta["token_endpoint"], timeout=30, data={
                "grant_type": "refresh_token", "refresh_token": rec["refresh_token"],
                "client_id": c["client_id"], "client_secret": c.get("client_secret", "")})
            if r.status_code != 200:
                raise RuntimeError(f"{email} has to sign in again ({r.text[:120]})")
            tok = r.json()
            rec["access_token"] = tok["access_token"]
            rec["expires_at"] = time.time() + float(tok.get("expires_in") or 3600)
            if tok.get("refresh_token"):
                rec["refresh_token"] = tok["refresh_token"]
            self._put_account(email, rec)
            return rec["access_token"]

    def http_auth(self, email):
        return _bearer(self, email)


def _bearer(google, email):
    import asyncio
    import httpx

    class Bearer(httpx.Auth):
        async def async_auth_flow(self, request):
            tok = await asyncio.to_thread(google.token, email)
            request.headers["Authorization"] = f"Bearer {tok}"
            response = yield request
            if response.status_code == 401:
                tok = await asyncio.to_thread(google.token, email, True)
                request.headers["Authorization"] = f"Bearer {tok}"
                yield request
    return Bearer()


class Product:

    def __init__(self, google, name, accounts):
        self.g, self.name = google, name
        self.accounts = list(accounts)
        self.servers = {}
        self.tools = None
        self.state, self.error, self.transport = "connecting", "", "http"

    def start(self):
        threads = []
        for email in self.accounts:
            srv = _rm.RemoteServer(f"{self.name}:{email}", product_url(self.name),
                                   transports=("http",),
                                   http_auth=self.g.http_auth(email))
            self.servers[email] = srv
            th = threading.Thread(target=srv.start, daemon=True)
            th.start()
            threads.append(th)
        for th in threads:
            th.join(_rm.CONNECT_TIMEOUT + 5)
        up = [s for s in self.servers.values() if s.state == "connected"]
        if up:
            self.tools = up[0].tools
            self.state, self.error = "connected", ""
        else:
            self.state = "failed"
            self.error = "; ".join(f"{e}: {s.error or s.state}"
                                   for e, s in self.servers.items())
        return self.registry_tools()

    def account_states(self):
        return {e: {"state": s.state, "error": s.error} for e, s in self.servers.items()}

    def registry_tools(self):
        if not self.tools:
            return None
        if len(self.accounts) < 2:
            return self.tools
        out = []
        for t in self.tools:
            t = json.loads(json.dumps(t))
            sch = t.setdefault("inputSchema", {"type": "object"})
            sch.setdefault("properties", {})["account"] = {
                "type": "string", "enum": list(self.accounts),
                "description": "Which Google account: " + ", ".join(self.accounts)
                               + f". Left out: {self.accounts[0]}."}
            out.append(t)
        return out

    def call(self, tool, arguments, timeout=120):
        args = dict(arguments or {})
        email = args.pop("account", None) or (self.accounts[0] if self.accounts else None)
        srv = self.servers.get(email)
        if srv is None:
            return {"error": f"'{email}' is not a Google account signed in here "
                             f"(there are: {', '.join(self.accounts) or 'none'})"}
        return srv.call(tool, args, timeout=timeout)

    def close(self):
        for s in self.servers.values():
            s.close()
        self.state = "closed"

    def status(self):
        return {"state": self.state, "tools": len(self.tools or []), "error": self.error,
                "transport": "http", "accounts": self.account_states()}
