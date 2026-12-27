import base64
import hashlib
import os
import re

import canvas_carry

MOST = 8
CHARS = 1_000_000
_DATA = re.compile(r"data:image/(png|jpeg|gif|webp);base64,([A-Za-z0-9+/=\s]+)\Z")
_KEPT = re.compile(r"[0-9a-f]{24}\.(?:png|jpg|gif|webp)\Z")
_EXT = {"png": ".png", "jpeg": ".jpg", "gif": ".gif", "webp": ".webp"}


def _folder():
    from hoplita_paths import hoplita_base
    d = os.path.join(hoplita_base(), "attachments")
    os.makedirs(d, exist_ok=True)
    return d


def fit(pictures):
    out, why, left = [], [], CHARS
    pictures = list(pictures or [])
    for i, uri in enumerate(pictures):
        m = _DATA.match(str(uri or ""))
        if not m or i >= MOST:
            why.append("not a picture" if not m else f"{MOST} at most in one message")
            continue
        got, bad = canvas_carry.smaller(base64.b64decode(m.group(2)), _EXT[m.group(1)],
                                        left // (min(len(pictures), MOST) - i))
        if got:
            out.append(got)
            left -= len(got)
        else:
            why.append(bad)
    return out, why


def keep(pictures):
    out = []
    for uri in (pictures if isinstance(pictures, list) else [])[:MOST]:
        m = _DATA.match(uri) if isinstance(uri, str) and len(uri) <= CHARS + 100 else None
        if not m:
            continue
        raw = base64.b64decode(m.group(2))
        path = os.path.join(_folder(), hashlib.sha256(raw).hexdigest()[:24] + _EXT[m.group(1)])
        if not os.path.exists(path):
            with open(path, "wb") as f:
                f.write(raw)
        out.append(path)
    return out


def named(message, paths):
    return message if not paths else (
        f"{message}\n\n[{len(paths)} picture(s) came with this message, in order, kept here as: "
        + ", ".join(paths) + "]").strip()


def content(message, paths):
    if not paths:
        return message
    return [{"type": "text", "text": named(message, paths)}] + [
        {"type": "image_url", "image_url": {"url": "file://" + p}} for p in paths]


def filled(messages):
    out = []
    for m in messages or []:
        c = m.get("content") if isinstance(m, dict) else None
        if not isinstance(c, list):
            out.append(m)
            continue
        parts = []
        for p in c:
            url = str(((p or {}).get("image_url") or {}).get("url") or "") if isinstance(p, dict) else ""
            if not url.startswith("file:"):
                parts.append(p)
                continue
            name = os.path.basename(url)
            try:
                if not _KEPT.match(name):
                    raise OSError
                with open(os.path.join(_folder(), name), "rb") as f:
                    raw = f.read()
                mime = {"jpg": "jpeg"}.get(name[25:], name[25:])
                parts.append({"type": "image_url", "image_url": {
                    "url": f"data:image/{mime};base64,{base64.b64encode(raw).decode()}"}})
            except OSError:
                parts.append({"type": "text", "text": "[a picture that is no longer here]"})
        out.append(dict(m, content=parts))
    return out
