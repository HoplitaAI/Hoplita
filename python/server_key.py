import hmac
import os
import secrets
from urllib.parse import urlsplit

import hoplita_paths

FILE = "server.key"
HEADER = "X-Hoplita-Key"
_LOOP = ("127.0.0.1", "localhost", "::1")


def path():
    return os.path.join(hoplita_paths.hoplita_base(), FILE)


def read():
    try:
        with open(path(), encoding="ascii") as fh:
            return fh.read().strip()
    except (OSError, UnicodeDecodeError):
        return ""


def make():
    got = read()
    if got:
        return got
    tmp = f"{path()}.{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write(secrets.token_urlsafe(32))
    os.replace(tmp, path())
    return read()


def headers():
    return {HEADER: read()}


def good(key, sent):
    for name, value in sent:
        if name == b"x-hoplita-key":
            got = value
        elif name == b"authorization" and value[:7].lower() == b"bearer ":
            got = value[7:]
        else:
            continue
        if key and hmac.compare_digest(got.strip(), key.encode()):
            return True
    return False


def same(url, base):
    try:
        a, b = urlsplit(url), urlsplit(base)
        if (a.port or 80) != (b.port or 80):
            return False
    except ValueError:
        return False
    return a.hostname == b.hostname or (a.hostname in _LOOP and b.hostname in _LOOP)


class Door:

    def __init__(self, inner, key):
        self.inner, self.key = inner, key

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" or good(self.key, scope.get("headers") or ()):
            await self.inner(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        alive = scope.get("path") == "/health" and scope.get("method") == "GET"
        body = b'{"status": "ok"}' if alive else (
            b'{"error": "this server answers its own window and terminal only: the request brings no key. '
            b'It goes in the X-Hoplita-Key header; the key is in server.key, in the folder of the install."}')
        await send({"type": "http.response.start", "status": 200 if alive else 401,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


_base = [""]


def use(url):
    import requests
    first, _base[0] = not _base[0], url or ""
    if not first:
        return
    real = requests.adapters.HTTPAdapter.send

    def send(self, request, *a, **k):
        if same(request.url, _base[0]):
            request.headers[HEADER] = read()
        else:
            request.headers.pop(HEADER, None)
        return real(self, request, *a, **k)
    requests.adapters.HTTPAdapter.send = send


_views = []


def for_views(url):
    use(url)
    if _views:
        return
    from PyQt6.QtWebEngineCore import (QWebEngineProfile, QWebEngineUrlRequestInfo,
                                       QWebEngineUrlRequestInterceptor)

    class Interceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            if not same(info.requestUrl().toString(), _base[0]):
                return
            who = info.initiator()
            opened = (who.isEmpty() and bytes(info.requestMethod()) == b"GET" and info.resourceType()
                      == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame)
            if opened or (who.isValid() and who.scheme() in ("http", "https") and same(who.toString(), _base[0])):
                info.setHttpHeader(HEADER.encode(), read().encode())
    _views.append(Interceptor())
    QWebEngineProfile.defaultProfile().setUrlRequestInterceptor(_views[0])
