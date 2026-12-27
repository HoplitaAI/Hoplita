import base64
import html as _html
import io
import json
import os
import re
from urllib.parse import unquote

import hoplita_hands

PAGE_CHARS = 1_900_000
SMALL = 150_000
_SIZES = ((1440, 84), (1280, 78), (1024, 70), (800, 62), (560, 50))
_TALLEST = 16_000
_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
         ".webp": "image/webp", ".bmp": "image/bmp", ".svg": "image/svg+xml"}
_IMG = re.compile(r"""(<img\b[^>]*?\bsrc\s*=\s*)(["'])(.*?)\2""", re.I | re.S)
_ELSEWHERE = ("http://", "https://", "data:", "blob:", "//")


def _uri(mime, raw):
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


def _picture(path, room):
    ext = os.path.splitext(path)[1].lower()
    if not hoplita_hands.is_image_path(path):
        return "", "not a picture file"
    if not os.path.isabs(path):
        return "", "give its whole path"
    if not os.path.isfile(path):
        return "", "there is no such file"
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        return "", f"it could not be read ({type(e).__name__})"
    return smaller(raw, ext, room)


def smaller(raw, ext, room):
    try:
        if len(raw) * 4 // 3 + 40 <= room and (len(raw) <= SMALL or ext in (".svg", ".gif")):
            return _uri(_MIME.get(ext, "image/png"), raw), ""
        if ext == ".svg":
            return "", "too large"
        from PIL import Image
        img = Image.open(io.BytesIO(raw))
        img = img.convert("RGBA" if "A" in img.getbands() or "transparency" in img.info else "RGB")
        for width, quality in _SIZES:
            k = min(1, width / img.width, _TALLEST / img.height)
            one = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k)))) if k < 1 else img
            buf = io.BytesIO()
            one.save(buf, format="WEBP", quality=quality)
            uri = _uri("image/webp", buf.getvalue())
            if len(uri) <= room:
                return uri, ""
        return "", "too large"
    except Exception as e:
        return "", f"it could not be read ({type(e).__name__})"


def carry(page, files=True):
    page = str(page or "")
    names = []
    for m in _IMG.finditer(page):
        src = m.group(3).strip()
        if src and not src.lower().startswith(_ELSEWHERE) and src not in names:
            names.append(src)
    if not names:
        return page, 0, []
    left, got, lost = PAGE_CHARS - len(page), {}, []
    for i, src in enumerate(names):
        path = _html.unescape(src)
        path = os.path.expanduser(unquote(path[7:]) if path.lower().startswith("file://") else path)
        uses = sum(1 for m in _IMG.finditer(page) if m.group(3).strip() == src)
        uri, why = _picture(path, left // (len(names) - i) // uses) if files else ("", "files here are not for this session")
        if uri:
            got[src] = uri
            left -= len(uri) * uses
        else:
            lost.append(f"{src}: {why}")

    def one(m):
        uri = got.get(m.group(3).strip())
        return f"{m.group(1)}{m.group(2)}{uri}{m.group(2)}" if uri else m.group(0)
    return _IMG.sub(one, page), len(got), lost


def paint(emit, name, args, files=True):
    a = args or {}
    asked = str(a.get("html") or "")
    page, n, lost = carry(asked, files)
    emit({"event": "canvas", "html": page, "tool": name, "append": bool(a.get("append"))})
    out = {"rendered": True, "chars": len(asked), "appended": bool(a.get("append"))}
    if n:
        out["pictures"] = n
    if lost:
        out["not_shown"] = lost
    return json.dumps(out, ensure_ascii=False)


def showing(emit, files=True):
    def out(ev):
        emit(ev)
        if ev.get("event") != "tool_progress":
            return
        a = ev.get("args") or {}
        if ev.get("key") == "image.generated" and a.get("src"):
            src = a.get("path") or a["src"]
            fig = (f'<figure style="display:inline-block;margin:12px;max-width:46%;vertical-align:top">'
                   f'<img src="{_html.escape(str(src))}" style="max-width:100%;border-radius:8px;display:block">'
                   f'<figcaption style="font:12px sans-serif;margin-top:6px">{_html.escape(str(a.get("prompt") or ""))}'
                   f'</figcaption></figure>')
            paint(emit, "generate_image", {"html": fig, "append": True}, files)
        elif ev.get("key") == "office.view" and a.get("path"):
            try:
                with open(str(a["path"]), encoding="utf-8") as f:
                    page = f.read()
            except OSError:
                return
            paint(emit, "office_info", {"html": page}, files)
    return out
