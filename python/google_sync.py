#!/usr/bin/env python3
import json
import threading
from datetime import datetime

STORE = "google_sign_ins"
SEEN = "google:synced"
_LOCK = threading.Lock()


def _same(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def reconcile(sql, google, products, set_products):
    with _LOCK:
        rows = {r["id"]: r for r in sql.load(STORE) if r.get("id")}
        seen = json.loads(sql.meta_get(SEEN) or "{}")
        now, changed = {}, False

        def content(rid):
            return rows[rid].get("payload") or {}

        def write(rid, payload):
            rev = int(rows.get(rid, {}).get("rev") or 0) + 1
            sql.upsert(STORE, rid, {"id": rid, "rev": rev, "payload": payload,
                                    "updated_at": datetime.now().isoformat()})

        mine = {f"account:{e}": google.portable(e) for e in google.accounts()}
        for rid in sorted(set(rows) | set(mine)):
            if rid == "client":
                continue
            email, here = rid.split(":", 1)[1], mine.get(rid)
            if rid not in rows:
                if rid in seen:
                    google.remove(email)
                    changed = True
                else:
                    write(rid, here)
                    now[rid] = here
            elif not _same(seen.get(rid), content(rid)):
                now[rid] = content(rid)
                if not _same(here, now[rid]):
                    google.take(email, now[rid])
                    changed = True
            elif here is None:
                sql.delete(STORE, rid)
            else:
                now[rid] = here
                if not _same(here, content(rid)):
                    write(rid, here)

        if "client" in rows and not _same(seen.get("client"), content("client")):
            c = content("client")
            if not _same(google.client(), c.get("client")):
                google.set_client(c["client"]["client_id"], c["client"]["client_secret"])
                changed = True
            if google.set_order(c.get("order") or []):
                changed = True
            if not _same(products(), c.get("products") or []):
                set_products(c.get("products") or [])
                changed = True
            now["client"] = c
        elif google.client():
            now["client"] = {"client": google.client(), "products": products(),
                             "order": google.accounts()}
            if "client" not in rows or not _same(now["client"], content("client")):
                write("client", now["client"])
        sql.meta_set(SEEN, json.dumps(now))
        return changed
