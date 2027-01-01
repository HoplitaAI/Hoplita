import re

_TAG = re.compile(r"</?think>", re.I)
_FENCE = re.compile(r"^[ \t]*(```|~~~).*?(?:^[ \t]*\1|\Z)", re.S | re.M)
_INLINE = re.compile(r"`(?=\S)[^`\n]+(?<=\S)`")
_QUOTES = {"`": "`", '"': '"', "'": "'", "«": "»", "“": "”"}


def _marks(text):
    code = [m.span() for m in _FENCE.finditer(text)] + [m.span() for m in _INLINE.finditer(text)]
    out = []
    for m in _TAG.finditer(text):
        a, b = m.span()
        if any(x <= a and b <= y for x, y in code):
            continue
        if a and _QUOTES.get(text[a - 1]) == text[b:b + 1]:
            continue
        out.append((a, b, m.group(0)[1] == "/"))
    return out


def strip(text):
    text = text or ""
    while True:
        marks = _marks(text)
        if not marks:
            return text
        a, b, closes = marks[0]
        if closes:
            text = text[b:]
            continue
        end = next((m[1] for m in marks[1:] if m[2]), None)
        text = text[:a] + (text[end:] if end else "")


_LEADING = re.compile(r"\s*(?:<think>.*?)?</think>(?![ \t]+\S)", re.S | re.I)


def answer(content, separated):
    if not separated:
        return strip(content)
    m = _LEADING.match(content or "")
    return content[m.end():] if m else content or ""


def of(message):
    m = message or {}
    return answer(m.get("content") or "", bool(m.get("reasoning_content") or m.get("reasoning")))


def leaked(reasoning, content, talked_of=False):
    r, c = (reasoning or "").rstrip(), (content or "").lstrip()
    if not r or not c:
        return False
    last = r.rsplit("\n", 1)[-1]
    q = last[-1:]
    if q in _QUOTES and c[0] == _QUOTES[q] and not c.startswith("```") \
            and (last.count(q) % 2 == 1 or _QUOTES[q] != q):
        return True
    return talked_of and (c[0].islower() or c[0] in ")]}»”,.;:") and q not in ".!?…"


def named(*texts):
    return any("</think>" in x.lower() for x in texts if isinstance(x, str))
