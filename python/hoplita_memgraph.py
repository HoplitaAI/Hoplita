
import json
import re

GROUP_SEP = "/"
_MAX_DEPTH = 4
_MAX_LABEL = 60


def clean_group(path):
    if not isinstance(path, str):
        return ""
    parts = [p.strip()[:_MAX_LABEL] for p in path.split(GROUP_SEP)]
    return GROUP_SEP.join(p for p in parts if p)[:400] if parts else ""


def group_levels(path):
    parts = [p for p in (path or "").split(GROUP_SEP) if p]
    return [GROUP_SEP.join(parts[:i + 1]) for i in range(len(parts))]


def graph(facts):
    ids = {f.get("id") for f in facts}
    groups = {}
    nodes = []
    edges = []
    for f in facts:
        g = clean_group(f.get("group", ""))
        for lv in group_levels(g):
            parent = lv.rsplit(GROUP_SEP, 1)[0] if GROUP_SEP in lv else ""
            e = groups.setdefault(lv, {"id": lv, "label": lv.rsplit(GROUP_SEP, 1)[-1],
                                       "parent": parent, "count": 0})
            e["count"] += 1
        nodes.append({"id": f.get("id"), "text": f.get("text", ""), "group": g,
                      "tags": f.get("tags") or [], "life": f.get("life") or "",
                      "kind": f.get("kind") or ""})
        for ln in f.get("links") or []:
            to = (ln or {}).get("to")
            if to in ids and to != f.get("id"):
                edges.append({"from": f.get("id"), "to": to,
                              "label": str((ln or {}).get("label") or "")[:80]})
    return {"groups": sorted(groups.values(), key=lambda g: g["id"]),
            "nodes": nodes, "edges": edges}


def apply_op(facts, op):
    by_id = {f.get("id"): f for f in facts}
    kind = (op or {}).get("op")
    if kind == "move":
        f = by_id.get(op.get("id"))
        if f is None:
            return False, "no such fact"
        f["group"] = clean_group(op.get("group", ""))
        return True, ""
    if kind == "rename":
        old, new = clean_group(op.get("group", "")), clean_group(op.get("to", ""))
        if not old:
            return False, "no package named"
        if new == old:
            return False, ""
        if new.startswith(old + GROUP_SEP):
            return False, "a package cannot go inside itself"
        n = 0
        for f in facts:
            g = clean_group(f.get("group", ""))
            if g == old or g.startswith(old + GROUP_SEP):
                f["group"] = clean_group(new + g[len(old):])
                n += 1
        return n > 0, "" if n else "no such package"
    if kind == "unpack":
        old = clean_group(op.get("group", ""))
        if not old:
            return False, "no package named"
        up = old.rsplit(GROUP_SEP, 1)[0] if GROUP_SEP in old else ""
        n = 0
        for f in facts:
            g = clean_group(f.get("group", ""))
            if g == old or g.startswith(old + GROUP_SEP):
                f["group"] = clean_group(up + g[len(old):])
                n += 1
        return n > 0, "" if n else "no such package"
    if kind == "link":
        a, b = by_id.get(op.get("from")), by_id.get(op.get("to"))
        if a is None or b is None or a is b:
            return False, "a link joins two different facts"
        links = [ln for ln in (a.get("links") or []) if (ln or {}).get("to") != b.get("id")]
        links.append({"to": b.get("id"), "label": str(op.get("label") or "")[:80]})
        a["links"] = links
        return True, ""
    if kind == "unlink":
        a, b = by_id.get(op.get("from")), op.get("to")
        changed = False
        for x, y in ((a, b), (by_id.get(b), op.get("from"))):
            if x is None:
                continue
            keep = [ln for ln in (x.get("links") or []) if (ln or {}).get("to") != y]
            if len(keep) != len(x.get("links") or []):
                x["links"] = keep
                changed = True
        return changed, "" if changed else "no such link"
    if kind == "text":
        f = by_id.get(op.get("id"))
        text = str(op.get("text") or "").strip()
        if f is None or not text:
            return False, "a fact needs its sentence"
        f["text"] = text[:2000]
        return True, ""
    return False, f"unknown op {kind!r}"


def outline(facts):
    if not any(clean_group(f.get("group", "")) for f in facts):
        return None
    tree = {}
    loose = []
    for f in facts:
        g = clean_group(f.get("group", ""))
        if not g:
            loose.append(f)
            continue
        node = tree
        for part in g.split(GROUP_SEP):
            node = node.setdefault(part, {})
        node.setdefault("\0facts", []).append(f)

    lines = []

    def fact_line(f, depth):
        s = f"{'  ' * depth}• [{f.get('id')}] {(f.get('text') or '').strip()}"
        ls = [ln for ln in (f.get("links") or []) if (ln or {}).get("to")]
        if ls:
            s += " → " + ", ".join(
                (f"{ln['label']} [{ln['to']}]" if ln.get("label") else f"[{ln['to']}]")
                for ln in ls)
        return s

    def walk(node, depth):
        for f in node.get("\0facts", []):
            lines.append(fact_line(f, depth))
        for name in sorted(k for k in node if k != "\0facts"):
            lines.append(f"{'  ' * depth}{name}:")
            walk(node[name], depth + 1)

    walk(tree, 0)
    for f in loose:
        lines.append(fact_line(f, 0))
    return lines


def siblings(facts, hit_ids, limit=6):
    hit = set(hit_ids)
    pkgs = {clean_group(f.get("group", "")) for f in facts if f.get("id") in hit}
    pkgs.discard("")
    linked = set()
    for f in facts:
        if f.get("id") in hit:
            linked |= {(ln or {}).get("to") for ln in (f.get("links") or [])}
        elif any((ln or {}).get("to") in hit for ln in (f.get("links") or [])):
            linked.add(f.get("id"))
    out = [f for f in facts if f.get("id") not in hit
           and (clean_group(f.get("group", "")) in pkgs or f.get("id") in linked)]
    return out[:limit]



ORGANIZE_PROMPT = """You arrange a person's memory into PACKAGES, like folders.

You get facts, one per line: [id] sentence. Put each fact in one package,
named by what it is about, in the person's own language. A package may hold
sub-packages, at most three levels ("food/japanese"). Make few packages, each
with several facts; a fact that fits nothing stays loose (leave it out).
Keep packages that already exist (listed under EXISTING) when a fact fits one.

Also join facts that go together across packages with a LINK, with a few
words saying how (e.g. "same place", "replaces", "because of"). Only links
that a reader would want; none is fine.

Answer ONLY with JSON:
{"groups": {"package/sub": ["id", ...]}, "links": [["id", "id", "words"]]}"""


def organize_request(facts, existing_groups):
    lines = [f"[{f.get('id')}] {(f.get('text') or '').strip()[:300]}" for f in facts]
    ex = "\n".join(sorted(existing_groups)) or "(none)"
    return [{"role": "system", "content": ORGANIZE_PROMPT},
            {"role": "user", "content": f"EXISTING:\n{ex}\n\nFACTS:\n" + "\n".join(lines)}]


def parse_organize(text, known_ids):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return None
    out = {"groups": {}, "links": []}
    for path, ids in (data.get("groups") or {}).items():
        g = clean_group(str(path))
        if not g or not isinstance(ids, list):
            continue
        g = GROUP_SEP.join(g.split(GROUP_SEP)[:3])
        for i in ids:
            i = str(i).strip("[] ")
            if i in known_ids and i not in out["groups"]:
                out["groups"][i] = g
    for ln in data.get("links") or []:
        if isinstance(ln, (list, tuple)) and len(ln) >= 2:
            a, b = str(ln[0]).strip("[] "), str(ln[1]).strip("[] ")
            if a in known_ids and b in known_ids and a != b:
                out["links"].append((a, b, str(ln[2])[:80] if len(ln) > 2 else ""))
    return out
