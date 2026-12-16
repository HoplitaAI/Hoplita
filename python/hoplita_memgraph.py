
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


def graph(facts, pasts=None):
    pasts = pasts or {}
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
                      "kind": f.get("kind") or "",
                      "past": pasts.get(f.get("id")) or []})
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
    by_id = {f.get("id"): f for f in facts}
    out, seen = [], set(hit)

    def take(f):
        if f is not None and f.get("id") not in seen:
            seen.add(f.get("id"))
            out.append(f)

    for h in hit_ids:
        me = by_id.get(h)
        if me is None:
            continue
        for ln in me.get("links") or []:
            take(by_id.get((ln or {}).get("to")))
        for f in facts:
            if any((ln or {}).get("to") == h for ln in (f.get("links") or [])):
                take(f)
        g = clean_group(me.get("group", ""))
        if g:
            for f in facts:
                if clean_group(f.get("group", "")) == g:
                    take(f)
        if len(out) >= limit:
            break
    return out[:limit]


def package_names(facts):
    seen = {}
    for f in facts:
        for lv in group_levels(clean_group(f.get("group", ""))):
            seen.setdefault(lv, {"id": lv, "text": lv.rsplit(GROUP_SEP, 1)[-1]})
    return list(seen.values())


def inside(facts, path):
    return [f for f in facts
            if clean_group(f.get("group", "")) == path
            or clean_group(f.get("group", "")).startswith(path + GROUP_SEP)]


def inherit(facts, old_id, new_id):
    by_id = {f.get("id"): f for f in facts}
    old, new = by_id.get(old_id), by_id.get(new_id)
    if old is None or new is None or old is new:
        return []
    before = {}

    def keep(f):
        before.setdefault(f.get("id"), dict(f, links=[dict(x) for x in (f.get("links") or [])]))

    if clean_group(old.get("group", "")) and not clean_group(new.get("group", "")):
        keep(new)
        new["group"] = clean_group(old.get("group", ""))
    mine = {(ln or {}).get("to") for ln in (new.get("links") or [])}
    for ln in old.get("links") or []:
        to = (ln or {}).get("to")
        if to and to != new_id and to not in mine:
            keep(new)
            new["links"] = list(new.get("links") or []) + [dict(ln)]
            mine.add(to)
    for f in facts:
        if f is old or f is new:
            continue
        ls = f.get("links") or []
        if not any((ln or {}).get("to") == old_id for ln in ls):
            continue
        keep(f)
        has, out = any((ln or {}).get("to") == new_id for ln in ls), []
        for ln in ls:
            if (ln or {}).get("to") != old_id:
                out.append(ln)
            elif not has:
                out.append(dict(ln, to=new_id))
                has = True
        f["links"] = out
    return list(before.values())


REVIEW_PROMPT = """Facts in a person's memory just changed. Other facts were filed with them:
in the same package, or joined to them by a link. Decide what the changes do
to each of those.

You get the CHANGES (what each fact SAID and what it says NOW, or that it is
no longer on record), what is NEW ON RECORD since, and the facts FILED WITH
the changed ones, one per line: [id] (package) sentence.

One verdict for each fact under FILED WITH, and only for those:
  stands   as true as before: the changes do not touch it.
  retire   it was only true, or only made sense, because of what a changed
           fact SAID.
  rewrite  it is still true, but its sentence states what a changed fact SAID
           as if it still held. Give the sentence as it is true now, with no
           word about the change or about how things were.

A fact about another matter that only shares the package stands. Judge only
what follows from the changes themselves; what does not clearly follow,
stands. Write the reason first and then the verdict that reason gives.

Answer ONLY with JSON, one entry for every fact under FILED WITH:
{"verdicts": [{"id": "...", "why": "...", "action": "stands|retire|rewrite", "text": "..."}]}"""


def review_request(changes, new, facts):
    said = "\n".join(f"- SAID: {(c.get('was') or '').strip()}\n"
                     f"  NOW: {(c.get('now') or '').strip() or '(no longer on record)'}"
                     for c in changes)
    fresh = "\n".join(f"- {t.strip()[:300]}" for t in new) or "(nothing)"
    lines = [f"[{f.get('id')}] ({clean_group(f.get('group', '')) or '-'}) "
             f"{(f.get('text') or '').strip()[:300]}" for f in facts]
    return [{"role": "system", "content": REVIEW_PROMPT},
            {"role": "user", "content": f"CHANGES:\n{said}\n\nNEW ON RECORD:\n{fresh}\n\n"
                                        "FILED WITH:\n" + "\n".join(lines)}]


def parse_review(data, known_ids):
    if isinstance(data, str):
        m = re.search(r"\{.*\}", data, re.S)
        try:
            data = json.loads(m.group(0)) if m else None
        except ValueError:
            data = None
    if not isinstance(data, dict) or not isinstance(data.get("verdicts"), list):
        return None
    out, seen = [], set()
    for v in data["verdicts"]:
        if not isinstance(v, dict):
            continue
        i = str(v.get("id") or "").strip("[] ")
        action = str(v.get("action") or "").strip().lower()
        if i not in known_ids or i in seen or action not in ("retire", "rewrite"):
            continue
        text = str(v.get("text") or "").strip()
        if action == "rewrite" and len(text) < 5:
            continue
        seen.add(i)
        out.append({"id": i, "action": action, "text": text[:2000],
                    "why": str(v.get("why") or "")[:200]})
    return out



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
