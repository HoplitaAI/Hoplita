#!/usr/bin/env python3


def place(s, end):
    who = s.get("who" if end == "w" else "other") or ""
    return who if who.startswith("far:") else s.get(end + "k") or who


def gather(story):
    into = {s["case"]: s["into"] for s in story if s["kind"] == "joined"}

    def root(c):
        for _hop in range(50):
            if c not in into:
                break
            c = into[c]
        return c
    by = {}
    for i, s in enumerate(story):
        if s["kind"] != "joined":
            by.setdefault(root(s.get("case") or f"line-{i}"), []).append(s)
    out = []
    for cid, steps in by.items():
        steps.sort(key=lambda s: (s.get("t") or 0, s["n"]))
        names, waiting = {}, {}
        for s in steps:
            for k, n in ((place(s, "w"), s.get("title")), (place(s, "o"), s.get("other_title"))):
                if k:
                    names.setdefault(k, n or "")
            if s["kind"] == "asked":
                waiting[s.get("ot") or s.get("other")] = True
            elif s["kind"] in ("answered", "failed"):
                waiting.pop(s.get("wt") or s["who"], None)
        first = steps[0]
        ends = [s for s in steps if s["kind"] in ("ended", "concluded")]
        mine = [s for s in ends if s.get("wk") and s.get("wk") == first.get("wk")]
        out.append({"id": cid, "steps": steps, "names": list(names.values()), "keys": list(names),
                    "title": next((s["why"] for s in steps if s.get("why")), "") or first.get("title") or "",
                    "t": steps[-1].get("t") or 0, "open": bool(waiting),
                    "end": None if waiting else (mine or ends or [None])[-1]})
    out.sort(key=lambda c: -c["t"])
    return out


def road_to(steps, step):
    keep, ask = {step["n"]}, [step]
    while ask:
        s = ask.pop()
        end = {s.get("wt") or s["who"], s.get("wk") or s["who"]}
        for p in steps:
            if p["n"] in keep or steps.index(p) >= steps.index(s):
                continue
            here = {p.get("ot"), p.get("ok"), p.get("other")} - {None, ""}
            if p["kind"] == "met":
                here |= {p.get("wt"), p.get("wk")} - {None, ""}
            if here & end:
                keep.add(p["n"])
                ask.append(p)
    return [s for s in steps if s["n"] in keep]


def finds(case, words):
    text = " ".join([case["title"], *case["names"], *(str(s.get(k) or "") for s in case["steps"]
                                                      for k in ("text", "why", "file", "doing"))]).lower()
    return all(w in text for w in words.lower().split())
