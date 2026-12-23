import difflib
import os
import re
import threading
import time

SAYS = {"text", "entry", "password text", "label", "document text", "paragraph", "heading", "static",
        "table cell", "list item", "caption", "alert", "notification", "status bar", "tool tip", "image"}
ACTS = {"button", "push button", "link", "entry", "text", "check box", "radio button", "page tab", "menu item",
        "combo box", "toggle button", "list item", "slider", "spin button", "password text", "menu",
        "check menu item", "radio menu item", "tree item", "table cell", "switch"}
FIELDS = {"entry", "text", "password text", "combo box", "spin button", "slider"}


def element_lines(nodes, new_id):
    out, inside, above, controls = [], 0, [], []
    for n in nodes:
        name = " ".join((n["name"] or "").split())
        text = " ".join((n["text"] or "").replace("\ufffc", " ").split())
        label = name or text
        act = n["act"] and n["role"] in ACTS
        if not label and not (act and n["role"] in FIELDS):
            continue
        depth = n.get("depth", 0)
        while above and above[-1][0] >= depth:
            above.pop()
        if not act and (any(label in s for _d, s in above) or label in controls[-3:]):
            continue
        above.append((depth, label))
        controls.append(label if act else None)
        inside += bool(n.get("inside"))
        line = f'{new_id(n["obj"])} ' if act else ""
        line += (n["role"] + " " if act or n["role"] in ("heading", "alert", "notification") else "")
        line += f'"{label[:160]}"'
        v = n.get("value") or (text if act and name and n["role"] in FIELDS else "")
        if v:
            line += " = " + str(v)[:160]
        if n["marks"]:
            line += " [" + ",".join(n["marks"]) + "]"
        out.append(line)
    return out, inside


_ID = re.compile(r"^[et]\d+ ")


def changes(before, after):
    if not before or len(after) < 18:
        return None
    sm = difflib.SequenceMatcher(None, before, after, autojunk=False)
    if sm.ratio() < 0.6:
        return None
    out = []
    for tag, a0, a1, b0, b1 in sm.get_opcodes():
        if tag == "equal":
            continue
        out += ["- " + _ID.sub("", x) for x in before[a0:a1]] + ["+ " + x for x in after[b0:b1]]
    return out



class Spot:
    __slots__ = ("x", "y", "w", "h", "text")

    def __init__(self, x, y, w, h, text):
        self.x, self.y, self.w, self.h, self.text = x, y, w, h, text

    @property
    def centre(self):
        return int(self.x + self.w / 2), int(self.y + self.h / 2)


def same_place(a, b):
    x, y = b.centre
    return (a.x - 4 <= x <= a.x + a.w + 4 and a.y - 4 <= y <= a.y + a.h + 4
            and difflib.SequenceMatcher(None, a.text, b.text).ratio() > 0.7)


_READER = {"engine": None, "why": None}
_READER_LOCK = threading.Lock()


def reader():
    if _READER["why"] is None:
        import importlib.util as _u
        missing = [n for n in ("rapidocr", "onnxruntime", "cv2") if _u.find_spec(n) is None]
        _READER["why"] = ("the text reader is not installed (python install.py --desktop)" if missing else "")
    return ("" if _READER["why"] else "rapidocr"), _READER["why"]


def _engine():
    if _READER["engine"] is None:
        import logging
        from rapidocr import RapidOCR
        logging.getLogger("RapidOCR").setLevel(logging.ERROR)
        _READER["engine"] = RapidOCR(params={
            "Global.use_cls": False, "Global.log_level": "error", "Det.limit_type": "max", "Det.limit_side_len": 1280,
            "EngineConfig.onnxruntime.intra_op_num_threads": min(4, os.cpu_count() or 2)})
    return _READER["engine"]


def _read(im, ox, oy):
    import numpy as np
    with _READER_LOCK:
        r = _engine()(np.asarray(im.convert("RGB"))[:, :, ::-1])
    out = []
    for text, box in zip(r.txts or (), r.boxes if r.boxes is not None else ()):
        xs, ys = [float(p[0]) for p in box], [float(p[1]) for p in box]
        if text.strip():
            out.append(Spot(ox + min(xs), oy + min(ys), max(xs) - min(xs), max(ys) - min(ys), text.strip()))
    return out


def read_picture(im, ox=0, oy=0, last=None):
    name, why = reader()
    if not name:
        raise RuntimeError(why)
    if last and last[0].size == im.size and last[2] == (ox, oy):
        from PIL import ImageChops
        box = ImageChops.difference(im.convert("L"), last[0].convert("L")).point(lambda v: 255 if v > 12 else 0).getbbox()
        if box is None:
            return list(last[1])
        x0, y0 = max(0, box[0] - 40), max(0, box[1] - 24)
        x1, y1 = min(im.width, box[2] + 40), min(im.height, box[3] + 24)
        cut = [s for s in last[1] if s.x - ox < x1 and s.x - ox + s.w > x0 and s.y - oy < y1 and s.y - oy + s.h > y0]
        for s in cut:
            x0, y0 = min(x0, int(s.x - ox) - 4), min(y0, int(s.y - oy) - 4)
            x1, y1 = max(x1, int(s.x - ox + s.w) + 4), max(y1, int(s.y - oy + s.h) + 4)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1)
        if (x1 - x0) * (y1 - y0) < 0.5 * im.width * im.height:
            inside = lambda s: (s.x - ox + s.w / 2 > x0 and s.x - ox + s.w / 2 < x1
                                and s.y - oy + s.h / 2 > y0 and s.y - oy + s.h / 2 < y1)
            return [s for s in last[1] if not inside(s)] + _read(im.crop((x0, y0, x1, y1)), ox + x0, oy + y0)
    return _read(im, ox, oy)


def spot_lines(spots, new_id, shown):
    rows = []
    for s in sorted(spots, key=lambda s: s.y + s.h / 2):
        mid = s.y + s.h / 2
        if rows and abs(mid - rows[-1][0]) <= max(5, 0.5 * s.h):
            rows[-1][1].append(s)
        else:
            rows.append((mid, [s]))
    out = []
    for _m, row in rows:
        out.append("   ".join('%s (%d,%d) "%s"' % ((new_id(s),) + shown(*s.centre) + (s.text[:120],))
                              for s in sorted(row, key=lambda s: s.x)))
    return out



def moved(a, b):
    from PIL import ImageChops
    a, b = a.convert("L").resize((160, 90)), b.convert("L").resize((160, 90))
    h = ImageChops.difference(a, b).histogram()
    return round(100.0 * sum(h[20:]) / (160 * 90), 1)


def moving(ims):
    from PIL import ImageChops
    w, h = ims[0].size
    k = max(1, w // 480)
    small = [i.convert("L").resize((w // k, h // k)) for i in ims]
    acc = None
    for a, b in zip(small, small[1:]):
        d = ImageChops.difference(a, b).point(lambda v: 255 if v > 24 else 0)
        acc = d if acc is None else ImageChops.lighter(acc, d)
    box = acc.getbbox() if acc else None
    if not box:
        return None
    mx, my = (box[2] - box[0]) // 6 + 12, (box[3] - box[1]) // 6 + 12
    x0, y0 = max(0, box[0] - mx) * k, max(0, box[1] - my) * k
    x1, y1 = min(w, (box[2] + mx) * k), min(h, (box[3] + my) * k)
    return (x0, y0, x1, y1) if (x1 - x0) * (y1 - y0) < 0.7 * w * h else None


def sheet(frames, width=1600):
    from PIL import Image, ImageDraw, ImageFont
    n = len(frames)
    w0, h0 = frames[0][1].size
    cols = min(range(1, min(n, 5) + 1), key=lambda c: abs((c * w0) / (-(-n // c) * h0) - 1.6))
    tw = (width - 6 * (cols + 1)) // cols
    th = max(1, int(h0 * tw / w0))
    rows = -(-n // cols)
    out = Image.new("RGB", (width, rows * (th + 24) + 6), (12, 14, 18))
    d = ImageDraw.Draw(out)
    try:
        font = ImageFont.load_default(15)
    except TypeError:
        font = ImageFont.load_default()
    for i, (t, im) in enumerate(frames):
        x, y = 6 + (i % cols) * (tw + 6), (i // cols) * (th + 24)
        d.text((x + 2, y + 4), f"{i + 1}   {t:.2f} s", fill=(235, 240, 250), font=font)
        out.paste(im.resize((tw, th), 1), (x, y + 24))
    return out, (tw, th)


def steady(capture, limit=2.5, gap=0.12):
    t0, last = time.time(), capture()
    calm = 0
    while time.time() - t0 < limit:
        time.sleep(gap)
        now = capture()
        calm = calm + 1 if moved(last, now) < 0.4 else 0
        last = now
        if calm >= 2:
            break
    return last
