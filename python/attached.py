import base64
import collections
import hashlib
import os
import sys
import tempfile
import threading

OFFICE = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MOST = 20 * 1024 * 1024
WHOLE = sys.maxsize
KEPT = 32

_lock = threading.Lock()
_texts = collections.OrderedDict()


def decode(raw):
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\0" in raw:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    odd = sum(1 for b in raw[:65536] if b < 32 and b not in (8, 9, 10, 12, 13, 27))
    return None if odd else raw.decode("cp1252", errors="replace")


def take(path):
    name = os.path.basename(path.rstrip("/\\"))
    if os.path.isdir(path):
        return None, "folder"
    try:
        size = os.path.getsize(path)
        if size > MOST:
            return None, "big"
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError:
        return None, "unread"
    ext = os.path.splitext(name)[1].lower()
    mime = PICTURES.get(ext) or OFFICE.get(ext) or ("application/pdf" if ext == ".pdf" else "")
    if not mime:
        if decode(raw) is None:
            return None, "kind"
        mime = "text/plain"
    return (name, base64.b64encode(raw).decode(), mime, len(raw)), ""


def _key(f):
    return hashlib.sha1((str(f[2]) + str(f[1])).encode()).hexdigest()


def documents(files):
    return [f for f in files or [] if not str(f[2]).startswith("image/")]


def ready(files):
    with _lock:
        return all(_key(f) in _texts for f in documents(files))


def text(f):
    k = _key(f)
    with _lock:
        if k in _texts:
            _texts.move_to_end(k)
            return _texts[k]
    got = _read(f)
    with _lock:
        _texts[k] = got
        while len(_texts) > KEPT:
            _texts.popitem(last=False)
    return got


def _read(f):
    name, b64, mime = f[0], f[1], str(f[2])
    try:
        raw = base64.b64decode(b64)
        if mime != "application/pdf" and mime not in OFFICE.values():
            return f"[{name}]\n{decode(raw) or raw.decode('utf-8', errors='replace')}"
        ext = ".pdf" if mime == "application/pdf" else next(e for e, m in OFFICE.items() if m == mime)
        fd, path = tempfile.mkstemp(suffix=ext)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
            if ext == ".pdf":
                import hoplita_pdf
                got, err = hoplita_pdf.plain_text(path, WHOLE)
                return f"[PDF: {name}]\n" + (got if not err else f"(could not extract text: {err})")
            import hoplita_office
            return f"[{name}]\n{hoplita_office.plain_text(path, WHOLE)}"
        finally:
            os.unlink(path)
    except Exception as e:
        return f"[{name}]\n(could not read: {e})"


def tokens(files):
    n = 0
    for f in documents(files):
        s = text(f)
        wide = 0 if s.isascii() else sum(1 for ch in s if ord(ch) >= 0x2E80)
        n += wide + (len(s) - wide) // 4
    return n


def content(msg, files):
    said = "\n\n".join([text(f) for f in documents(files)] + [msg])
    pics = [f for f in files if str(f[2]).startswith("image/")]
    if not pics:
        return said
    return [{"type": "text", "text": said}] + [
        {"type": "image_url", "image_url": {"url": f"data:{f[2]};base64,{f[1]}"}} for f in pics]


def line(msg, files):
    kb = sum(f[3] for f in files) / 1024
    return f"📎 {len(files)} file(s): {', '.join(f[0] for f in files)} ({kb:.0f}KB)" + (f"\n{msg}" if msg else "")
