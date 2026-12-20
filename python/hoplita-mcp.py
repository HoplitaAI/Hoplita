#!/usr/bin/env python3

import os, sys, json, time, platform, subprocess, base64, re, hashlib, getpass, uuid
import stat

for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass

from collections import OrderedDict
import asyncio
import hoplita_memgraph as _mg
import threading
import configparser
import shutil
import hmac
import mimetypes
from datetime import datetime, timedelta

import requests
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend
import fed_tools
import hoplita_background
import hoplita_children
import hoplita_kill
from hoplita_search import (rank_by_words, _norm_words,
                            _SEARCH_STOPS)
from hoplita_prompts import (_BROWSE_SYSTEM_HINTS, _CURATE_PROMPT,
                             _FACT_DEDUP_PROMPT, _LESSON_MERGE_PROMPT,
                             _PICK_SKILL_PROMPT, _PICK_SKILLS_PART,
                             _PICK_LESSONS_PART, _PICK_ANSWER, _PRUNE_PROMPT,
                             _FACT_GATE_PROMPT)

IS_WINDOWS = platform.system() == "Windows"


def hoplita_base():
    import hoplita_paths
    return hoplita_paths.hoplita_base()


def config_path():
    import hoplita_paths
    return hoplita_paths.config_path()


def load_config():
    import hoplita_llmcfg
    p = config_path()
    cfg, problem = hoplita_llmcfg.read_config(p, restore=False)
    if os.path.exists(p):
        print(f"[MCP] Config: {p}")
        if problem:
            print(f"[MCP] ⚠ config.ini is not well formed ({problem})", file=sys.stderr)
    else:
        print(f"[MCP] ⚠ Config not found: {p}")
    return _tolerant(cfg)


def _tolerant(cfg):
    import hoplita_llmcfg
    return hoplita_llmcfg.tolerant(cfg)


_HTTP_LOCAL = threading.local()


def _user_agent():
    try:
        import hoplita_version as _hv
        return f"HOPLITA/{_hv.GENERATION} (build {_hv.BUILD})"
    except Exception:
        return "HOPLITA"


def _http():
    s = getattr(_HTTP_LOCAL, "session", None)
    if s is None:
        s = requests.Session()
        s.headers["User-Agent"] = _user_agent()
        adapter = requests.adapters.HTTPAdapter(pool_connections=4,
                                                pool_maxsize=8, max_retries=0)
        s.mount("http://", adapter)
        s.mount("https://", adapter)
        _HTTP_LOCAL.session = s
    return s


def _council_others(ep=None):
    url, _key, mdl = _orch_base_endpoint(OrchestrationCtx(endpoint=ep or {}))
    me = (str(url or "").rstrip("/"), str(mdl or ""))
    return {n: m for n, m in _council_pool().items()
            if (str(m.get("base_url") or "").rstrip("/"),
                str(m.get("model") or "")) != me}


def _council_available(is_blocked=None, allowed=None, ep=None):
    if "call_council" not in TOOLS or not _council_others(ep):
        return False
    if is_blocked is not None and is_blocked("call_council"):
        return False
    return allowed is None or "call_council" in allowed


def _build_escalator(current_ep):
    if not CONFIG or not CONFIG.getboolean("CHAT", "escalate_on_stall",
                                           fallback=True):
        return None
    pool = _model_pool()
    if not pool:
        return None
    want = (CONFIG.get("CHAT", "escalate_model", fallback="") or "").strip()
    cur_model = (current_ep or {}).get("model", "")

    def _pick():
        if want and want.lower() not in ("auto", "router"):
            return pool.get(want)
        try:
            names = [n for n, m in pool.items() if m.get("model") != cur_model]
            if not names:
                return None
            if len(names) == 1:
                return pool[names[0]]
            desc = "\n".join(f"- {n}: {pool[n].get('profile', '')[:200]}"
                              for n in names)
            ans = _llm_call_json(
                "A task has DEFEATED the current model: it kept trying the "
                "same paths with no new data. Pick the ONE model from this "
                "list most likely to succeed where it failed. Answer only "
                f"{{\"model\": \"<name>\"}}.\n\n{desc}",
                max_tokens=40)
            pick = str((ans or {}).get("model", "")).strip()
            return pool.get(pick) or pool[names[0]]
        except Exception:
            return None

    def _escalate():
        m = _pick()
        if not m or m.get("model") == cur_model:
            return None
        label = m.get("model") or "?"

        def _chat(messages, tools):
            return _llm_chat_with_tools(
                messages, tools, base_url=m.get("base_url"),
                api_key=m.get("api_key"), model=m.get("model"))

        return _chat, label

    return _escalate


def _merge_extra_body(payload, base_url, model):
    try:
        import hoplita_llmcfg
        return hoplita_llmcfg.merge_extra_body(
            CONFIG, payload, base_url, model,
            warn=lambda m: print(f"[CONFIG] {m}", flush=True))
    except Exception as e:
        print(f"[CONFIG] extra_body ignored: {e}", flush=True)
        return payload


def _base_alias():
    if CONFIG and CONFIG.has_section("MODELS"):
        return (CONFIG.get("MODELS", "base", fallback="") or "").strip()
    return ""


def _machine_facts():
    sysname = platform.system() or "?"
    if sysname == "Windows":
        rel = platform.release()
        os_name, shell = f"Windows {rel}".strip(), "PowerShell / cmd.exe"
    elif sysname == "Darwin":
        os_name, shell = f"macOS {platform.mac_ver()[0]}".strip(), os.environ.get("SHELL", "/bin/zsh")
    else:
        os_name = sysname
        try:
            with open("/etc/os-release", encoding="utf-8") as fh:
                _kv = dict(l.rstrip("\n").split("=", 1) for l in fh if "=" in l)
            os_name = (_kv.get("PRETTY_NAME", "") or sysname).strip('"')
        except Exception:
            pass
        shell = os.environ.get("SHELL", "/bin/sh")
    return {"os": os_name, "arch": platform.machine() or "?", "shell": shell,
            "home": os.path.expanduser("~"), "sep": os.sep}


def _resolve_endpoint(section):
    import hoplita_llmcfg
    return hoplita_llmcfg.resolve_endpoint(CONFIG, section)



class ContextOverflow(Exception):
    overflow = True

    def __init__(self, prompt, reply, window):
        super().__init__(f"the prompt ({prompt} tokens) and the reply ({reply}) do not fit "
                         f"this model's window ({window})")
        self.prompt, self.reply, self.window = int(prompt), int(reply), int(window)


_OVERFLOW_PATTERNS = (
    (re.compile(r"prompt has (\d+) tokens and requests (\d+) reply tokens.*?context window is (\d+)", re.S), (0, 1, 2)),
    (re.compile(r"maximum context length is (\d+) tokens.*?\((\d+) in the messages, (\d+) in the completion\)", re.S), (1, 2, 0)),
)


def _context_overflow_of(text):
    for rx, order in _OVERFLOW_PATTERNS:
        m = rx.search(text or "")
        if m:
            g = [int(x) for x in m.groups()]
            return g[order[0]], g[order[1]], g[order[2]]
    return None


_REPLY_FLOOR = 8192


def _reply_that_fits(prompt, reply, window, margin=256):
    room = int(window) - int(prompt) - margin
    if room >= min(int(reply), _REPLY_FLOOR):
        return min(int(reply), room)
    return None


class VaultPasswordError(Exception):
    pass


try:
    import hoplita_storage
except Exception:
    hoplita_storage = None

_MCP_STARTED = datetime.now().isoformat(timespec="seconds")

_SQL = None
_SQL_FAILED = False


def _whiteboards_key():
    return getattr(_SQL, "key_hex", None) if _SQL is not None else None


try:
    import wb_store as _wb_store_mod
    _wb_store_mod.set_key_provider(_whiteboards_key)
except Exception as _e:
    _wb_store_mod = None
    print(f"[WB] whiteboard store unavailable: {_e}", file=sys.stderr)

try:
    import hoplita_autoresearch as _ar_mod
    _ar_mod.set_key_provider(_whiteboards_key)
except Exception as _e:
    _ar_mod = None
    print(f"[AR] autoresearch store unavailable: {_e}", file=sys.stderr)


def _get_sql(password=None):
    global _SQL, _SQL_FAILED
    if _SQL is not None or _SQL_FAILED:
        return _SQL
    if password is None:
        return None
    if hoplita_storage is None or not hoplita_storage.backend_available():
        _SQL_FAILED = True
        print("[SQL] ✗ sqlcipher3 not installed (REQUIRED). "
              "Install with: pip install sqlcipher3-wheels")
        return None
    try:
        _SQL = hoplita_storage.SqlStore(
            os.path.join(hoplita_base(), "hoplita.db"), password)
        hoplita_storage.set_tombstone_stores(fed_tools._SYNC_STORES)
        print(f"[SQL] ✓ SQLCipher store open: {_SQL.db_path}")
    except hoplita_storage.BadKeyError as e:
        raise VaultPasswordError("SQL") from e
    except Exception as e:
        _SQL_FAILED = True
        print(f"[SQL] ✗ Could not open SQLCipher store: {e}")
    return _SQL


class EncryptedStorageManager:
    SALT_SIZE = 32
    NONCE_SIZE = 12
    KEY_SIZE = 32
    VERSION = 1
    PBKDF2_ITERATIONS = 600_000

    DEFAULT_FILENAME = ""
    DEFAULT_DATA: dict = {}
    LOG_LABEL = ""
    SQL_LABEL = ""

    def __init__(self, json_path=None):
        if json_path is None:
            base = hoplita_base()
            os.makedirs(base, exist_ok=True)
            json_path = os.path.join(base, self.DEFAULT_FILENAME)
        self.json_path = json_path
        self.data = json.loads(json.dumps(self.DEFAULT_DATA))
        self._data_loaded = False
        self._password = None
        self._sql_shadow = None

    def _derive_key(self, salt):
        if not self._password:
            raise Exception("Password no inicializada")
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=self.KEY_SIZE,
                         salt=salt, iterations=self.PBKDF2_ITERATIONS,
                         backend=default_backend())
        return kdf.derive(self._password.encode("utf-8"))

    def set_password(self, password):
        self._password = password
        if not self._data_loaded:
            self.load_data()
            self._data_loaded = True

    def _decrypt_blob(self, encrypted_json):
        if encrypted_json.get("version") != self.VERSION:
            raise Exception(f"Unsupported version: {encrypted_json.get('version')}")
        salt = base64.b64decode(encrypted_json["salt"])
        key = self._derive_key(salt)
        blob = base64.b64decode(encrypted_json["encrypted_data"])
        nonce, ciphertext = blob[:self.NONCE_SIZE], blob[self.NONCE_SIZE:]
        return json.loads(AESGCM(key).decrypt(nonce, ciphertext, None).decode("utf-8"))

    def _encrypt_blob(self, data_obj):
        salt = os.urandom(self.SALT_SIZE)
        key = self._derive_key(salt)
        plaintext = json.dumps(data_obj, ensure_ascii=False, indent=2).encode("utf-8")
        nonce = os.urandom(self.NONCE_SIZE)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, None)
        return {
            "version": self.VERSION,
            "salt": base64.b64encode(salt).decode("utf-8"),
            "encrypted_data": base64.b64encode(nonce + ciphertext).decode("utf-8"),
        }


    def _sql_blob_keys(self):
        consumed = getattr(self, "SQL_ROW_KEYS", None) or self.SQL_STORES
        return {k: v for k, v in self.data.items() if k not in consumed}

    @staticmethod
    def _sql_sort_key(item):
        return str(item.get("created_at") or item.get("id")
                   or item.get("date") or item.get("site") or "")

    def _sql_rows(self):
        return {s: {self._sql_key(it): it for it in self.data.get(s, [])}
                for s in self.SQL_STORES}

    def _sql_rebuild(self, rows_by_store, blob):
        data = json.loads(json.dumps(self.DEFAULT_DATA))
        data.update(blob)
        for s in self.SQL_STORES:
            data[s] = sorted(rows_by_store.get(s, {}).values(),
                             key=self._sql_sort_key)
        return data

    def load_data(self):
        if not self.SQL_LABEL:
            self._legacy_load_json()
            return
        sql = _get_sql(self._password)
        if sql is None:
            raise RuntimeError(
                f"{self.LOG_LABEL}: SQLCipher backend not available — it is "
                f"required. Install it with: pip install sqlcipher3-wheels")
        if sql.meta_get("init:" + self.SQL_LABEL):
            rows_by_store = {s: {} for s in self.SQL_STORES}
            for s in self.SQL_STORES:
                for p in sql.load(s):
                    rows_by_store[s][self._sql_key(p)] = p
            blob_rows = sql.load(self.SQL_LABEL + "__blob")
            blob = blob_rows[0] if blob_rows else {}
            self.data = self._sql_rebuild(rows_by_store, blob)
            self._sql_shadow = self._sql_serialize()
            n = sum(len(v) for v in rows_by_store.values())
            print(f"[OK] {self.LOG_LABEL} loaded from SQLCipher ({n} rows)")
            return
        self._sql_shadow = {}
        self.save_data()
        sql.meta_set("init:" + self.SQL_LABEL, datetime.now().isoformat())
        print(f"[OK] {self.LOG_LABEL}: fresh SQLCipher store initialized")

    def _sql_serialize(self):
        out = {}
        for store, keyed in self._sql_rows().items():
            out[store] = {k: json.dumps(p, ensure_ascii=False, sort_keys=True)
                          for k, p in keyed.items()}
        blob = self._sql_blob_keys()
        out[self.SQL_LABEL + "__blob"] = {
            "blob": json.dumps(blob, ensure_ascii=False, sort_keys=True)}
        return out

    def _sql_key(self, payload):
        return (payload.get("uuid") or payload.get("id")
                or str(payload.get("site", "")).lower())

    def _legacy_load_json(self):
        enc_path = self.json_path + ".encrypted"
        if os.path.exists(enc_path):
            try:
                with open(enc_path, "r", encoding="utf-8") as f:
                    self.data = self._decrypt_blob(json.load(f))
                print(f"[OK] {self.LOG_LABEL} decrypted")
            except Exception as e:
                raise VaultPasswordError(self.LOG_LABEL) from e
            return
        try:
            if os.path.exists(self.json_path):
                print(f"[WARN] {self.LOG_LABEL}: using plain JSON {self.json_path}")
                with open(self.json_path, "r", encoding="utf-8") as f:
                    self.data = json.load(f)
            else:
                self.save_data()
                print(f"[OK] {self.LOG_LABEL}: created {self.json_path}.encrypted")
        except Exception as e:
            print(f"[ERR] Loading {self.LOG_LABEL}: {e}")
            self.data = json.loads(json.dumps(self.DEFAULT_DATA))

    BACKUP_KEEP = 30

    def _backup_before_save(self, path):
        try:
            if not os.path.exists(path):
                return
            bdir = os.path.join(os.path.dirname(path), "backups")
            os.makedirs(bdir, exist_ok=True)
            base = os.path.basename(path)
            mine = sorted(f for f in os.listdir(bdir) if f.startswith(base + "."))
            if mine:
                newest = os.path.getmtime(os.path.join(bdir, mine[-1]))
                import time as _t
                if _t.time() - newest < 600:
                    return
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            import shutil
            shutil.copy2(path, os.path.join(bdir, f"{base}.{stamp}"))
            mine = sorted(f for f in os.listdir(bdir) if f.startswith(base + "."))
            for old_f in mine[:-self.BACKUP_KEEP]:
                os.remove(os.path.join(bdir, old_f))
        except Exception as e:
            print(f"[WARN] backup of {self.LOG_LABEL} failed: {e}")

    def save_data(self):
        sql = _get_sql() if self.SQL_LABEL else None
        if sql is not None:
            try:
                current = self._sql_serialize()
                shadow = self._sql_shadow or {}
                new_shadow = {}
                for store, cur in current.items():
                    new_shadow[store] = sql.sync_store(
                        store, cur, shadow.get(store, {}))
                self._sql_shadow = new_shadow
                sql.maybe_backup()
            except Exception as e:
                print(f"[ERR] SQL save {self.LOG_LABEL}: {e}")
            return
        try:
            os.makedirs(os.path.dirname(self.json_path), exist_ok=True)
            target = self.json_path + ".encrypted"
            self._backup_before_save(target)
            with open(target, "w", encoding="utf-8") as f:
                json.dump(self._encrypt_blob(self.data), f, indent=2)
        except Exception as e:
            print(f"[ERR] Saving {self.LOG_LABEL}: {e}")



class TODOManager(EncryptedStorageManager):
    DEFAULT_FILENAME = "todo.json"
    DEFAULT_DATA = {"projects": ["general"], "appointments": [], "tasks": [],
                    "todo_lines": [],
                    "deleted_tasks": {}, "deleted_appointments": {}}
    SQL_LABEL = "todo"
    SQL_STORES = ("tasks", "appointments", "todo_lines")
    LINE_STATES = ("future", "planned", "doing", "review", "done")
    EVENTS_STORE = "project_events"
    LOG_LABEL = "TODO"
    DEFAULT_PROJECT = "general"

    def _migrate(self):
        if "categories" in self.data and "projects" not in self.data:
            self.data["projects"] = self.data.pop("categories")
            print(f"[TODO] Migration: 'categories' → 'projects'")
        if "projects" not in self.data or not self.data["projects"]:
            self.data["projects"] = [self.DEFAULT_PROJECT]
        elif self.DEFAULT_PROJECT not in self.data["projects"]:
            self.data["projects"].insert(0, self.DEFAULT_PROJECT)
        migrated_items = 0
        for item in self.data.get("appointments", []) + self.data.get("tasks", []):
            if "category" in item and "project" not in item:
                item["project"] = item.pop("category")
            if "project" not in item:
                item["project"] = self.DEFAULT_PROJECT
                migrated_items += 1
        if migrated_items:
            print(f"[TODO] Migration: {migrated_items} items assigned to default project")
            self.save_data()

    def load_data(self):
        super().load_data()
        self._migrate()


    def get_projects(self):
        return list(self.data.get("projects", [self.DEFAULT_PROJECT]))

    def add_project(self, name):
        name = (name or "").strip()
        if not name:
            return {"error": "Empty name"}
        if name in self.data["projects"]:
            return {"error": f"Project '{name}' already exists", "project": name}
        self.data["projects"].append(name)
        self.save_data()
        return {"added": True, "project": name}

    def rename_project(self, old, new):
        old = (old or "").strip()
        new = (new or "").strip()
        if not old or not new:
            return {"error": "Empty names"}
        if old == self.DEFAULT_PROJECT:
            return {"error": f"You cannot rename '{self.DEFAULT_PROJECT}'"}
        if old not in self.data["projects"]:
            return {"error": f"'{old}' does not exist"}
        if new in self.data["projects"]:
            return {"error": f"'{new}' already exists"}
        idx = self.data["projects"].index(old)
        self.data["projects"][idx] = new
        moved = 0
        for item in (self.data["appointments"] + self.data["tasks"]
                     + self.data.setdefault("todo_lines", [])):
            if item.get("project") == old:
                item["project"] = new
                moved += 1
        self.save_data()
        self._migrate_project_events(old, new)
        return {"renamed": True, "old": old, "new": new, "items_moved": moved}

    def delete_project(self, name):
        name = (name or "").strip()
        if name == self.DEFAULT_PROJECT:
            return {"error": f"You cannot delete '{self.DEFAULT_PROJECT}'"}
        if name not in self.data["projects"]:
            return {"error": f"'{name}' does not exist"}
        self.data["projects"].remove(name)
        moved = 0
        for item in (self.data["appointments"] + self.data["tasks"]
                     + self.data.setdefault("todo_lines", [])):
            if item.get("project") == name:
                item["project"] = self.DEFAULT_PROJECT
                moved += 1
        self.save_data()
        self._migrate_project_events(name, self.DEFAULT_PROJECT)
        return {"deleted": True, "project": name,
                "items_moved_to_default": moved}


    def add_appointment(self, date, title, description, rag_urls,
                        urgency="Normal", project=None):
        proj = project if project in self.data.get("projects", []) else self.DEFAULT_PROJECT
        apt = {
            "id": datetime.now().isoformat(), "date": date, "title": title,
            "description": description, "rag_urls": rag_urls, "urgency": urgency,
            "project": proj,
            "created_at": datetime.now().isoformat(),
        }
        self.data["appointments"].append(apt)
        self.save_data()
        return apt

    @staticmethod
    def _clean_deps(deps, own_uuid=None):
        out = []
        for d in (deps or []):
            d = str(d or "").strip()
            if d and d != own_uuid and d not in out:
                out.append(d)
        return out

    def _project_event(self, project, action, task, detail="", editor=None,
                       fed_rev=None):
        try:
            sql = _get_sql()
            if sql is None:
                return
            ts = datetime.now().isoformat()
            if fed_rev is not None:
                key = f"fed|{task.get('uuid', '')}|{int(fed_rev)}|{action}"
            else:
                key = f"{ts}|{uuid.uuid4().hex[:8]}"
            sql.upsert(self.EVENTS_STORE, key, {
                "key": key, "ts": ts, "project": str(project or ""),
                "action": str(action), "task": task.get("uuid", "") or "",
                "title": str(task.get("title", "") or ""),
                "detail": str(detail or ""),
                "editor": str(editor or ""),
                "host": "" if editor else platform.node()})
        except Exception:
            pass

    def _migrate_project_events(self, old, new):
        try:
            sql = _get_sql()
            if sql is None:
                return
            for ev in (sql.load(self.EVENTS_STORE) or []):
                if isinstance(ev, dict) and ev.get("project") == old \
                        and ev.get("key"):
                    ev["project"] = new
                    sql.upsert(self.EVENTS_STORE, ev["key"], ev)
        except Exception:
            pass

    def add_task(self, priority, title, description, rag_urls, progress=0,
                 project=None, deps=None, line=None, parent=None):
        proj = project if project in self.data.get("projects", []) else self.DEFAULT_PROJECT
        _par = self.get_task_by_uuid(parent) if parent else None
        if _par is not None:
            line = _par.get("line", "") or ""
        now = datetime.now().isoformat()
        task = {
            "id": now, "priority": priority, "title": title,
            "description": description, "rag_urls": rag_urls, "progress": progress,
            "project": proj,
            "uuid": uuid.uuid4().hex, "rev": 1, "editor": "",
            "deps": self._clean_deps(deps),
            "line": str(line or ""),
            "parent": _par.get("uuid") if _par is not None else "",
            "created_at": now,
            "updated_at": now,
        }
        self.data["tasks"].append(task)
        self.save_data()
        self._project_event(proj, "task_created", task)
        return task

    def update_appointment(self, apt_id, date=None, title=None, description=None,
                           rag_urls=None, urgency=None, project=None):
        for apt in self.data["appointments"]:
            if apt["id"] == apt_id:
                for k, v in (("date", date), ("title", title), ("description", description),
                             ("rag_urls", rag_urls), ("urgency", urgency)):
                    if v is not None: apt[k] = v
                if project is not None and project in self.data.get("projects", []):
                    apt["project"] = project
                apt["updated_at"] = datetime.now().isoformat()
                self.save_data()
                return apt
        return None

    def update_task(self, task_id, priority=None, title=None, description=None,
                    rag_urls=None, progress=None, project=None, deps=None,
                    line=None, parent=None):
        for task in self.data["tasks"]:
            if task["id"] == task_id:
                before = dict(task)
                for k, v in (("priority", priority), ("title", title), ("description", description),
                             ("rag_urls", rag_urls)):
                    if v is not None: task[k] = v
                if progress is not None:
                    task["progress"] = max(0, min(100, progress))
                if deps is not None:
                    task["deps"] = self._clean_deps(deps, own_uuid=task.get("uuid"))
                if parent is not None:
                    _par = self.get_task_by_uuid(parent) if parent else None
                    if _par is None or not self._would_cycle(task.get("uuid"), _par.get("uuid")):
                        task["parent"] = _par.get("uuid") if _par else ""
                        if _par is not None:
                            line = _par.get("line", "") or ""
                if line is not None:
                    task["line"] = str(line or "")
                    for _sub in self._subtree(task.get("uuid")):
                        _sub["line"] = task["line"]
                if project is not None and project in self.data.get("projects", []):
                    task["project"] = project
                task["rev"] = int(task.get("rev", 1)) + 1
                task["updated_at"] = datetime.now().isoformat()
                self.save_data()
                parts = []
                if task.get("progress") != before.get("progress"):
                    parts.append(f"{before.get('progress', 0)}% → {task['progress']}%")
                if title is not None and title != before.get("title"):
                    parts.append(f"«{before.get('title', '')}» → «{title}»")
                if priority is not None and priority != before.get("priority"):
                    parts.append(f"{before.get('priority', '')} → {priority}")
                if deps is not None and task.get("deps") != (before.get("deps") or []):
                    parts.append(f"🔗 {len(task['deps'])}")
                if project is not None and task.get("project") != before.get("project"):
                    parts.append(f"{before.get('project', '')} → {task['project']}")
                if line is not None and task.get("line") != (before.get("line") or ""):
                    _ln = self.get_line(task.get("line"))
                    parts.append("→ " + (_ln.get("title", "") if _ln else "—"))
                if parent is not None and task.get("parent") != (before.get("parent") or ""):
                    _pt = self.get_task_by_uuid(task.get("parent"))
                    parts.append("⤷ " + (_pt.get("title", "") if _pt else "—"))
                if parts:
                    self._project_event(task.get("project"), "task_updated",
                                        task, detail=" · ".join(parts))
                if progress is not None:
                    self._line_follows_work(task.get("line"))
                return task
        return None

    def get_task_by_uuid(self, u):
        if not u:
            return None
        return next((t for t in self.data.get("tasks", [])
                     if t.get("uuid") == u and not t.get("deleted")), None)

    def _subtree(self, u):
        out, todo, seen = [], [u], {u}
        while todo:
            cur = todo.pop()
            for t in self.data.get("tasks", []):
                if t.get("parent") == cur and t.get("uuid") not in seen \
                        and not t.get("deleted"):
                    seen.add(t.get("uuid"))
                    out.append(t)
                    todo.append(t.get("uuid"))
        return out

    def _would_cycle(self, u, new_parent):
        return new_parent == u or any(t.get("uuid") == new_parent
                                      for t in self._subtree(u))

    def _line_follows_work(self, line_uuid):
        ln = self.get_line(line_uuid)
        if ln is None:
            return
        mine = [t for t in self.get_tasks(ln.get("project"))
                if t.get("line") == line_uuid]
        if not mine:
            return
        prog = [int(t.get("progress") or 0) for t in mine]
        st = ln.get("state")
        if st in ("future", "planned") and any(p_ > 0 for p_ in prog):
            st = "doing"
        if st == "doing" and all(p_ >= 100 for p_ in prog):
            st = "review"
        if st != ln.get("state"):
            self.update_line(line_uuid, state=st)

    def _line_state(self, state, default="planned"):
        s_ = str(state or "").strip().lower()
        return s_ if s_ in self.LINE_STATES else default

    def get_line(self, line_uuid):
        if not line_uuid:
            return None
        for ln in self.data.get("todo_lines", []):
            if ln.get("uuid") == line_uuid and not ln.get("deleted"):
                return ln
        return None

    def get_lines(self, project=None):
        order = {s_: i for i, s_ in enumerate(self.LINE_STATES)}
        items = [ln for ln in self.data.get("todo_lines", [])
                 if not ln.get("deleted")
                 and (not project or ln.get("project") == project)]
        return sorted(items, key=lambda x: (order.get(x.get("state"), 9),
                                            str(x.get("created_at", ""))))

    def find_line(self, project, title):
        want = str(title or "").strip().lower()
        if not want:
            return None
        lines = self.get_lines(project)
        for ln in lines:
            if (ln.get("title") or "").strip().lower() == want:
                return ln
        hits = [ln for ln in lines if want in (ln.get("title") or "").lower()]
        return hits[0] if len(hits) == 1 else None

    def add_line(self, project, title, goal="", state="planned"):
        proj = project if project in self.data.get("projects", []) else self.DEFAULT_PROJECT
        title = str(title or "").strip()
        if not title:
            return {"error": "A line needs a title."}
        have = self.find_line(proj, title)
        if have is not None and (have.get("title") or "").strip().lower() == title.lower():
            return dict(have, exists=True)
        now = datetime.now().isoformat()
        line = {"id": now, "uuid": uuid.uuid4().hex, "rev": 1, "editor": "",
                "project": proj, "title": title, "goal": str(goal or "").strip(),
                "state": self._line_state(state), "deleted": False,
                "created_at": now, "updated_at": now}
        self.data.setdefault("todo_lines", []).append(line)
        self.save_data()
        self._project_event(proj, "line_created", line, detail=line["state"])
        return line

    def update_line(self, line_uuid, title=None, goal=None, state=None):
        ln = self.get_line(line_uuid)
        if ln is None:
            return None
        before = dict(ln)
        if title is not None and str(title).strip():
            ln["title"] = str(title).strip()
        if goal is not None:
            ln["goal"] = str(goal).strip()
        if state is not None:
            ln["state"] = self._line_state(state, ln.get("state", "planned"))
        if all(ln.get(k) == before.get(k) for k in ("title", "goal", "state")):
            return ln
        ln["rev"] = int(ln.get("rev", 1)) + 1
        ln["updated_at"] = datetime.now().isoformat()
        self.save_data()
        parts = []
        if ln.get("state") != before.get("state"):
            parts.append(f"{before.get('state', '')} → {ln['state']}")
        if ln.get("title") != before.get("title"):
            parts.append(f"{before.get('title', '')} → {ln['title']}")
        self._project_event(ln.get("project"), "line_updated", ln,
                            detail=" · ".join(parts))
        return ln

    def delete_line(self, line_uuid):
        ln = self.get_line(line_uuid)
        if ln is None:
            return None
        ln["deleted"] = True
        ln["rev"] = int(ln.get("rev", 1)) + 1
        ln["updated_at"] = datetime.now().isoformat()
        self.save_data()
        self._project_event(ln.get("project"), "line_deleted", ln)
        return ln

    def fed_items(self, project):
        out = []
        for tk in self.data.get("tasks", []):
            if tk.get("project") != project:
                continue
            out.append({"uuid": tk.get("uuid"), "rev": int(tk.get("rev", 1)),
                        "editor": tk.get("editor", ""),
                        "deleted": bool(tk.get("deleted", False)),
                        "local_only": bool(tk.get("local_only", False)),
                        "payload": {"title": tk.get("title", ""),
                                    "description": tk.get("description", ""),
                                    "progress": tk.get("progress", 0),
                                    "priority": tk.get("priority", "media"),
                                    "deps": list(tk.get("deps") or []),
                                    "line": tk.get("line", "") or "",
                                    "parent": tk.get("parent", "") or "",
                                    "rag_urls": tk.get("rag_urls", [])}})
        for ln in self.data.get("todo_lines", []):
            if ln.get("project") != project:
                continue
            out.append({"uuid": ln.get("uuid"), "rev": int(ln.get("rev", 1)),
                        "editor": ln.get("editor", ""),
                        "deleted": bool(ln.get("deleted", False)),
                        "local_only": bool(ln.get("local_only", False)),
                        "payload": {"kind": "line", "title": ln.get("title", ""),
                                    "goal": ln.get("goal", ""),
                                    "state": ln.get("state", "planned")}})
        return out

    def fed_stamp_editor(self, project, uuid_, editor):
        for tk in self.data.get("tasks", []) + self.data.get("todo_lines", []):
            if tk.get("uuid") == uuid_ and not tk.get("editor"):
                tk["editor"] = editor
                self.save_data()
                return True
        return False

    def _fed_upsert_line(self, project, item):
        p = item.get("payload", {})
        now = datetime.now().isoformat()
        lines = self.data.setdefault("todo_lines", [])
        ln = next((x for x in lines if x.get("uuid") == item["uuid"]), None)
        before = dict(ln) if ln is not None else None
        if ln is None:
            ln = {"id": now, "uuid": item["uuid"], "created_at": now}
            lines.append(ln)
        ln.update({"project": project, "title": p.get("title", ""),
                   "goal": p.get("goal", ""),
                   "state": self._line_state(p.get("state")),
                   "rev": int(item["rev"]), "editor": item.get("editor", ""),
                   "deleted": bool(item.get("deleted", False)),
                   "local_only": bool(item.get("local_only", False)),
                   "updated_at": now})
        self.save_data()
        _watched = ("title", "goal", "state", "deleted", "rev", "editor")
        if before is None:
            action = None if ln["deleted"] else "line_created"
        elif not any(ln.get(k) != before.get(k) for k in _watched):
            action = None
        elif ln["deleted"]:
            action = None if before.get("deleted") else "line_deleted"
        else:
            action = "line_updated"
        if action:
            detail = (f"{before.get('state', '')} → {ln['state']}"
                      if before and ln["state"] != before.get("state") else "")
            self._project_event(project, action, ln, detail=detail,
                                editor=item.get("editor", ""),
                                fed_rev=item.get("rev"))
        return ln

    def fed_upsert(self, project, item):
        p = item.get("payload", {})
        if p.get("kind") == "line":
            if project:
                projs = self.data.setdefault("projects", [self.DEFAULT_PROJECT])
                if project not in projs:
                    projs.append(project)
            return self._fed_upsert_line(project, item)
        now = datetime.now().isoformat()
        if project:
            projs = self.data.setdefault("projects", [self.DEFAULT_PROJECT])
            if project not in projs:
                projs.append(project)
        for tk in self.data.get("tasks", []):
            if tk.get("uuid") == item["uuid"]:
                before = dict(tk)
                tk["title"] = p.get("title", tk.get("title", ""))
                tk["description"] = p.get("description", tk.get("description", ""))
                tk["progress"] = p.get("progress", tk.get("progress", 0))
                tk["priority"] = p.get("priority", tk.get("priority", "media"))
                tk["deps"] = self._clean_deps(p.get("deps", tk.get("deps") or []),
                                              own_uuid=tk.get("uuid"))
                tk["rag_urls"] = p.get("rag_urls", tk.get("rag_urls", []))
                tk["line"] = p.get("line", tk.get("line", "")) or ""
                tk["parent"] = p.get("parent", tk.get("parent", "")) or ""
                tk["project"] = project
                tk["rev"] = int(item["rev"]); tk["editor"] = item.get("editor", "")
                tk["deleted"] = bool(item.get("deleted", False))
                tk["local_only"] = bool(item.get("local_only", False))
                tk["updated_at"] = now
                self.save_data()
                _watched = ("title", "description", "progress", "priority",
                            "deps", "line", "parent", "rag_urls", "deleted", "rev", "editor")
                changed = any(tk.get(k) != before.get(k) for k in _watched)
                if not changed:
                    action = None
                elif tk.get("deleted") and not before.get("deleted"):
                    action = "task_deleted"
                elif tk.get("deleted"):
                    action = None
                else:
                    action = "task_updated"
                detail = ""
                if action == "task_updated" \
                        and tk.get("progress") != before.get("progress"):
                    detail = f"{before.get('progress', 0)}% → {tk['progress']}%"
                if action:
                    self._project_event(project, action, tk, detail=detail,
                                        editor=item.get("editor", ""),
                                        fed_rev=item.get("rev"))
                return tk
        task = {"id": now, "uuid": item["uuid"], "rev": int(item["rev"]),
                "editor": item.get("editor", ""), "priority": p.get("priority", "media"),
                "title": p.get("title", ""), "description": p.get("description", ""),
                "deps": self._clean_deps(p.get("deps"), own_uuid=item["uuid"]),
                "rag_urls": p.get("rag_urls", []), "progress": p.get("progress", 0),
                "line": p.get("line", "") or "",
                "parent": p.get("parent", "") or "",
                "project": project, "created_at": now, "updated_at": now,
                "deleted": bool(item.get("deleted", False)),
                "local_only": bool(item.get("local_only", False))}
        self.data.setdefault("tasks", []).append(task)
        self.save_data()
        if not task.get("deleted"):
            self._project_event(project, "task_created", task,
                                editor=item.get("editor", ""),
                                fed_rev=item.get("rev"))
        return task

    def delete_appointment(self, appointment_id):
        gone = next((a for a in self.data["appointments"]
                     if a["id"] == appointment_id), None)
        self.data["appointments"] = [a for a in self.data["appointments"]
                                     if a["id"] != appointment_id]
        if gone:
            key = f"{gone.get('date','')}|{gone.get('title','').strip().lower()}"
            self.data.setdefault("deleted_appointments", {})[key] = datetime.now().isoformat()
        self.save_data()

    def get_deleted_appointments(self):
        return dict(self.data.get("deleted_appointments", {}))

    def delete_task(self, task_id):
        gone = next((t for t in self.data["tasks"] if t["id"] == task_id), None)
        self.data["tasks"] = [t for t in self.data["tasks"] if t["id"] != task_id]
        if gone:
            key = f"{gone.get('project','general')}|{gone.get('title','').strip().lower()}"
            self.data.setdefault("deleted_tasks", {})[key] = datetime.now().isoformat()
        self.save_data()
        if gone:
            self._project_event(gone.get("project"), "task_deleted", gone)

    def get_appointments(self, project=None):
        items = self.data.get("appointments", [])
        if project:
            items = [a for a in items if a.get("project", self.DEFAULT_PROJECT) == project]
        return sorted(items, key=lambda x: x["date"])

    def get_tasks(self, project=None):
        order = {"Alta": 1, "Media": 2, "Baja": 3}
        items = [t for t in self.data.get("tasks", []) if not t.get("deleted")]
        if project:
            items = [t for t in items if t.get("project", self.DEFAULT_PROJECT) == project]
        return sorted(items, key=lambda x: order.get(x.get("priority", "Media"), 4))

    def get_project_board(self, project=None, events_limit=250):
        proj = project or self.DEFAULT_PROJECT
        tasks = self.get_tasks(proj)
        live = {t.get("uuid") for t in tasks if t.get("uuid")}
        by_uuid = {t.get("uuid"): t for t in self.data.get("tasks", [])
                   if t.get("uuid")}
        missing = {}
        for t in tasks:
            for d in (t.get("deps") or []):
                if d in live or d in missing:
                    continue
                s = by_uuid.get(d)
                if s is None:
                    missing[d] = {"title": "", "state": "unknown"}
                elif s.get("deleted"):
                    missing[d] = {"title": s.get("title", ""),
                                  "state": "deleted",
                                  "editor": s.get("editor", "")}
                else:
                    missing[d] = {"title": s.get("title", ""),
                                  "state": "elsewhere",
                                  "project": s.get("project", "")}
        return {"project": proj, "tasks": tasks, "missing": missing,
                "lines": self.get_lines(proj),
                "line_states": list(self.LINE_STATES),
                "events": self.get_project_events(proj, events_limit)}

    def get_project_events(self, project=None, limit=250):
        try:
            sql = _get_sql()
            if sql is None:
                return []
            rows = [p for p in (sql.load(self.EVENTS_STORE) or [])
                    if isinstance(p, dict)
                    and (not project or p.get("project") == project)]
            rows.sort(key=lambda r: (str(r.get("ts", "")), str(r.get("key", ""))),
                      reverse=True)
            return rows[:max(1, int(limit or 250))]
        except Exception:
            return []

    def get_all_rag_urls(self):
        urls = []
        for apt in self.data.get("appointments", []):
            if apt.get("rag_urls"):
                urls.extend([u.strip() for u in apt["rag_urls"].split(",") if u.strip()])
        for task in self.data.get("tasks", []):
            if task.get("rag_urls"):
                urls.extend([u.strip() for u in task["rag_urls"].split(",") if u.strip()])
        seen, unique = set(), []
        for url in urls:
            if url not in seen:
                seen.add(url); unique.append(url)
        return unique

    def get_context_text(self, current_datetime=None, projects=None):
        parts = []
        now = current_datetime or datetime.now()
        parts.append(f"=== CURRENT DATE/TIME: {now.strftime('%Y-%m-%d %H:%M:%S (%A)')} ===")
        _keep = (None if projects is None
                 else {str(p) for p in projects})

        def _mine(item):
            return _keep is None or (item.get("project") or "general") in _keep

        apts = [a for a in self.get_appointments() if _mine(a)]
        if apts:
            parts.append("\n=== APPOINTMENTS ===")
            for apt in apts:
                emoji = {"Baja": "🟢", "Normal": "🔵", "Alta": "🟡", "Crítica": "🔴"}.get(apt.get("urgency", "Normal"), "⚪")
                parts.append(f"{emoji} [{apt.get('urgency', 'Normal')}] 📅 {apt['date']} - {apt['title']}\n"
                             f"{apt['description']}\nURLs RAG: {apt['rag_urls']}")
        tasks = [t for t in self.get_tasks() if _mine(t)]
        lines = [ln for ln in self.get_lines() if _mine(ln)]
        if lines:
            parts.append("\n=== LINES OF WORK (project / line [state]) ===")
            done_by = {}
            for ln in lines:
                if ln.get("state") == "done":
                    done_by[ln.get("project")] = done_by.get(ln.get("project"), 0) + 1
                    continue
                mine = [t for t in tasks if t.get("line") == ln.get("uuid")]
                fin = sum(1 for t in mine if int(t.get("progress") or 0) >= 100)
                parts.append(f"▸ {ln.get('project')} / {ln.get('title')} "
                             f"[{ln.get('state')}] — {fin}/{len(mine)} tasks done"
                             + (f" — {ln.get('goal')}" if ln.get("goal") else ""))
            for pr, n in done_by.items():
                parts.append(f"▸ {pr}: {n} line(s) done")
        if tasks:
            all_live = {x.get("uuid"): x for x in self.get_tasks()
                        if x.get("uuid")}
            all_any = {x.get("uuid"): x for x in self.data.get("tasks", [])
                       if x.get("uuid")}
            parts.append("\n=== TASKS (a subtask under its task, indented) ===")
            _here = {t.get("uuid") for t in tasks}
            _kids = {}
            for t in tasks:
                _kids.setdefault(t.get("parent") if t.get("parent") in _here else "", []).append(t)
            _order, _stack = [], [(t, 0) for t in reversed(_kids.get("", []))]
            _seen = set()
            while _stack:
                t, d_ = _stack.pop()
                if t.get("uuid") in _seen:
                    continue
                _seen.add(t.get("uuid"))
                _order.append((t, d_))
                _stack.extend((c, d_ + 1) for c in reversed(_kids.get(t.get("uuid"), [])))
            _order += [(t, 0) for t in tasks if t.get("uuid") not in _seen]
            for t, _depth in _order:
                emoji = {"Alta": "🔴", "Media": "🟡", "Baja": "🟢"}.get(t["priority"], "⚪")
                progress = t.get("progress", 0)
                bar = "█" * (progress // 10) + "░" * (10 - progress // 10)
                _ln = self.get_line(t.get("line")) if not _depth else None
                parts.append(("    " * _depth + "↳ " if _depth else "")
                             + f"{emoji} [{t['priority']}] {t['title']} - {progress}% {bar}"
                             + (f"  (line: {_ln.get('title')} [{_ln.get('state')}])"
                                if _ln else "") + "\n"
                             f"{t['description']}\nURLs RAG: {t['rag_urls']}")
                deps = t.get("deps") or []
                if deps:
                    names, ok = [], 0
                    for d in deps:
                        x = all_live.get(d)
                        if x is not None:
                            done = int(x.get("progress") or 0) >= 100
                            ok += 1 if done else 0
                            names.append(x.get("title", "")
                                         + (" ✔" if done else
                                            f" ({int(x.get('progress') or 0)}%)"))
                        else:
                            gone = all_any.get(d)
                            names.append("⚠ "
                                         + ((gone.get("title", "") + " (deleted)")
                                            if gone else "a task that no longer exists here"))
                    gate = ("READY — every dependency done" if ok == len(deps)
                            else f"BLOCKED — {ok}/{len(deps)} dependencies done")
                    parts.append(f"⛓ depends on: {', '.join(names)} → {gate}")
        return "\n".join(parts) if parts else "No appointments or tasks."



class NotesManager(EncryptedStorageManager):
    DEFAULT_FILENAME = "notes.json"
    DEFAULT_DATA = {"categories": {}, "deleted_notes": {}, "realms": {},
                    "local_only": {}}
    LOG_LABEL = "NOTES"
    SQL_LABEL = "notes"
    SQL_STORES = ("notes",)
    SQL_ROW_KEYS = ("categories",)

    SYSTEM_FOLDERS = ("working-memory", "compaction", "cmd_log")

    def get_realms(self):
        _have = self.data.get("categories", {}) or {}
        out = {c: "system" for c in self.SYSTEM_FOLDERS if c in _have}
        for c, r in (self.data.get("realms", {}) or {}).items():
            if c not in out:
                out[c] = r
        return out

    def get_realm(self, category):
        if category in self.SYSTEM_FOLDERS:
            return "system"
        return self.data.get("realms", {}).get(category, "personal")

    def set_realm(self, category, realm):
        if category in self.SYSTEM_FOLDERS:
            return False
        if realm not in ("dev", "personal"):
            return False
        if self.data.setdefault("realms", {}).get(category) == realm:
            return True
        self.data["realms"][category] = realm
        self.save_data()
        return True

    def get_local_only(self):
        return dict(self.data.get("local_only", {}))

    def set_local_only(self, category, flag):
        m = self.data.setdefault("local_only", {})
        if bool(m.get(category)) == bool(flag):
            return True
        if flag:
            m[category] = True
        else:
            m.pop(category, None)
        self.save_data()
        return True

    def get_skill_cats(self):
        return dict(self.data.get("skill_cats", {}))

    def set_skill_cat(self, category, flag):
        m = self.data.setdefault("skill_cats", {})
        if bool(m.get(category)) == bool(flag):
            return True
        if flag:
            m[category] = True
        else:
            m.pop(category, None)
        self.save_data()
        return True

    def _sql_rows(self):
        rows = {}
        for cat, notes in self.data.get("categories", {}).items():
            for n in notes:
                rows[self._sql_key(n)] = {**n, "category": cat}
        return {"notes": rows}

    def _sql_blob_keys(self):
        blob = {k: v for k, v in self.data.items() if k != "categories"}
        blob["__empty_categories"] = [
            c for c, ns in self.data.get("categories", {}).items() if not ns]
        return blob

    def _sql_rebuild(self, rows_by_store, blob):
        data = {"categories": {}, "deleted_notes": {}}
        empties = blob.pop("__empty_categories", [])
        data.update(blob)
        cats = data["categories"] = {}
        for p in sorted(rows_by_store.get("notes", {}).values(),
                        key=self._sql_sort_key):
            note = dict(p)
            cat = note.pop("category", "general")
            cats.setdefault(cat, []).append(note)
        for c in empties:
            cats.setdefault(c, [])
        return data

    _NOTE_FIXED_SALT = b"apita_notes_salt_v1"
    _NOTE_KDF_ITERATIONS = 100_000

    def _note_content_key(self):
        if not self._password:
            raise Exception("Password no inicializada")
        return self._note_content_key_for(self._password)

    def _note_content_key_for(self, password):
        kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32,
                         salt=self._NOTE_FIXED_SALT,
                         iterations=self._NOTE_KDF_ITERATIONS,
                         backend=default_backend())
        return kdf.derive(password.encode("utf-8"))

    @staticmethod
    def _seal_note(key, content):
        nonce = os.urandom(12)
        cipher = Cipher(algorithms.AES(key), modes.GCM(nonce), backend=default_backend())
        encryptor = cipher.encryptor()
        ciphertext = encryptor.update(content.encode("utf-8")) + encryptor.finalize()
        return base64.b64encode(nonce + encryptor.tag + ciphertext).decode("utf-8")

    @staticmethod
    def _open_note(key, encrypted_package):
        raw = base64.b64decode(encrypted_package)
        nonce, tag, ciphertext = raw[:12], raw[12:28], raw[28:]
        cipher = Cipher(algorithms.AES(key), modes.GCM(nonce, tag), backend=default_backend())
        decryptor = cipher.decryptor()
        return (decryptor.update(ciphertext) + decryptor.finalize()).decode("utf-8")

    def encrypt_note_content(self, content):
        try:
            return self._seal_note(self._note_content_key(), content)
        except Exception as e:
            print(f"[ERR] Encrypting note: {e}")
            return None

    def decrypt_note_content(self, encrypted_package):
        try:
            return self._open_note(self._note_content_key(), encrypted_package)
        except Exception as e:
            print(f"[ERR] Decrypting note: {e}")
            return None

    def rekey_note_contents(self, new_password):
        old_key = self._note_content_key()
        new_key = self._note_content_key_for(new_password)
        resealed = unreadable = 0
        for notes in self.data.get("categories", {}).values():
            for n in notes:
                if not n.get("encrypted"):
                    continue
                try:
                    plain = self._open_note(old_key, n.get("content", ""))
                except Exception:
                    unreadable += 1
                    continue
                n["content"] = self._seal_note(new_key, plain)
                resealed += 1
        return resealed, unreadable

    def add_category(self, name):
        if name.strip() and name not in self.data["categories"]:
            self.data["categories"][name] = []
            self.save_data()
            return True
        return False

    def delete_category(self, name):
        if name in self.data["categories"]:
            del self.data["categories"][name]
            self.save_data()
            return True
        return False

    def get_categories(self):
        return sorted(self.data["categories"].keys())

    RING_CAPS = {"cmd_log": 300, "working-memory": 40}
    WM_GLOBAL_CAP = 240

    def _ring_key(self, category, content):
        if category != WORKING_MEMORY:
            return ""
        c = content or ""
        if not c.startswith(_WM_TAG):
            return ""
        end = c.find("\n")
        raw = c[len(_WM_TAG):(end if end > 0 else len(c))].rstrip("]").strip()
        return raw.split(" ")[0] if raw else ""

    def _prune_ring(self, bucket, cap, per_conversation):
        if not per_conversation:
            extra = len(bucket) - cap
            if extra > 0:
                del bucket[:extra]
            return max(0, extra)
        buckets = {}
        for n in bucket:
            buckets.setdefault(n.get("conv", ""), []).append(n)
        doomed = set()
        for _k, notes in buckets.items():
            if len(notes) > cap:
                for n in notes[:len(notes) - cap]:
                    doomed.add(n["uuid"])
        if doomed:
            bucket[:] = [n for n in bucket if n["uuid"] not in doomed]
        gone = len(doomed)
        writer = (bucket[-1].get("conv", "") if bucket else "")
        while len(bucket) > self.WM_GLOBAL_CAP:
            _stale = {}
            for n in bucket:
                k = n.get("conv", "")
                if k != writer:
                    _stale[k] = max(_stale.get(k, ""), n.get("created_at", ""))
            if not _stale:
                break
            victim = min(_stale, key=_stale.get)
            oldest = next(n for n in bucket if n.get("conv", "") == victim)
            bucket.remove(oldest)
            gone += 1
        return gone

    def add_note(self, category, title, content, attachment=None):
        encrypted = self.encrypt_note_content(content)
        if encrypted is None:
            return None
        note = {
            "id": datetime.now().isoformat(), "title": title,
            "content": encrypted, "encrypted": True,
            "uuid": uuid.uuid4().hex, "rev": 1, "editor": "",
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "conv": self._ring_key(category, content),
            "attachment": attachment,
        }
        bucket = self.data["categories"].setdefault(category, [])
        bucket.append(note)
        _cap = self.RING_CAPS.get(category)
        if _cap:
            self._prune_ring(bucket, _cap,
                             per_conversation=(category == WORKING_MEMORY))
        self.save_data()
        return note

    def clear_category(self, category):
        bucket = self.data.get("categories", {}).get(category, [])
        n = len(bucket)
        if n:
            self.data["categories"][category] = []
            self.save_data()
        return n

    def update_note(self, category, note_id, title=None, content=None):
        if category not in self.data["categories"]:
            return False
        for note in self.data["categories"][category]:
            if note["id"] == note_id:
                if title is not None:
                    note["title"] = title
                if content is not None:
                    encrypted = self.encrypt_note_content(content)
                    note["content"] = encrypted if encrypted else content
                    note["encrypted"] = bool(encrypted)
                note["rev"] = int(note.get("rev", 1)) + 1
                note["updated_at"] = datetime.now().isoformat()
                self.save_data()
                return True
        return False

    def delete_note(self, category, note_id):
        if category not in self.data["categories"]:
            return False
        gone = next((n for n in self.data["categories"][category]
                     if n["id"] == note_id), None)
        before = len(self.data["categories"][category])
        self.data["categories"][category] = [n for n in self.data["categories"][category] if n["id"] != note_id]
        if len(self.data["categories"][category]) < before:
            if gone:
                key = f"{category}|{gone.get('title','').strip().lower()}"
                self.data.setdefault("deleted_notes", {})[key] = datetime.now().isoformat()
            self.save_data()
            return True
        return False

    def get_category_counts(self):
        return {cat: sum(1 for n in notes if not n.get("deleted"))
                for cat, notes in self.data.get("categories", {}).items()}

    def get_notes(self, category):
        notes = self.data["categories"].get(category, [])
        out = []
        for note in notes:
            if note.get("deleted"):
                continue
            if note.get("encrypted"):
                d = self.decrypt_note_content(note["content"])
                if d is not None:
                    copy = note.copy()
                    copy["content"] = d
                    out.append(copy)
                else:
                    out.append(note)
            else:
                out.append(note)
        return out

    def get_all_notes_from_category(self, category):
        notes = self.get_notes(category)
        if not notes:
            return ""
        parts = [f"=== CATEGORY: {category.upper()} ===\n"]
        for note in notes:
            parts.append(f"\n--- {note['title']} ---")
            parts.append(note["content"])
        return "\n".join(parts)

    def fed_items(self, category):
        out = []
        for n in self.data.get("categories", {}).get(category, []):
            content = n.get("content", "")
            if n.get("encrypted"):
                d = self.decrypt_note_content(content)
                content = d if d is not None else ""
            out.append({"uuid": n.get("uuid"), "rev": int(n.get("rev", 1)),
                        "editor": n.get("editor", ""),
                        "deleted": bool(n.get("deleted", False)),
                        "local_only": bool(n.get("local_only", False)),
                        "payload": {"title": n.get("title", ""), "content": content,
                                    "attachment": n.get("attachment")}})
        return out

    def fed_stamp_editor(self, category, uuid_, editor):
        for n in self.data.get("categories", {}).get(category, []):
            if n.get("uuid") == uuid_ and not n.get("editor"):
                n["editor"] = editor
                self.save_data()
                return True
        return False

    def fed_upsert(self, category, item):
        self.data.setdefault("categories", {}).setdefault(category, [])
        bucket = self.data["categories"][category]
        p = item.get("payload", {})
        enc = self.encrypt_note_content(p.get("content", ""))
        now = datetime.now().isoformat()
        for n in bucket:
            if n.get("uuid") == item["uuid"]:
                n["title"] = p.get("title", n.get("title", ""))
                n["content"] = enc if enc is not None else p.get("content", "")
                n["encrypted"] = enc is not None
                n["attachment"] = p.get("attachment", n.get("attachment"))
                n["rev"] = int(item["rev"]); n["editor"] = item.get("editor", "")
                n["deleted"] = bool(item.get("deleted", False))
                n["local_only"] = bool(item.get("local_only", False))
                n["updated_at"] = now
                self.save_data(); return n
        note = {"id": now, "uuid": item["uuid"], "rev": int(item["rev"]),
                "editor": item.get("editor", ""), "title": p.get("title", ""),
                "content": enc if enc is not None else p.get("content", ""),
                "encrypted": enc is not None, "attachment": p.get("attachment"),
                "created_at": now, "updated_at": now,
                "deleted": bool(item.get("deleted", False)),
                "local_only": bool(item.get("local_only", False))}
        bucket.append(note); self.save_data(); return note



class CredentialManager(EncryptedStorageManager):
    DEFAULT_FILENAME = "credentials.json"
    DEFAULT_DATA = {"credentials": []}
    LOG_LABEL = "CREDS"
    SQL_LABEL = "cred"
    SQL_STORES = ("credentials",)

    KINDS = ("web", "apikey", "card", "mail")

    def add_credential(self, site, username="", password="", url="", notes="",
                       totp_secret="", kind="web", secret="", number="",
                       expiry="", cvv="", holder="", smtp=""):
        kind = kind if kind in self.KINDS else "web"
        campos = {"username": username, "password": password, "url": url,
                  "notes": notes, "totp_secret": totp_secret, "kind": kind,
                  "secret": secret, "number": number, "expiry": expiry,
                  "cvv": cvv, "holder": holder, "smtp": smtp,
                  "updated_at": datetime.now().isoformat()}
        for cred in self.data["credentials"]:
            if cred["site"].lower() == site.lower():
                cred.update(campos)
                self.save_data()
                return cred
        cred = dict(campos, site=site,
                    created_at=datetime.now().isoformat())
        self.data["credentials"].append(cred)
        self.save_data()
        return cred

    def get_credential(self, site):
        site_l = site.lower()
        for cred in self.data["credentials"]:
            if cred["site"].lower() == site_l:
                return cred
        for cred in self.data["credentials"]:
            if site_l in cred["site"].lower() or site_l in cred.get("url", "").lower():
                return cred
        return None

    def get_otp(self, site):
        cred = self.get_credential(site)
        if not cred or not cred.get("totp_secret"):
            return None
        try:
            import hmac, struct
            secret = cred["totp_secret"].replace(" ", "").upper()
            padding = (-len(secret)) % 8
            if padding: secret += "=" * padding
            key = base64.b32decode(secret)
            counter = int(time.time()) // 30
            h = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
            offset = h[-1] & 0x0F
            code = (struct.unpack(">I", h[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000
            return f"{code:06d}"
        except Exception as e:
            print(f"[OTP] Error for {site}: {e}")
            return None

    def get_credential_safe(self, site):
        cred = self.get_credential(site)
        if not cred:
            return None
        kind = cred.get("kind") or "web"
        out = {"site": cred["site"], "kind": kind,
               "url": cred.get("url", ""), "notes": cred.get("notes", "")}
        if kind == "apikey":
            out["has_key"] = bool(cred.get("secret"))
            out["hint"] = "get_api_key to use it"
        elif kind == "mail":
            out["username"] = cred.get("username", "")
            out["has_password"] = bool(cred.get("password"))
            out["smtp"] = cred.get("smtp", "")
            out["hint"] = (f"mail_list / mail_read / mail_move / mail_send with "
                           f"account='{cred['site']}'")
        elif kind == "card":
            num = (cred.get("number") or "").replace(" ", "")
            out["last4"] = num[-4:] if len(num) >= 4 else ""
            out["holder"] = cred.get("holder", "")
            out["expiry"] = cred.get("expiry", "")
            out["has_card"] = bool(num)
            out["hint"] = "get_card for the full details (number, expiry, CVV)"
        else:
            out["username"] = cred.get("username", "")
            out["has_password"] = bool(cred.get("password"))
            out["has_otp"] = bool(cred.get("totp_secret"))
        return out

    def get_api_key(self, site):
        cred = self.get_credential(site)
        if not cred or (cred.get("kind") or "web") != "apikey":
            return None
        return cred.get("secret") or None

    def get_card(self, site):
        cred = self.get_credential(site)
        if not cred or (cred.get("kind") or "web") != "card":
            return None
        return {"number": cred.get("number", ""), "expiry": cred.get("expiry", ""),
                "cvv": cred.get("cvv", ""), "holder": cred.get("holder", "")}

    def list_sites(self):
        return [{"site": c["site"], "kind": c.get("kind") or "web",
                 "username": c.get("username", ""), "url": c.get("url", "")}
                for c in self.data["credentials"]]

    def delete_credential(self, site):
        site_l = site.lower()
        self.data["credentials"] = [c for c in self.data["credentials"] if c["site"].lower() != site_l]
        self.save_data()

    def get_all(self):
        return self.data.get("credentials", [])



class CronManager(EncryptedStorageManager):
    DEFAULT_FILENAME = "cron.json"
    DEFAULT_DATA = {"jobs": []}
    LOG_LABEL = "CRON"
    SQL_LABEL = "cron"
    SQL_STORES = ("jobs",)
    runs_here = staticmethod(lambda job: False)

    def _ours(self, job, here):
        try:
            return bool(self.runs_here(job)) == bool(here)
        except Exception:
            return not here

    def add_job(self, name, instruction, schedule_type,
                interval_minutes=0, fixed_datetime="", daily_times=None,
                weekdays=None, enabled=True, target="local", context=None,
                model="", own_tab=False, runner=""):
        job = {
            "id": datetime.now().isoformat(), "name": name,
            "instruction": instruction, "schedule_type": schedule_type,
            "interval_minutes": interval_minutes,
            "fixed_datetime": fixed_datetime,
            "daily_times": daily_times or [],
            "weekdays": weekdays or [],
            "enabled": enabled,
            "model": (model or "").strip(),
            "target": target or "local",
            "context": context or None,
            "own_tab": bool(own_tab),
            "runner": runner or "",
            "created_at": datetime.now().isoformat(),
            "last_run": None,
            "next_run": self._calc_next(schedule_type, interval_minutes, fixed_datetime, daily_times, None, weekdays),
            "run_count": 0, "log": [],
        }
        self.data["jobs"].append(job)
        self.save_data()
        return job

    def _calc_next(self, stype, interval=0, fixed_dt="", daily_times=None, last_run=None, weekdays=None):
        now = datetime.now()
        if stype == "fixed":
            try:
                dt = datetime.strptime(fixed_dt, "%Y-%m-%d %H:%M")
                return dt.isoformat() if dt > now else None
            except Exception:
                return None
        if stype == "interval":
            if interval <= 0: return None
            base = datetime.fromisoformat(last_run) if last_run else now
            nxt = base + timedelta(minutes=interval)
            if nxt <= now: nxt = now + timedelta(minutes=interval)
            return nxt.isoformat()
        if stype == "daily":
            if not daily_times: return None
            candidates = []
            for t_str in daily_times:
                try:
                    h, m = map(int, t_str.split(":"))
                    c = now.replace(hour=h, minute=m, second=0, microsecond=0)
                    if c <= now: c += timedelta(days=1)
                    candidates.append(c)
                except Exception:
                    pass
            return min(candidates).isoformat() if candidates else None
        if stype == "weekly":
            if not weekdays: return None
            try:
                h, m = map(int, (daily_times[0] if daily_times else "09:00").split(":"))
            except Exception:
                h, m = 9, 0
            candidates = []
            for wd in weekdays:
                try:
                    wd = int(wd)
                except Exception:
                    continue
                days_ahead = (wd - now.weekday()) % 7
                c = now.replace(hour=h, minute=m, second=0, microsecond=0) \
                    + timedelta(days=days_ahead)
                if c <= now:
                    c += timedelta(days=7)
                candidates.append(c)
            return min(candidates).isoformat() if candidates else None
        return None

    def update_job(self, job_id, **kwargs):
        for job in self.data["jobs"]:
            if job["id"] == job_id:
                for k, v in kwargs.items():
                    if (k in job or k in ("context", "own_tab", "model", "weekdays", "runner")) \
                            and k not in ("id", "created_at", "log"):
                        job[k] = v
                if any(k in kwargs for k in ("schedule_type", "interval_minutes",
                                              "fixed_datetime", "daily_times", "weekdays")):
                    job["next_run"] = self._calc_next(
                        job["schedule_type"], job["interval_minutes"],
                        job["fixed_datetime"], job["daily_times"], job["last_run"],
                        job.get("weekdays"))
                self.save_data()
                return job
        return None

    def delete_job(self, job_id):
        self.data["jobs"] = [j for j in self.data["jobs"] if j["id"] != job_id]
        self.save_data()

    def get_jobs(self):
        return self.data.get("jobs", [])

    def arm_startup_jobs(self, here=False):
        now = datetime.now().isoformat()
        n = 0
        for job in self.data.get("jobs", []):
            if job.get("schedule_type") == "startup" and job.get("enabled", True) \
                    and self._ours(job, here):
                job["next_run"] = now
                n += 1
        if n:
            self.save_data()
        return n

    def get_due_jobs(self, here=False):
        now = datetime.now()
        due = []
        for job in self.data["jobs"]:
            if not job.get("enabled", True): continue
            if not self._ours(job, here): continue
            nr = job.get("next_run")
            if not nr: continue
            try:
                if datetime.fromisoformat(nr) <= now:
                    due.append(job)
            except Exception:
                pass
        return due

    def log_execution(self, job_id, status, result):
        now = datetime.now()
        for job in self.data["jobs"]:
            if job["id"] == job_id:
                job["log"].append({"timestamp": now.isoformat(), "status": status, "result": result[:5000]})
                if len(job["log"]) > 50:
                    job["log"] = job["log"][-50:]
                job["last_run"] = now.isoformat()
                job["run_count"] = job.get("run_count", 0) + 1
                if job["schedule_type"] == "fixed":
                    job["next_run"] = None
                    job["enabled"] = False
                else:
                    job["next_run"] = self._calc_next(
                        job["schedule_type"], job["interval_minutes"],
                        job["fixed_datetime"], job["daily_times"], job["last_run"],
                        job.get("weekdays"))
                self.save_data()
                return

    def get_job_log(self, job_id):
        for job in self.data["jobs"]:
            if job["id"] == job_id:
                return job.get("log", [])
        return []

    def clear_job_log(self, job_id):
        for job in self.data["jobs"]:
            if job["id"] == job_id:
                job["log"] = []
                self.save_data()
                return True
        return False



EXP_META_PATH = os.path.join(hoplita_base(), "experience_meta.json")

_exp_docs: list = []
_exp_meta: list = []


LESSONS_META_PATH = os.path.join(hoplita_base(), "lessons_meta.json")
_lessons_data: list = []
_lessons_lock = threading.Lock()
FACTS_META_PATH = os.path.join(hoplita_base(), "facts_meta.json")
FACTS_PIN_THRESHOLD = 3
FACTS_INJECT_BUDGET = 20
FACTS_HITS_COOLDOWN_MIN = 30
_facts_data: list = []
_facts_lock = threading.Lock()


def _save_exp_to_disk():
    try:
        sql = _get_sql()
        if sql is not None:
            sql.replace_all("experience",
                            [(str(i), {"doc": d, "meta": m, "ord": i})
                             for i, (d, m) in enumerate(zip(_exp_docs, _exp_meta))])
            sql.meta_set("init:EXP", datetime.now().isoformat())
        else:
            os.makedirs(hoplita_base(), exist_ok=True)
            with open(EXP_META_PATH, "w", encoding="utf-8") as f:
                json.dump({"docs": _exp_docs, "meta": _exp_meta}, f, ensure_ascii=False)
    except Exception as e:
        print(f"[EXP] ERROR writing to disk ({EXP_META_PATH}): {e}", file=sys.stderr)


def init_experience():
    global _exp_docs, _exp_meta
    try:
        sql = _get_sql()
        if sql is None:
            _exp_docs, _exp_meta = [], []
            print("[MCP] Experience: new (empty)")
            return
        rows = sorted(sql.load("experience"), key=lambda r: r.get("ord", 0))
        _exp_docs = [r.get("doc", "") for r in rows]
        _exp_meta = [r.get("meta", {}) for r in rows]
        print(f"[MCP] Experience (SQLCipher): {len(_exp_docs)} exp")
    except Exception as e:
        print(f"[MCP] ⚠ Experience load: {e}", file=sys.stderr)
        _exp_docs, _exp_meta = [], []

def save_experience(goal, steps, result, feedback, tags=None, duration_s=0):
    doc_id = hashlib.md5(f"{goal}_{datetime.now().isoformat()}".encode()).hexdigest()[:16]
    steps_text = "\n".join(
        f"  [{s.get('step', i + 1)}] {s.get('action', '?')}: {s.get('detail', '')}" +
        (f"\n      $ {s['command']}" if s.get('command') else "")
        for i, s in enumerate(steps))
    doc = (f"GOAL: {goal}\nFEEDBACK: {feedback}\nTAGS: {','.join(tags or [])}\n"
           f"DATE: {datetime.now().isoformat()}\nSTEPS:\n{steps_text}\n"
           f"RESULT: {result[:500]}")
    meta = {"goal": goal[:200], "feedback": feedback,
            "date": datetime.now().isoformat(),
            "tags": ",".join(tags or []), "id": doc_id}
    _exp_docs.append(doc)
    _exp_meta.append(meta)
    _save_exp_to_disk()
    return {"saved": True, "id": doc_id, "total": len(_exp_docs)}

def list_experience(limit=100):
    out = []
    for i in range(len(_exp_meta) - 1, -1, -1):
        m = _exp_meta[i] or {}
        out.append({"id": m.get("id", str(i)), "goal": m.get("goal", ""),
                    "feedback": m.get("feedback", ""),
                    "date": m.get("date", ""),
                    "tags": [t for t in (m.get("tags", "") or "").split(",") if t],
                    "doc": (_exp_docs[i] if i < len(_exp_docs) else "")[:4000]})
        if len(out) >= max(1, int(limit or 100)):
            break
    return {"experiences": out, "total": len(_exp_docs)}


def search_experience(query, n_results=3):
    _items = [{"i": i_, "doc": d} for i_, d in enumerate(_exp_docs)]
    return {"results": [
        {"document": h["doc"],
         "metadata": _exp_meta[h["i"]] if h["i"] < len(_exp_meta) else {},
         "similarity": h.get("score", 0), "by": "words", "why": h.get("why", [])}
        for h in rank_by_words(query, _items, lambda x: x["doc"], k=n_results)]}

def _save_facts_to_disk():
    try:
        sql = _get_sql()
        if sql is not None:
            sql.replace_all("facts", [(f.get("id", str(i)), f)
                                      for i, f in enumerate(_facts_data)])
            sql.meta_set("init:FACTS", datetime.now().isoformat())
        else:
            os.makedirs(hoplita_base(), exist_ok=True)
            with open(FACTS_META_PATH, "w", encoding="utf-8") as f:
                json.dump({"facts": _facts_data}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[FACTS] ERROR writing to disk: {e}", file=sys.stderr)


def init_facts():
    global _facts_data
    sql = _get_sql()
    if sql is None:
        _facts_data = []
        print("[FACTS] 0 fact(s) (no SQL store)")
        return
    _facts_data = sorted(sql.load("facts"), key=lambda f: f.get("ts", ""))
    print(f"[FACTS] {len(_facts_data)} fact(s) loaded (SQLCipher)")


_INVISIBLE = re.compile(
    r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u206a-\u206f\ufeff"
    r"\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]")


def sanitize_memory_text(text):
    t = str(text or "")
    outside_n = len(_INVISIBLE.findall(t))
    t = _INVISIBLE.sub("", t)
    return t.strip(), outside_n


def _fact_live(f):
    return (f or {}).get("status", "live") != "archived"


def _live_facts():
    with _facts_lock:
        return [f for f in _facts_data if _fact_live(f)]


def _live_bytes():
    return sum(len((f.get("text") or "").strip()) + 40 for f in _live_facts())


def _fact_touch(f):
    f["updated"] = datetime.now().isoformat()


def _archive_fact(fact_id, reason, by=None):
    with _facts_lock:
        f = next((x for x in _facts_data if x.get("id") == fact_id), None)
        if f is None or not _fact_live(f):
            return None
        before = dict(f)
        f["status"] = "archived"
        f["archived_at"] = datetime.now().isoformat()
        f["archived_reason"] = str(reason or "")[:60]
        if by:
            f["superseded_by"] = by
        _fact_touch(f)
        _save_facts_to_disk()
        return before


_FACT_PAST_MAX = 12


def _fact_past(fact, _by_id=None, _seen=None):
    if _by_id is None:
        with _facts_lock:
            _by_id = {f.get("id"): f for f in _facts_data}
    _seen = _seen if _seen is not None else {fact.get("id")}
    out = []
    for oid in fact.get("replaces") or []:
        old = _by_id.get(oid)
        if old is None or oid in _seen:
            continue
        _seen.add(oid)
        out += _fact_past(old, _by_id, _seen)
        out.append({"text": old.get("text", ""), "until": old.get("archived_at", ""),
                    "how": "replaced"})
    out += [{"text": w["text"], "until": w.get("ts", ""), "how": "edited"}
            for w in (fact.get("history") or []) if w.get("text")]
    return sorted(out, key=lambda w: w.get("until") or "")


def _fact_now(fact, _by_id):
    cur, hops = fact, 0
    while cur is not None and not _fact_live(cur) and cur.get("superseded_by") and hops < 20:
        cur, hops = _by_id.get(cur.get("superseded_by")), hops + 1
    return cur if cur is not None and _fact_live(cur) else None


def _facts_with_past(query, n_results=5):
    out = {"facts": search_facts(query, n_results)}
    then = search_fact_history(query, 3)
    if then:
        out["no_longer_true"] = [{"was": h["text"], "until": (h.get("until") or "")[:10],
                                  "now": h.get("now", "")} for h in then]
    return out


def search_fact_history(query, n_results=3):
    if not query:
        return []
    with _facts_lock:
        by_id = {f.get("id"): f for f in _facts_data}
        pool = []
        for f in _facts_data:
            if not _fact_live(f) and f.get("archived_reason") == "superseded":
                now = _fact_now(f, by_id)
                pool.append({"text": f.get("text", ""), "until": f.get("archived_at", ""),
                             "now": (now or {}).get("text", ""), "now_id": (now or {}).get("id", ""),
                             "how": "replaced"})
            elif _fact_live(f):
                for w in f.get("history") or []:
                    if w.get("text"):
                        pool.append({"text": w["text"], "until": w.get("ts", ""),
                                     "now": f.get("text", ""), "now_id": f.get("id", ""),
                                     "how": "edited"})
    hits = rank_by_words(query, pool, lambda r: r.get("text", ""), k=n_results)
    return [{k: v for k, v in h.items() if k != "score"} | {"score": h.get("score", 0)}
            for h in hits]


def _restore_fact_image(image):
    if not isinstance(image, dict) or not image.get("id"):
        return False
    with _facts_lock:
        f = next((x for x in _facts_data if x.get("id") == image["id"]), None)
        if f is None:
            f = dict(image)
            _facts_data.append(f)
        else:
            f.clear()
            f.update(image)
        _fact_touch(f)
        _save_facts_to_disk()
    return True


FACT_GATE_MIN_SCORE = 0.25


def _fact_gate(text, kind, live):
    cands = rank_by_words(text, live, lambda f: f.get("text", ""), k=5)
    cands = [c for c in cands if c.get("score", 0) >= FACT_GATE_MIN_SCORE
             or len(c.get("why") or []) >= 2]
    if not cands:
        return None
    stored = "\n".join(f"[{c.get('id')}] {c.get('text', '')}" for c in cands)
    try:
        r = _llm_call_json(_FACT_GATE_PROMPT.format(kind=kind or "durable", new=text,
                                                    stored=stored),
                           breaker=False, quiet=True, timeout=120)
    except Exception:
        return None
    if not isinstance(r, dict):
        return None
    action = str(r.get("action") or "").strip().lower()
    target = str(r.get("target") or "").strip().strip("[]")
    if action == "new":
        return {"action": "new", "why": str(r.get("why") or "")[:160]}
    if action not in ("same", "update", "supersede") or target not in {c.get("id") for c in cands}:
        return None
    out = {"action": action, "target": target, "why": str(r.get("why") or "")[:160]}
    if action == "update":
        merged, _h = sanitize_memory_text(r.get("text"))
        if len(merged) < 5:
            return None
        out["text"] = merged
    return out


def _add_fact(text, tags=None, kind="durable", report=None, gate=True, life=None, until=None):
    report = report if isinstance(report, dict) else {}
    text, _hidden = sanitize_memory_text(text)
    if _hidden:
        print(f"[FACTS] {_hidden} invisible character(s) stripped from a "
              f"fact before storing it", file=sys.stderr)
    if not text:
        return None
    now = datetime.now().isoformat()
    text_low = text.lower()

    def _should_count_hit(existing):
        try:
            last = datetime.fromisoformat(existing.get("last_seen", existing.get("ts", "")))
            mins = (datetime.now() - last).total_seconds() / 60.0
            return mins >= FACTS_HITS_COOLDOWN_MIN
        except Exception:
            return True

    with _facts_lock:
        for existing in _facts_data:
            if _fact_live(existing) and existing.get("text", "").lower() == text_low:
                report["action"] = "same"
                if _should_count_hit(existing):
                    existing["hits"] = existing.get("hits", 1) + 1
                    existing["last_seen"] = now
                    _save_facts_to_disk()
                    print(f"[FACTS] reinforce (exact) hits={existing['hits']}: {text[:60]}")
                else:
                    print(f"[FACTS] re-save ignored (cooldown, exact): {text[:60]}")
                return existing

    with _facts_lock:
        similar = rank_by_words(text, [f for f in _facts_data if _fact_live(f)],
                                lambda f: f.get("text", ""), k=1)
        if similar and similar[0].get("score", 0) >= 0.9:
            existing = next((f for f in _facts_data
                             if f.get("id") == similar[0].get("id")), None)
            if existing is not None:
                report["action"] = "same"
                if _should_count_hit(existing):
                    existing["hits"] = existing.get("hits", 1) + 1
                    existing["last_seen"] = now
                    _save_facts_to_disk()
                    print(f"[FACTS] reinforce (words) hits={existing['hits']}: "
                          f"{existing['text'][:60]}")
                return existing

    decision = _fact_gate(text, kind, _live_facts()) if gate else None
    if decision:
        report["gated"] = True
        with _facts_lock:
            tgt = next((f for f in _facts_data if f.get("id") == decision.get("target")), None) \
                if decision.get("target") else None
        if tgt is not None and decision["action"] == "same":
            report.update(decision)
            with _facts_lock:
                if _should_count_hit(tgt):
                    tgt["hits"] = tgt.get("hits", 1) + 1
                tgt["last_seen"] = now
                _save_facts_to_disk()
            print(f"[FACTS] gate: same as [{tgt['id']}]: {text[:60]}")
            return tgt
        if tgt is not None and decision["action"] == "update":
            report.update(decision, before=dict(tgt))
            with _facts_lock:
                hist = list(tgt.get("history") or [])[-(_FACT_PAST_MAX - 1):]
                hist.append({"text": tgt.get("text", ""), "ts": now})
                tgt["history"] = hist
                tgt["text"] = decision["text"]
                tgt["hits"] = tgt.get("hits", 1) + 1
                tgt["last_seen"] = now
                _fact_touch(tgt)
                _save_facts_to_disk()
            print(f"[FACTS] gate: updated [{tgt['id']}]: {decision['text'][:60]}")
            _fact_changed(tgt["id"], hist[-1]["text"], decision["text"])
            return tgt

    fact = {
        "id": str(uuid.uuid4())[:8],
        "text": text,
        "kind": kind if kind in ("durable", "intencion", "estado") else "durable",
        "tags": [t for t in (tags or []) if isinstance(t, str)][:10],
        "ts": now,
        "hits": 1,
        "last_seen": now,
    }
    if life in _FACT_LIVES:
        fact["life"] = life
    if _valid_until(until):
        fact["until"] = until
    with _facts_lock:
        _facts_data.append(fact)
        _save_facts_to_disk()
    if decision and decision.get("action") == "supersede":
        before = _archive_fact(decision["target"], "superseded", by=fact["id"])
        if before is not None:
            with _facts_lock:
                fact["replaces"] = (list(fact.get("replaces") or []) + [decision["target"]])[-_FACT_PAST_MAX:]
                _fact_touch(fact)
                _save_facts_to_disk()
        report.update(decision, before=before)
        _fact_inherit(decision["target"], fact["id"])
        _fact_changed(fact["id"], (before or {}).get("text", ""), text)
        print(f"[FACTS] gate: [{fact['id']}] supersedes [{decision['target']}]: {text[:60]}")
    else:
        report.setdefault("action", "new")
        print(f"[FACTS] +new: {text[:80]}")
    _memory_pressure()
    return fact


def tool_add_fact_checked(text, tags=None, kind=None, life=None, until=None):
    report = {}
    fact = _add_fact(text, tags, kind or "durable", report=report,
                     life=str(life or "").strip().lower(), until=until)
    if fact is None:
        return {"added": False, "error": "empty fact"}
    out = {"added": report.get("action") in ("new", "supersede", None), "fact": fact,
           "memory": report.get("action", "new")}
    if report.get("action") in ("same", "update", "supersede"):
        out["target"] = report.get("target")
        if report.get("why"):
            out["why"] = report["why"]
        return out
    try:
        with _facts_lock:
            others = [f for f in _facts_data if f.get("id") != fact.get("id") and _fact_live(f)]
        near = rank_by_words(fact.get("text", ""), others,
                              lambda f: f.get("text", ""), k=3)
        _best = max((c.get("score", 0) for c in near), default=0)
        related = [{"id": c.get("id"), "text": c.get("text", "")[:160]}
                   for c in near
                   if c.get("score", 0) > 0
                   and (c.get("score", 0) >= 0.5 * _best
                        or len(c.get("why") or []) >= 2)]
        if related and report.get("gated"):
            related = []
        if related:
            out["related_existing"] = related
            out["warning"] = ("These stored facts overlap the new one. "
                              "BEFORE you answer the user: if the new fact "
                              "SUPERSEDES one of them, delete_fact/edit_fact "
                              "the stale one NOW — two contradictory facts "
                              "ride every future turn and poison it. If "
                              "they genuinely coexist, say nothing.")
    except Exception:
        pass
    return out


def _remove_fact(fact_id):
    with _facts_lock:
        idx = next((i for i, f in enumerate(_facts_data)
                    if f.get("id") == fact_id), -1)
        if idx < 0:
            return False
        del _facts_data[idx]
        for f in _facts_data:
            if any((ln or {}).get("to") == fact_id for ln in (f.get("links") or [])):
                f["links"] = [ln for ln in f["links"] if (ln or {}).get("to") != fact_id]
                _fact_touch(f)
        _save_facts_to_disk()
    return True


def _remove_fact_told(fact_id):
    f = next((x for x in _live_facts() if x.get("id") == fact_id), None)
    was, near = (f or {}).get("text", ""), _fact_near(fact_id)
    if not _remove_fact(fact_id):
        return False
    _fact_changed(fact_id, was, "", near=near)
    return True


def _update_fact_told(fact_id, text=None, tags=None, hits=None):
    f = next((x for x in _live_facts() if x.get("id") == fact_id), None)
    was = (f or {}).get("text", "")
    out = _update_fact(fact_id, text=text, tags=tags, hits=hits)
    if out is not None:
        _fact_changed(fact_id, was, out.get("text", ""))
    return out


def _update_fact(fact_id, text=None, tags=None, hits=None):
    with _facts_lock:
        idx = next((i for i, f in enumerate(_facts_data) if f.get("id") == fact_id), -1)
        if idx < 0:
            return None
        fact = _facts_data[idx]
        if text is not None and text.strip() and text.strip() != fact.get("text"):
            if (fact.get("text") or "").strip():
                fact["history"] = (list(fact.get("history") or []) + [{
                    "text": fact["text"], "ts": datetime.now().isoformat()}])[-_FACT_PAST_MAX:]
            fact["text"] = text.strip()
            _fact_touch(fact)
        if tags is not None:
            _tags = [t for t in tags if isinstance(t, str)][:10]
            if _tags != fact.get("tags"):
                fact["tags"] = _tags
                _fact_touch(fact)
        if hits is not None:
            try:
                fact["hits"] = max(1, int(hits))
            except (ValueError, TypeError):
                pass
        fact["last_seen"] = datetime.now().isoformat()
        _save_facts_to_disk()
        return fact


def rank_relevant(query, items, textof, k=5):
    return rank_by_words(query, items, textof, k)

def search_facts(query, n_results=3, min_score=None):
    if not query:
        return []
    all_facts = _live_facts()
    out = rank_by_words(query, all_facts, lambda f: f.get("text", ""), k=n_results)
    _mark_facts_recalled([h.get("id") for h in out])
    return out


def _mark_facts_recalled(ids):
    if not ids:
        return
    now = datetime.now()
    changed = False
    with _facts_lock:
        for f in _facts_data:
            if f.get("id") not in ids:
                continue
            try:
                last = datetime.fromisoformat(f.get("last_recalled", ""))
                if (now - last).total_seconds() / 60 < FACTS_HITS_COOLDOWN_MIN:
                    continue
            except Exception:
                pass
            f["recalls"] = int(f.get("recalls", 0)) + 1
            f["last_recalled"] = now.isoformat()
            changed = True
    if changed:
        _save_facts_to_disk()


def _fact_recency_weight(last_seen):
    try:
        seen = datetime.fromisoformat(last_seen)
        days = max(0.0, (datetime.now() - seen).total_seconds() / 86400.0)
        return 1.0 / (1.0 + days / 30.0)
    except Exception:
        return 0.5


FACTS_CATALOGUE_BYTES = 12000


def facts_catalogue(budget=None):
    budget = budget or FACTS_CATALOGUE_BYTES
    try:
        sql = _get_sql()
        if sql is not None:
            _en_base = sql.count("facts")
            if _en_base != len(_facts_data):
                print(f"[FACTS] memoria {len(_facts_data)} ≠ base {_en_base} "
                      f"→ recargando", file=sys.stderr)
                init_facts()
    except Exception as _e:
        print(f"[FACTS] could not check the store: {_e}", file=sys.stderr)
    all_facts = [f for f in _live_facts() if f.get("life") not in ("volatile", "relevant")]
    if not all_facts:
        return "", 0, 0
    _weight = lambda f: ((f.get("hits", 1) + f.get("recalls", 0))
                         * _fact_recency_weight(
                             f.get("last_seen", f.get("ts", ""))))
    _stable = sorted(all_facts, key=lambda f: (f.get("ts", ""),
                                               f.get("id", "")))
    if sum(len((f.get("text") or "").strip()) + 40 for f in _stable) <= budget:
        all_facts = _stable
    else:
        all_facts.sort(key=_weight, reverse=True)
    def _age(f):
        try:
            return (datetime.now()
                    - datetime.fromisoformat(f.get("ts", ""))).days
        except Exception:
            return None

    lines, used, inside, chosen = [], 0, 0, []
    for f in all_facts:
        t_ = (f.get("text", "") or "").strip().replace("\n", " ")
        if not t_:
            continue
        _k = f.get("kind", "durable")
        _days = _age(f) if _k in ("intencion", "estado") else None
        _mark = ""
        if _days is not None and _days >= 30:
            _mark = (f"   [{_k}, {_days // 30} month(s) ago — ask before "
                     f"taking it as current]")
        elif _k == "intencion":
            _mark = "   [intent]"
        line_ = f"  • [{f.get('id', '?')}] {t_}{_mark}"
        if used + len(line_) > budget and inside:
            break
        lines.append(line_)
        chosen.append(dict(f, text=f"{t_}{_mark}"))
        used += len(line_) + 1
        inside += 1
    tree = _mg.outline(chosen)
    if tree:
        lines = ["  " + ln for ln in tree]
    return "\n".join(lines), inside, len(all_facts) - inside


FACTS_RELEVANT_BYTES = 2500


def facts_relevant(query, shown_ids, since=""):
    rest = [f for f in _live_facts() if f.get("id") not in shown_ids]
    if not rest:
        return []
    fresh = [f for f in rest if since and (f.get("ts") or "") > since]
    picked = {f["id"]: f for f in fresh}
    if query:
        q = str(query)[:600]
        found = []
        for h in rank_by_words(q, [f for f in rest if f["id"] not in picked],
                               lambda f: f.get("text", ""), k=12):
            if h.get("score", 0) > 0:
                picked.setdefault(h["id"], next(f for f in rest if f["id"] == h["id"]))
                found.append(h["id"])
        for f in _mg.siblings(rest, found):
            picked.setdefault(f["id"], f)
        for pk in rank_by_words(q, _mg.package_names(rest), lambda p: p.get("text", ""), k=3):
            if pk.get("score", 0) > 0:
                for f in _mg.inside(rest, pk["id"])[:8]:
                    picked.setdefault(f["id"], f)
    kept, used = [], 0
    for f in picked.values():
        line = f"  • [{f.get('id')}] {(f.get('text') or '').strip()}"
        if used + len(line) > FACTS_RELEVANT_BYTES and kept:
            break
        kept.append(f)
        used += len(line) + 1
    tree = _mg.outline(kept)
    if tree:
        return ["  " + ln for ln in tree]
    return [f"  • [{f.get('id')}] {(f.get('text') or '').strip()}" for f in kept]


def select_facts_for_injection(query, budget=None):
    budget = budget or FACTS_INJECT_BUDGET
    all_facts = _live_facts()
    if not all_facts:
        return []
    pinned = [f for f in all_facts if f.get("hits", 1) >= FACTS_PIN_THRESHOLD]
    rest = [f for f in all_facts if f.get("hits", 1) < FACTS_PIN_THRESHOLD]
    _peso = lambda f: (f.get("hits", 1)
                       * _fact_recency_weight(f.get("last_seen", f.get("ts", ""))))
    pinned.sort(key=_peso, reverse=True)
    sel = [{**f, "_pinned": True} for f in pinned[:budget]]
    gap = budget - len(sel)
    if gap > 0 and rest and query:
        sel += rank_by_words(query[:500], rest, lambda f: f.get("text", ""),
                             k=gap)
    return sel

def _save_lessons_to_disk():
    try:
        sql = _get_sql()
        if sql is not None:
            sql.replace_all("lessons", [(l.get("id", str(i)), l)
                                        for i, l in enumerate(_lessons_data)])
            sql.meta_set("init:LESSONS", datetime.now().isoformat())
        else:
            os.makedirs(hoplita_base(), exist_ok=True)
            with open(LESSONS_META_PATH, "w", encoding="utf-8") as f:
                json.dump({"lessons": _lessons_data}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[LESSONS] ERROR writing to disk ({LESSONS_META_PATH}): {e}", file=sys.stderr)


def init_lessons():
    global _lessons_data
    try:
        sql = _get_sql()
        if sql is None:
            _lessons_data = []
            print("[MCP] Lessons: new (empty)")
            return
        _lessons_data = sorted(sql.load("lessons"),
                               key=lambda l: l.get("created", ""))
        active = sum(1 for l in _lessons_data if not l.get("stale"))
        print(f"[MCP] Lessons (SQLCipher): {len(_lessons_data)} total "
              f"({active} active)")
    except Exception as e:
        print(f"[MCP] ⚠ Lessons load: {e}")

def _llm_max_tokens():
    return CONFIG.getint("CHAT", "max_tokens", fallback=32768)


def _side_timeout(floor):
    try:
        return max(floor, CONFIG.getint("CHAT", "timeout", fallback=floor)) if CONFIG else floor
    except Exception:
        return floor


_LLM_CALL_FAILS = {"count": 0, "limit": 3, "disabled": False,
                   "last_error": "", "since": ""}


_TOKENS_LOCK = threading.Lock()
_TOKENS_STORE = "token_usage"
_TOKENS_KEEP_DAYS = 400
_tokens_cache = None


def _tokens_load():
    global _tokens_cache
    if _tokens_cache is not None:
        return _tokens_cache
    _tokens_cache = {}
    try:
        sql = _get_sql()
        if sql is not None:
            legacy = []
            for r in sql.load(_TOKENS_STORE):
                if not (isinstance(r, dict) and r.get("model")):
                    continue
                if r.get("day"):
                    _tokens_cache[(r["model"], r["day"])] = {
                        "calls": int(r.get("calls", 0)),
                        "prompt": int(r.get("prompt", 0)),
                        "completion": int(r.get("completion", 0))}
                else:
                    legacy.append(r)
            if legacy:
                day0 = ((sql.meta_get("tokens:since") or "")[:10]
                        or datetime.now().strftime("%Y-%m-%d"))
                for r in legacy:
                    k = (r["model"], day0)
                    row = _tokens_cache.setdefault(
                        k, {"calls": 0, "prompt": 0, "completion": 0})
                    row["calls"] += int(r.get("calls", 0))
                    row["prompt"] += int(r.get("prompt", 0))
                    row["completion"] += int(r.get("completion", 0))
                    sql.delete(_TOKENS_STORE, r["model"])
                    sql.upsert(_TOKENS_STORE, f"{r['model']}|{day0}",
                               dict(row, model=r["model"], day=day0))
    except Exception:
        pass
    return _tokens_cache


_tokens_ids = None


def _tokens_ids_load():
    global _tokens_ids
    if _tokens_ids is None:
        _tokens_ids = {}
        try:
            sql = _get_sql()
            raw = (sql.meta_get("tokens:ids") if sql is not None else "") or ""
            _tokens_ids = dict(json.loads(raw)) if raw else {}
        except Exception:
            _tokens_ids = {}
    return _tokens_ids


def _count_tokens(model, usage, sent=""):
    try:
        model = (model or "").strip() or "?"
        sent = (sent or "").strip()
        if sent and sent != model:
            with _TOKENS_LOCK:
                ids = _tokens_ids_load()
                if ids.get(model) != sent:
                    ids[model] = sent
                    sql = _get_sql()
                    if sql is not None:
                        sql.meta_set("tokens:ids", json.dumps(ids, ensure_ascii=False))
        if sent:
            model = sent
        u = usage or {}
        p = int(u.get("prompt_tokens") or 0)
        c = int(u.get("completion_tokens") or 0)
        if p <= 0 and c <= 0:
            return
        day = datetime.now().strftime("%Y-%m-%d")
        with _TOKENS_LOCK:
            cache = _tokens_load()
            row = cache.setdefault((model, day),
                                   {"calls": 0, "prompt": 0, "completion": 0})
            row["calls"] += 1
            row["prompt"] += p
            row["completion"] += c
            sql = _get_sql()
            if sql is not None:
                sql.upsert(_TOKENS_STORE, f"{model}|{day}",
                           dict(row, model=model, day=day))
                if not (sql.meta_get("tokens:since") or ""):
                    sql.meta_set("tokens:since", _chat_now_iso())
                _floor = (datetime.now()
                          - timedelta(days=_TOKENS_KEEP_DAYS)
                          ).strftime("%Y-%m-%d")
                for (m_, d_) in [k for k in cache if k[1] < _floor]:
                    cache.pop((m_, d_), None)
                    sql.delete(_TOKENS_STORE, f"{m_}|{d_}")
    except Exception:
        pass


def _tokens_model_names():
    names = {}
    try:
        for sec in (CONFIG.sections() if CONFIG else []):
            if not sec.lower().startswith("model:"):
                continue
            mid = (_resolve_endpoint(sec)[2] or "").strip()
            if mid:
                names.setdefault(mid, sec.split(":", 1)[1].strip())
        with _TOKENS_LOCK:
            ids = dict(_tokens_ids_load())
        for answered, sent in ids.items():
            if answered not in names and sent in names:
                names[answered] = names[sent]
    except Exception:
        pass
    return names


def tokens_stats():
    with _TOKENS_LOCK:
        data = {k: dict(v) for k, v in _tokens_load().items()}
    per_model = {}
    days = []
    for (m, d), v in data.items():
        agg = per_model.setdefault(
            m, {"calls": 0, "prompt": 0, "completion": 0})
        for k in ("calls", "prompt", "completion"):
            agg[k] += v[k]
        days.append(dict(v, model=m, day=d,
                         total=v["prompt"] + v["completion"]))
    names = _tokens_model_names()
    with _TOKENS_LOCK:
        ids = dict(_tokens_ids_load())
    for r in days:
        r["name"] = names.get(r["model"], "")
        r["sent"] = ids.get(r["model"], "")
    rows = [dict(v, model=m, name=names.get(m, ""), sent=ids.get(m, ""),
                 total=v["prompt"] + v["completion"])
            for m, v in per_model.items()]
    rows.sort(key=lambda r: r["total"], reverse=True)
    days.sort(key=lambda r: (r["day"], r["model"]))
    since = ""
    try:
        sql = _get_sql()
        if sql is not None:
            since = sql.meta_get("tokens:since") or ""
    except Exception:
        pass
    return {"since": since, "models": rows, "days": days,
            "total": sum(r["total"] for r in rows)}


def tokens_reset():
    global _tokens_cache
    with _TOKENS_LOCK:
        n = len({m for (m, _d) in _tokens_load()})
        _tokens_cache = {}
        try:
            sql = _get_sql()
            if sql is not None:
                for r in sql.load(_TOKENS_STORE):
                    if isinstance(r, dict) and r.get("model"):
                        sql.delete(
                            _TOKENS_STORE,
                            f"{r['model']}|{r['day']}" if r.get("day")
                            else r["model"])
                sql.meta_set("tokens:since", _chat_now_iso())
        except Exception:
            pass
    return {"reset": True, "models_cleared": n}


def _llm_breaker_rearm(why=""):
    was = bool(_LLM_CALL_FAILS.get("disabled"))
    prev = _LLM_CALL_FAILS.get("last_error", "")
    _LLM_CALL_FAILS["count"] = 0
    _LLM_CALL_FAILS["disabled"] = False
    if was:
        print(f"[LESSONS] breaker rearmed ({why or 'explicit pass'}); "
              f"it had tripped on: {prev or 'unknown'}", file=sys.stderr)
    return {"was_tripped": was, "previous_error": prev} if was else None


def _extract_json_block(text, last=False):
    hits = []
    starts = sorted(
        (i0, op, cl) for op, cl in (("{", "}"), ("[", "]"))
        for i0 in [text.find(op)] if i0 != -1)
    if last:
        starts = sorted(
            (i, op, cl) for op, cl in (("{", "}"), ("[", "]"))
            for i, ch in enumerate(text) if ch == op)
    _skip_until = -1
    for i0, opener, closer in starts:
        if i0 <= _skip_until:
            continue
        depth = 0
        for i in range(i0, len(text)):
            if text[i] == opener: depth += 1
            elif text[i] == closer:
                depth -= 1
                if depth == 0:
                    try:
                        hits.append(json.loads(text[i0:i + 1]))
                        _skip_until = i
                    except Exception:
                        pass
                    break
        if hits and not last:
            return hits[0]
    return hits[-1] if hits else None


_JSON_CALLERS = {"pick_skill_for": "SKILL-PICK", "pick_for_turn": "SKILL-PICK", "_pick": "ESCALATE",
                 "_extract_lessons_from_experience": "LESSONS",
                 "_decide_lesson_action": "LESSONS", "curate_memory": "MEMORY-CURATE",
                 "curate_lessons": "LESSONS-MERGE", "curate_fact_dups": "FACTS-DEDUP"}


_NO_THINK_EXTRA = {"response_format": {"type": "json_object"},
                   "chat_template_kwargs": {"enable_thinking": False}}
_EXTRA_REJECTED = {}
_EXTRA_NAMED = {}
_JSON_MODE_BROKEN = {}


def _json_mode_corrupt(obj):
    return isinstance(obj, dict) and any(
        not k or not (k[0].isalpha() or k[0] == "_") for k in obj)


def _norm_base(base_url):
    return (base_url or "").rstrip("/").lower()


def _llm_call_json(prompt, max_tokens=None, timeout=60, breaker=True,
                   _grew=False, _who=None, quiet=False, _follow=None,
                   system=None, endpoint=None, usage_sink=None):
    if breaker and _LLM_CALL_FAILS["disabled"]:
        return None
    if _who is None:
        try:
            _caller = sys._getframe(1).f_code.co_name
        except Exception:
            _caller = ""
        _who = _JSON_CALLERS.get(_caller, (_caller or "side-call").upper().strip("_"))
    try:
        base_url, api_key, model = endpoint or _resolve_endpoint("MEMORY")
    except Exception as _e:
        print(f"[{_who}] no LLM endpoint: {_e}")
        return None
    if not model:
        return None
    if max_tokens is None:
        max_tokens = _llm_max_tokens()
    _json_rule = ("Respond DIRECTLY with valid pure JSON. "
                  "Do NOT include intermediate reasoning. "
                  "Do NOT use <think> tags, markdown, or prose before or after. "
                  "Only the JSON, ready for json.loads().")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content":
                (f"{system.rstrip()}\n\n{_json_rule}" if system else _json_rule)},
            {"role": "user", "content": prompt},
        ] + list(_follow or []),
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }

    def _ask_again(reasoning_text, what):
        if not quiet:
            print(f"[{_who}] {what} (finish_reason={finish}, "
                  f"{len(reasoning_text)} chars of reasoning) — asking once "
                  f"more for the object itself.")
        return _llm_call_json(
            prompt, max_tokens=max(max_tokens, 2000), timeout=timeout,
            breaker=breaker, _grew=True, _who=_who, quiet=quiet, system=system,
            endpoint=endpoint, usage_sink=usage_sink,
            _follow=[{"role": "assistant", "content": reasoning_text[:6000]},
                     {"role": "user", "content":
                      "That was your reasoning, not an answer. Write ONLY the "
                      "JSON object now — no reasoning, no prose, nothing "
                      "before or after it."},
                     {"role": "assistant", "content": "{"}])

    def _trip(why=""):
        if why:
            _LLM_CALL_FAILS["last_error"] = str(why)[:300]
        if not breaker:
            return
        _LLM_CALL_FAILS["count"] += 1
        if _LLM_CALL_FAILS["count"] >= _LLM_CALL_FAILS["limit"]:
            _LLM_CALL_FAILS["disabled"] = True
            _LLM_CALL_FAILS["since"] = _chat_now_iso()
            print(f"[{_who}] Circuit breaker: {_LLM_CALL_FAILS['count']} failures "
                  f"in a row → helper disabled for the REST OF THIS PASS. "
                  f"The next explicit pass rearms it. "
                  f"Likely cause: model stuck in thinking, max_tokens too short, "
                  f"or a buggy LLM server. Check the messages above.")

    try:
        _json_mode = not _JSON_MODE_BROKEN.get(_norm_base(base_url))
        raw = _llm_chat_with_tools(payload["messages"], None, timeout=timeout,
                                   base_url=base_url, api_key=api_key,
                                   model=model, temperature=0.2,
                                   max_tokens=max_tokens,
                                   extra=(_NO_THINK_EXTRA if _json_mode else
                                          {k: v for k, v in _NO_THINK_EXTRA.items()
                                           if k != "response_format"}))
        raw_json = {"usage": (raw or {}).get("usage") or {}}
        if usage_sink is not None:
            try:
                usage_sink(raw_json["usage"])
            except Exception:
                pass
        msg = (raw or {}).get("message") or {}
        finish = (raw or {}).get("finish_reason") or "?"
        if _follow and _follow[-1].get("role") == "assistant" \
                and isinstance(msg.get("content"), str) and msg.get("content"):
            _pre = str(_follow[-1].get("content") or "")
            if _pre and not msg["content"].lstrip().startswith(_pre):
                msg = {**msg, "content": _pre + msg["content"]}
        content_raw = msg.get("content", "") or ""

        def _plain_again(why):
            if not _json_mode or _JSON_MODE_BROKEN.get(_norm_base(base_url)):
                return False
            _JSON_MODE_BROKEN[_norm_base(base_url)] = str(why)[:200]
            print(f"[{_who}] under the server's JSON mode: {why} — asked again "
                  f"without it, and never with it again on {base_url}.")
            return True

        def _again():
            return _llm_call_json(prompt, max_tokens=max_tokens, timeout=timeout,
                                  breaker=breaker, _grew=_grew, _who=_who, quiet=quiet,
                                  _follow=_follow, system=system, endpoint=endpoint,
                                  usage_sink=usage_sink)
        reasoning = msg.get("reasoning_content", "") or msg.get("reasoning", "") or ""

        def _cut_retry(what):
            _mt = max(max_tokens * 2,
                      max_tokens + len(reasoning or content_raw) // 3)
            if not quiet:
                print(f"[{_who}] {what} was CUT at max_tokens={max_tokens} "
                  f"(finish_reason=length) — retrying once at {_mt}.")
            return _llm_call_json(prompt, max_tokens=_mt,
                                  timeout=timeout, breaker=breaker, _grew=True,
                                  _who=_who, quiet=quiet, system=system,
                                  endpoint=endpoint, usage_sink=usage_sink)

        if not content_raw and not reasoning:
            usage = raw_json.get("usage", {})
            other_keys = [k for k in msg.keys() if k not in ("role", "content", "tool_calls")]
            if not quiet:
                print(f"[{_who}] LLM content empty. finish_reason={finish} "
                  f"usage={usage} other_keys={other_keys}")
            if finish == "length" and not _grew:
                return _cut_retry("the whole budget went to reasoning: it")
            if _plain_again(f"empty answer (finish_reason={finish})"):
                return _again()
            _trip(f"empty answer (finish_reason={finish})")
            return None
        if not content_raw and reasoning:
            _rescued = _extract_json_block(reasoning, last=True)
            if _rescued is not None:
                print(f"[{_who}] answer rescued from reasoning_content "
                      f"({len(reasoning)} chars, no visible response).")
                _LLM_CALL_FAILS["count"] = 0
                return _rescued
            if not quiet:
                print(f"[{_who}] LLM only reasoning ({len(reasoning)} chars in "
                  f"reasoning_content), no visible response.")
            if finish == "length" and not _grew:
                return _cut_retry("the answer")
            if not _grew:
                return _ask_again(reasoning, "the model only reasoned")
            _trip("the model only produced reasoning, no answer")
            return None

        content = re.sub(r"<think>.*?</think>", "", content_raw, flags=re.DOTALL | re.IGNORECASE)
        content = re.sub(r"<think>.*$", "", content, flags=re.DOTALL | re.IGNORECASE)
        content = content.strip()

        if not content:
            _rescued = _extract_json_block(content_raw, last=True)
            if _rescued is not None:
                print(f"[{_who}] answer rescued from inside <think> "
                      f"({len(content_raw)} chars, nothing after).")
                _LLM_CALL_FAILS["count"] = 0
                return _rescued
            raw_len = len(content_raw)
            if not quiet:
                print(f"[{_who}] LLM generated {raw_len} chars but ALL was internal reasoning "
                  f"(<think> tags) with no JSON after. The model didn't complete the "
                  f"response — raise max_tokens or use a less verbose model for lessons.")
            if finish == "length" and not _grew:
                return _cut_retry("the answer")
            if not _grew:
                return _ask_again(content_raw, "all of it was <think>")
            _trip("all of it was <think>: raise max_tokens or use a less "
                  "verbose model")
            return None

        parsed = _extract_json_block(content)
        if parsed is not None and _json_mode_corrupt(parsed) \
                and _plain_again(f"mangled object {content[:80]!r}"):
            return _again()
        if parsed is not None:
            _LLM_CALL_FAILS["count"] = 0
            return parsed
        if finish == "length" and not _grew:
            return _cut_retry("the JSON")
        if not quiet:
            print(f"[{_who}] LLM didn't return parseable JSON "
              f"(finish_reason={finish}): {content[:200]!r}")
        if finish != "length" and _plain_again(f"unparseable JSON: {content[:80]!r}"):
            return _again()
        _trip(f"unparseable JSON (finish_reason={finish}): {content[:120]!r}")
        return None
    except requests.exceptions.Timeout:
        if not quiet:
            print(f"[{_who}] LLM timeout {timeout}s")
        _trip(f"timeout after {timeout}s")
        return None
    except Exception as e:
        if not quiet:
            print(f"[{_who}] LLM error: {e}")
        _trip(str(e))
        return None


_LAST_WIRE = {}
_LAST_WIRE_MAX = 32


def _compact_timeout():
    chat_t = CONFIG.getint("CHAT", "timeout", fallback=120) if CONFIG else 120
    own = CONFIG.getint("CHAT", "compact_timeout", fallback=0) if CONFIG else 0
    return own if own > 0 else max(900, chat_t)


_VISION_DESC = None
_VISION_LOCK = threading.Lock()
_VISION_PROMPT = (
    "Describe this image for a model that cannot see it and must work from "
    "your words alone. Everything that matters: all visible text verbatim, "
    "numbers, the elements of an interface and where they are, people, "
    "objects, colours that carry meaning, the layout. Complete and precise; "
    "no preamble, no opinion.")


def _background_model_name():
    import hoplita_llmcfg as _lc
    named = ((CONFIG.get("MEMORY", "model", fallback="") or "").strip()
             if CONFIG is not None and CONFIG.has_section("MEMORY") else "")
    if named:
        return named
    return _lc.base_alias(CONFIG) or _resolve_endpoint("API")[2] or "?"


def _vision_describer(blind_model=""):
    import hoplita_llmcfg as _lc
    if CONFIG is None:
        return None
    want = (CONFIG.get("CHAT", "vision_model", fallback="") or "").strip()
    if want.lower() == "none":
        return None
    cands = []
    if want:
        sec = _lc.model_section(CONFIG, want)
        if sec:
            cands.append(_resolve_endpoint(sec))
    else:
        cands.append(_resolve_endpoint("API"))
        for _n, m in _model_pool().items():
            cands.append((m["base_url"], m["api_key"], m["model"]))
    for u, k, m in cands:
        if m and m.strip() != (blind_model or "").strip() and _lc.model_sees(CONFIG, u, m):
            return u, k, m
    return None


def _vision_cache():
    global _VISION_DESC
    if _VISION_DESC is None:
        try:
            p = os.path.join(hoplita_base(), "vision_descriptions.json")
            with open(p, encoding="utf-8") as fh:
                _VISION_DESC = json.load(fh)
        except Exception:
            _VISION_DESC = {}
    return _VISION_DESC


def _vision_cache_save():
    try:
        d = _vision_cache()
        if len(d) > 500:
            for k_ in list(d)[:len(d) - 500]:
                d.pop(k_, None)
        p = os.path.join(hoplita_base(), "vision_descriptions.json")
        with open(p + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False)
        os.replace(p + ".tmp", p)
    except Exception as e:
        print(f"[VISION] could not keep the descriptions: {e}", file=sys.stderr)


def _describe_images_for(messages, blind_model):
    desc = _vision_describer(blind_model)
    if not desc:
        return messages, 0
    d_url, d_key, d_model = desc
    out, n_new, n = [], 0, 0
    for m in messages or []:
        c = m.get("content") if isinstance(m, dict) else None
        if not (isinstance(c, list) and any(isinstance(p, dict) and "image" in str(p.get("type", ""))
                                            for p in c)):
            out.append(m)
            continue
        parts = []
        for p in c:
            if not (isinstance(p, dict) and "image" in str(p.get("type", ""))):
                parts.append(p)
                continue
            key = hashlib.sha256(json.dumps(p, sort_keys=True).encode()).hexdigest()
            with _VISION_LOCK:
                text = _vision_cache().get(key)
            if text is None:
                try:
                    r = _llm_chat_with_tools(
                        [{"role": "user", "content": [{"type": "text", "text": _VISION_PROMPT}, p]}],
                        None, base_url=d_url, api_key=d_key, model=d_model)
                    text = ((r or {}).get("message") or {}).get("content") or ""
                    text = text.strip()
                except Exception as e:
                    print(f"[VISION] {d_model} could not describe a picture: {e}", file=sys.stderr)
                    text = ""
                if text:
                    with _VISION_LOCK:
                        _vision_cache()[key] = text
                        _vision_cache_save()
                    n_new += 1
            if text:
                parts.append({"type": "text", "text":
                              f"[image described by {d_model} for {blind_model}, which "
                              f"cannot see images]\n{text}"})
                n += 1
            else:
                parts.append(p)
        out.append(dict(m, content=parts))
    if n_new:
        try:
            _ctx = getattr(_ORCH, "ctx", None)
            if _ctx is not None:
                _ctx.emit({"event": "image_described", "by": d_model,
                           "for": blind_model, "n": n_new})
        except Exception:
            pass
    return out, n


_SERVER_VISION = {}
_IMAGES_REFUSED = {}
_IMAGES_REFUSED_FOR_S = 3600


def _carries_images(messages):
    return any(isinstance(m, dict) and isinstance(m.get("content"), list)
               and any(isinstance(p, dict) and "image" in str(p.get("type", ""))
                       for p in m["content"]) for m in messages or [])


def _refuses_images(status, body):
    if status not in (400, 404, 415, 422):
        return False
    b = (body or "").lower()
    return any(w in b for w in ("image", "vision", "multimodal", "visual"))


def _without_images(messages, model, why):
    import fed_agent as _fa
    messages, _n_desc = _describe_images_for(messages, model)
    messages, _paths = _park_images(messages, model, why)
    messages, _n_img = _fa.strip_images(messages, model)
    print(f"[VISION] {model} {why}: {_n_desc} image(s) described, "
          f"{len(_paths)} kept as a file, {_n_img} replaced by a note")
    _ctx = getattr(_ORCH, "ctx", None)
    if _paths and _ctx is not None and not getattr(_ctx, "_told_not_seen", False):
        _ctx._told_not_seen = True
        try:
            _ctx.emit({"event": "image_not_seen", "model": model,
                       "server": why.startswith("is served"),
                       "path": _paths[-1], "n": len(_paths)})
        except Exception:
            pass
    return messages


def _server_says_blind(base_url, api_key, model):
    import hoplita_llmcfg
    if hoplita_llmcfg.lend_of_url(base_url):
        return False
    key = f"{base_url}|{model}"
    now = time.time()
    _ref = _IMAGES_REFUSED.get(key)
    if _ref and now - _ref < _IMAGES_REFUSED_FOR_S:
        return True
    hit = _SERVER_VISION.get(key)
    if hit and now - hit[0] < 120:
        return hit[1] is False
    sees = None
    try:
        root = base_url[:-3] if base_url.rstrip("/").endswith("/v1") else base_url
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        r = _http().get(root.rstrip("/") + "/props", headers=headers, timeout=4)
        if r.status_code == 200:
            mod = (r.json() or {}).get("modalities")
            if isinstance(mod, dict) and "vision" in mod:
                sees = bool(mod.get("vision"))
    except Exception:
        sees = None
    _SERVER_VISION[key] = (now, sees)
    return sees is False


_OLLAMA_WINDOW = {}
_NOT_OLLAMA = {}


def _ollama_window(base_url, api_key, model):
    key = f"{base_url}|{model}"
    now = time.time()
    hit = _OLLAMA_WINDOW.get(key)
    if hit and now - hit[0] < 60:
        return hit[1]
    root = base_url[:-3] if base_url.rstrip("/").endswith("/v1") else base_url
    root = root.rstrip("/")
    if _NOT_OLLAMA.get(root):
        return 0
    window = 0
    try:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        _v = _http().get(root + "/api/version", headers=headers, timeout=4)
        try:
            _is_ollama = _v.status_code == 200 and "version" in (_v.json() or {})
        except Exception:
            _is_ollama = False
        if not _is_ollama:
            _NOT_OLLAMA[root] = True
        if _is_ollama:
            for attempt in (0, 1):
                ps = _http().get(root + "/api/ps", headers=headers, timeout=4).json() or {}
                own = next((m for m in ps.get("models") or []
                            if model in (m.get("name"), m.get("model"))), None)
                if own is not None:
                    window = int(own.get("context_length") or 0)
                    break
                if attempt == 0:
                    _http().post(root + "/api/generate", json={"model": model},
                                 headers=headers, timeout=300)
    except Exception:
        window = 0
    _OLLAMA_WINDOW[key] = (now, window)
    return window


_SERVER_TOOLS = {}


def _server_says_no_tools(base_url, api_key, model):
    import hoplita_llmcfg
    if hoplita_llmcfg.lend_of_url(base_url):
        return False
    key = f"{base_url}|{model}"
    now = time.time()
    hit = _SERVER_TOOLS.get(key)
    if hit and now - hit[0] < 120:
        return hit[1] is False
    takes = None
    try:
        root = base_url[:-3] if base_url.rstrip("/").endswith("/v1") else base_url
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        r = _http().post(root.rstrip("/") + "/api/show", json={"model": model},
                         headers=headers, timeout=4)
        if r.status_code == 200:
            caps = (r.json() or {}).get("capabilities")
            if isinstance(caps, list):
                takes = "tools" in caps
    except Exception:
        takes = None
    _SERVER_TOOLS[key] = (now, takes)
    return takes is False


class ModelTakesNoTools(Exception):
    no_retry = True


class PromptCannotFit(Exception):
    no_retry = True


_CHARS_PER_TOKEN = {}
_CHARS_PER_TOKEN_FIRST = 3.5


def _prompt_chars(messages, tools):
    return _estimate_prompt_tokens(messages, tools) * 4


def _prompt_tokens_ahead(base_url, model, messages, tools, optimistic=False):
    ratio = _CHARS_PER_TOKEN.get(f"{base_url}|{model}",
                                 4.0 if optimistic else _CHARS_PER_TOKEN_FIRST)
    return int(_prompt_chars(messages, tools) / ratio * (1.0 if optimistic else 1.03)) + 1


def _learn_token_ratio(base_url, model, messages, tools, usage):
    pt = int((usage or {}).get("prompt_tokens") or 0)
    if pt < 1000 or (usage or {}).get("estimated"):
        return
    r = _prompt_chars(messages, tools) / pt
    if not 1.0 <= r <= 8.0:
        return
    key = f"{base_url}|{model}"
    old = _CHARS_PER_TOKEN.get(key)
    _CHARS_PER_TOKEN[key] = r if old is None else old * 0.7 + r * 0.3


def _check_fits(base_url, api_key, model, messages, tools, max_tokens):
    window = _ollama_window(base_url, api_key, model)
    ollama = window > 0
    if not ollama:
        window = _window_known(base_url, api_key, model)
    if window <= 0:
        return None
    prompt = _prompt_tokens_ahead(base_url, model, messages, tools)
    reply = int(max_tokens or 0)
    if ollama:
        reply = min(reply, window // 2)
    if prompt + reply <= window:
        return None
    fits = _reply_that_fits(prompt, reply, window)
    if fits:
        return fits
    fixed = _prompt_tokens_ahead(
        base_url, model, [m for m in messages if m.get("role") == "system"], tools,
        optimistic=True)
    if ollama and fixed + reply > window:
        raise PromptCannotFit(
            f"Ollama runs {model} with a {window}-token window, and HOPLITA's "
            f"instructions and tools alone are about {fixed} tokens: Ollama would "
            f"cut them and the model would answer without them. Give it a bigger "
            f"window — 32768 or more — in the Ollama app (Settings → Context "
            f"length) or with OLLAMA_CONTEXT_LENGTH=32768 where Ollama starts, "
            f"then restart Ollama.")
    if not ollama and fixed + _REPLY_FLOOR > window:
        raise PromptCannotFit(
            f"{model} runs with a {window}-token window, and HOPLITA's "
            f"instructions and tools alone are about {fixed} tokens: no "
            f"compaction makes room. Run it with a bigger window.")
    raise ContextOverflow(prompt, reply, window)


def _park_images(messages, model, why):
    out, paths = [], []
    for m in messages or []:
        c = m.get("content") if isinstance(m, dict) else None
        if not (isinstance(c, list) and any(isinstance(p, dict) and "image" in str(p.get("type", ""))
                                            for p in c)):
            out.append(m)
            continue
        parts = []
        for p in c:
            if not (isinstance(p, dict) and "image" in str(p.get("type", ""))):
                parts.append(p)
                continue
            path = ""
            try:
                url = str(((p.get("image_url") or {}).get("url")) or "")
                head, _, b64 = url.partition(",")
                if head.startswith("data:") and b64:
                    ext = {"image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp"}.get(
                        head[5:].split(";")[0], ".png")
                    raw = base64.b64decode(b64)
                    d = os.path.join(hoplita_base(), "attachments")
                    os.makedirs(d, exist_ok=True)
                    path = os.path.join(d, hashlib.sha256(raw).hexdigest()[:24] + ext)
                    if not os.path.exists(path):
                        with open(path, "wb") as fh:
                            fh.write(raw)
            except Exception as e:
                print(f"[VISION] could not keep a picture as a file: {e}", file=sys.stderr)
                path = ""
            if path:
                paths.append(path)
                parts.append({"type": "text", "text":
                              f"[picture not shown to you: {model} {why}. It is saved at "
                              f"{path} — do not look for it anywhere else. Tell the person "
                              f"you cannot see pictures; when a tool can do what they asked "
                              f"from the file (OCR, for example), use it on that path.]"})
            else:
                parts.append(p)
        out.append(dict(m, content=parts))
    return out, paths


def _msgs_without_ts(messages):
    return [{k: v for k, v in m.items() if k != "ts"} if isinstance(m, dict) and "ts" in m else m
            for m in (messages or [])]


_STREAM_REFUSED = {}


class _StreamError(Exception):
    pass


class _ChatReply:

    def __init__(self, status_code, text="", data=None, clock=None):
        self.status_code = status_code
        self.text = text
        self._data = data
        self.clock = clock or {}

    def json(self):
        if self._data is not None:
            return self._data
        return json.loads(self.text or "{}")


def _merge_tool_delta(calls, frag):
    idx = frag.get("index")
    cur = None
    if isinstance(idx, int):
        cur = next((c for c in calls if c["_i"] == idx), None)
    elif frag.get("id"):
        cur = next((c for c in calls if c.get("id") == frag["id"]), None)
    if cur is None:
        cur = {"_i": idx if isinstance(idx, int) else len(calls), "id": "",
               "type": "function", "function": {"name": "", "arguments": ""}}
        calls.append(cur)
    if frag.get("id") and not cur["id"]:
        cur["id"] = frag["id"]
    if frag.get("type"):
        cur["type"] = frag["type"]
    fn = frag.get("function") or {}
    name = fn.get("name")
    if name and name != cur["function"]["name"]:
        cur["function"]["name"] += name
    args = fn.get("arguments")
    if args:
        cur["function"]["arguments"] += args if isinstance(args, str) else json.dumps(args)


def _add_parts(parts, value):
    got = False
    for piece in value if isinstance(value, list) else [value]:
        if isinstance(piece, str):
            piece = {"type": "text", "text": piece}
        if not isinstance(piece, dict):
            continue
        kind = piece.get("type")
        last = parts[-1] if parts and parts[-1].get("type") == kind else None
        inner = piece.get(kind) if kind in ("thinking", "reasoning") else None
        if isinstance(inner, list):
            if last is not None and isinstance(last.get(kind), list):
                _add_parts(last[kind], inner)
            else:
                mine = []
                _add_parts(mine, inner)
                parts.append(dict(piece, **{kind: mine}))
            got = got or bool(inner)
        elif isinstance(inner, str) or (inner is None and isinstance(piece.get("text"), str)):
            field = kind if isinstance(inner, str) else "text"
            if last is not None and isinstance(last.get(field), str):
                last[field] += piece[field]
            else:
                parts.append(dict(piece))
            got = got or bool(piece[field])
        else:
            parts.append(dict(piece))
            got = True
    return got


def _read_stream(r, t_sent):
    content, reasoning, rkey = [], [], "reasoning_content"
    calls, finish, usage, timings, model, cid = [], "", None, None, "", ""
    parts = []
    t_first = t_last = None
    pieces = 0
    for raw in r.iter_lines():
        if not raw:
            continue
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        if not line.startswith("data:"):
            continue
        body = line[5:].strip()
        if body == "[DONE]":
            break
        try:
            ch = json.loads(body)
        except ValueError:
            continue
        if isinstance(ch.get("error"), (dict, str)):
            raise _StreamError(json.dumps({"error": ch["error"]}))
        model = ch.get("model") or model
        cid = ch.get("id") or cid
        if isinstance(ch.get("usage"), dict):
            usage = ch["usage"]
        if isinstance(ch.get("timings"), dict):
            timings = ch["timings"]
        for c in ch.get("choices") or []:
            d = c.get("delta") or c.get("message") or {}
            got = False
            if isinstance(d.get("content"), str) and d["content"]:
                if parts:
                    _add_parts(parts, d["content"])
                else:
                    content.append(d["content"])
                got = True
            elif d.get("content"):
                if content:
                    _add_parts(parts, "".join(content))
                    content = []
                got = _add_parts(parts, d["content"])
            for k in ("reasoning_content", "reasoning"):
                if isinstance(d.get(k), str) and d[k]:
                    reasoning.append(d[k])
                    rkey = k
                    got = True
            for frag in d.get("tool_calls") or []:
                _merge_tool_delta(calls, frag)
                got = True
            if got:
                now = time.time()
                t_first = t_first or now
                t_last = now
                pieces += 1
            if c.get("finish_reason"):
                finish = c["finish_reason"]
    msg = {"role": "assistant", "content": parts or "".join(content)}
    if reasoning:
        msg[rkey] = "".join(reasoning)
    if calls:
        for c in calls:
            c.pop("_i", None)
        msg["tool_calls"] = calls
    data = {"id": cid, "model": model,
            "choices": [{"index": 0, "message": msg, "finish_reason": finish}]}
    if usage is not None:
        data["usage"] = usage
    if timings is not None:
        data["timings"] = timings
    return data, {"sent": t_sent, "first": t_first, "last": t_last, "pieces": pieces}


_STREAM_MAY_REFUSE = (400, 404, 405, 415, 422, 500, 501)
_STREAM_ANSWERED = set()


def _chat_post(base_url, payload, headers, timeout):
    url = f"{base_url}/chat/completions"
    key = _norm_base(base_url)
    if _STREAM_REFUSED.get(key):
        r = _http().post(url, json=payload, headers=headers, timeout=timeout)
        return _ChatReply(r.status_code, r.text or "")
    sp = dict(payload, stream=True, stream_options={"include_usage": True})
    proof = f"{key}|{payload.get('model')}"
    t0 = time.time()

    def _whole(why):
        r2 = _http().post(url, json=payload, headers=headers, timeout=timeout)
        w = _ChatReply(r2.status_code, r2.text or "")
        try:
            m2 = ((w.json().get("choices") or [{}])[0].get("message") or {}) \
                if r2.status_code == 200 else {}
        except ValueError:
            m2 = {}
        w.holds = bool(m2.get("content") or m2.get("tool_calls")
                       or m2.get("reasoning_content") or m2.get("reasoning"))
        if w.holds:
            _STREAM_REFUSED[key] = str(why)[:200]
            print(f"[LLM] {base_url} answered a streamed call with {str(why)[:120]!r} "
                  f"and the same call whole with an answer: asked without stream "
                  f"from now on.", file=sys.stderr)
        return w

    r = _http().post(url, json=sp, headers=headers, timeout=timeout, stream=True)
    try:
        if r.status_code != 200:
            text = r.text or ""
            if (r.status_code in _STREAM_MAY_REFUSE and proof not in _STREAM_ANSWERED
                    and not _context_overflow_of(text)):
                return _whole(text or f"HTTP {r.status_code}")
            return _ChatReply(r.status_code, text)
        if "text/event-stream" not in (r.headers.get("Content-Type") or "").lower():
            _STREAM_ANSWERED.add(proof)
            return _ChatReply(r.status_code, r.text or "")
        try:
            data, clock = _read_stream(r, t0)
        except _StreamError as e:
            return _ChatReply(500, str(e))
        m = data["choices"][0]["message"]
        if not (m.get("content") or m.get("tool_calls") or m.get("reasoning_content")
                or m.get("reasoning")):
            w = _whole("an empty stream")
            if w.holds:
                return w
        _STREAM_ANSWERED.add(proof)
        return _ChatReply(200, "", data, clock)
    finally:
        r.close()


def _client_timings(clock, usage):
    first, last, sent = clock.get("first"), clock.get("last"), clock.get("sent")
    if not (first and last and sent) or clock.get("pieces", 0) < 3:
        return {}
    out = {}
    ct = int(usage.get("completion_tokens") or 0)
    if ct and last - first >= 0.05:
        out["decode_tokens"] = ct
        out["decode_s"] = round(last - first, 3)
    pt = int(usage.get("prompt_tokens") or 0) if not usage.get("estimated") else 0
    if pt:
        out["prefill_tokens"] = max(0, pt - int(usage.get("cached_tokens") or 0))
        out["prefill_s"] = round(first - sent, 3)
    if out:
        out["timing"] = "client"
    return out


def _llm_chat_with_tools(messages, tools, timeout=None,
                         base_url=None, api_key=None, model=None,
                         temperature=None, max_tokens=None, extra=None):
    if not getattr(_REVIEWING, "on", False):
        global _LAST_TURN_LLM
        _LAST_TURN_LLM = time.time()
    if not (base_url and model):
        base_url, api_key, model = _resolve_endpoint("API")
    if not model:
        raise Exception("No model configured in [API]")
    if timeout is None:
        timeout = CONFIG.getint("CHAT", "timeout", fallback=120) if CONFIG else 120
    import hoplita_llmcfg as _lc_t
    if _lc_t.lend_of_url(base_url):
        timeout = max(int(timeout or 0), _lend_timeout()) + 60
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    import fed_agent as _fa
    messages = _msgs_without_ts(messages)
    messages = _fa.single_system(messages)
    try:
        import hoplita_llmcfg as _lc
        _why = ""
        if _carries_images(messages) and CONFIG is not None:
            if not _lc.model_sees(CONFIG, base_url, model):
                _why = "is declared without vision"
            elif _server_says_blind(base_url, api_key, model):
                _why = "is served without vision (its server says so)"
        if _why:
            messages = _without_images(messages, model, _why)
    except Exception as _e:
        print(f"[VISION] could not check images for {model}: {_e}", file=sys.stderr)
    global _LAST_WIRE
    if tools:
        try:
            _conv = _turn_conv() or "-"
            _prev = _LAST_WIRE.get(_conv) or {}
            _div = _fa.prefix_divergence(_prev.get("messages"), _prev.get("tools"),
                                         messages, tools)
            if _prev.get("messages") is not None:
                if _div:
                    print(f"[PREFIX] broke ({model}): {_div}")
                else:
                    print(f"[PREFIX] kept ({model}): {len(_prev['messages'])} messages shared, "
                          f"+{len(messages) - len(_prev['messages'])} new")
            _LAST_WIRE.pop(_conv, None)
            _LAST_WIRE[_conv] = {"messages": [dict(m) for m in messages], "tools": tools}
            while len(_LAST_WIRE) > _LAST_WIRE_MAX:
                _LAST_WIRE.pop(next(iter(_LAST_WIRE)))
        except Exception as _e:
            print(f"[PREFIX] could not compare: {_e}", file=sys.stderr)
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.7 if temperature is None else temperature,
        "max_tokens": int(max_tokens) if max_tokens else _llm_max_tokens(),
    }
    if tools:
        payload["tools"] = tools
    _merge_extra_body(payload, base_url, model)
    _extra_used = False
    _sent_extra = []
    if extra and not _EXTRA_REJECTED.get(_norm_base(base_url)):
        extra = {k: v for k, v in dict(extra).items()
                 if k not in _EXTRA_NAMED.get(_norm_base(base_url), ())}
        _sent_extra = list(extra)
        for _k, _v in dict(extra).items():
            if isinstance(_v, dict) and isinstance(payload.get(_k), dict):
                payload[_k] = {**payload[_k], **_v}
            else:
                payload[_k] = _v
        _extra_used = bool(_sent_extra)
    _fits = _check_fits(base_url, api_key, model, messages, tools,
                        payload["max_tokens"])
    if _fits:
        payload["max_tokens"] = _fits
    r = _chat_post(base_url, payload, headers, timeout)
    if _extra_used and r.status_code in (400, 422) and not _context_overflow_of(r.text or ""):
        _named = [k for k in _sent_extra if k in (r.text or "")]
        _drop = _named if _named and len(_named) < len(_sent_extra) else list(_sent_extra)
        if _drop == _named and len(_named) < len(_sent_extra):
            _EXTRA_NAMED.setdefault(_norm_base(base_url), set()).update(_named)
        else:
            _EXTRA_REJECTED[_norm_base(base_url)] = (r.text or "")[:200]
        print(f"[LLM] {base_url} rejected per-call extra fields "
              f"({_drop}): {(r.text or '')[:120]!r} — repeating without "
              f"them and not sending them to this endpoint again.",
              file=sys.stderr)
        for _k in _drop:
            payload.pop(_k, None)
        _merge_extra_body(payload, base_url, model)
        r = _chat_post(base_url, payload, headers, timeout)
        _left = [k for k in _sent_extra if k not in _drop]
        if _left and r.status_code in (400, 422) and not _context_overflow_of(r.text or ""):
            _EXTRA_REJECTED[_norm_base(base_url)] = (r.text or "")[:200]
            for _k in _left:
                payload.pop(_k, None)
            _merge_extra_body(payload, base_url, model)
            r = _chat_post(base_url, payload, headers, timeout)
    if _refuses_images(r.status_code, r.text or "") and _carries_images(messages):
        _IMAGES_REFUSED[f"{base_url}|{model}"] = time.time()
        print(f"[VISION] {model} refused a request with images "
              f"({(r.text or '')[:120]!r}): repeating without them.",
              file=sys.stderr)
        messages = _without_images(
            messages, model, "is served without vision (its server refused the picture)")
        payload["messages"] = messages
        r = _chat_post(base_url, payload, headers, timeout)
    if r.status_code != 200:
        _ov = _context_overflow_of(r.text or "")
        _fit = _reply_that_fits(*_ov) if _ov else None
        if _fit:
            print(f"[LLM] reply reserve {_ov[1]} does not fit {model}'s window "
                  f"({_ov[2]}) after a {_ov[0]}-token prompt: asking for {_fit}.",
                  file=sys.stderr)
            payload["max_tokens"] = _fit
            r = _chat_post(base_url, payload, headers, timeout)
            _ov = _context_overflow_of(r.text or "") if r.status_code != 200 else None
        if _ov:
            raise ContextOverflow(*_ov)
    if r.status_code != 200:
        body = r.text[:600]
        if r.status_code == 400 and "does not support tools" in body:
            raise ModelTakesNoTools(
                f"{model} takes no tools (its server says so), and this turn needs "
                f"them. Pick a model that takes tools for it; this one can still "
                f"describe pictures or answer without tools. Server: {body[:160]}")
        if ("parse tool call arguments" in body or "missing closing quote" in body
                or "parse_error" in body):
            raise Exception(
                f"LLM output TRUNCATED mid tool-call (hit [CHAT] max_tokens="
                f"{_llm_max_tokens()}). Send big content in chunks — render_html "
                f"accepts append=true — or raise max_tokens. Server: {body[:160]}")
        raise Exception(f"LLM HTTP {r.status_code}: {body[:200]}")
    data = r.json()
    choice = data.get("choices", [{}])[0]
    usage = data.get("usage", {}) or {}
    if not usage.get("prompt_tokens"):
        usage = dict(usage)
        usage["prompt_tokens"] = _estimate_prompt_tokens(messages, tools)
        usage["estimated"] = True
    if tools:
        _pd = usage.get("prompt_tokens_details")
        _cached = _pd.get("cached_tokens") if isinstance(_pd, dict) else None
        if _cached is None:
            _cached = (data.get("timings") or {}).get("cache_n") \
                if isinstance(data.get("timings"), dict) else None
        if _cached is not None:
            print(f"[PREFIX] served ({model}): {_cached} of "
                  f"{usage.get('prompt_tokens')} prompt tokens from cache")
            usage = dict(usage)
            usage["cached_tokens"] = int(_cached)
    usage = dict(usage)
    _split = _call_timings(data)
    if _split:
        _split["timing"] = "server"
    else:
        _pd2 = usage.get("prompt_tokens_details")
        if usage.get("cached_tokens") is None and isinstance(_pd2, dict) \
                and _pd2.get("cached_tokens") is not None:
            usage["cached_tokens"] = int(_pd2["cached_tokens"])
        _split = _client_timings(getattr(r, "clock", {}) or {}, usage)
    usage.update(_split)
    _count_tokens(data.get("model") or model, usage, sent=model)
    _learn_token_ratio(base_url, model, messages, tools, usage)
    return {"message": _fa.flatten_parts(choice.get("message", {}) or {}),
            "usage": usage,
            "finish_reason": choice.get("finish_reason", "") or "",
            "window": _window_known(base_url, api_key, model)}


TIMING_FIELDS = ("prefill_tokens", "prefill_s", "decode_tokens", "decode_s", "timing")


def _call_timings(data):
    tm = data.get("timings") if isinstance(data, dict) else None
    if not isinstance(tm, dict):
        return {}
    out = {}
    try:
        if tm.get("prompt_ms") is not None and tm.get("prompt_n") is not None:
            out["prefill_tokens"] = int(tm["prompt_n"])
            out["prefill_s"] = round(float(tm["prompt_ms"]) / 1000, 3)
        if tm.get("predicted_ms") and tm.get("predicted_n"):
            out["decode_tokens"] = int(tm["predicted_n"])
            out["decode_s"] = round(float(tm["predicted_ms"]) / 1000, 3)
    except (TypeError, ValueError):
        return {}
    return out


_WINDOW_SEEN = {}


def _window_known(base_url, api_key, model):
    key = f"{base_url}|{model}"
    hit = _WINDOW_SEEN.get(key)
    if hit and time.time() - hit[1] < 60:
        return hit[0]
    try:
        n = int(agent_context_limit(base_url, api_key or "", model).get("limit", 0) or 0)
    except Exception:
        n = 0
    _WINDOW_SEEN[key] = (n, time.time())
    return n


def _estimate_prompt_tokens(messages, tools=None):
    chars = 0
    for m in (messages or []):
        c = m.get("content")
        if isinstance(c, str):
            chars += len(c)
        elif isinstance(c, list):
            for p in c:
                if isinstance(p, dict) and p.get("type") == "text":
                    chars += len(p.get("text", ""))
        chars += 8
    if tools:
        try:
            chars += len(json.dumps(tools))
        except Exception:
            pass
    return max(1, chars // 4)


def _extract_lessons_from_experience(goal, steps, result, feedback, tags):
    steps_text = "\n".join(
        f"  [{i + 1}] {s.get('action', '?')}: {s.get('detail', '')}"
        for i, s in enumerate(steps[:10]))
    prompt = _t("prompts.lesson_extractor", goal=goal, feedback=feedback,
                tags=','.join(tags or []), steps=steps_text, result=result[:400])
    result_data = _llm_call_json(prompt, timeout=60)
    if isinstance(result_data, dict):
        if "lessons" in result_data and isinstance(result_data["lessons"], list):
            result_data = result_data["lessons"]
        elif "text" in result_data:
            result_data = [result_data]
        else:
            print(f"[LESSONS] LLM returned dict with unrecognized structure")
            return []
    if not isinstance(result_data, list):
        print(f"[LESSONS] LLM returned unexpected type: {type(result_data).__name__}")
        return []
    if not result_data:
        print(f"[LESSONS] LLM judged there were no generalizable lessons")
        return []
    valid = []
    for item in result_data[:3]:
        if not isinstance(item, dict):
            continue
        text = (item.get("text") or "").strip()[:200]
        if not text:
            continue
        valid.append({
            "text": text,
            "tags": [t for t in (item.get("tags") or []) if isinstance(t, str)][:5],
            "confidence": max(0.0, min(1.0, float(item.get("confidence", 0.5)))),
        })
    if valid:
        print(f"[LESSONS] Extracted {len(valid)} from '{goal[:50]}'")
    else:
        print(f"[LESSONS] LLM responded but no lesson was valid")
    return valid


def _decide_lesson_action(new_lesson, existing_lesson):
    prompt = f"""Compare these two lessons learned by an AI agent:

EXISTING: "{existing_lesson['text']}"  (confidence={existing_lesson.get('confidence', 0.5):.2f})
NEW:      "{new_lesson['text']}"  (confidence={new_lesson.get('confidence', 0.5):.2f})

What is the relationship between them?
- "reaffirm" = the new one says the same as the existing one (reinforces, adds no new info)
- "refine"   = the new one adds nuance/detail compatible with the existing one (enriches)
- "refute"   = the new one contradicts the existing one (the old one was incorrect)

Respond ONLY with JSON: {{"action": "reaffirm|refine|refute", "merged_text": "..."}}
Only include merged_text if action="refine"."""
    result = _llm_call_json(prompt, timeout=30)
    if not isinstance(result, dict):
        return None, None
    action = result.get("action", "").lower()
    if action not in ("reaffirm", "refine", "refute"):
        return None, None
    return action, result.get("merged_text", "").strip()[:200]


USER_STATED_CONFIDENCE = 0.9


def _add_lesson_with_consolidation(new_lesson, source_id):
    with _lessons_lock:
        vivas = [l for l in _lessons_data if not l.get("stale")]
        near = rank_by_words(new_lesson["text"], vivas,
                              lambda l: l.get("text", ""), k=1)
        if near and near[0].get("score", 0) >= 0.9:
            ex = next((l for l in vivas if l["id"] == near[0]["id"]), None)
            if ex is not None:
                action, merged = _decide_lesson_action(new_lesson, ex)
                if action in ("reaffirm", "refine") \
                        and "user_stated" in (new_lesson.get("tags") or []):
                    ex["tags"] = sorted(set((ex.get("tags") or []) + ["user_stated"]))
                    ex["confidence"] = max(float(ex.get("confidence", 0.5)),
                                           float(new_lesson.get("confidence", 0.5)))
                if action == "reaffirm":
                    ex["confidence"] = min(1.0, ex.get("confidence", 0.5) + 0.05)
                    ex["sources"] = list(set(ex.get("sources", []) + [source_id]))
                    ex["updated"] = datetime.now().isoformat()
                    _save_lessons_to_disk()
                    return
                if action == "refine" and merged:
                    ex["text"] = merged
                    ex["sources"] = list(set(ex.get("sources", []) + [source_id]))
                    ex["updated"] = datetime.now().isoformat()
                    _save_lessons_to_disk()
                    return
                if action == "refute":
                    ex["stale"] = True
                    ex["updated"] = datetime.now().isoformat()
        _add_lesson_raw(new_lesson["text"], new_lesson.get("tags", []),
                        float(new_lesson.get("confidence", 0.5)), [source_id])
        _save_lessons_to_disk()

def _add_lesson_raw(text, tags, confidence, sources):
    lesson_id = hashlib.md5(
        f"{text}_{datetime.now().isoformat()}".encode()).hexdigest()[:12]
    now = datetime.now().isoformat()
    _lessons_data.append({
        "id": lesson_id, "text": text, "tags": tags, "confidence": confidence,
        "sources": sources, "stale": False, "created": now, "updated": now,
    })
    print(f"[LESSONS] +new conf={confidence:.2f}: {text[:60]}")

def _extract_and_store_lessons_async(goal, steps, result, feedback, tags,
                                     source_id, user_note=""):
    try:
        if not CONFIG.getboolean("LESSONS", "extract_on_feedback", fallback=True):
            return
        lessons = _extract_lessons_from_experience(goal, steps, result, feedback, tags)
        if not lessons:
            return
        for lesson in lessons:
            if user_note:
                lesson["confidence"] = max(float(lesson.get("confidence", 0.5)),
                                           USER_STATED_CONFIDENCE)
                lesson["tags"] = list(set(lesson.get("tags", []) + ["user_stated"]))
                print(f"[LESSONS] user-stated → conf {lesson['confidence']:.2f}: "
                      f"{lesson.get('text','')[:70]}")
            _add_lesson_with_consolidation(lesson, source_id)
    except Exception as e:
        print(f"[LESSONS] Async extraction failed: {e}", file=sys.stderr)


import queue as _queue_mod
_LESSON_EXTRACTION_QUEUE = _queue_mod.Queue()
_LAST_USER_ACTIVITY = time.time()
_LAST_TURN_LLM = 0.0
_REVIEWING = threading.local()
_LESSON_WORKER_STARTED = False
_LESSON_WORKER_IDLE_S = 8


def _lesson_worker_loop():
    while True:
        try:
            job = _LESSON_EXTRACTION_QUEUE.get()
        except Exception:
            time.sleep(1)
            continue
        _urgent = len(job) > 6 and bool(job[6])
        while not _urgent:
            idle = time.time() - _LAST_USER_ACTIVITY
            if idle >= _LESSON_WORKER_IDLE_S:
                break
            time.sleep(min(2.0, _LESSON_WORKER_IDLE_S - idle))
        try:
            _extract_and_store_lessons_async(*job)
        except Exception as e:
            print(f"[LESSONS] Worker exception: {e}", file=sys.stderr)
        finally:
            _LESSON_EXTRACTION_QUEUE.task_done()


def _ensure_lesson_worker():
    global _LESSON_WORKER_STARTED
    if _LESSON_WORKER_STARTED:
        return
    _LESSON_WORKER_STARTED = True
    threading.Thread(target=_lesson_worker_loop, daemon=True,
                     name="lesson_worker").start()
    print("[LESSONS] Worker started (single-threaded, idle-wait %ds)" %
          _LESSON_WORKER_IDLE_S, file=sys.stderr)




def search_lessons(query, n_results=3, min_confidence=0.0,
                   exclude_stale=True):
    if not _lessons_data:
        return {"lessons": []}
    vivas = [l for l in _lessons_data
             if not (exclude_stale and l.get("stale"))
             and l.get("confidence", 0) >= min_confidence]
    return {"lessons": [
        {"id": l["id"], "text": l["text"], "tags": l.get("tags", []),
         "confidence": l.get("confidence", 0.5), "by": "words",
         "why": l.get("why", []), "similarity": l.get("score", 0),
         "sources_count": len(l.get("sources", []))}
        for l in rank_by_words(query, vivas, lambda l: l.get("text", ""),
                               k=n_results)]}


def list_lessons(include_stale=False):
    out = []
    for l in _lessons_data:
        if not include_stale and l.get("stale"):
            continue
        out.append({
            "id": l["id"], "text": l["text"], "tags": l.get("tags", []),
            "confidence": l.get("confidence", 0.5),
            "stale": l.get("stale", False),
            "sources_count": len(l.get("sources", [])),
            "updated": l.get("updated", l.get("created", "")),
        })
    return {"lessons": out, "total": len(out)}


def deactivate_lesson(lesson_id):
    with _lessons_lock:
        for l in _lessons_data:
            if l["id"] == lesson_id:
                l["stale"] = True
                l["updated"] = datetime.now().isoformat()
                _save_lessons_to_disk()
                return {"ok": True, "id": lesson_id, "action": "deactivated"}
    return {"ok": False, "error": f"lesson {lesson_id} not found"}


def delete_lesson(lesson_id):
    global _lessons_data
    with _lessons_lock:
        before = len(_lessons_data)
        _lessons_data = [l for l in _lessons_data if l["id"] != lesson_id]
        if len(_lessons_data) == before:
            return {"ok": False, "error": f"lesson {lesson_id} not found"}
        _save_lessons_to_disk()
        return {"ok": True, "id": lesson_id, "action": "deleted"}


def add_lesson(text, tags=None, confidence=0.7):
    if not text or not text.strip():
        return {"ok": False, "error": "empty text"}
    with _lessons_lock:
        _add_lesson_raw(text.strip(), tags or [], float(confidence),
                        ["consolidation"])
        _save_lessons_to_disk()
    return {"ok": True, "text": text.strip(), "action": "added"}


def list_facts():
    out = []
    for f in _facts_data:
        out.append({
            "id": f["id"], "text": f["text"], "tags": f.get("tags", []),
            "status": f.get("status", "live"),
            "pinned": f.get("pinned", False),
            "hits": f.get("hits", 1),
            "recalls": f.get("recalls", 0),
            "last_recalled": f.get("last_recalled", ""),
        })
    return {"facts": out, "total": len(out)}





_notes_docs: list = []
_notes_meta: list = []


def _load_notes_index():
    global _notes_docs, _notes_meta
    try:
        sql = _get_sql()
        if sql is None:
            return False
        rows = sorted(sql.load("notes_index"), key=lambda r: r.get("ord", 0))
        if not rows:
            return False
        _notes_docs = [r.get("doc", "") for r in rows]
        _notes_meta = [r.get("meta", {}) for r in rows]
        print(f"[MCP] Notes: {len(_notes_docs)} chunks (SQLCipher)")
        return True
    except Exception as e:
        print(f"[MCP] ⚠ Notes load: {e}")
    return False

def _index_notes_on_boot():
    if not notes_mgr:
        return
    indexed = {m.get("title", "") for m in _notes_meta if m.get("type") == "note"}
    all_titles = set()
    pending = []
    for cat in notes_mgr.get_categories():
        if cat in _NO_INDEX_CATEGORIES:
            continue
        for note in notes_mgr.get_notes(cat):
            t = note.get("title", "")
            all_titles.add(t)
            if t not in indexed:
                pending.append((cat, t, note.get("content", "")))


HOPLITA_VERSION = "1.0"
CONFIG = None
todo_mgr = None
notes_mgr = None
cred_mgr = None
cron_mgr = None
fed_store = None


def _fed_migrate(manager):
    changed = False
    data = getattr(manager, "data", {})
    for _cat, notes in data.get("categories", {}).items():
        for n in notes:
            if not n.get("uuid"):
                n["uuid"] = uuid.uuid4().hex; n.setdefault("rev", 1)
                n.setdefault("editor", ""); n.setdefault("deleted", False)
                n.setdefault("local_only", False); changed = True
    for tk in data.get("tasks", []):
        if not tk.get("uuid"):
            tk["uuid"] = uuid.uuid4().hex; tk.setdefault("rev", 1)
            tk.setdefault("editor", ""); tk.setdefault("deleted", False)
            tk.setdefault("local_only", False); changed = True
    if changed and hasattr(manager, "save_data"):
        manager.save_data()
    return changed


def _session_pack_tools():
    try:
        pack = fed_tools.my_pack()
    except Exception:
        pack = None
    if not pack:
        return None
    return _pack_tool_names(pack, terminal=True, may_orchestrate=True)


def _session_tools(peer=""):
    names = _session_pack_tools()
    listed = fed_tools.get_contact_tools(peer) if peer else None
    if listed is None:
        return names
    allowed = set(_allowed_tools())
    own = (set(listed) & allowed) - _SUBAGENT_BANNED_TOOLS
    own |= _ALWAYS_IN_PROFILE & allowed
    return own if names is None else set(names) & own


def _build_session_system(message, own=False):
    try:
        parts = [_t("prompts.session_agent"),
                 _t("prompts.today", date=datetime.now().strftime("%Y-%m-%d"))]
        try:
            _pack = fed_tools.my_pack()
        except Exception:
            _pack = None
        if _pack:
            parts.insert(0, hoplita_children.system_block(_pack))
        fact_lines, les_lines = [], []
        inject_ctx = True
        try:
            if CONFIG is not None:
                inject_ctx = CONFIG.getboolean("CHAT", "session_inject_context",
                                               fallback=True)
        except Exception:
            inject_ctx = True
        inject_ctx = inject_ctx and own
        if inject_ctx and message:
            try:
                facts = select_facts_for_injection(message, budget=20) or []
            except Exception:
                facts = []
            fact_lines = [f"- {f.get('text', '')}" for f in facts if f.get("text")]
            if fact_lines:
                parts.append(_t("prompts.session_facts_header") + "\n" +
                             "\n".join(fact_lines))
            try:
                les = (search_lessons(message, n_results=2, min_confidence=0.85)
                       or {}).get("lessons", [])
            except Exception:
                les = []
            les_lines = [f"- {l.get('text', '')}" for l in les if l.get("text")]
            if les_lines:
                parts.append(_t("prompts.session_lessons_header") + "\n" +
                             "\n".join(les_lines))
        lang = _t("prompts.language_directive")
        if lang:
            parts.append(lang)
        _sys = "\n\n".join(p for p in parts if p) or None
        try:
            print(f"[SESSION] enrich → system={len(_sys or '')} chars · "
                  f"facts={len(fact_lines) if inject_ctx else 0} · "
                  f"lessons={len(les_lines) if inject_ctx else 0}",
                  file=sys.stderr)
        except Exception:
            pass
        return _sys
    except Exception as e:
        try:
            print(f"[SESSION] enrich FAILED: {e}", file=sys.stderr)
        except Exception:
            pass
        return None


def reload_all_data():
    for m in (todo_mgr, notes_mgr, cred_mgr, cron_mgr):
        if m is not None:
            try:
                m._data_loaded = False
                m._sql_shadow = None
                m.load_data()
                m._data_loaded = True
            except Exception as e:
                print(f"[SYNC] reload {getattr(m,'LOG_LABEL','?')}: {e}", file=sys.stderr)
    try:
        init_facts(); init_lessons(); init_experience(); _load_notes_index()
    except Exception as e:
        print(f"[SYNC] reload modules: {e}", file=sys.stderr)
    try:
        import wb_sync as _wbs
        _wbs.reconcile()
    except Exception as e:
        print(f"[SYNC] reload whiteboards: {e}", file=sys.stderr)


def init_managers(password):
    global CONFIG, todo_mgr, notes_mgr, cred_mgr, cron_mgr, fed_store
    CONFIG = load_config()
    todo_mgr = TODOManager(); todo_mgr.set_password(password)
    notes_mgr = NotesManager(); notes_mgr.set_password(password)
    try:
        _fed_migrate(todo_mgr); _fed_migrate(notes_mgr)
    except Exception as e:
        print(f"[MCP] ⚠ fed-fields migration: {e}")
    cred_mgr = CredentialManager(); cred_mgr.set_password(password)
    cron_mgr = CronManager(); cron_mgr.set_password(password)

    try:
        from hoplita_federation import build_identity_store
        import fed_tools
        FedStore = build_identity_store(EncryptedStorageManager)
        fed_store = FedStore(); fed_store.set_password(password)
        fed_tools.set_store_getter(lambda: fed_store)
        fed_tools.set_notes_getter(lambda: notes_mgr)
        fed_tools.set_project_journal(
            lambda path, text: tool_project_journal(path, text))

        import fed_agent

        def _spill_tool_result(tool_name, text):
            if getattr(_REVIEWING, "on", False):
                return ""
            _title = (f"{WORKING_MEMORY}: {tool_name} "
                      f"{datetime.now().strftime('%H:%M:%S')}")
            try:
                _taken = {(r_.get("title") or "") for r_ in
                          (notes_mgr.data.get("categories", {}) or {})
                          .get(WORKING_MEMORY, []) or []
                          if not r_.get("deleted")}
            except Exception:
                _taken = set()
            _base, _k = _title, 2
            while _title in _taken:
                _title = f"{_base} #{_k}"
                _k += 1
            try:
                _obj = json.loads(text)
                if isinstance(_obj, (dict, list)):
                    text = json.dumps(_obj, ensure_ascii=False, indent=1)
            except Exception:
                pass
            tool_add_note(WORKING_MEMORY,
                          _title, f"{_wm_tag_line()}\n{text}",
                          _system=True)
            _tq = _title.replace("'", "\\'")
            return (f"search_working_memory(query='<words, a name, a "
                    f"figure>', title='{_tq}') for the passages that mention "
                    f"it; read_note(category='{WORKING_MEMORY}', "
                    f"title='{_tq}') reads it in order")
        fed_agent.configure_spill(_spill_tool_result)
        fed_agent.configure_turn_summariser(
            lambda lines, prior: _summarise_lines(lines, prior)[0] or None)
        fed_tools.set_todo_getter(lambda: todo_mgr)
        fed_tools.set_sql_getter(_get_sql)
        fed_tools.set_reload_getter(reload_all_data)
        fed_tools.set_config_reloader(reload_config_endpoint)
        def _sess_chat_load(uid):
            r = tool_chat_session_load({"uuid": uid})
            return (r.get("session") or {}).get("history") if "session" in r else None

        def _sess_chat_save(uid, peer, history):
            sess = {"title": f"🟢 {peer}", "peer": peer, "history": history,
                    "model": peer}
            if uid:
                sess["uuid"] = uid
            r = tool_chat_session_save({"session": sess})
            if r.get("error"):
                raise RuntimeError(r["error"])
            return r.get("uuid", "")
        fed_tools.set_session_chat_store(_sess_chat_load, _sess_chat_save)
        hoplita_children.set_runner(_child_run_local)
        hoplita_children.set_models_getter(lambda: list(_model_pool()))
        print("[MCP] ✓ Federation ready")
    except VaultPasswordError:
        raise
    except Exception as e:
        print(f"[MCP] ⚠ Federation unavailable: {e}")
    init_experience()
    init_lessons()
    init_facts()
    _load_notes_index()
    _index_notes_on_boot()
    try:
        _wm_gone = wm_sweep_window_ids()
        if _wm_gone:
            print(f"[MCP] working memory: {_wm_gone} note(s) owned only by a "
                  f"window's tab number, dropped")
    except Exception as e:
        print(f"[MCP] ⚠ working-memory sweep: {e}")
    try:
        _ensure_curate_worker()
    except Exception as e:
        print(f"[MCP] ⚠ automatic memory review: {e}")
    print("[MCP] ✓ Managers OK")



_LINUX_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
_MAC_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
           "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15")


def _search_perplexity(query):
    api_key = CONFIG.get("PERPLEXITY", "api_key", fallback="")
    if not api_key or api_key == "tu_perplexity_key":
        return {"error": "Perplexity API key no configurada"}
    model = CONFIG.get("PERPLEXITY", "model", fallback="sonar-pro")
    url = CONFIG.get("PERPLEXITY", "url", fallback="https://api.perplexity.ai")
    if not url.endswith("/chat/completions"):
        url = url.rstrip("/") + "/chat/completions"
    r = requests.post(url,
        json={"model": model, "messages": [{"role": "user", "content": query}],
              "return_citations": True},
        headers={"Authorization": f"Bearer {api_key}",
                 "Content-Type": "application/json",
                 "User-Agent": _user_agent()},
        timeout=CONFIG.getint("CHAT", "timeout", fallback=120))
    if r.status_code != 200:
        return {"error": f"HTTP {r.status_code}: {r.text[:300]}"}
    d = r.json()
    _count_tokens(d.get("model") or model, d.get("usage") or {}, sent=model)
    return {
        "provider": "perplexity",
        "kind": "answer",
        "result": d.get("choices", [{}])[0].get("message", {}).get("content", ""),
        "citations": d.get("citations", []),
    }


def _search_firecrawl(query):
    api_key = CONFIG.get("FIRECRAWL", "api_key", fallback="")
    if not api_key or api_key.startswith("tu_"):
        return {"error": "Firecrawl API key no configurada"}
    url = CONFIG.get("FIRECRAWL", "url", fallback="https://api.firecrawl.dev")
    endpoint = url.rstrip("/") + "/v2/search"
    limit = CONFIG.getint("FIRECRAWL", "limit", fallback=5)
    chars = CONFIG.getint("FIRECRAWL", "max_chars", fallback=0)
    payload = {
        "query": query,
        "limit": limit,
        "sources": [{"type": "web"}],
        "scrapeOptions": {"formats": [{"type": "markdown"}]},
    }
    r = requests.post(endpoint,
        json=payload,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        timeout=CONFIG.getint("CHAT", "timeout", fallback=120))
    if r.status_code != 200:
        return {"error": f"HTTP {r.status_code}: {r.text[:300]}"}
    d = r.json()
    data = d.get("data")
    if not isinstance(data, dict):
        return {"error": f"Firecrawl: unexpected response shape: {r.text[:300]}"}
    results = []
    citations = []
    for item in data.get("web") or []:
        src_url = item.get("url", "")
        results.append({
            "title": item.get("title", ""),
            "url": src_url,
            "content": (lambda _t: _t[:chars] if chars > 0 else _t)(
                item.get("markdown") or item.get("description") or ""),
        })
        if src_url:
            citations.append(src_url)
    return {
        "provider": "firecrawl",
        "kind": "sources",
        "results": results,
        "citations": citations,
    }


def _search_exa(query):
    api_key = CONFIG.get("EXA", "api_key", fallback="").strip()
    if not api_key or api_key.startswith("tu_"):
        return {"error": "Exa API key not configured ([EXA] api_key)."}
    base = CONFIG.get("EXA", "url", fallback="https://api.exa.ai").rstrip("/")
    mode = CONFIG.get("EXA", "mode", fallback="search").strip().lower()
    limit = CONFIG.getint("EXA", "limit", fallback=5)
    chars = CONFIG.getint("EXA", "max_chars", fallback=0)
    timeout = CONFIG.getint("CHAT", "timeout", fallback=120)
    headers = {"x-api-key": api_key, "Content-Type": "application/json",
               "User-Agent": _user_agent()}

    if mode == "answer":
        r = requests.post(f"{base}/answer",
                          json={"query": query, "text": True},
                          headers=headers, timeout=timeout)
        if r.status_code != 200:
            return {"error": f"HTTP {r.status_code}: {r.text[:300]}"}
        d = r.json() or {}
        cites = d.get("citations") or []
        return {"provider": "exa", "kind": "answer",
                "result": d.get("answer", ""),
                "citations": [c.get("url", "") for c in cites if isinstance(c, dict)]}

    payload = {"query": query, "numResults": limit,
               "contents": {"text": ({"maxCharacters": chars} if chars > 0
                                     else True)}}
    _type = CONFIG.get("EXA", "type", fallback="auto").strip().lower()
    if _type and _type != "auto":
        payload["type"] = _type
    r = requests.post(f"{base}/search", json=payload, headers=headers,
                      timeout=timeout)
    if r.status_code != 200:
        return {"error": f"HTTP {r.status_code}: {r.text[:300]}"}
    d = r.json() or {}
    results, citations = [], []
    for item in (d.get("results") or []):
        if not isinstance(item, dict):
            continue
        u = item.get("url", "")
        body = item.get("text") or item.get("summary") or ""
        if not body and isinstance(item.get("highlights"), list):
            body = " … ".join(str(h) for h in item["highlights"])
        results.append({"title": item.get("title", ""), "url": u,
                        "content": (str(body)[:chars] if chars > 0
                                    else str(body)),
                        "published": item.get("publishedDate", "")})
        if u:
            citations.append(u)
    return {"provider": "exa", "kind": "sources", "results": results,
            "citations": citations, "count": len(results)}


def _search_tavily(query):
    api_key = CONFIG.get("TAVILY", "api_key", fallback="").strip()
    if not api_key or api_key.startswith("tu_"):
        return {"error": "Tavily API key not configured ([TAVILY] api_key)."}
    base = CONFIG.get("TAVILY", "url",
                      fallback="https://api.tavily.com").rstrip("/")
    depth = CONFIG.get("TAVILY", "depth", fallback="basic").strip().lower()
    limit = CONFIG.getint("TAVILY", "limit", fallback=5)
    want_answer = CONFIG.getboolean("TAVILY", "include_answer", fallback=True)
    payload = {"query": query, "max_results": limit,
               "search_depth": ("advanced" if depth == "advanced" else "basic"),
               "include_answer": bool(want_answer)}
    r = requests.post(f"{base}/search", json=payload,
                      headers={"Authorization": f"Bearer {api_key}",
                               "Content-Type": "application/json"},
                      timeout=CONFIG.getint("CHAT", "timeout", fallback=120))
    if r.status_code != 200:
        return {"error": f"HTTP {r.status_code}: {r.text[:300]}"}
    d = r.json() or {}
    results, citations = [], []
    for item in (d.get("results") or []):
        if not isinstance(item, dict):
            continue
        u = item.get("url", "")
        results.append({"title": item.get("title", ""), "url": u,
                        "content": str(item.get("content") or ""),
                        "score": item.get("score")})
        if u:
            citations.append(u)
    answer = str(d.get("answer") or "").strip()
    out = {"provider": "tavily", "kind": "answer" if answer else "sources",
           "results": results, "citations": citations, "count": len(results)}
    if answer:
        out["result"] = answer
    return out


SEARCH_PROVIDERS = {
    "perplexity": _search_perplexity,
    "firecrawl": _search_firecrawl,
    "exa": _search_exa,
    "tavily": _search_tavily,
}


def tool_search_web(query):
    provider = (CONFIG.get("SEARCH", "provider", fallback="perplexity")
                if CONFIG else "perplexity").strip().lower()
    fn = SEARCH_PROVIDERS.get(provider)
    if not fn:
        return {"error": f"Unknown search provider '{provider}'. "
                         f"Available: {', '.join(SEARCH_PROVIDERS)}"}
    try:
        return fn(query)
    except Exception as e:
        return {"error": f"[{provider}] {e}"}


def _cmd_cwd(cwd):
    c = _project_path(cwd) if cwd else _turn_project()
    return c if c and os.path.isdir(c) else (cwd or None)


WINDOW_TOOLS = ("terminal_tabs", "terminal_open", "terminal_type", "terminal_screen")


_WINDOW_CALLS = {}
_WINDOW_LOCK = threading.Lock()
_WINDOW_POLLED = [0.0]


def _window_call(conv, tab, tool, arguments, timeout=20):
    if time.time() - _WINDOW_POLLED[0] > 5:
        return _no_terminal()
    box = {"id": uuid.uuid4().hex[:12], "conv": conv or "", "tab": tab or "",
           "tool": tool, "args": arguments or {}, "claimed": False,
           "ev": threading.Event(), "result": None}
    with _WINDOW_LOCK:
        _WINDOW_CALLS[box["id"]] = box
    try:
        if not box["ev"].wait(timeout):
            return {"error": "the window did not answer in time"}
        return box["result"]
    finally:
        with _WINDOW_LOCK:
            _WINDOW_CALLS.pop(box["id"], None)


def _window_calls_claim():
    _WINDOW_POLLED[0] = time.time()
    out = []
    with _WINDOW_LOCK:
        for b in _WINDOW_CALLS.values():
            if not b["claimed"]:
                b["claimed"] = True
                out.append({k: b[k] for k in ("id", "conv", "tab", "tool", "args")})
    return out


def _no_terminal():
    return {"error": "There is no terminal window on this side: the terminals live in "
                     "the HOPLITA window, and this turn runs without one. run_command "
                     "and exec_command run here without a terminal."}


def _turn_fence():
    f = getattr(_TURN_SESSION, "fence", None)
    if f:
        return f
    tid = _turn_id_here()
    while tid:
        snap = _TURN_SNAPSHOTS.get(tid)
        if snap is not None:
            return snap.get("fence") or None
        tid = tid.rsplit("~", 1)[0] if "~" in tid else ""
    jid = getattr(hoplita_background.CURRENT, "job", "") or ""
    if jid:
        job = hoplita_background._JOBS.get(jid) or {}
        return _TAB_FENCE.get(job.get("tab") or "") or _TAB_FENCE.get(job.get("conv") or "")
    return None


def tool_run_command(command, cwd=None, timeout=60):
    import hoplita_fence
    import signal as _sig
    cwd = _cmd_cwd(cwd) or os.getcwd()
    for danger in ('rm -rf /', 'format c:', 'mkfs', 'dd if=/dev/zero'):
        if danger in command.lower():
            return {"error": "Blocked"}
    fence = _turn_fence()
    why = hoplita_fence.refusal(fence)
    if why:
        return {"error": why}
    kw = {}
    if fence:
        kw["preexec_fn"] = hoplita_fence.preexec(fence)
    elif os.name == "posix":
        kw["start_new_session"] = True
    try:
        p = subprocess.Popen(command, shell=True, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, cwd=cwd, **kw,
                             **__import__("hoplita_paths").no_console())
        try:
            so, se = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, _sig.SIGKILL) if os.name == "posix" else p.kill()
            except Exception:
                p.kill()
            p.communicate()
            return {"error": f"Timeout ({timeout}s)"}
        out = {"exit_code": p.returncode, "stdout": (so or "")[-5000:],
               "stderr": (se or "")[-2000:]}
        if fence:
            out["fence"] = hoplita_fence.describe(fence)
        return out
    except Exception as e:
        return {"error": str(e)}


def tool_exec_command(command, cwd=None, timeout=600):
    return hoplita_background.run_shell(command, _cmd_cwd(cwd), timeout,
                                        fence=_turn_fence())


def _turn_conv_tab(turn_id=""):
    tid = (turn_id or "").strip()
    snap = _TURN_SNAPSHOTS.get(tid) if tid else None
    while snap is None and "~" in tid:
        tid = tid.rsplit("~", 1)[0]
        snap = _TURN_SNAPSHOTS.get(tid)
    if snap:
        return (snap.get("conv") or snap.get("uuid") or "", snap.get("tab") or "")
    return (getattr(_TURN_SESSION, "conv", "") or getattr(_TURN_SESSION, "uuid", "") or "",
            getattr(_TURN_SESSION, "tab", "") or "")


def _turn_id_here():
    import fed_agent as _fa
    own = _fa.turn_for_tool()
    if own:
        return own
    ctx = getattr(_ORCH, "ctx", None)
    return (getattr(ctx, "turn_id", "") or "") if ctx is not None else ""


def _background_run_tool(name, arguments):
    tools = _allowed_tools()
    if name not in tools:
        return {"error": f"'{name}' is not available here"}
    import fed_agent as _fa
    _shape = _fa.args_contract_complaint(name, arguments, TOOL_PARAMS.get(name))
    if _shape:
        return _shape
    try:
        res = tools[name]["fn"](arguments if isinstance(arguments, dict) else {})
    except KeyError as e:
        import fed_agent as _fa
        _k = e.args[0] if e.args else None
        _spec = TOOL_PARAMS.get(name) or {}
        if isinstance(_k, str) and _k in (_spec.get("properties") or {}):
            return _fa.args_complaint(name, arguments, e, _spec)
        return {"error": f"failed executing '{name}': {e}"}
    except Exception as e:
        return {"error": f"failed executing '{name}': {e}"}
    return res


def _background_deliver(conv, tab, text, turn=""):
    import fed_agent as _fa
    _own = (turn or "").strip()
    while _own:
        if _fa.inject(_own, text, kind="background"):
            return True
        _own = _own.rsplit("~", 1)[0] if "~" in _own else ""
    for _tid, _snap in list(_TURN_SNAPSHOTS.items()):
        if not ((conv and (_snap.get("conv") == conv or _snap.get("uuid") == conv))
                or (tab and _snap.get("tab") == tab)):
            continue
        with _AGENT_TURNS_LOCK:
            _live = _tid in _AGENT_TURNS
        if _live and _fa.inject(_tid, text, kind="background"):
            return True
    return False


def _background_ceiling():
    return CONFIG.getint("CHAT", "max_threads", fallback=8) if CONFIG else 8


class _BackgroundAdapter:

    @staticmethod
    def start(name, arguments, label, turn_id, delegated=False, work=None):
        conv, tab = _turn_conv_tab(turn_id)
        job = hoplita_background.new_run(conv, tab, turn_id, name, arguments,
                                         label, delegated=delegated)
        if job.get("error"):
            return job
        if not delegated and work is not None:
            hoplita_background.start_run(job, work)
        return job

    @staticmethod
    def live_for_turn(turn_id):
        return hoplita_background.live_for_turn(turn_id)


def tool_background_run(tool, arguments, label=""):
    tool = (tool or "").strip()
    if tool and tool not in _allowed_tools():
        return {"error": f"'{tool}' is not available here"}
    turn = _turn_id_here()
    job = _BackgroundAdapter.start(
        tool, arguments if isinstance(arguments, dict) else {}, label, turn,
        delegated=False,
        work=lambda _n=tool, _a=arguments: _background_run_tool(
            _n, _a if isinstance(_a, dict) else {}))
    if job.get("error"):
        return job
    return {"started": True, "job_id": job["id"], "tool": tool,
            "label": job.get("label", ""),
            "note": "It runs on its own; its result reaches the conversation "
                    "as a message when it lands. background_stop(job_id) "
                    "cancels it."}


def tool_background_watch(a):
    a = a if isinstance(a, dict) else {}
    job_id = (a.get("job_id") or "").strip()
    if (a.get("file") or "").strip():
        probe = {"kind": "file", "path": a["file"].strip()}
    elif (a.get("command") or "").strip():
        probe = {"kind": "command", "command": a["command"].strip(),
                 "cwd": (a.get("cwd") or "").strip()}
    elif str(a.get("terminal") or "").strip():
        probe = {"kind": "terminal", "terminal": str(a["terminal"]).strip(),
                 "text": str(a.get("text") or ""), "output": bool(a.get("output"))}
    elif (a.get("tool") or "").strip():
        probe = {"kind": "tool", "tool": a["tool"].strip(),
                 "arguments": a.get("arguments") if isinstance(a.get("arguments"), dict) else {}}
    else:
        probe = {}
    turn = _turn_id_here()
    conv, tab = _turn_conv_tab(turn)
    import fed_agent as _fa
    out = hoplita_background.new_watch(
        conv, tab, turn, (a.get("label") or "").strip(), probe,
        every_s=a.get("every_s") or hoplita_background.DEFAULT_EVERY_S,
        wake=a.get("wake") or "change", until_s=a.get("until_s") or 0,
        job_id=job_id,
        blocked=lambda n: n not in _allowed_tools() or not _fa.tool_may(n))
    if out.get("error"):
        return out
    j = out["job"]
    res = {"job_id": j["id"], "label": j.get("label"), "every_s": j.get("every_s"),
           "wake": j.get("wake"), "until_s": j.get("until_s")}
    if out.get("updated"):
        res["updated"] = True
        res["note"] = "The watch goes on with the new settings."
    else:
        res["now"] = out.get("baseline", "")
        res["note"] = ("Watching. You are told when it changes, as a message: "
                       "in this turn if you are working, or it wakes this "
                       "conversation. Go on with something else, or end your "
                       "turn; do not poll. background_stop(job_id) ends it.")
    return res


def tool_background_stop(job_id):
    j = hoplita_background.stop((job_id or "").strip(), "stopped on request")
    if j is None:
        return {"error": f"no job '{job_id}'. background_list shows them."}
    return {"stopped": True, "job_id": j["id"], "label": j.get("label"),
            "state": j.get("state")}


def tool_background_list(all_convs=False):
    if all_convs:
        jobs = hoplita_background.list_jobs()
    else:
        conv, tab = _turn_conv_tab(_turn_id_here())
        jobs = (hoplita_background.list_jobs(conv=conv, tab=tab)
                if (conv or tab) else hoplita_background.list_jobs())
    return {"jobs": jobs, "live": len([j for j in jobs if j.get("state") == "live"]),
            "ceiling": hoplita_background.ceiling()}


def tool_canvas_see(max_width=None):
    return {"error": "no canvas here: canvas_see captures the GUI's live "
                     "canvas, and this caller (CLI / direct MCP) has none."}


def tool_canvas_eval(js):
    return {"error": "no canvas here: canvas_eval runs in the GUI's live "
                     "canvas, and this caller (CLI / direct MCP) has none. "
                     "render_html returns the HTML for the client to save "
                     "or open instead."}


def tool_dashboard_render(html):
    if not html or not html.strip():
        return {"error": "empty html"}
    return {"rendered": False,
            "reason": "dashboard_render requires the GUI (Dashboard tab). "
                      "Without a GUI there is no canvas. The HTML is returned so the "
                      "client can save it or open it in a browser if desired.",
            "html": html, "chars": len(html)}


def _note_open_call(category, title):
    _cat_s = str(category or "").replace("'", "\\'")
    _title_s = str(title or "").replace("'", "\\'")
    return f"read_note(category='{_cat_s}', title='{_title_s}')"


def _path_is_a_note(path):
    p = str(path or "").strip().strip("/")
    if "/" not in p or os.path.exists(os.path.expanduser(p)):
        return None
    cat, title = p.split("/", 1)
    try:
        notes = notes_mgr.get_notes(cat) if notes_mgr else []
    except Exception:
        return None
    if not notes:
        return None
    for n_ in notes:
        t_ = str(n_.get("title", ""))
        if t_ == title or t_.endswith(title) or title in t_:
            return cat, t_
    return cat, title



def _media_dir():
    d = os.path.join(hoplita_base(), "media")
    os.makedirs(d, exist_ok=True)
    return d


def _image_cfg():
    if not CONFIG or not CONFIG.has_section("IMAGE"):
        return "", "", "", "1024x1024", 300
    return ((CONFIG.get("IMAGE", "base_url", fallback="") or "").strip().rstrip("/"),
            (CONFIG.get("IMAGE", "api_key", fallback="") or "").strip(),
            (CONFIG.get("IMAGE", "model", fallback="") or "").strip(),
            (CONFIG.get("IMAGE", "size", fallback="1024x1024") or "1024x1024").strip(),
            CONFIG.getint("IMAGE", "timeout", fallback=300))


_IMG_SIGS = ((b"\x89PNG", "png"), (b"\xff\xd8", "jpg"), (b"GIF8", "gif"))


def _image_ext(raw):
    for sig, ext in _IMG_SIGS:
        if raw.startswith(sig):
            return ext
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return "png"


def _image_save(raw, stem="img"):
    ext = _image_ext(raw)
    name = f"{stem}_{datetime.now().strftime('%Y%m%d-%H%M%S')}_{uuid.uuid4().hex[:6]}.{ext}"
    path = os.path.join(_media_dir(), name)
    with open(path, "wb") as fh:
        fh.write(raw)
    out = {"path": path, "src": "file://" + path, "bytes": len(raw)}
    try:
        from PIL import Image
        with Image.open(path) as im:
            out["width"], out["height"] = im.size
    except Exception:
        pass
    return out


def _image_ref_bytes(ref):
    import hoplita_hands as _hands
    ref = str(ref or "").strip()
    if ref.lower() in ("attached", "attached images", "adjuntas", "adjuntadas"):
        got = _turn_attached_images()
        if not got:
            return None, ("refs=['attached'] but no picture was pasted in this "
                          "conversation. Ask the user to paste it, or name a file.")
        return [(f"attached_{i}.{(m.split('/')[-1] or 'png')}", base64.b64decode(b64), m)
                for i, (m, b64) in enumerate(got)], ""
    pth = os.path.expanduser(ref[7:] if ref.startswith("file://") else ref)
    if not _hands.is_image_path(pth) or not os.path.isfile(pth):
        return None, f"'{ref}' is not an image file here."
    with open(pth, "rb") as fh:
        raw = fh.read()
    return [(os.path.basename(pth), raw, mimetypes.guess_type(pth)[0] or "image/png")], ""


def _image_request(prompt, refs=None, size=None, n=1):
    base_url, api_key, model, dsize, timeout = _image_cfg()
    if not base_url:
        return {"error": "no picture server configured: set [IMAGE] base_url "
                         "(and model) to a server that speaks the OpenAI "
                         "Images API."}
    prompt = (prompt or "").strip()
    if not prompt:
        return {"error": "generate_image needs a prompt."}
    size = (size or dsize or "").strip()
    n = max(1, min(int(n or 1), 4))
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    files, refs = [], [r for r in (refs or []) if str(r or "").strip()]
    for r in refs:
        got, err = _image_ref_bytes(r)
        if err:
            return {"error": err}
        files.extend(got)
    try:
        if files:
            data = {"prompt": prompt, "n": str(n)}
            if model:
                data["model"] = model
            if size:
                data["size"] = size
            field = "image" if len(files) == 1 else "image[]"
            r = _http().post(f"{base_url}/images/edits", data=data,
                             files=[(field, (nm, raw, mime)) for nm, raw, mime in files],
                             headers=headers, timeout=timeout)
        else:
            body = {"prompt": prompt, "n": n, "response_format": "b64_json"}
            if model:
                body["model"] = model
            if size:
                body["size"] = size
            r = _http().post(f"{base_url}/images/generations", json=body,
                             headers={**headers, "Content-Type": "application/json"},
                             timeout=timeout)
            if r.status_code == 400 and "response_format" in (r.text or ""):
                body.pop("response_format", None)
                r = _http().post(f"{base_url}/images/generations", json=body,
                                 headers={**headers, "Content-Type": "application/json"},
                                 timeout=timeout)
    except Exception as e:
        return {"error": f"picture server unreachable: {str(e)[:200]}"}
    if r.status_code != 200:
        return {"error": f"picture server HTTP {r.status_code}: {(r.text or '')[:300]}"}
    try:
        payload = r.json()
    except Exception:
        return {"error": "picture server answered no JSON."}
    items = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not items:
        return {"error": f"picture server answered without images: {str(payload)[:200]}"}
    out_imgs = []
    for it in items:
        raw = None
        if isinstance(it, dict) and it.get("b64_json"):
            try:
                raw = base64.b64decode(it["b64_json"])
            except Exception:
                raw = None
        elif isinstance(it, dict) and it.get("url"):
            try:
                rr = _http().get(it["url"], timeout=timeout)
                raw = rr.content if rr.status_code == 200 else None
            except Exception:
                raw = None
        if not raw:
            continue
        saved = _image_save(raw, "edit" if files else "img")
        if isinstance(it, dict) and it.get("revised_prompt"):
            saved["revised_prompt"] = str(it["revised_prompt"])[:500]
        out_imgs.append(saved)
        try:
            import fed_agent as _fa_img
            _fa_img.tool_progress("image.generated", path=saved["path"],
                                  src=saved["src"], prompt=prompt[:160],
                                  model=model or "?")
        except Exception:
            pass
    if not out_imgs:
        return {"error": "picture server answered, but no image could be read."}
    sources = ["attached" if str(r).strip().lower() in ("attached", "attached images", "adjuntas", "adjuntadas")
               else os.path.expanduser(str(r)) for r in refs]
    return {"images": out_imgs, "model": model, "prompt": prompt, "size": size,
            "edited_from": len(files) or None, "sources": sources or None,
            "must_look": [i["path"] for i in out_imgs],
            "note": "Shown on the canvas already, and NOT SEEN by you yet: before you "
                    "say anything about what it shows, see_image(path). To keep editing "
                    "THIS result (\"now also…\", \"keep going\", \"on this one…\"), "
                    "refs=[\"" + out_imgs[0]["path"] + "\"]; to start over from the picture "
                    "the person pasted (\"that was not it\", \"do it again\"), "
                    "refs=[\"attached\"]. To compose (a frame, a caption, other pictures), "
                    "render_html with <img src=\"" + out_imgs[0]["src"] + "\">."}


def tool_generate_image(prompt, size=None, n=1, refs=None):
    return _image_request(prompt, refs=refs, size=size, n=n)


def tool_edit_image(prompt, refs, size=None, n=1):
    refs = [refs] if isinstance(refs, str) else list(refs or [])
    if not refs:
        return {"error": "edit_image needs refs: image file paths, or 'attached' "
                         "for the pictures in the user's message."}
    return _image_request(prompt, refs=refs, size=size, n=n)


def tool_see_image(path, max_width=1024):
    import hoplita_hands as _hands
    p = os.path.expanduser(str(path or "").strip())
    if not _hands.is_image_path(p):
        return {"error": f"'{path}' is not an image file (png/jpg/gif/webp/bmp/svg)."}
    if not os.path.isfile(p):
        return {"error": f"'{path}' does not exist."}
    try:
        from PIL import Image
        import io as _io
        img = Image.open(p)
        w, h = img.size
        mw = max(64, int(max_width or 1024))
        if w > mw:
            img = img.convert("RGB") if img.mode not in ("RGB", "RGBA") else img
            img = img.resize((mw, max(1, int(h * mw / w))))
        buf = _io.BytesIO()
        (img.convert("RGB") if img.mode == "P" else img).save(buf, format="PNG")
        raw = buf.getvalue()
        return {"path": p, "width": w, "height": h, "shown_width": img.size[0],
                "bytes": os.path.getsize(p),
                "screenshot_b64": base64.b64encode(raw).decode("ascii"),
                "screenshot_mime": "image/png",
                "note": "The image is attached right after this round's tool "
                        "results: look at it. Two images per round at most."}
    except Exception as e:
        return {"error": f"could not open the image: {e}"}


def tool_read_file(path):
    import hoplita_hands as _hands
    if _hands.is_image_path(path):
        return {"error": f"'{path}' is an image, not text",
                "message": f"Look at it with see_image(path='{path}') — it is "
                           "attached as a picture for you to read."}
    _ext = os.path.splitext(str(path or ""))[1].lower()
    if _ext == ".pdf":
        return {"error": f"'{path}' is a PDF, not text",
                "message": f"Read it with pdf_info(source='{path}', text='full')."}
    if _ext in _hoplita_office().OFFICE_EXTS:
        return {"error": f"'{path}' is an office document, not text",
                "message": f"Read it with office_info(source='{path}'); "
                           "edit it with office."}
    try:
        p = os.path.expanduser(path)
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            c = f.read()
        if len(c) <= 100000:
            return {"result": c, "size": os.path.getsize(p)}
        head = c[:100000]
        head = head[:head.rfind("\n") + 1] or head
        shown, total = head.count("\n"), len(c.splitlines())
        return {"result": head, "size": os.path.getsize(p),
                "cut": f"lines 1-{shown} of {total}. The rest EXISTS and is not here.",
                "next": f"code_read_range(path={json.dumps(path)}, start_line={shown + 1}, "
                        f"end_line={min(total, shown + 2000)})"}
    except Exception as e:
        _hit = _path_is_a_note(path)
        if _hit:
            return {"error": f"'{path}' is a NOTE, not a file",
                    "message": "Notes are not on disk. Read it with "
                               + _note_open_call(*_hit) + "."}
        return {"error": str(e)}


def tool_list_dir(path=".", recursive=False):
    try:
        p = os.path.expanduser(path or ".")
        if recursive:
            lines = []
            for root, dirs, files in os.walk(p):
                dirs[:] = [d for d in dirs
                           if not d.startswith('.') and d not in ('node_modules', '__pycache__', '.git')]
                for f in files:
                    lines.append(os.path.relpath(os.path.join(root, f), p))
                if len(lines) > 300: break
            return {"result": "\n".join(lines)}
        entries = []
        for e in sorted(os.scandir(p), key=lambda x: x.name):
            try:
                entries.append({"name": e.name, "is_dir": e.is_dir(),
                                "size": e.stat().st_size if not e.is_dir() else 0})
            except OSError:
                entries.append({"name": e.name, "is_dir": False, "size": 0,
                                "broken_link": True})
        return {"entries": entries}
    except Exception as e:
        return {"error": str(e)}




_MEM_STORES = ("facts", "lessons", "notes", "tasks", "appointments",
               "conversation")


def _recall_todo(query, k):
    def _txt(it):
        return f"{it.get('title', '')} — {it.get('description', '')}".strip(" —")

    out = {}
    for kind, items in (("tasks", todo_mgr.get_tasks()),
                        ("appointments", todo_mgr.get_appointments())):
        out[kind] = [{"kind": kind, "title": it.get("title", ""),
                      "text": _txt(it), "id": it.get("id", ""),
                      "project": it.get("project", ""),
                      "score": it.get("score", 0),
                      "matched": it.get("why") or it.get("by", "")}
                     for it in rank_relevant(query, items, _txt, k=k)]
    return out


def log_turn_message(session, role, text, tab=""):
    try:
        sql = _get_sql()
        if sql is None:
            return False
        return sql.log_message(session, role, (text or "")[:20000],
                               ts=_chat_now_iso(), tab=tab)
    except Exception as e:
        print(f"[LOG] {e}", file=sys.stderr)
        return False


def backfill_message_log():
    try:
        sql = _get_sql()
        if sql is None or not getattr(sql, "fts", False):
            return 0
        if sql.meta_get("msglog_backfilled"):
            return 0
        n = 0
        for row in _chat_sessions_rows():
            if row.get("deleted"):
                continue
            sid = row.get("uuid", "")
            for m in (row.get("history") or []):
                c = m.get("content")
                if isinstance(c, str) and c.strip():
                    if sql.log_message(sid, m.get("role", ""), c[:20000],
                                       ts=row.get("updated_at", "")):
                        n += 1
        sql.meta_set("msglog_backfilled", "1")
        if n:
            print(f"[LOG] {n} message(s) from saved sessions put into the "
                  f"searchable log", file=sys.stderr)
        return n
    except Exception as e:
        print(f"[LOG] backfill: {e}", file=sys.stderr)
        return 0


def _clip_at(text, n, at):
    text = text or ""
    return text if len(text) <= n else f"{text[:n]} [… cut: session_read(at={at})]"


def tool_session_read(at, before=3, after=3):
    try:
        sql = _get_sql()
        if sql is None:
            return {"error": "store unavailable"}
        before = max(0, min(int(before), 20))
        after = max(0, min(int(after), 20))
        rows = sql.message_context(int(at), before, after)
        if not rows:
            return {"error": f"nothing logged at {at}"}
        return {"at": int(at),
                "messages": [{"at": r["rowid"], "when": r.get("ts", ""),
                              "session": r.get("session", ""), "role": r["role"],
                              "text": _clip_at(r["text"], 4000, r["rowid"])}
                             for r in rows],
                "earlier": f"session_read(at={rows[0]['rowid']}, before={before or 3}, after=0)",
                "later": f"session_read(at={rows[-1]['rowid']}, before=0, after={after or 3})"}
    except Exception as e:
        return {"error": str(e)}


def tool_session_moments(query, limit=4, window_min=5):
    try:
        sql = _get_sql()
        if sql is None:
            return {"error": "store unavailable"}
        if not getattr(sql, "fts", False):
            return {"error": "this build has no FTS5", "moments": []}
        out = []
        for m in sql.search_moments(query, limit=limit, window_min=window_min):
            out.append({
                "when": m.get("ts", ""), "session": m.get("session", ""),
                "matched_terms": m.get("covers", []), "score": m.get("score", 0),
                "messages": [{"at": x["rowid"], "role": x["role"],
                              "text": _clip_at(x["text"], 900, x["rowid"])}
                             for x in sql.moment_messages(m["from_rowid"],
                                                          m["to_rowid"])]})
        return {"query": query, "moments": out,
                "total_logged": sql.messages_count()}
    except Exception as e:
        return {"error": str(e)}


def tool_session_search(query, limit=6, session=None, context=1,
                        include_machinery=False):
    try:
        sql = _get_sql()
        if sql is None:
            return {"error": "store unavailable"}
        if not getattr(sql, "fts", False):
            return {"error": "this build has no FTS5: the log is not searchable",
                    "hits": []}
        hits = sql.search_messages(query, limit=max(1, int(limit)),
                                   session=session,
                                   roles=("*",) if include_machinery else None)
        out = []
        for h in hits:
            item = {"at": h["rowid"], "session": h["session"], "role": h["role"],
                    "ts": h["ts"], "text": _clip_at(h["text"], 1200, h["rowid"])}
            shown = {h["rowid"]}
            if context:
                item["around"] = [
                    {"at": c["rowid"], "role": c["role"], "text": _clip_at(c["text"], 400, c["rowid"])}
                    for c in sql.message_context(h["rowid"], context, context)
                    if c["rowid"] != h["rowid"]]
                shown |= {c["at"] for c in item["around"]}
            ex = {}
            for part, row in (sql.message_exchange(h["rowid"]) or {}).items():
                if row and row["rowid"] not in shown:
                    shown.add(row["rowid"])
                    ex[part] = {"at": row["rowid"], "role": row["role"],
                                "text": _clip_at(row["text"], 400, row["rowid"])}
            if ex:
                item["exchange"] = ex
            out.append(item)
        return {"query": query, "hits": out, "total_logged": sql.messages_count()}
    except Exception as e:
        return {"error": str(e)}


def _proposals_rows():
    sql = _get_sql()
    return (sql.load("memory_proposals") if sql is not None else [])


def tool_propose_memory_change(target_id, action, why, quotes,
                               new_text="", target_kind="fact",
                               absorbed=None):
    sql = _get_sql()
    if sql is None:
        return {"error": "store unavailable"}
    if action not in ("retire", "replace", "merge", "prune", "fade", "ask"):
        return {"error": "action must be retire, replace, merge or prune"}
    quotes = [q for q in (quotes or []) if isinstance(q, dict) and q.get("text")]
    if action in ("prune", "fade", "ask") and not quotes:
        _f = next((x for x in _facts_data if x.get("id") == target_id), None)
        if _f is None:
            return {"error": "no such fact"}
        quotes = [{"ts": _f.get("ts", ""), "role": "fact",
                   "text": _f.get("text", "")}]
    if not quotes:
        return {"error": "NO QUOTE, NO PROPOSAL. Something being old is not "
                         "evidence that it happened: bring what was said, "
                         "verbatim, with session_moments. If you cannot find "
                         "it, propose nothing — «I do not know» is a valid "
                         "answer."}
    if action in ("replace", "merge") and not (new_text or "").strip():
        return {"error": f"{action} needs new_text"}
    if action == "merge" and not absorbed:
        return {"error": "merge needs the ids it absorbs"}
    for r in _proposals_rows():
        if r.get("target_id") == target_id and r.get("action") == action \
                and r.get("status") == "rejected":
            return {"skipped": "rejected_before",
                    "note": "This was proposed and declined. Do not push."}
        if r.get("target_id") == target_id and r.get("status") == "pending":
            return {"skipped": "already_pending"}
    pid = uuid.uuid4().hex[:10]
    _obj = next((f for f in _facts_data if f.get("id") == target_id), None)
    row = {"id": pid, "target_id": target_id, "target_kind": target_kind,
            "target_text": (_obj or {}).get("text", ""),
            "action": action, "new_text": (new_text or "").strip(),
            "absorbed": list(absorbed or []),
            "why": (why or "").strip(), "quotes": quotes[:5],
            "status": "pending", "created": _chat_now_iso()}
    sql.upsert("memory_proposals", pid, row)
    return {"proposed": True, "id": pid}


_CURATE_RECHECK_DAYS = 21
_CURATE_EXPIRABLE = ("intencion", "estado")
_CURATE_DURABLE_AFTER = 90


def _curate_candidates(kinds=None, recheck_days=_CURATE_RECHECK_DAYS,
                       with_stats=False):
    kinds = tuple(kinds) if kinds else _CURATE_EXPIRABLE
    now_ = datetime.now()

    def _days(value):
        try:
            return (now_ - datetime.fromisoformat(value)).days
        except Exception:
            return None

    _rows = _proposals_rows()
    _pend = {r.get("target_id") for r in _rows if r.get("status") == "pending"}
    _rej = {r.get("target_id") for r in _rows if r.get("status") == "rejected"}
    ya = _pend | _rej
    with _facts_lock:
        all_facts = [f for f in _facts_data if _fact_live(f)]
    out = []
    stats = {"total": len(all_facts), "awaiting_decision": 0, "rejected": 0,
             "recently_reviewed": 0, "next_due_days": None}
    for f in all_facts:
        if f.get("id") in ya:
            stats["awaiting_decision" if f.get("id") in _pend
                  else "rejected"] += 1
            continue
        seen = _days(f.get("curated", ""))
        if seen is not None and seen < recheck_days:
            stats["recently_reviewed"] += 1
            _due = recheck_days - seen
            if stats["next_due_days"] is None or _due < stats["next_due_days"]:
                stats["next_due_days"] = _due
            continue
        age = _days(f.get("ts", ""))
        k = f.get("kind", "durable")
        if k in kinds:
            prio = 0
        elif "durable" in kinds or (age is not None
                                    and age >= _CURATE_DURABLE_AFTER):
            prio = 1
        else:
            prio = 2
        out.append((prio, -(age or 0), f))
    out.sort(key=lambda x: (x[0], x[1]))
    if with_stats:
        return [f for _p, _e, f in out], stats
    return [f for _p, _e, f in out]


_FACT_BIRTH_TALK_MIN = 120


def _curate_evidence(fact, window_min=5, max_lines=24):
    sql = _get_sql()
    text_ = (fact.get("text") or "").strip()
    if sql is None or not text_:
        return []
    since = fact.get("ts") or ""
    try:
        since = (datetime.fromisoformat(since[:26])
                 + timedelta(minutes=_FACT_BIRTH_TALK_MIN)).isoformat()
    except Exception:
        pass
    try:
        import math
        from hoplita_search import _norm_words, _same_word
        _n = max(1, sql.messages_count())
        words = list(dict.fromkeys(_norm_words(text_)))
        if _n >= 20:
            rare = [w for w in words if 0 < sql.word_df(w)
                    and math.log(_n / sql.word_df(w)) >= 3.0]
            if not rare:
                return []
            query = " ".join(rare)
        else:
            rare = [w for w in words if len(w) >= 5]
            query = text_
        momentos = sql.search_moments(query, limit=3, window_min=window_min,
                                      roles=("user",), since=since)
    except Exception as e:
        print(f"[CURATE] search failed: {e}", file=sys.stderr)
        return []

    def _speaks_of_it(m):
        said = set()
        for r in sql.moment_messages(m["from_rowid"], m["to_rowid"], pad=0,
                                     roles=("user",)):
            said.update(_norm_words(r.get("text") or ""))
        return any(w in said for w in rare) or \
            sum(1 for w in words if any(_same_word(w, x) for x in said)) >= 2
    momentos = [m for m in momentos if _speaks_of_it(m)]
    def _min(v):
        try:
            return datetime.fromisoformat(v).timestamp() / 60.0
        except Exception:
            return None

    seen_ids, lines = set(), []
    for m in momentos:
        m_min = _min(m.get("ts") or "")
        for r in sql.moment_messages(m["from_rowid"], m["to_rowid"],
                                     pad=1, cap=12):
            if (r.get("ts") or "") <= since or r["rowid"] in seen_ids:
                continue
            r_min = _min(r.get("ts") or "")
            if (m_min is not None and r_min is not None
                    and abs(r_min - m_min) > window_min * 3):
                continue
            seen_ids.add(r["rowid"])
            lines.append(r)
    lines.sort(key=lambda r: r.get("rowid", 0))
    return lines[:max_lines]


_FACT_LIVES = ("volatile", "relevant", "permanent")
_LIFE_V = 3
_LIFE_PROMPT = """Each line below is something a memory system stored about a person, with
how many times it was stored. Today is {today}. Sort each one by how long it
is worth keeping.

PERMANENT is a short list: it rides in front of the model in EVERY
conversation, about any topic, for years. A line is PERMANENT only if knowing
it would change, for the better, an answer about almost anything months from
now:
- who the person is and how to tell them apart; the people close to them;
  where they live and work;
- their health that lasts;
- how they want to be answered;
- what they own and live with for years (a home, a vehicle, an animal), and
  their long-standing roles and commitments.

NOT PERMANENT, whatever the wording says:
- One act written as a trait: "uses <a tool> for <a job>", "is interested in
  <a subject>", "is researching <a subject>", "has <a file or a document>".
  Stored once or twice, it is that one occasion, not who they are.
- An opinion or a judgement about a thing, said once.
- Remarks on how they talk, write or feel.
- Anything tied to a day, a date or a deadline.

RELEVANT: something ongoing that will matter across conversations for weeks
or months and then end. Read the verb: an activity over days or weeks
(planning, preparing, choosing, building, learning, moving, a problem that
keeps coming back) is RELEVANT, whatever its subject.

VOLATILE: worth something only inside the conversation or the task where it
came up. Read the verb: one act or one finding (asked, looked up, tried,
opened, ran, got an error, said in passing) is VOLATILE, whatever its
subject. A part, setting or detail of something being fixed or built belongs
to that task, not to the person.

When unsure whether a line is PERMANENT, it is not: it still comes in when
its topic does. Between RELEVANT and VOLATILE, choose RELEVANT: those are
asked about before they go.

DATES: a line that names a day, a date or a deadline (an appointment, a
trip, an exam, a delivery) also gets that day as "until", YYYY-MM-DD, read
against today. It is forgotten after it.

{lines}

Answer with the numbers of each kind (a number in one list only; numbers in
no list count as RELEVANT), and the dates:
{{"permanent": [numbers], "volatile": [numbers], "until": {{"number": "YYYY-MM-DD"}}}}"""


def _valid_until(v):
    try:
        return bool(v) and datetime.strptime(str(v)[:10], "%Y-%m-%d") is not None and len(str(v)) == 10
    except ValueError:
        return False


def _classify_facts_life(facts, batch=30):
    out = {}
    today = datetime.now().strftime("%Y-%m-%d")
    for start in range(0, len(facts), batch):
        chunk = facts[start:start + batch]
        lines = "\n".join(f"{i}. (stored {int(f.get('hits', 1) or 1)}×) {f.get('text', '')}"
                          for i, f in enumerate(chunk))
        r_ = _llm_call_json(_LIFE_PROMPT.format(lines=lines, today=today),
                            timeout=_side_timeout(300), breaker=False)
        if not isinstance(r_, dict):
            continue

        def _nums(key):
            got = set()
            for x in (r_.get(key) or []) if isinstance(r_.get(key), list) else []:
                try:
                    got.add(int(x))
                except (TypeError, ValueError):
                    pass
            return got
        perm, vol = _nums("permanent"), _nums("volatile")
        until = {}
        for k, v in (r_.get("until") or {}).items() if isinstance(r_.get("until"), dict) else []:
            try:
                if _valid_until(v):
                    until[int(k)] = str(v)
            except (TypeError, ValueError):
                pass
        for i in range(len(chunk)):
            out[start + i] = {"life": ("permanent" if i in perm else
                                       "volatile" if i in vol else "relevant"),
                              "until": until.get(i)}
    return out


def _life_days():
    def _g(k, d):
        try:
            return max(0, CONFIG.getint("MEMORY", k, fallback=d)) if CONFIG else d
        except Exception:
            return d
    return _g("volatile_days", 3), _g("ask_after_days", 30)


def _sort_facts_life():
    with _facts_lock:
        todo = [f for f in _facts_data
                if _fact_live(f) and (f.get("life") not in _FACT_LIVES
                                      or f.get("life_v") != _LIFE_V)]
    if not todo:
        return 0
    got = _classify_facts_life(todo)
    with _facts_lock:
        for i, f in enumerate(todo):
            if i in got:
                f["life"] = got[i]["life"]
                f["life_v"] = _LIFE_V
                if got[i].get("until"):
                    f["until"] = got[i]["until"]
                else:
                    f.pop("until", None)
        _save_facts_to_disk()
    return len(got)


def _fact_silence(f, lines=()):
    last = None
    for m in [f.get("last_seen"), f.get("ts"), f.get("last_recalled")] + \
             [r.get("ts") for r in (lines or ())]:
        try:
            d = datetime.fromisoformat(str(m)[:26])
        except Exception:
            continue
        last = d if last is None or d > last else last
    return (datetime.now() - last).days if last else None


def expire_facts():
    vdays, adays = _life_days()
    rows = _proposals_rows()
    waiting = {r.get("target_id") for r in rows if r.get("status") == "pending"}
    today = datetime.now().strftime("%Y-%m-%d")
    with _facts_lock:
        live = [f for f in _facts_data if _fact_live(f)
                and (f.get("life") in ("volatile", "relevant") or f.get("until"))
                and f.get("id") not in waiting]
    faded, asked = [], []
    for f in live:
        if f.get("until") and str(f["until"]) < today:
            p_ = tool_propose_memory_change(
                f["id"], "fade", f"its day ({f['until']}) has passed", [])
            if p_.get("proposed"):
                faded.append(p_["id"])
            continue
        if f.get("life") not in ("volatile", "relevant"):
            continue
        days = vdays if f["life"] == "volatile" else adays
        if not days:
            continue
        quick = _fact_silence(f)
        if quick is None or quick < days:
            continue
        ev = _curate_evidence(f)
        said = [r for r in ev if r.get("role") == "user"]
        f["heard"] = ({"ts": said[-1].get("ts", ""), "text": (said[-1].get("text") or "")[:160]}
                      if said else None)
        silent = _fact_silence(f, ev)
        if silent is None or silent < days:
            continue
        if f["life"] == "volatile":
            p_ = tool_propose_memory_change(
                f["id"], "fade", f"a passing moment; nothing about it for {silent} days", [])
            if p_.get("proposed"):
                faded.append(p_["id"])
        else:
            p_ = tool_propose_memory_change(
                f["id"], "ask", f"nothing about it for {silent} days", [])
            if p_.get("proposed"):
                asked.append({"id": p_["id"], "fact": f.get("text", ""), "days": silent})
    if any("heard" in f for f in live):
        with _facts_lock:
            _save_facts_to_disk()
    applied = _apply_curator_proposals(faded) if faded else []
    return {"faded": len(applied), "asked": asked}


def curate_memory(limit=None, kinds=None, recheck_days=_CURATE_RECHECK_DAYS,
                  window_min=5):
    sql = _get_sql()
    if sql is None:
        return {"error": "store unavailable"}
    if not getattr(sql, "fts", None):
        return {"error": "no conversation log to check against",
                "note": "The message log is off or empty: without what was "
                        "said there is no evidence, and without evidence this "
                        "proposes nothing."}
    _rearmed = _llm_breaker_rearm("curate_memory")
    reviewed, proposals, no_trace, ok = [], [], [], 0
    if limit is not None and int(limit) < 0:
        recheck_days = 0
    _cr = _curate_candidates(kinds, recheck_days, with_stats=True)
    _cands, _pool_stats = _cr if isinstance(_cr, tuple) else (_cr, {})
    if limit is None:
        limit = min(60, max(6, -(-len(_cands) // 3)))
    elif int(limit) < 0:
        limit = max(1, len(_cands))
    _todo = _cands[:max(1, int(limit))]
    _review_step("facts")
    _review_step(total=len(_todo), limit=_side_timeout(90))
    traced = 0
    for _n, f in enumerate(_todo):
        _review_step(done=_n, current=f.get("text", ""))
        lines = _curate_evidence(f, window_min=window_min)
        traced += bool(lines)
        if not lines:
            ok += 1
            v_ = _llm_call_json(_PRUNE_PROMPT.format(text=f.get("text", "")),
                                max_tokens=200, timeout=_side_timeout(60))
            if not isinstance(v_, dict):
                no_trace.append(f.get("text", ""))
                _why = ((f"the model answered with "
                         f"{type(v_).__name__}, not an object")
                        if v_ is not None else
                        (_LLM_CALL_FAILS.get("last_error", "")
                         or "the model did not answer"))
                if _LLM_CALL_FAILS.get("disabled"):
                    _why = (f"breaker open since "
                            f"{_LLM_CALL_FAILS.get('since', '?')} — {_why}")
                reviewed.append({"fact": f.get("text", ""), "verdict": "error",
                                 "why": _why})
                continue
            _mark_curated(f["id"])
            if not bool(v_.get("vacuous")):
                no_trace.append(f.get("text", ""))
                reviewed.append({"fact": f.get("text", ""), "verdict": "stands",
                                 "why": str(v_.get("why", ""))[:200]})
                continue
            reviewed.append({"fact": f.get("text", ""), "verdict": "vacuous",
                             "why": str(v_.get("why", ""))[:200]})
            p_ = tool_propose_memory_change(
                f["id"], "prune", str(v_.get("why", ""))[:300], [])
            if p_.get("proposed"):
                proposals.append({"id": p_["id"], "fact": f.get("text", ""),
                                  "action": "prune"})
            continue
        try:
            age = (datetime.now()
                    - datetime.fromisoformat(f.get("ts", ""))).days
            age = f"{age} days ago"
        except Exception:
            age = "an unknown time ago"
        numbered = "\n".join(
            f"[{i}] {(r.get('ts') or '')[:16]} {r.get('role', '?')}: "
            f"{(r.get('text') or '')[:400]}" for i, r in enumerate(lines))
        ok += 1
        r_ = _llm_call_json(_CURATE_PROMPT.format(
            age=age, text=f.get("text", ""), lines=numbered),
            max_tokens=500, timeout=_side_timeout(90))
        if not isinstance(r_, dict):
            _why = ((f"the model answered with "
                     f"{type(r_).__name__}, not an object")
                    if r_ is not None else
                    (_LLM_CALL_FAILS.get("last_error", "")
                     or "the model did not answer"))
            if _LLM_CALL_FAILS.get("disabled"):
                _why = (f"breaker open since "
                        f"{_LLM_CALL_FAILS.get('since', '?')} — {_why}")
            reviewed.append({"fact": f.get("text", ""), "verdict": "error",
                             "why": _why})
            continue
        _mark_curated(f["id"])
        v = str(r_.get("verdict", "unknown")).lower().strip()
        reviewed.append({"fact": f.get("text", ""), "verdict": v,
                          "why": str(r_.get("why", ""))[:200]})
        if v not in ("happened", "dropped"):
            continue
        quotes_ = []
        for n in (r_.get("lines") or [])[:3]:
            try:
                row = lines[int(n)]
            except (ValueError, TypeError, IndexError):
                continue
            quotes_.append({"ts": row.get("ts", ""), "role": row.get("role", ""),
                          "text": (row.get("text") or "")[:400]})
        if not quotes_:
            reviewed[-1]["verdict"] = "unknown"
            reviewed[-1]["why"] = ("it said yes but pointed at no line — no "
                                   "quote, no proposal")
            continue
        p = tool_propose_memory_change(
            f["id"], "replace" if v == "happened" else "retire",
            str(r_.get("why", ""))[:300], quotes_,
            new_text=str(r_.get("new_text", ""))[:300])
        if p.get("proposed"):
            proposals.append({"id": p["id"], "fact": f.get("text", ""),
                               "action": "replace" if v == "happened"
                                         else "retire"})
    out = {"asked": ok, "checked": ok + len(no_trace), "traced": traced,
           "untraced": len(_todo) - traced,
           "proposals": proposals, "reviewed": reviewed,
           "no_trace": no_trace[:20],
           "pool": len(_cands), "pool_stats": _pool_stats,
           "pending": len([r for r in _proposals_rows()
                           if r.get("status") == "pending"])}
    _errs = [r for r in reviewed if r.get("verdict") == "error"]
    if _errs:
        out["errors"] = len(_errs)
        out["error_last"] = _errs[-1].get("why", "")
    if _rearmed:
        out["llm_breaker_was_tripped"] = dict(
            _rearmed, note="the LLM helper was disabled before this pass, so "
                           "every earlier pass reported nothing having asked "
                           "anything. Rearmed for this run.")
    if _LLM_CALL_FAILS.get("disabled"):
        out["llm_breaker"] = {
            "tripped": True,
            "since": _LLM_CALL_FAILS.get("since", ""),
            "last_error": _LLM_CALL_FAILS.get("last_error", ""),
            "note": "the LLM helper is disabled after "
                    f"{_LLM_CALL_FAILS['limit']} failures in a row: every "
                    "verdict after it tripped is 'error' without anything "
                    "having been asked. It rearms by itself on the next "
                    "explicit pass, or on an MCP restart."}
    return out



_AUTOLOG_STORE = "memory_autolog"
_MERGE_MAX_GROUPS = 4
_MERGE_MIN_LESSONS = 4


def _autolog_rows():
    sql = _get_sql()
    return (sql.load(_AUTOLOG_STORE) if sql is not None else [])


_AUTOLOG_KEEP = 120


def _autolog(kind, summary, undo):
    sql = _get_sql()
    if sql is None:
        return None
    row = {"id": str(uuid.uuid4())[:8], "ts": _chat_now_iso(), "kind": kind,
           "summary": summary, "undo": undo, "undone": False}
    sql.upsert(_AUTOLOG_STORE, row["id"], row)
    try:
        rows = sorted(_autolog_rows(), key=lambda r: r.get("ts", ""))
        for r_ in rows[:max(0, len(rows) - _AUTOLOG_KEEP)]:
            sql.delete(_AUTOLOG_STORE, r_["id"])
    except Exception:
        pass
    return row


def memory_undo(entry_id):
    sql = _get_sql()
    if sql is None:
        return {"error": "store unavailable"}
    row = next((r for r in _autolog_rows() if r.get("id") == entry_id), None)
    if row is None:
        return {"error": "not found"}
    if row.get("undone"):
        return {"error": "already undone"}
    if row.get("undo_gone"):
        return {"error": "its facts were deleted"}
    u = row.get("undo") or {}
    back = 0
    for img in (u.get("facts_before") or []):
        if _restore_fact_image(img):
            back += 1
    _gb = u.get("graph_before") or {}
    if _gb:
        with _facts_lock:
            for f in _facts_data:
                b = _gb.get(f.get("id"))
                if b is not None:
                    f["group"] = b.get("group", "")
                    f["links"] = b.get("links", [])
                    _fact_touch(f)
                    back += 1
            _save_facts_to_disk()
    if u.get("proposal"):
        for r_ in _proposals_rows():
            if r_.get("id") == u["proposal"]:
                r_["status"] = "rejected"
                r_["decided"] = _chat_now_iso()
                sql.upsert("memory_proposals", r_["id"], r_)
    with _lessons_lock:
        for lid in (u.get("deactivated") or []):
            for l in _lessons_data:
                if l["id"] == lid and l.get("stale"):
                    l["stale"] = False
                    l["updated"] = datetime.now().isoformat()
                    back += 1
        _lessons_data[:] = [l for l in _lessons_data
                            if l["id"] not in set(u.get("added") or [])]
        _save_lessons_to_disk()
    row["undone"] = True
    row["undone_at"] = _chat_now_iso()
    sql.upsert(_AUTOLOG_STORE, entry_id, row)
    return {"ok": True, "reactivated": back,
            "removed": len(u.get("added") or [])}


_LESSON_MERGE_BUDGET = 40000


def curate_lessons(max_groups=_MERGE_MAX_GROUPS):
    active = [l for l in _lessons_data if not l.get("stale")]
    if len(active) < _MERGE_MIN_LESSONS:
        return {"looked_at": len(active), "merged": [], "deactivated": 0,
                "why": "too few to consolidate"}
    _lines, _used = [], 0
    for i, l in enumerate(active):
        _ln = f"{i}. {l.get('text','')}"
        if _used + len(_ln) + 1 > _LESSON_MERGE_BUDGET and _lines:
            break
        _lines.append(_ln)
        _used += len(_ln) + 1
    numbered = "\n".join(_lines)
    if len(_lines) < len(active):
        print(f"[LESSONS] curation read {len(_lines)} of {len(active)} lessons: "
              f"the rest did not fit {_LESSON_MERGE_BUDGET} characters",
              file=sys.stderr)
    try:
        r_ = _llm_call_json(_LESSON_MERGE_PROMPT.format(lessons=numbered),
                            timeout=_side_timeout(300), breaker=False)
    except Exception as e:
        return {"looked_at": len(_lines), "merged": [], "deactivated": 0,
                "error": str(e)[:200]}
    if not isinstance(r_, dict):
        _why = _LLM_CALL_FAILS.get("last_error", "")
        return {"looked_at": len(_lines), "merged": [], "deactivated": 0,
                "error": "the model did not answer with an object"
                         + (f" — {_why}" if _why else "")}

    def _pick(idx):
        try:
            return active[int(idx)]
        except (ValueError, TypeError, IndexError):
            return None

    done, gone = [], 0
    for g in (r_.get("groups") or [])[:max(1, int(max_groups))]:
        merged_text = str(g.get("merged", "") or "").strip()
        group = [x for x in (_pick(i) for i in (g.get("ids") or [])) if x]
        _ids = {l["id"] for l in group}
        if len(_ids) < 2 or len(merged_text) < 10:
            continue
        _said = any("user_stated" in (l.get("tags") or []) for l in group)
        _new = add_lesson(merged_text,
                          ["consolidation"] + (["user_stated"] if _said else []),
                          USER_STATED_CONFIDENCE if _said else 0.85)
        if not _new.get("ok"):
            continue
        _added = next((l["id"] for l in reversed(_lessons_data)
                       if l.get("text") == merged_text), None)
        _off = []
        for l in group:
            if deactivate_lesson(l["id"]).get("ok"):
                _off.append(l["id"])
                gone += 1
        entry = _autolog(
            "lessons_merged",
            {"merged": merged_text, "why": str(g.get("why", ""))[:200],
             "replaced": [l.get("text", "")[:160] for l in group]},
            {"added": [_added] if _added else [], "deactivated": _off})
        done.append({"entry": (entry or {}).get("id"), "merged": merged_text,
                     "replaced": len(_off)})
    noise = []
    for i in (r_.get("noise") or [])[:max_groups]:
        l = _pick(i)
        if l and deactivate_lesson(l["id"]).get("ok"):
            noise.append(l["id"])
    if noise:
        entry = _autolog("lessons_retired",
                         {"count": len(noise),
                          "texts": [l.get("text", "")[:160] for l in
                                    (_pick(i) for i in (r_.get("noise") or []))
                                    if l][:max_groups]},
                         {"added": [], "deactivated": noise})
        done.append({"entry": (entry or {}).get("id"), "retired": len(noise)})
        gone += len(noise)
    return {"looked_at": len(_lines), "merged": done, "deactivated": gone}


_DEDUP_MAX_GROUPS = 4


def curate_fact_dups(max_groups=_DEDUP_MAX_GROUPS):
    all_facts = [dict(f) for f in _live_facts()]
    if len(all_facts) < 4:
        return {"looked_at": len(all_facts), "proposed": [],
                "why": "too few to repeat"}
    numbered = "\n".join(
        f"{i}. [{(f.get('last_seen') or f.get('ts') or '')[:10]}] "
        f"{f.get('text', '')}" for i, f in enumerate(all_facts))
    if len(numbered) > 14000:
        return _curate_fact_dup_groups(all_facts, max_groups)
    try:
        r_ = _llm_call_json(_FACT_DEDUP_PROMPT.format(facts=numbered[:14000]),
                            timeout=_side_timeout(300), breaker=False)
    except Exception as e:
        return {"looked_at": len(all_facts), "proposed": [],
                "error": str(e)[:200]}
    if isinstance(r_, list):
        if any(isinstance(x, dict) and "id" in x and "ids" not in x for x in r_):
            r_ = {"groups": [], "noise": r_}
        else:
            r_ = {"groups": r_, "noise": []}
    if not isinstance(r_, dict):
        _why = _LLM_CALL_FAILS.get("last_error", "")
        return {"looked_at": len(all_facts), "proposed": [],
                "error": "the model did not answer with an object"
                         + (f" — {_why}" if _why else "")}

    def _pick(idx):
        try:
            return all_facts[int(idx)]
        except (ValueError, TypeError, IndexError):
            return None

    proposed = []
    _groups = [g for g in (r_.get("groups") or []) if isinstance(g, dict)]
    for g in _groups[:max(1, int(max_groups))]:
        merged = str(g.get("merged", "") or "").strip()
        group = [x for x in (_pick(i) for i in (g.get("ids") or [])) if x]
        _ids = sorted({f["id"] for f in group})
        if len(_ids) < 2 or len(merged) < 5:
            continue
        group.sort(key=lambda f: f.get("last_seen") or f.get("ts") or "",
                   reverse=True)
        target = group[0]
        ev = [{"ts": (f.get("last_seen") or f.get("ts") or "")[:10],
               "role": "memoria", "text": f.get("text", "")} for f in group]
        p = tool_propose_memory_change(
            target["id"], "merge", str(g.get("why", ""))[:300], ev,
            new_text=merged,
            absorbed=[f["id"] for f in group[1:]])
        if p.get("proposed"):
            proposed.append({"id": p["id"], "merged": merged,
                             "absorbs": len(group) - 1})
    for n_ in (r_.get("noise") or [])[:max(1, int(max_groups))]:
        if not isinstance(n_, dict):
            continue
        f = _pick(n_.get("id"))
        if f is None:
            continue
        p = tool_propose_memory_change(
            f["id"], "retire", str(n_.get("why", ""))[:300],
            [{"ts": (f.get("ts") or "")[:10], "role": "memoria",
              "text": f.get("text", "")}])
        if p.get("proposed"):
            proposed.append({"id": p["id"], "noise": f.get("text", "")[:120]})
    return {"looked_at": len(all_facts), "proposed": proposed}


def _curate_fact_dup_groups(all_facts, max_groups):
    parent = {f["id"]: f["id"] for f in all_facts}

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for f in all_facts:
        others = [o for o in all_facts if o["id"] != f["id"]]
        for h in rank_by_words(f.get("text", ""), others, lambda o: o.get("text", ""), k=3):
            if h.get("score", 0) >= 0.5:
                parent[root(f["id"])] = root(h["id"])
    groups = {}
    for f in all_facts:
        groups.setdefault(root(f["id"]), []).append(f)
    clusters = sorted((g for g in groups.values() if 2 <= len(g) <= 12), key=len, reverse=True)
    proposed, looked = [], 0
    for cl in clusters[:12]:
        numbered = "\n".join(f"{i}. [{(f.get('last_seen') or f.get('ts') or '')[:10]}] "
                              f"{f.get('text', '')}" for i, f in enumerate(cl))
        looked += len(cl)
        try:
            r_ = _llm_call_json(_FACT_DEDUP_PROMPT.format(facts=numbered), timeout=_side_timeout(300), breaker=False)
        except Exception:
            continue
        if isinstance(r_, list):
            r_ = {"groups": r_, "noise": []}
        if not isinstance(r_, dict):
            continue
        for g in [g for g in (r_.get("groups") or []) if isinstance(g, dict)][:max(1, int(max_groups))]:
            merged = str(g.get("merged", "") or "").strip()
            try:
                grp = [cl[int(i)] for i in (g.get("ids") or []) if 0 <= int(i) < len(cl)]
            except (ValueError, TypeError):
                continue
            if len({f["id"] for f in grp}) < 2 or len(merged) < 5:
                continue
            grp.sort(key=lambda f: f.get("last_seen") or f.get("ts") or "", reverse=True)
            ev = [{"ts": (f.get("last_seen") or f.get("ts") or "")[:10], "role": "memoria",
                   "text": f.get("text", "")} for f in grp]
            p = tool_propose_memory_change(grp[0]["id"], "merge", str(g.get("why", ""))[:300], ev,
                                           new_text=merged, absorbed=[f["id"] for f in grp[1:]])
            if p.get("proposed"):
                proposed.append({"id": p["id"], "merged": merged, "absorbs": len(grp) - 1})
    return {"looked_at": len(all_facts), "grouped": looked, "groups": len(clusters),
            "proposed": proposed}


_REVIEW_PROGRESS = {"running": False, "phase": "", "done": 0, "total": 0,
                    "current": "", "since": 0.0, "moved": 0.0, "limit": 0}


def _review_step(phase=None, done=None, total=None, current=None, limit=None):
    if phase is not None:
        _REVIEW_PROGRESS.update(phase=phase, done=0, total=0, current="",
                                limit=_side_timeout(300))
    if limit is not None:
        _REVIEW_PROGRESS["limit"] = limit
    if done is not None:
        _REVIEW_PROGRESS["done"] = done
    if total is not None:
        _REVIEW_PROGRESS["total"] = total
    if current is not None:
        _REVIEW_PROGRESS["current"] = current[:160]
    _REVIEW_PROGRESS["moved"] = time.time()


_REVIEW_LOCK = threading.Lock()


def memory_review(facts=None):
    with _REVIEW_LOCK:
        return _memory_review_locked(facts)


def _memory_review_locked(facts):
    _REVIEW_PROGRESS.update(running=True, phase="", done=0, total=0, current="",
                            since=time.time(), moved=time.time())
    try:
        return _memory_review(facts)
    finally:
        _REVIEW_PROGRESS.update(running=False, phase="", done=0, total=0, current="")


def _memory_review(facts):
    out = {"at": _chat_now_iso()}
    _r = _llm_breaker_rearm("memory_review")
    if _r:
        out["llm_breaker_was_tripped"] = _r
    _review_step("lessons")
    try:
        out["lessons"] = curate_lessons()
    except Exception as e:
        out["lessons"] = {"error": str(e)[:200]}
    _review_step("classify")
    try:
        out["sorted"] = _sort_facts_life()
        out["expired"] = expire_facts()
    except Exception as e:
        out["expired"] = {"error": str(e)[:200]}
    try:
        out["facts"] = curate_memory(limit=facts)
    except Exception as e:
        out["facts"] = {"error": str(e)[:200]}
    _review_step("duplicates")
    try:
        out["duplicates"] = curate_fact_dups()
    except Exception as e:
        out["duplicates"] = {"error": str(e)[:200]}
    try:
        _pids = [p.get("id") for p in ((out.get("facts") or {}).get("proposals") or [])] + \
                [p.get("id") for p in ((out.get("duplicates") or {}).get("proposed") or [])]
        _review_step("apply")
        out["applied"] = _apply_curator_proposals([p for p in _pids if p])
    except Exception as e:
        out["applied"] = {"error": str(e)[:200]}
    try:
        out["related"] = curate_ripples()
    except Exception as e:
        out["related"] = {"error": str(e)[:200]}
    _review_step("arrange")
    try:
        out["arranged"] = curate_arrange()
    except Exception as e:
        out["arranged"] = {"error": str(e)[:200]}
    try:
        sql = _get_sql()
        if sql is not None:
            sql.meta_set("curate:last", out["at"])
    except Exception:
        pass
    return out


_RIPPLE_KEY = "memgraph:ripples"
_RIPPLE_MAX = 60
_RIPPLE_NEAR = 14
_RIPPLE_TRIES = 3
_RIPPLE_TURN_S = 300
_ripple_lock = threading.Lock()
_ripple_quiet = threading.local()


def _ripple_rows():
    return list(_mg_meta(_RIPPLE_KEY, []) or [])


def _fact_near(fact_id):
    try:
        return [f.get("id") for f in _mg.siblings(_live_facts(), [fact_id], limit=_RIPPLE_NEAR)]
    except Exception:
        return []


def _fact_inherit(old_id, new_id):
    with _facts_lock:
        before = _mg.inherit(_facts_data, old_id, new_id)
        if before:
            ids = {b.get("id") for b in before}
            for f in _facts_data:
                if f.get("id") in ids:
                    _fact_touch(f)
            _save_facts_to_disk()
    return before


def _fact_changed(fact_id, was, now, near=None):
    if getattr(_ripple_quiet, "on", False):
        return
    was, now = (was or "").strip(), (now or "").strip()
    if not was or was == now:
        return
    try:
        if near is None:
            near = _fact_near(fact_id)
        near = [i for i in near if i != fact_id]
        if not near:
            return
        with _ripple_lock:
            rows = _ripple_rows()
            rows.append({"id": fact_id, "was": was[:600], "now": now[:600],
                         "near": near, "ts": datetime.now().isoformat()})
            _mg_meta_set(_RIPPLE_KEY, rows[-_RIPPLE_MAX:])
    except Exception as e:
        print(f"[MEMORY] change not queued: {e}", file=sys.stderr)


def curate_ripples():
    rows = _ripple_rows()
    if not rows:
        return {"changes": 0, "applied": []}
    _review_step("related")
    _review_step(total=1, limit=_side_timeout(180))
    left, pids, done = [], [], []
    _ripple_quiet.on = True
    try:
        changed = {r_.get("id") for r_ in rows}
        live = _live_facts()
        by = {f.get("id"): f for f in live}
        near, _seen = [], set()
        for r_ in rows:
            for i in (r_.get("near") or []):
                if i in by and i not in changed and i not in _seen:
                    _seen.add(i)
                    near.append(by[i])
        try:
            since = (min(datetime.fromisoformat(str(r_.get("ts"))[:26]) for r_ in rows)
                     - timedelta(seconds=_RIPPLE_TURN_S)).isoformat()
        except Exception:
            since = "9"
        new = [f for f in live if f.get("id") not in changed and f.get("id") not in _seen
               and str(f.get("ts") or "") >= since]
        near = near[:_RIPPLE_NEAR * 2]
        if not near:
            return {"changes": len(rows), "applied": []}
        _review_step(current=rows[0].get("was", ""))
        msgs = _mg.review_request(rows, [f.get("text", "") for f in new[:12]], near)
        r = _llm_call_json(msgs[1]["content"], system=msgs[0]["content"],
                           breaker=False, quiet=True, timeout=_side_timeout(180))
        verdicts = _mg.parse_review(r, {f.get("id") for f in near})
        if verdicts is None:
            for r_ in rows:
                r_["tries"] = int(r_.get("tries") or 0) + 1
                if r_["tries"] < _RIPPLE_TRIES:
                    left.append(r_)
            return {"changes": len(rows), "applied": [], "waiting": len(left)}
        change = "; ".join(f"{r_.get('was', '')} -> {r_.get('now') or '(no longer on record)'}"
                           for r_ in rows)[:600]
        for v in verdicts:
            f = by[v["id"]]
            why = v["why"] or change
            if v["action"] == "retire":
                p = tool_propose_memory_change(
                    f["id"], "retire", why,
                    [{"ts": rows[-1].get("ts", ""), "role": "memoria", "text": change}])
                if p.get("proposed"):
                    pids.append(p["id"])
            elif v["action"] == "rewrite" and v["text"] != (f.get("text") or "").strip():
                img = dict(f)
                _update_fact(f["id"], text=v["text"])
                e = _autolog("facts_rewrite",
                             {"action": "rewrite", "fact": img.get("text", "")[:160],
                              "new_text": v["text"][:160], "why": why[:200]},
                             {"facts_before": [img]})
                done.append({"action": "rewrite", "fact": f["id"], "entry": (e or {}).get("id")})
        done += _apply_curator_proposals(pids)
    finally:
        _ripple_quiet.on = False
        with _ripple_lock:
            _taken = {(r_.get("id"), r_.get("ts")) for r_ in rows}
            fresh = [r_ for r_ in _ripple_rows() if (r_.get("id"), r_.get("ts")) not in _taken]
            _mg_meta_set(_RIPPLE_KEY, (left + fresh)[-_RIPPLE_MAX:])
    return {"changes": len(rows), "applied": done, "waiting": len(left)}


def curate_arrange():
    facts = [dict(f) for f in _live_facts()]
    loose = [f for f in facts
             if not _mg.clean_group(f.get("group", "")) and not f.get("arranged_at")]
    packaged = len(facts) - sum(1 for f in facts if not _mg.clean_group(f.get("group", "")))
    if len(loose) < (1 if packaged else 3):
        return {"looked_at": 0, "filed": 0}
    prop = _mg_propose(loose, facts)
    if prop is None:
        return {"looked_at": len(loose), "filed": 0,
                "error": "the model gave no arrangement that could be read"}
    before = _mg_apply(prop, looked_at={f.get("id") for f in loose})
    entry = None
    if before:
        entry = _autolog("facts_arrange",
                         {"action": "arrange", "fact": "", "count": len(before),
                          "new_text": ", ".join(sorted(set(prop["groups"].values())))[:300]},
                         {"graph_before": before})
    return {"looked_at": len(loose), "filed": len(before), "entry": (entry or {}).get("id")}


_CURATE_WAKE = threading.Event()
_PRESSURE_EVERY_S = 3600
_pressure_last = [0.0]


def _memory_pressure():
    try:
        if _live_bytes() > FACTS_CATALOGUE_BYTES and \
                time.time() - _pressure_last[0] > _PRESSURE_EVERY_S:
            _CURATE_WAKE.set()
    except Exception:
        pass


_CURATE_TICK_S = 900
_curate_started = False


def _curate_cfg():
    if CONFIG is None:
        return True, 168, None
    def _g(k, d):
        try:
            return CONFIG.get("MEMORY", k, fallback=str(d))
        except Exception:
            return str(d)
    on = str(_g("auto_review", "on")).strip().lower() not in (
        "0", "off", "no", "false")
    try:
        hours = max(1, int(float(_g("review_every_hours", 168))))
    except Exception:
        hours = 168
    try:
        _rf = str(_g("review_facts", "0")).strip().lower()
        facts = None if _rf in ("0", "auto", "") else max(1, int(float(_rf)))
    except Exception:
        facts = None
    return on, hours, facts


def _curate_due(hours):
    sql = _get_sql()
    if sql is None:
        return False
    last = ""
    try:
        last = sql.meta_get("curate:last") or ""
    except Exception:
        pass
    if not last:
        return False
    try:
        return (datetime.now()
                - datetime.fromisoformat(last)).total_seconds() >= hours * 3600
    except Exception:
        return True


_EXPIRE_EVERY_S = 3600
_expire_last = [time.time()]


def _curate_loop():
    while True:
        try:
            woken = _CURATE_WAKE.wait(_CURATE_TICK_S)
            _CURATE_WAKE.clear()
            on, hours, facts = _curate_cfg()
            if on and time.time() - _expire_last[0] >= _EXPIRE_EVERY_S:
                _expire_last[0] = time.time()
                try:
                    with _REVIEW_LOCK:
                        _sort_facts_life()
                        _ex = expire_facts()
                    if _ex.get("faded") or _ex.get("asked"):
                        print(f"[MEMORY] clock: {_ex['faded']} passing fact(s) archived, "
                              f"{len(_ex['asked'])} question(s) for the person", file=sys.stderr)
                except Exception as _e:
                    print(f"[MEMORY] clock: {_e}", file=sys.stderr)
            if woken and on and time.time() - _pressure_last[0] > _PRESSURE_EVERY_S:
                _pressure_last[0] = time.time()
                r = memory_review(facts=facts)
                print(f"[MEMORY] pressure pass: {len(r.get('applied') or [])} change(s) "
                      f"applied, live memory {_live_bytes()} bytes", file=sys.stderr)
                continue
            if not on or not _curate_due(hours):
                continue
            try:
                _get_sql().meta_set("curate:last", _chat_now_iso())
            except Exception:
                pass
            r = memory_review(facts=facts)
            _les = (r.get("lessons") or {})
            _fac = (r.get("facts") or {})
            print(f"[MEMORY] weekly pass: {len(_les.get('merged') or [])} "
                  f"merge(s), {_les.get('deactivated', 0)} rule(s) retired, "
                  f"{len(_fac.get('proposals') or [])} proposal(s)",
                  file=sys.stderr)
        except Exception as e:
            print(f"[MEMORY] pass failed: {e}", file=sys.stderr)


def _ensure_curate_worker():
    global _curate_started
    if _curate_started:
        return
    _curate_started = True
    try:
        sql = _get_sql()
        if sql is not None and not (sql.meta_get("curate:last") or ""):
            sql.meta_set("curate:last", _chat_now_iso())
    except Exception:
        pass
    threading.Thread(target=_curate_loop, daemon=True,
                     name="memory_review").start()
    _on, _h, _ = _curate_cfg()
    print(f"[MEMORY] automatic review: {'on' if _on else 'off'} "
          f"(every {_h}h)", file=sys.stderr)


def _mark_curated(fact_id):
    with _facts_lock:
        for f in _facts_data:
            if f.get("id") == fact_id:
                f["curated"] = datetime.now().isoformat()
                _save_facts_to_disk()
                return True
    return False


def tool_recall(query, terms=None, n_results=4):
    q = (query or "").strip()
    if isinstance(terms, str):
        terms = [terms]
    extra = [str(t_).strip() for t_ in (terms or []) if str(t_).strip()]
    if not q and not extra:
        return {"error": "recall needs a query"}
    q = " ".join([q] + extra).strip()
    found, failed = {}, []
    try:
        _hits = search_facts(q, n_results)
        with _facts_lock:
            _by = {x.get("id"): x for x in _facts_data}
        found["facts"] = []
        for f in _hits:
            row = {"text": f.get("text", ""), "id": f.get("id", ""), "score": f.get("score", 0)}
            _past = _fact_past(_by.get(f.get("id")) or f, _by)
            if _past:
                row["before"] = [f"{(w.get('until') or '')[:10]}: {w.get('text', '')}"
                                 for w in _past[-3:]]
            found["facts"].append(row)
        _then = [h for h in search_fact_history(q, n_results)
                 if h.get("now_id") not in {f.get("id") for f in _hits}]
        if _then:
            found["facts_no_longer_true"] = [
                {"was": h["text"], "until": (h.get("until") or "")[:10], "now": h.get("now", "")}
                for h in _then]
    except Exception as e:
        failed.append(f"facts: {e}")
    try:
        found["lessons"] = [{"text": l.get("text", ""), "id": l.get("id", ""),
                             "confidence": l.get("confidence", 0)}
                            for l in (search_lessons(q, n_results, 0.0)
                                      or {}).get("lessons", [])]
    except Exception as e:
        failed.append(f"lessons: {e}")
    try:
        found["notes"] = [{"title": r.get("title", ""),
                           "category": r.get("category", ""),
                           "id": r.get("id", ""),
                           "open": _note_open_call(r.get("category", ""),
                                                   r.get("title", "")),
                           "excerpt": (r.get("content", "") or "")[:300]}
                          for r in (tool_search_notes(q) or {}).get("results",
                                                                    [])[:n_results]]
    except Exception as e:
        failed.append(f"notes: {e}")
    try:
        found.update(_recall_todo(q, n_results))
    except Exception as e:
        failed.append(f"todo: {e}")
    try:
        _log = tool_session_moments(q, limit=max(2, n_results // 2))
        found["conversation"] = [
            {"when": m.get("when", ""), "matched": m.get("matched_terms", []),
             "at": (m.get("messages") or [{}])[0].get("at"),
             "text": " | ".join(f"{x['role']}@{x.get('at')}: {_clip_at(x['text'], 180, x.get('at'))}"
                                for x in m.get("messages", [])[:6])}
            for m in (_log.get("moments") or [])]
        if _log.get("error"):
            failed.append(f"conversation: {_log['error']}")
    except Exception as e:
        failed.append(f"conversation: {e}")
    total = sum(len(v) for v in found.values())
    out = {"query": (query or "").strip(), "searched_terms": extra or None,
           "found": {k: v for k, v in found.items() if v},
           "total": total,
           "looked_in": [k for k in _MEM_STORES if k not in
                         {f.split(":")[0] for f in failed}]}
    if failed:
        out["could_not_search"] = failed
    if not total:
        out["note"] = ("Nothing recorded about this in any store. This is the "
                       "whole memory, not one drawer of it.")
    if not extra:
        out["hint"] = ("Searched by WORDS, with no `terms` given. If this is "
                       "not what you meant, retry with `terms` listing the "
                       "words the record itself would likely contain "
                       "(synonyms, the category word, brands, proper names) "
                       "before telling the user there is no record.")
    return out


def _with_scope(result, key, kind):
    if isinstance(result, dict) and not (result.get(key) or []):
        result["note"] = _scope_note(kind)
    return result


def _scope_note(kind):
    return (f"0 results — and this searched {kind} ONLY. "
            f"Your memory is split across {', '.join(_MEM_STORES)}; "
            f"call recall(query) to search all of them before concluding "
            f"there is no record of something.")


_NO_INDEX_CATEGORIES = {"cmd_log"}


def tool_search_notes(search_term, category=None):
    if category:
        blocked = _outside_child_scope(category)
        if blocked:
            return blocked
    cats = [category] if category else notes_mgr.get_categories()
    _scope = hoplita_children.notes_scope()
    if _scope is not None:
        cats = [c for c in cats if c in _scope]
    sl = (search_term or "").lower().strip()
    if not sl:
        results = []
        for cat in cats:
            for note in notes_mgr.get_notes(cat):
                results.append({"category": cat, "title": note["title"],
                                "open": _note_open_call(cat, note["title"]),
                                "content": note.get("content", "")[:500],
                                "id": note["id"], "score": 1})
        return {"results": results[:20]}

    from hoplita_search import find_passages, _norm_words as _nw, _same_word
    ids_now = set(_turn_conv_ids())
    docs = []
    for cat in cats:
        if not category and cat in _NO_INDEX_CATEGORIES:
            continue
        for note in notes_mgr.get_notes(cat):
            text = note.get("content", "") or ""
            if cat == WORKING_MEMORY:
                if not (ids_now and (_wm_sessions_of(note) or set()) & ids_now):
                    continue
                text = _wm_text(note)
            docs.append({"category": cat, "title": note.get("title", ""),
                         "id": note.get("id", ""), "text": text})
    found = find_passages(sl, docs, context=1, k=60)
    rows = {}
    for p_ in found["passages"]:
        d = p_["doc"]
        r = rows.get(id(d))
        if r is None:
            r = rows[id(d)] = {"doc": d, "covers": set(), "best": 0.0, "passages": []}
        r["covers"] |= set(p_["matched"])
        r["best"] = max(r["best"], p_["score"])
        if len(r["passages"]) < 2:
            r["passages"].append({"lines": f"{p_['from']}-{p_['to']}",
                                  "matched": p_["matched"], "text": p_["text"][:900]})
    _q = list(dict.fromkeys(_nw(sl)))
    for d in docs:
        _tw = _nw(d["title"])
        _title_hits = {w for w in _q if any(_same_word(w, x) for x in _tw)}
        if not _title_hits:
            continue
        r = rows.get(id(d))
        if r is None:
            r = rows[id(d)] = {"doc": d, "covers": set(), "best": 0.0, "passages": []}
        r["covers"] |= _title_hits
    out = []
    for r in rows.values():
        d = r["doc"]
        out.append({"category": d["category"], "title": d["title"],
                    "open": _note_open_call(d["category"], d["title"]),
                    "content": (r["passages"][0]["text"] if r["passages"]
                                else d["text"][:500]),
                    "passages": r["passages"],
                    "id": d["id"], "matched": sorted(r["covers"]),
                    "score": round(len(r["covers"]) + r["best"], 3),
                    "source": "words"})
    out.sort(key=lambda x: x["score"], reverse=True)
    return {"results": out[:10]}


def _skill_payload(note, cat):
    out = {"skill": note.get("title", ""), "category": cat,
           "content": note.get("content", "") or ""}
    if cat == "shared-skills":
        out["shared"] = True
        out["note"] = ("Skill shared by a contact (see @origin in the title). "
                       "Use it with judgment.")
    return out


def tool_skill_folder(category=None, on=True):
    _default = _skills_category()
    try:
        reales = list(notes_mgr.get_categories() or [])
    except Exception:
        reales = []
    cat = (category or "").strip()
    if cat:
        if cat not in reales:
            return {"error": f"'{cat}' is not a note folder.",
                    "folders": reales}
        if cat == _default:
            return {"error": f"'{cat}' is the default skills folder "
                             f"([BROWSER] default_skill_category): it is always "
                             f"in, and it is changed there, not here."}
        notes_mgr.set_skill_cat(cat, bool(on))
    return {"ok": True, "default": _default,
            "skills_folders": _skills_categories(),
            "added": sorted(k for k, v in
                            (notes_mgr.get_skill_cats() or {}).items() if v)}


def tool_use_skill(search_term, category=None):
    own_cat = _skills_category()
    try:
        reales = list(notes_mgr.get_categories() or [])
    except Exception:
        reales = []
    asked_cat = (category or "").strip()
    cats = []
    if asked_cat and asked_cat in reales:
        cats.append(asked_cat)
    elif asked_cat:
        search_term = f"{search_term} {asked_cat}".strip()[:300]
    for c in list(_skills_categories()) + ["shared-skills"]:
        if c in reales and c not in cats:
            cats.append(c)
    if hoplita_children.notes_scope() is not None:
        cats = [c for c in cats if hoplita_children.notes_allowed(c)]
    elif not cats:
        cats = [own_cat]

    def _key(s):
        return " ".join(_norm_words(s or ""))

    target = _key(search_term)
    for cat in cats:
        try:
            notas = list(notes_mgr.get_notes(cat) or [])
        except Exception:
            continue
        for n in notas:
            tit = _key(n.get("title", ""))
            if tit and (tit == target or target.startswith(tit + " ")
                        or tit.startswith(target + " ")):
                return _skill_payload(n, cat)

    results = []
    for cat in cats:
        results.extend(tool_search_notes(search_term, cat).get("results", []))
    if results:
        results.sort(key=lambda r: r.get("score", 0), reverse=True)
        best = results[0]
        for n in notes_mgr.get_notes(best["category"]):
            if n["id"] == best["id"]:
                return _skill_payload(n, best["category"])
    _idx = skills_index()
    return {"error": f"No saved skill matches '{search_term}'.",
            "available": _idx[:1500] if _idx else "(none saved)",
            "note": "Call use_skill again with one of the TITLES above as "
                    "search_term (the part before the dash). `category` is a "
                    "FOLDER name, never the description — and a skill that "
                    "lives in a project's own folder is not in this list: "
                    "for those, pass category='<that folder>' or read_note "
                    "it."}


def _outside_child_scope(category):
    if hoplita_children.notes_allowed(category):
        return None
    return {"error": hoplita_children.scope_refusal(category)}


def _system_folder_refusal(category):
    if category not in NotesManager.SYSTEM_FOLDERS:
        return None
    return {"error": f"'{category}' is a SYSTEM folder the machine writes "
                     f"(digested tool results / archives / command log) — "
                     f"notes put here are untagged orphans that die with "
                     f"the ring.",
            "instead": ("for the pinned working note the user reads and "
                        "edits (the 📌 post-it): sticky_note(text=...). "
                        "For documentation that must LAST: add_note into a "
                        "user folder — get_note_categories() lists them.")}


def tool_add_note(category, title, content, _system=False):
    blocked = _outside_child_scope(category)
    if blocked:
        return blocked
    if not _system:
        refusal = _system_folder_refusal(category)
        if refusal:
            return refusal
    _wrong = _project_title_refusal(category, title, _system)
    if _wrong:
        return {"added": False, **_wrong}
    if not _system:
        _routed = _project_title_route(category, title, content)
        if _routed is not None:
            return _routed
    if category not in notes_mgr.get_categories():
        notes_mgr.add_category(category)
    n = notes_mgr.add_note(category, title, content)
    fed_tools.after_local_mutation("notes", "add_note", (category,), {}, n)
    return {"added": True, "id": n["id"] if n else None, "title": title}


def tool_delete_note(category, note_id):
    blocked = _outside_child_scope(category)
    if blocked:
        return blocked
    notes_mgr.delete_note(category, note_id)
    fed_tools.after_local_mutation("notes", "delete_note", (category,), {}, None)
    return {"deleted": True}


def tool_update_note(category, note_id, title=None, content=None, changes=None):
    blocked = _outside_child_scope(category)
    if blocked:
        return blocked
    refusal = _system_folder_refusal(category)
    if refusal:
        return refusal
    if changes:
        cur = next((n_ for n_ in (notes_mgr.get_notes(category) or [])
                    if n_.get("id") == note_id), None)
        if cur is None:
            return {"updated": False, "error": "note not found"}
        body = cur.get("content", "") or ""
        for i, ch in enumerate(changes if isinstance(changes, list) else []):
            old_ = (ch or {}).get("old", "")
            if not old_:
                return {"updated": False, "error": f"changes[{i}]: 'old' is empty"}
            n_hits = body.count(old_)
            if n_hits != 1:
                return {"updated": False,
                        "error": f"changes[{i}]: 'old' matches {n_hits} times, "
                                 f"must match exactly once — widen it",
                        "old_preview": old_[:120]}
            body = body.replace(old_, (ch or {}).get("new", ""), 1)
        content = body
    if title is not None:
        _row = next((n_ for n_ in (notes_mgr.data.get("categories", {}) or {}).get(category, []) or []
                     if n_.get("id") == note_id), None)
        _same = _row is not None and (_row.get("title", "") or "").strip().lower() == title.strip().lower()
        _wrong = None if _same else _project_title_refusal(category, title, False)
        if _wrong:
            return {"updated": False, **_wrong}
    ok = notes_mgr.update_note(category, note_id, title=title, content=content)
    if not ok:
        return {"updated": False, "error": "note not found"}
    fed_tools.after_local_mutation("notes", "update_note", (category,), {}, None)
    return {"updated": True, "note_id": note_id}


def tool_get_credential_safe(site):
    c = cred_mgr.get_credential_safe(site)
    return c if c else {"error": f"No creds for '{site}'"}


def tool_get_card(site):
    card = cred_mgr.get_card(site)
    if card:
        return dict(card, site=site)
    c = cred_mgr.get_credential_safe(site)
    if c:
        return {"error": f"'{site}' is stored as kind '{c.get('kind')}', "
                         f"not 'card'.", "kind": c.get("kind")}
    return {"error": f"No credential stored for '{site}'."}


def tool_get_api_key(site):
    key = cred_mgr.get_api_key(site)
    if key:
        return {"site": site, "api_key": key}
    c = cred_mgr.get_credential_safe(site)
    if c:
        return {"error": f"'{site}' is stored as kind '{c.get('kind')}', not "
                         f"'apikey'. There is no API key here.",
                "kind": c.get("kind")}
    return {"error": f"No credential stored for '{site}'."}


def _mail_cred(account):
    boxes = [c for c in cred_mgr.get_all() if (c.get("kind") or "web") == "mail"]
    if not account:
        if len(boxes) == 1:
            return boxes[0], None
        if not boxes:
            return None, {"error": "No mailbox stored. The user adds one in the "
                                   "credential manager (kind 'mail': address, "
                                   "password, IMAP server)."}
        return None, {"error": "Several mailboxes are stored: name one with "
                               "'account'.", "accounts": [c["site"] for c in boxes]}
    c = cred_mgr.get_credential(account)
    if not c:
        return None, {"error": f"No credential stored for '{account}'.",
                      "accounts": [b["site"] for b in boxes]}
    if (c.get("kind") or "web") != "mail":
        return None, {"error": f"'{c['site']}' is stored as kind '{c.get('kind') or 'web'}', "
                               f"not 'mail'.", "accounts": [b["site"] for b in boxes]}
    return c, None


def tool_mail(op, a):
    import hoplita_mail as _hm
    cred, err = _mail_cred(a.get("account"))
    if err:
        return err
    try:
        if op == "folders":
            return _hm.folders(cred)
        if op == "list":
            return _hm.list_messages(cred, a.get("folder") or "INBOX", a.get("limit", 25),
                                     bool(a.get("unseen")), a.get("since"), a.get("before"),
                                     a.get("from"), a.get("subject"), a.get("text"),
                                     a.get("to"))
        if op == "read":
            if a.get("uid") is None:
                return {"error": "Missing uid (mail_list gives it)."}
            return _hm.read_message(cred, a["uid"], a.get("folder") or "INBOX",
                                    a.get("max_chars", 20000))
        if op == "move":
            return _hm.move_messages(cred, a.get("uids"), a.get("to"),
                                     a.get("folder") or "INBOX")
        if op == "send":
            return _hm.send_message(cred, a.get("to"), a.get("subject") or "",
                                    a.get("body") or "", a.get("cc"), a.get("bcc"),
                                    a.get("html"), a.get("attachments"),
                                    a.get("reply_to_uid"), a.get("folder") or "INBOX",
                                    a.get("from_name"), a.get("save_sent", True) is not False)
    except _hm.MailError as e:
        return {"error": str(e), "account": cred.get("site")}
    return {"error": f"unknown mail operation '{op}'"}


def tool_get_otp(site):
    code = cred_mgr.get_otp(site)
    return {"otp": code, "site": site} if code else {"error": f"No OTP for '{site}'"}


def _outside_child_projects(project):
    if hoplita_children.projects_allowed(project):
        return None
    return {"error": hoplita_children.project_refusal(project)}


def tool_get_todo_context():
    _scope = hoplita_children.projects_scope()
    if _scope is None:
        return {"context": todo_mgr.get_context_text()}
    return {"context": todo_mgr.get_context_text(projects=_scope),
            "scope": _scope}


_APT_DATE_FMTS = ("%Y-%m-%d %H:%M", "%Y-%m-%d")
_APT_DATE_RULE = "'YYYY-MM-DD HH:MM', or 'YYYY-MM-DD' for a whole day"


def _apt_date_ok(date):
    for fmt in _APT_DATE_FMTS:
        try:
            if datetime.strptime(date, fmt).strftime(fmt) == date:
                return True
        except (TypeError, ValueError):
            pass
    return False


def _apt_date_match(stored, date):
    stored = str(stored or "")
    return stored == date if len(date) > 10 else stored[:10] == date


def tool_add_appointment(date, title, desc, urgency="Normal", project=None):
    date = str(date or "").strip()
    if not _apt_date_ok(date):
        return {"error": f"date must be {_APT_DATE_RULE}; got '{date}'"}
    a = todo_mgr.add_appointment(date, title, desc, "", urgency, project)
    return {"added": True, "id": a["id"], "project": a["project"]}


def _resolve_task_deps(names, project, exclude_uuid=None):
    pool = [t for t in todo_mgr.get_tasks(project)
            if t.get("uuid") and t.get("uuid") != exclude_uuid]
    uuids, misses = [], []
    for name in (names or []):
        name = str(name or "").strip()
        if not name:
            continue
        hit = next((t for t in pool if t["uuid"] == name), None)
        if hit is None:
            hit = next((t for t in pool
                        if name.lower() in t.get("title", "").lower()), None)
        if hit is None:
            misses.append(name)
        elif hit["uuid"] not in uuids:
            uuids.append(hit["uuid"])
    return uuids, misses


def _task_in_flight(tk):
    if int(tk.get("progress") or 0) >= 100 or tk.get("parent"):
        return False
    ln = todo_mgr.get_line(tk.get("line"))
    return ln is None or ln.get("state") in ("doing", "review")


def _line_of(project, line):
    if not line:
        return None, None
    proj = project if project in todo_mgr.get_projects() else todo_mgr.DEFAULT_PROJECT
    ln = todo_mgr.find_line(proj, line)
    if ln is None:
        have = [x.get("title", "") for x in todo_mgr.get_lines(proj)]
        return None, {"error": "line_not_found",
                      "message": f"'{proj}' has no line called '{line}'. "
                                 f"Lines: {', '.join(have) or 'none'}. "
                                 f"add_line creates one."}
    return ln, None


def _task_named(project, title):
    want = (title or "").strip().lower()
    mine = [t for t in todo_mgr.get_tasks(project) if (t.get("title") or "").strip()]
    hit = [t for t in mine if t["title"].strip().lower() == want] \
        or [t for t in mine if want and want in t["title"].lower()]
    if len(hit) == 1:
        return hit[0], None
    return None, {"error": "task_not_found" if not hit else "task_ambiguous",
                  "message": f"no single task of '{project}' is called '{title}'.",
                  "tasks": [t["title"][:80] for t in (hit or mine)][:20]}


def tool_add_task(title, desc, priority="Media", progress=0, project=None,
                  depends_on=None, line=None, parent=None):
    blocked = _outside_child_projects(project)
    if blocked:
        return blocked
    par = None
    if parent:
        par, err = _task_named(project, parent)
        if err:
            return err
        line = None
    ln, err = _line_of(project, line)
    if err:
        return err
    if par is not None:
        ln = todo_mgr.get_line(par.get("line"))
    _planned = ln is not None and ln.get("state") in ("future", "planned")
    if project and int(progress or 0) < 100 and not _planned and par is None \
            and _is_project_folder(project):
        _open = [tk for tk in todo_mgr.get_tasks(project) if _task_in_flight(tk)]
        if len(_open) >= _OPEN_TASKS_CAP:
            return {"error": "board_full",
                    "message": f"'{project}' already has {len(_open)} tasks being "
                               f"worked (max {_OPEN_TASKS_CAP}). Finish or delete "
                               f"one, or put this in a line that is planned "
                               f"(add_line, then add_task with line).",
                    "open": [(tk.get("title") or "")[:80] for tk in _open]}
    t = todo_mgr.add_task(priority, title, desc, "", progress, project,
                          line=(ln or {}).get("uuid", ""),
                          parent=(par or {}).get("uuid"))
    fed_tools.after_local_mutation("todo", "add_task", (), {}, t)
    out = {"added": True, "id": t["id"], "project": t["project"]}
    if par is not None:
        out["subtask_of"] = par.get("title")
    if ln is not None:
        out["line"] = ln.get("title")
    if depends_on:
        uuids, misses = _resolve_task_deps(depends_on, t["project"],
                                           exclude_uuid=t.get("uuid"))
        todo_mgr.update_task(t["id"], deps=uuids)
        fed_tools.after_local_mutation(
            "todo", "update_task", (t["id"],), {"project": t["project"]}, t)
        out["deps"] = len(uuids)
        if misses:
            out["deps_not_found"] = misses
    return out


def tool_task_depends(task_title, depends_on, project=None):
    _scope = hoplita_children.projects_scope()
    for t in todo_mgr.get_tasks(project):
        if _scope is not None and (t.get("project") or "general") not in _scope:
            continue
        if task_title.lower() in t["title"].lower():
            uuids, misses = _resolve_task_deps(
                depends_on, t.get("project"), exclude_uuid=t.get("uuid"))
            todo_mgr.update_task(t["id"], deps=uuids)
            fed_tools.after_local_mutation(
                "todo", "update_task", (t["id"],),
                {"project": t.get("project")}, t)
            out = {"updated": True, "task": t["title"], "deps": len(uuids)}
            if misses:
                out["deps_not_found"] = misses
            return out
    return {"error": f"Task '{task_title}' not found"}


def tool_update_task_progress(task_title, new_progress):
    _scope = hoplita_children.projects_scope()
    for t in todo_mgr.get_tasks():
        if _scope is not None and (t.get("project") or "general") not in _scope:
            continue
        if task_title.lower() in t["title"].lower():
            todo_mgr.update_task(t["id"], progress=new_progress)
            fed_tools.after_local_mutation(
                "todo", "update_task", (), {"project": t.get("project")}, t)
            return {"updated": True, "task": t["title"], "progress": new_progress}
    return {"error": f"Task '{task_title}' not found"}


def _visible_line(line, project=None):
    _scope = hoplita_children.projects_scope()
    projs = [project] if project else todo_mgr.get_projects()
    hits = []
    for pr in projs:
        if _scope is not None and pr not in _scope:
            continue
        ln = todo_mgr.find_line(pr, line)
        if ln is not None:
            hits.append(ln)
    if len(hits) == 1:
        return hits[0], None
    if not hits:
        return None, {"error": f"Line '{line}' not found"
                               + (f" in '{project}'" if project else "")}
    return None, {"error": f"'{line}' names a line in several projects: "
                           + ", ".join(sorted({h.get('project', '') for h in hits}))
                           + ". Say which with project."}


def tool_add_line(title, goal="", project=None, state="planned"):
    blocked = _outside_child_projects(project)
    if blocked:
        return blocked
    ln = todo_mgr.add_line(project, title, goal, state)
    if ln.get("error"):
        return ln
    fed_tools.after_local_mutation("todo", "add_line", (), {"project": ln["project"]}, ln)
    return {"added": not ln.get("exists"), "line": ln["title"], "project": ln["project"],
            "state": ln["state"]}


def tool_update_line(line, state=None, title=None, goal=None, project=None):
    ln, err = _visible_line(line, project)
    if err:
        return err
    if state is not None and str(state).strip().lower() not in todo_mgr.LINE_STATES:
        return {"error": f"state must be one of {', '.join(todo_mgr.LINE_STATES)}."}
    ln = todo_mgr.update_line(ln["uuid"], title=title, goal=goal, state=state)
    fed_tools.after_local_mutation("todo", "update_line", (), {"project": ln["project"]}, ln)
    mine = [t for t in todo_mgr.get_tasks(ln["project"]) if t.get("line") == ln["uuid"]]
    out = {"updated": True, "line": ln["title"], "state": ln["state"],
           "project": ln["project"]}
    if ln["state"] == "done":
        _open = [t.get("title", "") for t in mine if int(t.get("progress") or 0) < 100]
        if _open:
            out["open_tasks"] = _open
    return out


def tool_delete_line(line, project=None):
    ln, err = _visible_line(line, project)
    if err:
        return err
    todo_mgr.delete_line(ln["uuid"])
    fed_tools.after_local_mutation("todo", "delete_line", (), {"project": ln["project"]}, ln)
    return {"deleted": True, "line": ln["title"], "project": ln["project"]}


def tool_task_line(task_title, line, project=None):
    _scope = hoplita_children.projects_scope()
    for t in todo_mgr.get_tasks(project):
        if _scope is not None and (t.get("project") or "general") not in _scope:
            continue
        if task_title.lower() in t["title"].lower():
            ln = None
            if line:
                ln, err = _line_of(t.get("project"), line)
                if err:
                    return err
            todo_mgr.update_task(t["id"], line=(ln or {}).get("uuid", ""))
            fed_tools.after_local_mutation(
                "todo", "update_task", (t["id"],), {"project": t.get("project")}, t)
            return {"updated": True, "task": t["title"],
                    "line": (ln or {}).get("title", "")}
    return {"error": f"Task '{task_title}' not found"}


def tool_list_todo_projects():
    _scope = hoplita_children.projects_scope()
    if _scope is not None:
        return {"projects": [p for p in todo_mgr.get_projects() if p in _scope],
                "scope": _scope}
    out = {"projects": todo_mgr.get_projects()}
    try:
        sql = _get_sql()
        if sql is not None:
            linked = {}
            for name in out["projects"]:
                p = sql.meta_get(f"code_path:{name}")
                if p:
                    linked[name] = p
            if linked:
                out["code_linked"] = linked
    except Exception:
        pass
    return out


def tool_list_appointments(project=None):
    apts = todo_mgr.get_appointments(project)
    LIMIT = 40
    if len(apts) <= LIMIT:
        return {"count": len(apts),
                "appointments": [{"id": a["id"], "date": a["date"],
                                  "title": a["title"],
                                  "description": a.get("description", ""),
                                  "urgency": a.get("urgency", "Normal"),
                                  "project": a.get("project", "general")}
                                 for a in apts]}
    from collections import Counter
    by_title = Counter(a["title"] for a in apts)
    return {"count": len(apts), "truncated": True,
            "summary_by_title": [{"title": t, "copies": n}
                                 for t, n in by_title.most_common()],
            "hint": "There are many appointments (probably duplicates). Use "
                    "delete_all_appointments with 'contains' to clean up by "
                    "title, e.g. contains='<word in the title>'."}


def tool_delete_appointment(title=None, date=None, apt_id=None):
    if apt_id:
        hit = next((a for a in todo_mgr.get_appointments()
                    if a["id"] == str(apt_id).strip()), None)
        if hit is None:
            return {"error": f"No appointment with id '{apt_id}'"}
        todo_mgr.delete_appointment(hit["id"])
        return {"deleted": 1, "title": hit["title"], "dates": [hit["date"]]}
    tl = (title or "").strip().lower()
    if not tl:
        return {"error": "Missing title (or the id list_appointments gives)"}
    if date is not None:
        date = str(date).strip()
        if not _apt_date_ok(date):
            return {"error": f"date must be {_APT_DATE_RULE}; got '{date}'"}
    matches = [a for a in todo_mgr.get_appointments()
               if a["title"].strip().lower() == tl
               and (date is None or _apt_date_match(a["date"], date))]
    if not matches:
        return {"error": f"No appointments with title '{title}'"
                         + (f" and date {date}" if date else "")}
    for a in matches:
        todo_mgr.delete_appointment(a["id"])
    return {"deleted": len(matches), "title": title,
            "dates": [a["date"] for a in matches]}


def tool_delete_all_appointments(contains=None, date=None, project=None,
                                 confirm=False):
    if date is not None:
        date = str(date).strip()
        if not _apt_date_ok(date):
            return {"error": f"date must be {_APT_DATE_RULE}; got '{date}'"}
    apts = todo_mgr.get_appointments(project)
    sub = (contains or "").strip().lower()
    victims = [a for a in apts
               if (not sub or sub in a["title"].strip().lower())
               and (date is None or _apt_date_match(a["date"], date))]
    if not sub and date is None and project is None:
        return {"error": "Total deletion of the calendar disabled via "
                         "tool. Add a filter: contains (title substring), "
                         "date, or project.",
                "would_delete": len(victims)}
    for a in victims:
        todo_mgr.delete_appointment(a["id"])
    return {"deleted": len(victims),
            "filter": {"contains": contains, "date": date, "project": project}}


def tool_add_todo_project(name):
    if hoplita_children.projects_scope() is not None:
        return {"error": hoplita_children.project_refusal(name)}
    return todo_mgr.add_project(name)


def tool_delete_todo_project(name):
    if hoplita_children.projects_scope() is not None:
        return {"error": hoplita_children.project_refusal(name)}
    return todo_mgr.delete_project(name)


def tool_list_cron():
    return {"jobs": [
        {"id": j["id"], "name": j["name"], "type": j["schedule_type"],
         "enabled": j.get("enabled", True), "next": j.get("next_run"),
         "runs": j.get("run_count", 0),
         "context": ((j.get("context") or {}).get("title") or None),
         "own_tab": bool(j.get("own_tab")),
         "this_tab": bool(_turn_job()) and j["id"] == _turn_job()}
        for j in cron_mgr.get_jobs()]}


def _turn_job():
    return getattr(_TURN_SESSION, "job", "") or ""


import threading as _thr_sess
_TURN_SESSION = _thr_sess.local()
_THIS_SESSION = ("this", "this one", "current", "esta", "esta conversacion",
                 "esta conversación", "esta conver", "la actual", "actual",
                 "self", "@this")


def _set_turn_session(uuid_, code_project="", conv="", rag_docs=0, images=None,
                      job="", fence=None):
    _TURN_SESSION.uuid = (uuid_ or "").strip()
    if fence:
        fence = dict(fence, write=list(fence.get("write") or []))
        _proj = (code_project or "").strip()
        if _proj and os.path.isdir(_proj) and _proj not in fence["write"]:
            fence["write"].append(_proj)
    _TURN_SESSION.fence = fence or None
    if (conv or "").strip():
        if fence:
            _TAB_FENCE[(conv or "").strip()] = fence
        else:
            _TAB_FENCE.pop((conv or "").strip(), None)
    _TURN_SESSION.job = (job or "").strip()
    _TURN_SESSION.project = (code_project or "").strip()
    _TURN_SESSION.rag_docs = int(rag_docs or 0)
    _TURN_SESSION.images = list(images or [])
    _TURN_SESSION.conv = ((uuid_ or "").strip() or (conv or "").strip())
    _TURN_SESSION.tab = (conv or "").strip()


_TURN_SNAPSHOTS = {}
_TURN_SNAPSHOT_FIELDS = ("uuid", "project", "rag_docs", "images", "conv", "tab",
                         "job", "fence")
_TAB_FENCE = {}


def _turn_snapshot_file(turn_id):
    if turn_id:
        _TURN_SNAPSHOTS[turn_id] = {k: getattr(_TURN_SESSION, k, None)
                                    for k in _TURN_SNAPSHOT_FIELDS}


def _turn_snapshot_drop(turn_id):
    _TURN_SNAPSHOTS.pop(turn_id, None)
    _TURN_MESSAGES.pop(turn_id, None)


_TURN_MESSAGES = {}


def _turn_messages_file(turn_id, messages):
    if turn_id and messages:
        _TURN_MESSAGES[turn_id] = messages


def _turn_messages_of(turn_id=""):
    tid = (turn_id or "").strip()
    while tid:
        if tid in _TURN_MESSAGES:
            return _TURN_MESSAGES[tid]
        tid = tid.rsplit("~", 1)[0] if "~" in tid else ""
    return []


def _turn_session():
    return getattr(_TURN_SESSION, "uuid", "") or ""


def _turn_conv():
    return (getattr(_TURN_SESSION, "conv", "") or "").strip()


def _turn_conv_ids():
    out = []
    for i in (getattr(_TURN_SESSION, "tab", "") or "",
              getattr(_TURN_SESSION, "uuid", "") or "",
              _turn_conv()):
        if i and i not in out:
            out.append(i)
    return out


def _turn_project():
    return getattr(_TURN_SESSION, "project", "") or ""


def _turn_attached_images():
    return list(getattr(_TURN_SESSION, "images", None) or [])


def _attached_images_of(messages):
    import fed_agent as _fa_att
    for m in reversed(messages or []):
        if not isinstance(m, dict) or m.get("role") != "user":
            continue
        out = []
        c = m.get("content")
        _shot_head = _fa_att.HARNESS_TAG + "\n" + _fa_att._t("canvas.shot")
        if isinstance(c, list) and any(isinstance(p_, dict) and p_.get("type") == "text"
                                       and str(p_.get("text", "")).startswith(_shot_head)
                                       for p_ in c):
            continue
        if isinstance(c, list):
            for part in c:
                if not isinstance(part, dict) or part.get("type") != "image_url":
                    continue
                url = str(((part.get("image_url") or {}).get("url")) or "")
                mm = re.match(r"^data:([\w/.+-]+);base64,(.+)$", url, re.S)
                if mm:
                    out.append((mm.group(1), mm.group(2)))
        if out:
            return out
    return []


def _turn_rag():
    return int(getattr(_TURN_SESSION, "rag_docs", 0) or 0)


def _project_path(path):
    root = _turn_project()
    if not root or not isinstance(path, (str, type(None))):
        return path
    p = (path or "").strip()
    if not p or p == ".":
        return root
    p = os.path.expanduser(p)
    if os.path.isabs(p):
        return p
    return os.path.normpath(os.path.join(root, p))


def _spill_path_intercept(name, args):
    if not isinstance(args, dict) or notes_mgr is None:
        return None
    p = args.get("path")
    if not isinstance(p, str) or not p.strip():
        return None
    p = p.strip()
    if not (p.startswith(f"{WORKING_MEMORY}:") or p.startswith(f"{WORKING_MEMORY}/")):
        try:
            rows = (notes_mgr.data.get("categories", {}) or {}).get(WORKING_MEMORY, []) or []
            if not any((r_.get("title") or "").strip() == p and not r_.get("deleted")
                       for r_ in rows):
                return None
        except Exception:
            return None
    title = p.split("/", 1)[1] if p.startswith(f"{WORKING_MEMORY}/") else p
    res = tool_read_note(WORKING_MEMORY, title=title,
                         start_line=args.get("start_line"),
                         end_line=args.get("end_line"))
    if isinstance(res, dict):
        res = dict(res)
        res["note"] = (f"'{p}' is a working-memory NOTE, not a file: served "
                       f"here; its call is {_note_open_call(WORKING_MEMORY, title)}.")
    return json.dumps(res, ensure_ascii=False, default=str)


def _spill_aware(name, fn):
    def run(a):
        hit = _spill_path_intercept(name, a)
        return hit if hit is not None else fn(a)
    return run


def _project_scoped(fn, keys=("path", "project_path")):
    def run(a):
        if isinstance(a, dict) and _turn_project():
            a = dict(a)
            for i, k in enumerate(keys):
                if k in a or i == 0:
                    a[k] = _project_path(a.get(k))
        return fn(a)
    return run


def _cron_context_from_session(ref, live=False):
    if (ref or "").strip().lower() in _THIS_SESSION:
        _cur = _turn_session()
        if not _cur:
            return None, ("this conversation is not saved, so there is "
                          "nothing to attach to. In the GUI: save it (it gets "
                          "a name) and attach it by that name. From the CLI "
                          "there are no saved conversations at all, so name an "
                          "already saved one or create the job without "
                          "context.")
        ref = _cur
    if live:
        row, err = _session_resolve(ref)
        if err:
            return None, err
        return {"session": row.get("uuid"), "title": row.get("title", ""),
                "dated": row.get("updated_at", ""), "source": "live",
                "text": "", "live": True}, ""
    b = tool_session_brief({"session": ref})
    if b.get("error"):
        return None, b["error"]
    return {"session": b["uuid"], "title": b["title"], "dated": b["dated"],
            "source": b["source"], "text": b["text"],
            "live": False, "frozen": True}, ""


def tool_add_cron(name, instruction, stype, interval=0, fixed_dt="", daily_times=None,
                  target="local", context_session="", model="",
                  context_live=None, context_current=None, own_tab=False):
    ctx = None
    if context_current is True and not (context_session or "").strip() \
            and not _turn_session():
        return {"error": ("you asked for THIS conversation's context and there "
                          "is none: this turn does not belong to a saved "
                          "conversation. Save it first, name another one, or "
                          "create the job without context.")}
    if (context_current is None or context_current) \
            and not (context_session or "").strip() and _turn_session():
        context_session = "this"
        if context_live is None:
            context_live = True
    if (context_session or "").strip():
        if context_live is None:
            context_live = True
        ctx, err = _cron_context_from_session(context_session, context_live)
        if err:
            return {"error": f"context session: {err}"}
    if own_tab and (target or "local") != "local":
        return {"error": "own_tab is for a job that runs here: a job for a "
                         "child or a friend runs on their machine, in their tabs"}
    j = cron_mgr.add_job(name, instruction, stype, interval, fixed_dt, daily_times,
                         target=target, context=ctx, model=model,
                         own_tab=bool(own_tab))
    out = {"added": True, "id": j["id"], "target": j.get("target", "local"),
           "own_tab": j.get("own_tab", False)}
    if ctx:
        out["context"] = {"title": ctx["title"], "dated": ctx["dated"],
                          "source": ctx["source"],
                          "live": ctx["live"]}
    return out


def tool_cron_set_context(job_id, session="", live=True):
    if not (session or "").strip():
        j = cron_mgr.update_job(job_id, context=None)
        return {"updated": True, "context": None} if j else {"error": "No encontrado"}
    ctx, err = _cron_context_from_session(session, live)
    if err:
        return {"error": err}
    j = cron_mgr.update_job(job_id, context=ctx)
    if not j:
        return {"error": "No encontrado"}
    return {"updated": True, "context": {"title": ctx["title"],
                                         "dated": ctx["dated"],
                                         "source": ctx["source"],
                                         "live": ctx["live"]}}


_CRON_EDITABLE = ("name", "instruction", "schedule_type", "interval_minutes",
                  "fixed_datetime", "daily_times", "weekdays", "model", "enabled")


def tool_update_cron(a):
    jid = (a.get("job_id") or "").strip() or _turn_job()
    if not jid:
        return {"error": "no job_id, and this tab does not work for a job: "
                         "name the job (list_cron gives the ids)"}
    old = next((j for j in cron_mgr.get_jobs() if j["id"] == jid), None)
    if old is None:
        return {"error": f"no job with id {jid}"}
    ch = {k: a[k] for k in _CRON_EDITABLE if k in a and a[k] is not None}
    if not ch:
        return {"error": "nothing to change: give instruction, name, "
                         "schedule_type, interval_minutes, daily_times, "
                         "weekdays, fixed_datetime, model or enabled"}
    st = ch.get("schedule_type", old.get("schedule_type"))
    if st not in ("interval", "daily", "weekly", "fixed", "startup"):
        return {"error": f"schedule_type {st!r}: interval, daily, weekly, "
                         "fixed or startup"}
    if "interval_minutes" in ch:
        try:
            ch["interval_minutes"] = int(ch["interval_minutes"])
        except (TypeError, ValueError):
            return {"error": "interval_minutes must be a whole number"}
    if st == "interval" and int(ch.get("interval_minutes",
                                       old.get("interval_minutes") or 0)) < 1:
        return {"error": "an interval job needs interval_minutes of 1 or more"}
    if "instruction" in ch and (old.get("instruction") or "").startswith(
            "__ALERT_ON_COMPLETE__\n") \
            and not ch["instruction"].startswith("__ALERT_ON_COMPLETE__\n"):
        ch["instruction"] = "__ALERT_ON_COMPLETE__\n" + ch["instruction"]
    j = cron_mgr.update_job(jid, **ch)
    if not j:
        return {"error": f"no job with id {jid}"}
    try:
        import fed_agent
        fed_agent.tool_progress("cron.updated", job=jid,
                                fields=",".join(sorted(ch)))
    except Exception:
        pass
    return {"updated": True, "id": jid, "changed": sorted(ch),
            "name": j.get("name"), "schedule_type": j.get("schedule_type"),
            "interval_minutes": j.get("interval_minutes"),
            "daily_times": j.get("daily_times"), "enabled": j.get("enabled", True),
            "next": j.get("next_run")}


def tool_delete_cron(job_id):
    cron_mgr.delete_job(job_id)
    return {"deleted": True}


def tool_toggle_cron(job_id, enabled):
    j = cron_mgr.update_job(job_id, enabled=enabled)
    return {"updated": True} if j else {"error": "No encontrado"}


_current_cron_job_id = None


def tool_set_cron_context(job_id):
    global _current_cron_job_id
    _current_cron_job_id = job_id
    return {"set": True, "job_id": job_id}


def tool_delete_current_cron():
    global _current_cron_job_id
    jid = _turn_job() or _current_cron_job_id
    if not jid:
        return {"error": "No active CRON"}
    cron_mgr.delete_job(jid)
    if jid == _current_cron_job_id:
        _current_cron_job_id = None
    try:
        import fed_agent
        fed_agent.tool_progress("cron.self_deleted", job=jid)
    except Exception:
        pass
    return {"deleted": True, "job_id": jid}


def tool_disable_current_cron():
    jid = _turn_job() or _current_cron_job_id
    if not jid:
        return {"error": "No active CRON"}
    cron_mgr.update_job(jid, enabled=False)
    try:
        import fed_agent
        fed_agent.tool_progress("cron.self_disabled", job=jid)
    except Exception:
        pass
    return {"disabled": True, "job_id": jid}


def tool_alert(title, message):
    print(f"[MCP] 🔔 ALERT: {title} — {message}")
    return {"alerted": True, "title": title, "message": message}


def tool_get_agentic_config():
    base_url, _, model = _resolve_endpoint("API")
    return {"base_url": base_url, "model": model,
            "platform": f"{platform.system()}/{platform.machine()}"}


def tool_search_rag(query, top_k=5):
    results = []
    for n in tool_search_notes(query).get("results", []):
        results.append({"source": f"notes/{n['category']}",
                        "text": n.get("content", "")[:300], "title": n["title"]})
    for e in search_experience(query, top_k).get("results", []):
        results.append({"source": "experience", "text": e.get("document", "")[:300],
                        "similarity": e.get("similarity", 0)})
    if not results:
        return {"results": [], "count": 0,
                "note": "Nothing about this in the knowledge base (notes and "
                        "experience). Do NOT infer an answer from unrelated "
                        "material: say so, or get the facts with another tool."}
    return {"results": results[:top_k], "count": len(results)}


_SCRAPE_MIN_USEFUL = 200


def _looks_like_chrome(text):
    t = (text or "").strip()
    if not t:
        return True, "empty"
    enlaces = sum(len(m.group(0)) for m in re.finditer(r"\[[^\]]*\]\([^)]*\)", t))
    ratio = enlaces / max(len(t), 1)
    clean = re.sub(r"\[[^\]]*\]\([^)]*\)", " ", t)
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", clean)]
    prose = max((len(p) for p in paragraphs), default=0)
    if prose >= 400:
        return False, ""
    if ratio > 0.35:
        return True, f"mostly links ({ratio:.0%} of the text is link markup)"
    if prose < 200:
        return True, f"no prose paragraph (longest is {prose} chars)"
    return False, ""

def _scrape_crawl4ai(url, timeout_s, max_depth=0, max_pages=10):
    from crawl4ai import AsyncWebCrawler, CrawlerRunConfig, CacheMode
    kwargs = dict(cache_mode=CacheMode.BYPASS, page_timeout=timeout_s * 1000)
    def _c4b(key, default):
        return CONFIG.getboolean("CRAWL4AI", key, fallback=default) if CONFIG else default
    if _c4b("override_navigator", True):
        kwargs["override_navigator"] = True
    if _c4b("magic", False):
        kwargs["magic"] = True
    if _c4b("simulate_user", False):
        kwargs["simulate_user"] = True
    if max_depth > 0:
        from crawl4ai.deep_crawling import BFSDeepCrawlStrategy
        kwargs["deep_crawl_strategy"] = BFSDeepCrawlStrategy(
            max_depth=max_depth, max_pages=max_pages, include_external=False)
    run_cfg = CrawlerRunConfig(**kwargs)
    browser_cfg = None
    if _c4b("stealth", True):
        try:
            from crawl4ai import BrowserConfig
            browser_cfg = BrowserConfig(enable_stealth=True, verbose=False)
        except Exception:
            browser_cfg = None

    async def _run():
        _cw = (AsyncWebCrawler(config=browser_cfg, verbose=False)
               if browser_cfg is not None else AsyncWebCrawler(verbose=False))
        async with _cw as c:
            res = await c.arun(url=url, config=run_cfg)
            pages = res if isinstance(res, list) else [res]
            parts = []
            for p in pages:
                if not getattr(p, "success", False):
                    continue
                md = getattr(p, "markdown", "") or ""
                md = getattr(md, "raw_markdown", md)
                if str(md).strip():
                    u = getattr(p, "url", url)
                    parts.append(f"# {u}\n{md}" if len(pages) > 1 else str(md))
            if not parts:
                err = getattr(pages[0], "error_message", "no content") if pages else "no result"
                raise Exception(err)
            return "\n\n---\n\n".join(parts)
    return hoplita_kill.run_coro(_run())


def _scrape_requests(url, timeout_s=30):
    r = requests.get(url, headers={"User-Agent": _LINUX_UA},
                     timeout=timeout_s, allow_redirects=True)
    r.raise_for_status()
    if "html" not in r.headers.get("content-type", ""):
        return r.text
    text = re.sub(r'<script[^>]*>.*?</script>', '', r.text,
                  flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<style[^>]*>.*?</style>', '', text,
                  flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    import html as html_mod
    return html_mod.unescape(text)


def tool_scrape_url(url, max_chars=10000, escalate=True, depth=None):
    if not url.startswith("http"):
        url = "https://" + url
    tried = []
    _best = None

    def _ok(text, engine):
        return {"engine": engine, "url": url, "text": text[:max_chars],
                "chars": len(text), "tried": tried}

    try:
        _to = CONFIG.getint("CRAWL4AI", "timeout", fallback=60) if CONFIG else 60
        _depth = (int(depth) if depth is not None else
                  (CONFIG.getint("CRAWL4AI", "max_depth", fallback=0) if CONFIG else 0))
        _mp = CONFIG.getint("CRAWL4AI", "max_pages", fallback=10) if CONFIG else 10
        txt = _scrape_crawl4ai(url, _to, max_depth=_depth, max_pages=_mp)
        if txt and len(txt.strip()) >= _SCRAPE_MIN_USEFUL:
            _chrome, _pq = _looks_like_chrome(txt)
            if not _chrome:
                return _ok(txt, "crawl4ai")
            tried.append(f"crawl4ai: {_pq}")
            _best = _best or (txt, "crawl4ai", _pq)
        else:
            tried.append("crawl4ai: too little content")
    except ImportError:
        tried.append("crawl4ai: not installed")
    except Exception as e:
        tried.append(f"crawl4ai: {e}"[:120])

    try:
        txt = _scrape_requests(url)
        if txt and len(txt.strip()) >= _SCRAPE_MIN_USEFUL:
            _chrome, _pq = _looks_like_chrome(txt)
            if not _chrome:
                return _ok(txt, "requests")
            tried.append(f"requests: {_pq}")
            _best = _best or (txt, "requests", _pq)
        else:
            tried.append("requests: too little content (JavaScript page?)")
    except requests.exceptions.HTTPError as e:
        _code = getattr(getattr(e, "response", None), "status_code", 0)
        if _code in (404, 410, 401):
            return {"engine": "requests", "url": url, "text": "",
                    "chars": 0, "http_status": _code,
                    "tried": tried + [f"requests: HTTP {_code}"],
                    "error": f"HTTP {_code}",
                    "hint": ("The server answered: this URL is not there "
                             "(404/410) or needs credentials (401). It was NOT "
                             "a fetch that failed, so no browser was started — "
                             "one would take minutes to be told the same. "
                             "Check the path: a part of it that does not "
                             "exist looks exactly like this.")}
        tried.append(f"requests: {e}"[:120])
    except Exception as e:
        tried.append(f"requests: {e}"[:120])

    if escalate:
        try:
            import socket as _sck
            from urllib.parse import urlparse as _urp
            _host = _urp(url).hostname or ""
            if _host:
                _sck.getaddrinfo(_host, None)
        except OSError:
            return {"error": "dns_unresolvable", "url": url,
                    "message": f"'{_host}' does not resolve: the URL is "
                               f"dead or invented. Do NOT retry it — find "
                               f"the information through another source.",
                    "tried": tried}
        except Exception:
            pass
        print(f"[SCRAPE] {url}: both scrapers failed → escalating to browser-use",
              file=sys.stderr)
        try:
            import fed_agent as _fa_mod
            _fa_mod.tool_progress("scrape.escalating", url=url[:120])
        except Exception:
            pass
        res = tool_browse_web(
            task=("Read this page and return ALL its useful readable content "
                  "verbatim: prices, plans, tables, terms, code blocks. "
                  "Do not summarise, do not shorten, do not comment.\n\n"
                  "HOW TO READ IT: the page is probably longer than the "
                  "window, so one scroll is not reading it. Keep scrolling "
                  "while what appears is NEW AND PART OF WHAT WAS ASKED "
                  "FOR — content that loads as you scroll counts.\n\n"
                  "STOP as soon as any of these is true, and answer with "
                  "what you have:\n"
                  "  · scrolling stops revealing anything new (a document "
                  "that ends: a README, an article, a docs page);\n"
                  "  · what keeps appearing is MORE OF THE SAME LIST — "
                  "headline after headline, product after product. That is "
                  "an endless feed and it has no bottom: scrolling it to the "
                  "end never happens, and everything past the first screens "
                  "is unrelated to what was asked. Stop and SAY it is an "
                  "endless feed, so whoever asked knows the page was not "
                  "exhausted;\n"
                  "  · you already have what was asked for.\n"
                  "Reaching the bottom is not the goal. Coming back with the "
                  "content that answers the request is.\n\n"
                  "HOW TO ANSWER: the text itself IS your answer. Do not "
                  "write it to a file, do not save it anywhere, do not answer "
                  "with a description of what you did — a report that a file "
                  "was written is not the content and is worth nothing to "
                  "whoever asked."),
            url=url)
        if isinstance(res, dict) and not res.get("error"):
            body = str(res.get("result") or res.get("final_result") or "")
            if len(body.strip()) >= _SCRAPE_MIN_USEFUL:
                return _ok(body, "browser-use")
            if body.strip():
                tried.append(f"browser-use: {len(body.strip())} chars — a "
                             f"report, not the page")
            else:
                tried.append("browser-use: empty result")
        else:
            tried.append(f"browser-use: {(res or {}).get('error')}"[:120])

    if _best:
        txt, eng, pq = _best
        return {"engine": eng, "url": url, "text": txt[:max_chars],
                "chars": len(txt), "tried": tried,
                "warning": (f"This looks like page chrome, not the article "
                            f"({pq}). The real content was not extracted. "
                            f"Do NOT call scrape_url on this URL again — it "
                            f"will return the same. Use browse_web with a "
                            f"specific task, or work from another source.")}
    return {"error": f"Could not read {url} with any engine", "tried": tried,
            "hint": "Try browse_web with a specific task, or screenshot_web."}



def tool_screenshot_web(url, headless=None, output_path=None):
    if headless is None:
        headless = CONFIG.getboolean("BROWSER", "headless", fallback=False)
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        return {"error": "playwright no instalado. pip install playwright && playwright install chromium"}

    async def _do():
        pw = await async_playwright().start()
        try:
            br = await pw.chromium.launch(headless=headless)
            try:
                page = await br.new_page(viewport={"width": 1280, "height": 900})
                full_url = url if url.startswith("http") else "https://" + url
                await page.goto(full_url, wait_until="domcontentloaded", timeout=30_000)
                await page.wait_for_timeout(2000)
                pdf_bytes = await page.pdf(format="A4", print_background=True)
                title = await page.title()
                text = await page.evaluate("document.body ? document.body.innerText.substring(0, 5000) : ''")
                return title, text, pdf_bytes
            finally:
                await br.close()
        finally:
            await pw.stop()

    try:
        title, text, pdf_bytes = asyncio.run(_do())
    except Exception as e:
        return {"error": str(e)}

    if output_path:
        out = os.path.expanduser(output_path)
    else:
        out = os.path.join("/tmp", f"screenshot_{int(time.time())}.pdf")
    try:
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "wb") as f:
            f.write(pdf_bytes)
    except Exception as e:
        return {"error": f"Could not save PDF: {e}"}

    return {"title": title, "text": text, "pdf_path": out, "pdf_size": len(pdf_bytes)}



def _is_small_model(model_name):
    m = (model_name or "").lower()
    return any(s in m for s in ("3b", "7b", "8b", "ministral", "phi-3", "phi-4", "mini",
                                "gemma-2b", "qwen2.5-3b", "qwen3-4b", "tiny"))


def _browse_force_schema():
    mode = (CONFIG.get("BROWSER", "structured_output", fallback="auto").strip().lower()
            if CONFIG else "auto")
    if mode in ("force", "true", "1", "yes", "on"):
        return True
    if mode in ("off", "false", "0", "no"):
        return False
    return True


def _browse_endpoint(endpoint=None):
    raw = CONFIG.get("BROWSER", "model", fallback="").strip() if CONFIG else ""
    if raw:
        return _resolve_endpoint("BROWSER")
    if isinstance(endpoint, dict) and (endpoint.get("model") or "").strip():
        return ((endpoint.get("base_url") or "").rstrip("/"),
                endpoint.get("api_key") or "", endpoint["model"].strip())
    ctx = getattr(_ORCH, "ctx", None)
    ep = getattr(ctx, "endpoint", None) if ctx else None
    if isinstance(ep, dict) and (ep.get("model") or "").strip():
        return ((ep.get("base_url") or "").rstrip("/"),
                ep.get("api_key") or "", ep["model"].strip())
    return _resolve_endpoint("BROWSER")


async def _browse_async(task, start_url, headless, max_steps, endpoint=None):
    os.environ.setdefault("ANONYMIZED_TELEMETRY", "false")
    try:
        from browser_use.agent.service import Agent
        from browser_use.llm import ChatOpenAI as BUChatOpenAI
        from browser_use.browser.session import BrowserSession
    except ImportError as e:
        return {"error": f"browser-use no disponible: {e}", "success": False}

    full_task = task
    _initial_actions = None
    if start_url:
        u = start_url if start_url.startswith("http") else "https://" + start_url
        _initial_actions = [{"navigate": {"url": u, "new_tab": False}}]
        full_task = (f"You are already on {u} — it was opened for you; do not "
                     f"retype or shorten that URL. Then: {task}")
    try:
        import fed_agent as _fa_mod2
        _tail_ctx = _fa_mod2.conversation_tail_for_tool()
    except Exception:
        _tail_ctx = []
    if _tail_ctx:
        full_task += (
            "\n\nCONVERSATION CONTEXT (oldest first). Whatever it already "
            "settled — the thing, its place, its colour, its size, its "
            "date, its version — RULES: if this task contradicts it, "
            "trust the conversation:\n  "
            + "\n  ".join(_tail_ctx))

    base_url, api_key, model = _browse_endpoint(endpoint)
    if not model:
        return {"error": "BROWSER model no configurado", "success": False}

    is_small = _is_small_model(model)

    _llm_kwargs = dict(
        model=model,
        api_key=api_key or "dummy",
        base_url=base_url,
        dont_force_structured_output=_browse_force_schema() is False,
        add_schema_to_system_prompt=_browse_force_schema() is False,
        temperature=0.1,
        frequency_penalty=None,
        max_completion_tokens=_llm_max_tokens(),
    )
    try:
        llm = BUChatOpenAI(**_llm_kwargs)
    except TypeError as e:
        print(f"[BROWSE] ⚠ ChatOpenAI kwargs unsupported ({e}) → retrying lean",
              file=sys.stderr)
        for k in ("dont_force_structured_output", "add_schema_to_system_prompt",
                  "frequency_penalty", "max_completion_tokens"):
            _llm_kwargs.pop(k, None)
        llm = BUChatOpenAI(**_llm_kwargs)

    vp_w = CONFIG.getint("BROWSER", "viewport_width", fallback=1366)
    vp_h = CONFIG.getint("BROWSER", "viewport_height", fallback=900)
    cookies_path = os.path.join(hoplita_base(), "browser_cookies.json")

    session_kwargs = {
        "headless": headless,
        "viewport": {"width": vp_w, "height": vp_h},
        "user_agent": CONFIG.get("BROWSER", "user_agent", fallback=_MAC_UA),
        "locale": (CONFIG.get("BROWSER", "locale", fallback="").strip()
                   or {"es": "es-ES", "en": "en-US"}.get(
                       CONFIG.get("APP", "language", fallback="en").strip().lower()[:2], "en-US")),
        "wait_between_actions": CONFIG.getfloat("BROWSER", "wait_between_actions", fallback=1.2),
        "wait_for_network_idle_page_load_time": CONFIG.getfloat("BROWSER", "wait_network_idle", fallback=3.0),
        "cookies_file": cookies_path,
        "args": ["--password-store=basic"],
    }
    browser_session = None
    while browser_session is None:
        try:
            browser_session = BrowserSession(**session_kwargs)
        except TypeError as e:
            _bad = re.search(r"unexpected keyword argument '(\w+)'", str(e))
            if not _bad or _bad.group(1) not in session_kwargs:
                raise
            print(f"[BROWSE] ⚠ this browser-use does not take "
                  f"'{_bad.group(1)}': launched without it", file=sys.stderr)
            session_kwargs.pop(_bad.group(1))

    sensitive_data = {}
    _mention_only = []
    _task_low = (full_task or "").lower()
    if cred_mgr:
        for entry in cred_mgr.list_sites():
            site = entry["site"] if isinstance(entry, dict) else str(entry)
            if not _cred_boards(site, _task_low):
                _mention_only.append(site)
                continue
            cred = cred_mgr.get_credential(site)
            if cred:
                sensitive_data[f"{site}_username"] = cred.get("username", "")
                sensitive_data[f"{site}_password"] = cred.get("password", "")
                otp = cred_mgr.get_otp(site)
                if otp:
                    sensitive_data[f"{site}_otp"] = otp

    cred_hint = ""
    if sensitive_data:
        sites = sorted({k.rsplit("_", 1)[0] for k in sensitive_data})
        cred_hint = (
            f"\n\nAVAILABLE CREDENTIALS: {', '.join(sites)}. "
            f"Use placeholders {{{sites[0]}_username}} / {{{sites[0]}_password}} — "
            "the system substitutes the real values at runtime."
        )
    if _mention_only:
        cred_hint += (
            f"\n\nOTHER STORED CREDENTIALS (names only, their secrets are "
            f"NOT on board this run): {', '.join(sorted(_mention_only))}. "
            "If this task turns out to need one of them, do NOT improvise a "
            "login: finish with a report saying WHICH site is needed, and "
            "the task will be rerun with that site named so its credential "
            "boards.")

    vision_cfg = CONFIG.get("BROWSER", "use_vision", fallback="auto").lower()
    if vision_cfg in ("", "auto"):
        import hoplita_llmcfg
        use_vision = hoplita_llmcfg.model_sees(CONFIG, base_url, model)
        _vsrc = "model_sees"
    else:
        use_vision = vision_cfg in ("true", "1", "yes", "on")
        _vsrc = "[BROWSER] use_vision"
    print(f"[BROWSE] vision={use_vision} decided by {_vsrc} "
          f"(model={model})")

    agent_kwargs = {
        "task": full_task,
        **({"initial_actions": _initial_actions} if _initial_actions else {}),
        "llm": llm,
        "browser_session": browser_session,
        "sensitive_data": sensitive_data or None,
        "use_vision": use_vision,
        "extend_system_message": _BROWSE_SYSTEM_HINTS
                                 + (("\n\n" + cred_hint.strip()) if cred_hint.strip() else ""),
        "max_actions_per_step": CONFIG.getint("BROWSER", "max_actions_per_step", fallback=3),
    }
    use_thinking_cfg = CONFIG.get("BROWSER", "use_thinking", fallback="").strip().lower()
    if use_thinking_cfg in ("false", "0", "no", "off"):
        agent_kwargs["use_thinking"] = False
    elif use_thinking_cfg in ("true", "1", "yes", "on"):
        agent_kwargs["use_thinking"] = True

    flash_cfg = CONFIG.get("BROWSER", "flash_mode", fallback="auto").strip().lower()
    if flash_cfg in ("false", "0", "no", "off"):
        flash = False
    else:
        flash = True
    agent_kwargs["flash_mode"] = flash
    if flash:
        agent_kwargs.setdefault("use_thinking", False)

    fb_alias = CONFIG.get("BROWSER", "fallback_model", fallback="").strip()
    if fb_alias and fb_alias.lower() not in {k.lower() for k in _model_pool()}:
        print(f"[BROWSE] fallback_model '{fb_alias}' is disabled in [MODELS]: "
              f"no fallback this run", file=sys.stderr)
        fb_alias = ""
    if fb_alias:
        fb_sec = model_section(CONFIG, fb_alias)
        if fb_sec:
            fb_url, fb_key, fb_model = _resolve_endpoint(fb_sec)
            try:
                agent_kwargs["fallback_llm"] = BUChatOpenAI(
                    model=fb_model, base_url=fb_url, api_key=fb_key or "dummy",
                    temperature=0.1)
                print(f"[BROWSE] fallback_llm = {fb_alias} ({fb_model})")
            except Exception as e:
                print(f"[BROWSE] ⚠ fallback_llm {fb_alias}: {e}", file=sys.stderr)
        else:
            print(f"[BROWSE] ⚠ fallback_model '{fb_alias}' has no [{fb_sec}] section",
                  file=sys.stderr)

    try:
        agent = Agent(**agent_kwargs)
    except TypeError:
        for k in ("extend_system_message", "max_actions_per_step", "use_thinking",
                  "flash_mode", "fallback_llm", "initial_actions"):
            agent_kwargs.pop(k, None)
        agent = Agent(**agent_kwargs)

    print(f"[BROWSE] model={model} vision={use_vision} flash={flash} "
          f"forced_schema={_browse_force_schema()} max_steps={max_steps} "
          f"→ {full_task[:80]}")
    print(f"[BROWSE] boards → task {len(full_task)} chars · conversation lines "
          f"{len(_tail_ctx)} · credentials boarded {len(sensitive_data) // 2} "
          f"(values masked) · names-only {len(_mention_only)} · "
          f"memory/lessons/rules/code project: none", file=sys.stderr)

    try:
        history = await agent.run(max_steps=max_steps)
    except Exception as e:
        import traceback; traceback.print_exc()
        try: await browser_session.close()
        except Exception: pass
        return {"error": f"Agent crashed: {e}", "success": False}

    try: await browser_session.close()
    except Exception: pass

    if not history:
        return {"result": "No history", "success": False, "steps_used": 0}

    is_success = None
    try: is_success = history.is_successful()
    except Exception: pass

    final = ""
    try: final = history.final_result() or ""
    except Exception: pass

    if not final:
        try:
            for h in reversed(history.history):
                r = h.result
                items = r if isinstance(r, list) else ([r] if r else [])
                for item in items:
                    ec = getattr(item, "extracted_content", None)
                    if ec:
                        final = str(ec)
                        break
                if final:
                    break
        except Exception as e:
            print(f"[BROWSE] history scan: {e}")

    n_steps = len(history.history) if history.history else 0
    emoji = "✅" if is_success else ("⚠" if final else "❌")
    print(f"[BROWSE] {emoji} success={is_success} steps={n_steps}/{max_steps}: {final[:120]}")

    out = {
        "result": final or "The browser run ended without a result",
        "success": bool(is_success),
        "steps_used": n_steps,
        "max_steps": max_steps,
    }
    if not is_success:
        errs = []
        try:
            for e in history.errors():
                e = " ".join(str(e or "").split())[:200]
                if e and e not in errs:
                    errs.append(e)
        except Exception:
            pass
        try:
            last_url = next((u for u in reversed(history.urls()) if u), "")
        except Exception:
            last_url = ""
        if errs:
            out["errors"] = errs[-4:]
        if last_url:
            out["last_url"] = last_url
    return out


def _cred_boards(site, task_low):
    _s = (site or "").lower().strip()
    if not _s or not task_low:
        return False
    if _s in task_low:
        return True
    _parts = _s.split(".")
    _core = _parts[-2] if len(_parts) >= 2 else _s
    return bool(_core and len(_core) > 3 and _core in task_low)


def tool_browse_web(task, url="", headless=None, max_steps=None, endpoint=None):
    if headless is None:
        headless = CONFIG.getboolean("BROWSER", "headless", fallback=False)
    if max_steps is None:
        max_steps = CONFIG.getint("BROWSER", "max_steps_default", fallback=30)
    try:
        return hoplita_kill.run_coro(_browse_async(task, url, headless, max_steps,
                                                   endpoint=endpoint))
    except Exception as e:
        import traceback; traceback.print_exc()
        return {"error": str(e), "success": False}



import fnmatch as _fnmatch

_CODE_SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.venv', 'venv', 'dist', 'build',
                   'target', '.mypy_cache', '.next', 'coverage'}
_CODE_SKIP_EXTS = {'.pyc', '.pyo', '.o', '.so', '.exe', '.dll', '.jpg', '.png', '.gif',
                   '.ico', '.woff', '.pdf', '.zip', '.tar', '.gz', '.lock'}
_CODE_EXT_LANG = {
    '.py': 'python', '.go': 'go', '.js': 'javascript', '.ts': 'typescript',
    '.jsx': 'react', '.tsx': 'react-ts', '.rs': 'rust', '.java': 'java',
    '.kt': 'kotlin', '.c': 'c', '.cpp': 'cpp', '.rb': 'ruby', '.php': 'php',
    '.sh': 'bash', '.html': 'html', '.css': 'css', '.sql': 'sql',
    '.yaml': 'yaml', '.yml': 'yaml', '.toml': 'toml', '.json': 'json',
    '.md': 'markdown', '.ini': 'ini', '.vue': 'vue', '.svelte': 'svelte',
}


def tool_code_projects():
    out, seen = [], set()
    sql = _get_sql()
    names = []
    try:
        if sql is not None:
            raw = sql.meta_get("code_projects") or "[]"
            names = [n for n in json.loads(raw) if isinstance(n, str)]
    except Exception:
        names = []
    try:
        if notes_mgr is not None:
            for cat in (notes_mgr.get_categories() or []):
                if sql is not None and sql.meta_get(f"code_path:{cat}"):
                    names.append(cat)
    except Exception:
        pass
    for name in names:
        if name in seen:
            continue
        seen.add(name)
        path = ""
        try:
            path = (sql.meta_get(f"code_path:{name}") or "") if sql else ""
        except Exception:
            path = ""
        notes = 0
        try:
            notes = len(notes_mgr.get_notes(name) or []) if notes_mgr else 0
        except Exception:
            notes = 0
        peers = []
        try:
            peers = [p.get("handle") for p in (fed_tools.tool_fed_code_peers(
                project=name) or {}).get("peers", [])]
        except Exception:
            peers = []
        out.append({"name": name, "path": path,
                    "exists": bool(path) and os.path.isdir(path),
                    "notes": notes, "peers": peers})
    out.sort(key=lambda p: (not p["exists"], p["name"].lower()))
    return {"projects": out, "count": len(out)}


def tool_code_name(path="."):
    p = os.path.abspath(os.path.expanduser(path or "."))
    name = os.path.basename(p.rstrip("/\\")) or p
    cat, notes = _project_notes(p)
    return {"name": name, "path": p, "exists": bool(notes),
            "category": cat or name}


def tool_code_index(path=".", name=None):
    p = os.path.expanduser(path or ".")
    if not os.path.isdir(p):
        return {"error": f"Not a directory: {p}"}
    if (name or "").strip():
        try:
            sql = _get_sql()
            if sql is not None:
                sql.meta_set(f"code_name_for:{os.path.abspath(p)}",
                             str(name).strip()[:60])
        except Exception:
            pass
    _memory_born = False
    try:
        _memory_born = bool(_project_memory_ensure(p))
    except Exception:
        pass
    files = []
    lang_count = {}
    total_size = 0
    for root, dirs, fnames in os.walk(p):
        dirs[:] = [d for d in dirs if d not in _CODE_SKIP_DIRS and not d.startswith('.')]
        for fn in fnames:
            ext = os.path.splitext(fn)[1].lower()
            if ext in _CODE_SKIP_EXTS:
                continue
            fp = os.path.join(root, fn)
            try:
                size = os.path.getsize(fp)
            except OSError:
                continue
            lang = _CODE_EXT_LANG.get(ext, 'other')
            lang_count[lang] = lang_count.get(lang, 0) + 1
            total_size += size
            files.append({"path": os.path.relpath(fp, p), "size": size, "lang": lang})
            if len(files) > 500:
                break
        if len(files) > 500:
            break
    root_files = set(os.listdir(p))
    _MANIFESTS = {
        'go.mod': 'go', 'go.work': 'go',
        'Cargo.toml': 'rust',
        'package.json': 'node',
        'requirements.txt': 'python', 'setup.py': 'python',
        'pyproject.toml': 'python', 'Pipfile': 'python',
        'pom.xml': 'java-maven',
        'build.gradle': 'jvm-gradle', 'build.gradle.kts': 'jvm-gradle',
        'settings.gradle': 'jvm-gradle',
        'composer.json': 'php',
        'Gemfile': 'ruby',
        'CMakeLists.txt': 'cmake',
        'Makefile': 'make', 'makefile': 'make', 'GNUmakefile': 'make',
        'meson.build': 'meson', 'configure.ac': 'autotools',
        'mix.exs': 'elixir', 'build.sbt': 'scala',
        'Package.swift': 'swift', 'pubspec.yaml': 'dart',
        'stack.yaml': 'haskell', 'cpanfile': 'perl',
        'Dockerfile': 'docker',
        'docker-compose.yml': 'docker', 'compose.yaml': 'docker',
    }
    found_manifests = [f for f in _MANIFESTS if f in root_files]
    for f in root_files:
        if f.endswith(('.csproj', '.sln', '.fsproj')):
            found_manifests.append(f); _MANIFESTS[f] = 'dotnet'
        elif f.endswith('.cabal'):
            found_manifests.append(f); _MANIFESTS[f] = 'haskell'
    found_manifests.sort()
    project_type = sorted({_MANIFESTS[f] for f in found_manifests})
    files.sort(key=lambda x: x["size"], reverse=True)
    _docs = [f["path"] for f in files
             if os.path.basename(f["path"]).lower().startswith(
                 ("readme", "architecture", "design", "contributing"))
             or f["path"].lower().endswith(".md")][:5]
    out = {"project_dir": os.path.abspath(p),
           "project_type": project_type or ["unknown"],
           "total_files": len(files), "total_size": total_size,
           "languages": lang_count, "files": files[:200],
           "survey": ("To UNDERSTAND this project (asked what it is, what it "
                      "does, how it hangs together): 1) read the docs first"
                      + (f" — it has {', '.join(_docs)}" if _docs else
                         " (none found here)")
                      + "; 2) read the dependency/build manifest"
                      + (f" — it has {', '.join(found_manifests[:5])}"
                         if found_manifests else
                         " (none at the root: plain sources, the listing "
                         "above still says the languages)")
                      + ": what it is built ON says what it IS; 3) find "
                        "the entry point (main/init/index/config) and "
                        "code_outline it; 4) code_outline the biggest "
                        "sources above; 5) answer from what YOU read — "
                        "never ask the user which file, the listing above "
                        "is the whole choice.")}
    if _memory_born:
        out["memory_born"] = True
        out["memory_note"] = ("This project's memory folder was just created "
                              "in Notes (rules + project seeded) and its "
                              "same-named task project ensured.")
    if len(files) > 500:
        out["truncated"] = True
        out["note"] = ("Indexing stopped after 500 files: totals and language "
                       "counts cover only what was walked. Use code_search "
                       "for anything specific.")
    return out


_STRUCTURE_PATTERNS = {
    '.py': r'^\s*(class |def |async def )',
    '.go': r'^(func |type )',
    '.js': r'^\s*(function |class |const \w+ = |export )',
    '.ts': r'^\s*(function |class |interface |type |export )',
    '.rs': r'^\s*(fn |struct |enum |impl |trait |pub )',
    '.java': r'^\s*(public |private |protected |class )',
    '.kt': r'^\s*(fun |class |object |data class )',
    '.rb': r'^\s*(def |class |module )',
    '.php': r'^\s*(function |class |interface |trait )',
    '.c': r'^[A-Za-z_][A-Za-z0-9_ \t\*]*[ \t\*][A-Za-z_][A-Za-z0-9_]*\s*\([^;]*$',
    '.h': r'^[A-Za-z_][A-Za-z0-9_ \t\*]*[ \t\*][A-Za-z_][A-Za-z0-9_]*\s*\([^;]*$',
    '.cpp': r'^[A-Za-z_][A-Za-z0-9_ \t\*]*[ \t\*][A-Za-z_][A-Za-z0-9_]*\s*\([^;]*$',
    '.cc': r'^[A-Za-z_][A-Za-z0-9_ \t\*]*[ \t\*][A-Za-z_][A-Za-z0-9_]*\s*\([^;]*$',
    '.cxx': r'^[A-Za-z_][A-Za-z0-9_ \t\*]*[ \t\*][A-Za-z_][A-Za-z0-9_]*\s*\([^;]*$',
    '.hpp': r'^[A-Za-z_][A-Za-z0-9_ \t\*]*[ \t\*][A-Za-z_][A-Za-z0-9_]*\s*\([^;]*$',
    '.hh': r'^[A-Za-z_][A-Za-z0-9_ \t\*]*[ \t\*][A-Za-z_][A-Za-z0-9_]*\s*\([^;]*$',
}


def _code_extract_structure(lines, path):
    pat = _STRUCTURE_PATTERNS.get(os.path.splitext(path)[1].lower())
    if not pat:
        return []
    return [{"line": i + 1, "text": line.strip()[:120]}
            for i, line in enumerate(lines) if re.match(pat, line)][:100]


_CODE_WHOLE_MAX = 24000


_CODE_SYM_CACHE = {}

_SYM_NAME = re.compile(
    r'^\s*(?:pub\s+|public\s+|private\s+|protected\s+|export\s+|async\s+)*'
    r'(?:class|def|func|function|type|struct|enum|impl|trait|interface|'
    r'module|object|data\s+class|fun|fn|const|var|let)\s+'
    r'([A-Za-z_][A-Za-z0-9_]*)')


def _code_symbol_index(root):
    root = os.path.abspath(os.path.expanduser(root or "."))
    idx, newest, nfiles, walked = {}, 0.0, 0, 0
    for dirpath, dirs, fnames in os.walk(root):
        dirs[:] = [d for d in dirs
                   if d not in _CODE_SKIP_DIRS and not d.startswith('.')]
        walked += len(fnames)
        for fn in fnames:
            ext = os.path.splitext(fn)[1].lower()
            pat = _STRUCTURE_PATTERNS.get(ext)
            if not pat or ext in _CODE_SKIP_EXTS:
                continue
            fp = os.path.join(dirpath, fn)
            try:
                st = os.stat(fp)
                if st.st_size > 4_000_000:
                    continue
                newest = max(newest, st.st_mtime)
                with open(fp, encoding="utf-8", errors="replace") as fh:
                    lines = fh.read().splitlines()
            except Exception:
                continue
            nfiles += 1
            rel = os.path.relpath(fp, root)
            for i, line in enumerate(lines):
                if not re.match(pat, line):
                    continue
                m = _SYM_NAME.match(line)
                if not m:
                    continue
                idx.setdefault(m.group(1), []).append(
                    (rel, i + 1, line.strip()[:160]))
    stamp = (newest, nfiles, walked)
    cached = _CODE_SYM_CACHE.get(root)
    if cached and cached[0] == stamp:
        return cached[1], nfiles, False
    _CODE_SYM_CACHE[root] = (stamp, idx)
    return idx, nfiles, True


_CODE_SCOPE_CACHE = {}
_BRACE_EXTS = {".go", ".js", ".ts", ".rs", ".java", ".kt", ".php",
               ".c", ".h", ".cpp", ".cc", ".cxx", ".hpp", ".hh"}
_DECL_NAME_GO = re.compile(r'^\s*func\s*\([^)]*\)\s*([A-Za-z_][A-Za-z0-9_]*)')
_DECL_NAME_CALL = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)\s*\(')


def _decl_name(line):
    m = _DECL_NAME_GO.match(line) or _SYM_NAME.match(line)
    if m:
        return m.group(1)
    m = _DECL_NAME_CALL.search(line)
    return m.group(1) if m else line.strip()[:40]


def _strip_code_line(line, block=False):
    out, i, n, q = [], 0, len(line), ""
    while i < n:
        c = line[i]
        if block:
            if line[i:i + 2] == "*/":
                block = False
                i += 1
        elif q:
            if c == "\\":
                i += 1
            elif c == q:
                q = ""
        elif c in "\"'`":
            q = c
        elif c == "/" and line[i:i + 2] == "//":
            break
        elif c == "/" and line[i:i + 2] == "/*":
            block = True
            i += 1
        else:
            out.append(c)
        i += 1
    return "".join(out), block


def _code_scopes(path):
    p = os.path.abspath(os.path.expanduser(path))
    try:
        st = os.stat(p)
        stamp = (st.st_mtime, st.st_size)
    except OSError:
        return [], ""
    hit = _CODE_SCOPE_CACHE.get(p)
    if hit and hit[0] == stamp:
        return hit[1], hit[2]
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return [], ""
    ext = os.path.splitext(p)[1].lower()
    scopes, how = [], ""
    if ext == ".py":
        try:
            import ast as _ast
            tree = _ast.parse(text)

            def walk(node, prefix):
                for ch in _ast.iter_child_nodes(node):
                    if isinstance(ch, (_ast.FunctionDef, _ast.AsyncFunctionDef,
                                       _ast.ClassDef)):
                        name = prefix + ch.name
                        start = min([ch.lineno]
                                    + [d.lineno for d in ch.decorator_list])
                        scopes.append((name, "class" if isinstance(ch, _ast.ClassDef)
                                       else "def", start, ch.end_lineno))
                        walk(ch, name + ".")
                    else:
                        walk(ch, prefix)
            walk(tree, "")
            how = "parser"
        except (SyntaxError, ValueError):
            scopes, how = [], ""
    pat = _STRUCTURE_PATTERNS.get(ext)
    if not how and pat:
        lines = text.split("\n")
        decls = [i for i, l in enumerate(lines) if re.match(pat, l)]
        if ext in _BRACE_EXTS:
            how = "braces"
            for i in decls:
                depth, opened, end, blk = 0, False, None, False
                for j in range(i, min(len(lines), i + 5000)):
                    if j > i and not opened and re.match(pat, lines[j]):
                        break
                    ended = False
                    code, blk = _strip_code_line(lines[j], blk)
                    for c in code:
                        if c == "{":
                            depth += 1
                            opened = True
                        elif c == "}":
                            depth -= 1
                        elif c == ";" and not opened:
                            ended = True
                            break
                    if ended:
                        break
                    if opened and depth <= 0:
                        end = j + 1
                        break
                    if not opened and j > i + 8:
                        break
                if opened:
                    scopes.append((_decl_name(lines[i]), "decl", i + 1, end))
        else:
            how = "indent"
            for i in decls:
                ind = len(lines[i]) - len(lines[i].lstrip())
                end = len(lines)
                for j in range(i + 1, len(lines)):
                    l = lines[j]
                    if l.strip() and (len(l) - len(l.lstrip())) <= ind:
                        end = j + 1 if l.strip().split()[0] == "end" else j
                        break
                while end > i + 1 and not lines[end - 1].strip():
                    end -= 1
                scopes.append((_decl_name(lines[i]), "decl", i + 1, end))
    if len(_CODE_SCOPE_CACHE) > 400:
        _CODE_SCOPE_CACHE.clear()
    _CODE_SCOPE_CACHE[p] = (stamp, scopes, how)
    return scopes, how


def _scope_at(scopes, line):
    inner = None
    for sc in scopes:
        if sc[3] is not None and sc[2] <= line <= sc[3] and (inner is None or sc[2] >= inner[2]):
            inner = sc
    if inner:
        return inner
    above = [sc for sc in scopes if sc[3] is None and sc[2] <= line]
    return max(above, key=lambda sc: sc[2]) if above else None


def _turn_line_cap():
    try:
        import fed_agent as _fa
        return int(getattr(_fa._tool_emit, "line_cap", 0) or 0)
    except Exception:
        return 0


def _tool_line_cap():
    try:
        import fed_agent as _fa
        return int(_fa.line_cap_for_tool())
    except Exception:
        try:
            return max(1000, CONFIG.getint("AGENTIC", "tool_result_max_chars",
                                           fallback=8000))
        except Exception:
            return 8000


def _read_call(path, a, b):
    return (f"code_read_range(path={json.dumps(path, ensure_ascii=False)}, "
            f"start_line={a}, end_line={b})")


def _read_plan(lines, s, e, cap):
    budget = max(400, cap - 400)
    plan, a, size = [], s, 0
    for i in range(s - 1, min(e, len(lines))):
        w = len(json.dumps(f"{i + 1}: {lines[i]}", ensure_ascii=False)) - 1
        if i + 1 > a and size + w > budget:
            plan.append((a, i))
            a, size = i + 1, 0
        size += w
    plan.append((a, e))
    return plan


def _scope_fields(path, line, cap, lines_of=None):
    scopes, how = _code_scopes(path)
    ext = os.path.splitext(path)[1].lower()
    sc = _scope_at(scopes, line) if scopes else None
    if sc is None:
        if how == "parser":
            return {"scope": None,
                    "scope_note": f"line {line} is at module level: inside no "
                                  f"function or class (parsed)."}
        why = ("nothing this index parses declares above it" if how
               else f"'{ext or 'this'}' files are not parsed for structure")
        return {"scope": None,
                "scope_note": f"could not tell which function holds line "
                              f"{line}: {why}. It may still be inside one; "
                              f"read around it."}
    name, kind, s, e = sc
    out = {"scope": name}
    if e is None:
        out["scope_lines"] = f"{s}-?"
        out["scope_note"] = (f"declared at line {s}; where it ends could not "
                             f"be told (its brace never closes in what was "
                             f"read). It may extend past line {line}: "
                             f"code_read_range from {s} on.")
        return out
    out["scope_lines"] = f"{s}-{e}"
    out["scope_size"] = e - s + 1
    if how != "parser":
        out["scope_how"] = ("span by brace matching, not a parser"
                            if how == "braces" else
                            "span by indentation, not a parser")
    lines = None
    if lines_of is not None:
        lines = lines_of.get(path)
    if lines is None:
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().split("\n")
        except OSError:
            lines = []
        if lines_of is not None:
            lines_of[path] = lines
    if lines:
        plan = _read_plan(lines, s, e, cap)
        if len(plan) == 1:
            out["read"] = _read_call(path, s, e)
        else:
            out["read"] = (_read_call(path, *plan[0]) + " then "
                           + ", ".join(f"{a}-{b}" for a, b in plan[1:])
                           + f" (the function is bigger than this turn's "
                             f"{cap}-char result: {len(plan)} reads)")
    return out


def tool_code_symbols(query="", path="", limit=40):
    if not (path or "").strip():
        return {"error": "code_symbols needs 'path': the project directory, "
                         "or one file in it. In code mode that is the open "
                         "project's path (shown in the [CODE MODE] note)."}
    root = os.path.abspath(os.path.expanduser(path))
    only_file = None
    if os.path.isfile(root):
        only_file = root
        root = _git_root(root) or os.path.dirname(root)
    if not os.path.isdir(root):
        return {"error": f"Not a directory or file: {root}"}
    try:
        idx, nfiles, built = _code_symbol_index(root)
    except Exception as e:
        return {"error": str(e)}
    if only_file:
        _rel = os.path.relpath(only_file, root)
        idx = {n: [(rf, l, d) for (rf, l, d) in v if rf == _rel] for n, v in idx.items()}
        idx = {n: v for n, v in idx.items() if v}
        nfiles = 1
    total = sum(len(v) for v in idx.values())
    q = (query or "").strip()
    if not q:
        crowded = sorted(
            ((f, sum(1 for v in idx.values() for (rf, _l, _d) in v if rf == f))
             for f in {rf for v in idx.values() for (rf, _l, _d) in v}),
            key=lambda x: -x[1])[:12]
        return {"symbols": total, "files": nfiles, "cached": not built,
                "busiest_files": [{"file": f, "symbols": n} for f, n in crowded],
                "hint": "Call it again with a name to get file:line without "
                        "reading anything, with the span of its body and the "
                        "code_read_range that reads it whole."}
    ql = q.lower()
    exact = [(n, v) for n, v in idx.items() if n == q]
    ci = [(n, v) for n, v in idx.items() if n != q and n.lower() == ql]
    part = [(n, v) for n, v in idx.items()
            if n != q and n.lower() != ql and ql in n.lower()]
    out, seen = [], 0
    cap = _tool_line_cap()
    lines_of = {}
    for name, places in exact + ci + sorted(part, key=lambda x: len(x[0])):
        for rel, line, decl in places:
            m = {"symbol": name, "file": rel, "line": line,
                 "declaration": decl}
            fp = os.path.join(root, rel)
            sc = next((x for x in _code_scopes(fp)[0] if x[2] == line), None)
            if sc and sc[3] is not None:
                m["ends"] = sc[3]
                m["lines"] = sc[3] - line + 1
                m.update({k: v for k, v in _scope_fields(fp, line, cap, lines_of).items()
                          if k in ("read", "scope_how")})
            else:
                m["ends"] = None
                m["read"] = (_read_call(fp, max(1, line - 2), line + 40)
                             + " — where it ends could not be told; read on "
                               "if the body continues")
            out.append(m)
            seen += 1
            if seen >= int(limit):
                break
        if seen >= int(limit):
            break
    return {"query": q, "found": len(out), "total_symbols": total,
            "files": nfiles, "cached": not built, "matches": out,
            "cap_chars": cap,
           "hint": ("Each match says where its body ends and the exact "
                    "code_read_range that reads it whole (split into the "
                    "reads that fit when it is bigger than one result)."
                    if out else
                    "No declaration by that name. It may be a local, an "
                    "attribute or defined in a language this index does not "
                    "parse; code_search finds it as text.")}


def tool_code_read_smart(path, search=None):
    max_chars = _CODE_WHOLE_MAX
    p = os.path.expanduser(path)
    if os.path.isdir(p):
        return {"error": f"'{p}' is a DIRECTORY and this reads one file — "
                         f"code_index lists it, code_search searches it."}
    if not os.path.isfile(p):
        return {"error": f"Not a file: {p}"}
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception as e:
        return {"error": str(e)}
    lines = content.split("\n")
    size = len(content)
    if size <= max_chars:
        out = {"content": content, "lines": len(lines), "size": size,
               "complete": True}
        if search and search.lower() not in content.lower():
            out["search_note"] = (f"'{search}' does NOT appear in this "
                                  f"file; the whole file follows because "
                                  f"it fits.")
        return out
    if search:
        sl = search.lower()
        matching = []
        for i, line in enumerate(lines):
            if sl in line.lower():
                s, e = max(0, i - 5), min(len(lines), i + 10)
                matching.append({"line": i + 1,
                                 "chunk": "\n".join(f"{j + 1}: {lines[j]}" for j in range(s, e))})
                if len(matching) >= 20:
                    break
        return {"matches": matching,
                "total_matches": sum(1 for l in lines if sl in l.lower()),
                "lines": len(lines), "size": size, "complete": False}
    structure = _code_extract_structure(lines, p)
    head = "\n".join(f"{i + 1}: {lines[i]}" for i in range(min(50, len(lines))))
    ts = max(0, len(lines) - 30)
    tail = "\n".join(f"{i + 1}: {lines[i]}" for i in range(ts, len(lines)))
    return {"structure": structure, "head": head, "tail": tail,
            "lines": len(lines), "size": size, "complete": False,
            "hint": f"File of {len(lines)} lines / {size} chars: too big to "
                    f"read whole (cap {_CODE_WHOLE_MAX}). Above are its "
                    f"structure, the first 50 lines and the last 30. To get "
                    f"the rest call code_read_smart(search='term') for the "
                    f"places a term appears, or code_read_range(start_line, "
                    f"end_line) for exact lines — the structure lists the "
                    f"line numbers. Never fill a gap from memory."}


def tool_code_read_range(path, start_line, end_line):
    p = os.path.expanduser(path)
    if os.path.isdir(p):
        return {"error": f"'{p}' is a DIRECTORY and this reads one file — "
                         f"code_index lists it, code_search searches it."}
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        s = max(0, int(start_line) - 1)
        e = min(len(lines), int(end_line))
        rows = [f"{i + 1}: {lines[i]}" for i in range(s, e)]
        content = "".join(rows)
        cap = _turn_line_cap()
        if not cap or len(content) + 200 <= cap:
            return {"content": content, "range": f"{s + 1}-{e}",
                    "total_lines": len(lines)}
        def _envelope(e2, n):
            return {"content": "", "range": f"{s + 1}-{e2}",
                    "total_lines": len(lines),
                    "cut": f"lines {s + 1}-{e2} of {len(lines)}. The rest "
                           f"EXISTS and is not here. Never fill it in from "
                           f"memory.",
                    "asked": f"lines {s + 1}-{e} are {len(content)} chars; "
                             f"one result carries {cap} this turn: {n} "
                             f"lines of this file fit in it here. Ask for "
                             f"ranges that size, or for a function by its "
                             f"span (code_search and code_symbols give it).",
                    "next": _read_call(path, e2 + 1, min(e, e2 + max(1, n)))}
        budget = max(300, cap - len(json.dumps(_envelope(e, 99999), ensure_ascii=False)) - 40)
        kept, size = [], 0
        for r in rows:
            w = len(json.dumps(r, ensure_ascii=False)) - 2
            if kept and size + w > budget:
                break
            kept.append(r)
            size += w
        e2 = s + len(kept)
        out = _envelope(e2, len(kept))
        out["content"] = "".join(kept)
        return out
    except Exception as e:
        return {"error": str(e)}


_SEARCH_CACHE = {}
_SEARCH_PAGE_LINES = 1000


def _search_counts(root, query, file_pattern, single):
    t0 = time.time()
    ql = query.lower()
    found, engine = [], ""
    g = _search_grep(query)
    if g:
        cmd = [g, "-rIicHF", "-D", "skip"]
        if file_pattern:
            cmd.append(f"--include={file_pattern}")
        cmd.append("--exclude-dir=.*")
        cmd += [f"--exclude-dir={d}" for d in sorted(_CODE_SKIP_DIRS)]
        for e in sorted(_CODE_SKIP_EXTS):
            cmd += [f"--exclude=*{e}", f"--exclude=*{e.upper()}"]
        cmd += ["--", query, root]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                               env=dict(os.environ, LC_ALL="C"), timeout=900,
                               **__import__("hoplita_paths").no_console())
            if r.returncode not in (0, 1):
                raise OSError(r.stderr.strip()[:200] or f"grep exit {r.returncode}")
            for ln in r.stdout.splitlines():
                fp, _, n = ln.rpartition(":")
                if n.isdigit() and int(n) > 0:
                    found.append((fp, int(n)))
            engine = "grep"
        except (OSError, subprocess.TimeoutExpired):
            engine = ""
    if not engine:
        engine = "python"
        if single:
            paths = [root]
        else:
            paths = []
            for r_, dirs, fnames in os.walk(root):
                dirs[:] = [d for d in dirs if d not in _CODE_SKIP_DIRS and not d.startswith(".")]
                for fn in fnames:
                    if os.path.splitext(fn)[1].lower() in _CODE_SKIP_EXTS:
                        continue
                    if file_pattern and not _fnmatch.fnmatch(fn, file_pattern):
                        continue
                    paths.append(os.path.join(r_, fn))
        for fp in paths:
            if not _search_readable(fp):
                continue
            n = 0
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                    for line in fh:
                        if ql in line.lower():
                            n += 1
            except OSError:
                continue
            if n:
                found.append((fp, n))
    base = os.path.dirname(root) or "." if single else root
    files = sorted(((os.path.relpath(fp, base).replace(os.sep, "/"), os.path.abspath(fp), n)
                    for fp, n in found), key=lambda x: x[0])
    return files, engine, round(time.time() - t0, 2)


def _search_grep(query):
    if not query.isascii():
        return None
    return shutil.which("grep")


def _search_readable(fp):
    try:
        st = os.stat(fp)
        if not stat.S_ISREG(st.st_mode):
            return False
        with open(fp, "rb") as fh:
            return b"\0" not in fh.read(8192)
    except OSError:
        return False


def _search_lines(paths, query):
    ql = query.lower()
    out = {fp: [] for fp in paths}
    g = _search_grep(query)
    if g and paths:
        try:
            for k in range(0, len(paths), 100):
                chunk = paths[k:k + 100]
                r = subprocess.run([g, "-nIiHF", "-D", "skip", "--", query] + chunk, capture_output=True,
                                   text=True, errors="replace",
                                   env=dict(os.environ, LC_ALL="C"), timeout=300,
                                   **__import__("hoplita_paths").no_console())
                if r.returncode not in (0, 1):
                    raise OSError(r.stderr.strip()[:200] or f"grep exit {r.returncode}")
                for ln in r.stdout.splitlines():
                    for fp in chunk:
                        if ln.startswith(fp + ":"):
                            rest = ln[len(fp) + 1:]
                            no, _, text = rest.partition(":")
                            if no.isdigit():
                                out[fp].append((int(no), text.strip()[:200]))
                            break
            return out
        except (OSError, subprocess.TimeoutExpired):
            pass
    for fp in paths:
        if not _search_readable(fp):
            out[fp] = []
            continue
        try:
            with open(fp, "r", encoding="utf-8", errors="replace") as fh:
                out[fp] = [(i, line.strip()[:200]) for i, line in enumerate(fh, 1)
                           if ql in line.lower()]
        except OSError:
            out[fp] = []
    return out


def _search_call(path, query, file_pattern, cursor):
    args = f"path={json.dumps(path, ensure_ascii=False)}, query={json.dumps(query, ensure_ascii=False)}"
    if file_pattern:
        args += f", file_pattern={json.dumps(file_pattern, ensure_ascii=False)}"
    return f"code_search({args}, cursor={json.dumps(cursor)})"


def tool_code_search(path, query, file_pattern=None, per_scope=5, cursor=None):
    if not (path or "").strip():
        return {"error": "code_search needs 'path': the directory to search. "
                         "In code mode that is the open project's path "
                         "(shown in the [CODE MODE] note).",
                "searched": None}
    p = os.path.abspath(os.path.expanduser(path))
    if not os.path.exists(p):
        return {"error": f"{p} does not exist", "searched": p}
    if not str(query or "").strip():
        return {"error": "code_search needs 'query': the literal text to find (an empty text matches every line and says nothing)", "searched": p}
    if "\n" in query or "\r" in query:
        return {"error": "the text to find is ONE line: a line break in it matches nothing. Search one line, then the next.", "searched": p}
    single = os.path.isfile(p)
    sid = hashlib.sha1(f"{p}|{query.lower()}|{file_pattern or ''}".encode("utf-8")).hexdigest()[:8]
    ent = _SEARCH_CACHE.get(sid)
    if ent is None:
        files, engine, secs = _search_counts(p, query, file_pattern, single)
        ent = {"files": files, "total": sum(n for _, _, n in files),
               "engine": engine, "seconds": secs, "t": time.time()}
        _SEARCH_CACHE[sid] = ent
        while len(_SEARCH_CACHE) > 12:
            _SEARCH_CACHE.pop(min(_SEARCH_CACHE, key=lambda k: _SEARCH_CACHE[k]["t"]))
    ent["t"] = time.time()
    files, total = ent["files"], ent["total"]
    out = {"searched": p, "mode": "literal substring", "engine": ent["engine"],
           "seconds": ent["seconds"], "hits_total": total, "files_total": len(files)}
    if not files:
        out.update({"results": [], "functions": [], "page": None, "next": None})
        if any(c in query for c in "\\^$|()[]{}+*?"):
            out["note"] = ("your query contains regex metacharacters, but this "
                           "search is LITERAL: they were matched as plain "
                           "characters. Write the text exactly as it appears in "
                           "the code, or use code_outline/code_symbols for "
                           "structural questions.")
        return out
    dirs = {}
    for rel, _, n in files:
        d = rel.split("/", 1)[0] if "/" in rel else "."
        h = dirs.setdefault(d, [0, 0])
        h[0] += n
        h[1] += 1
    ranked = sorted(dirs.items(), key=lambda kv: (-kv[1][0], kv[0]))
    out["by_dir"] = [{"dir": d, "hits": h, "files": f} for d, (h, f) in ranked[:30]]
    if len(ranked) > 30:
        out["by_dir"].append({"others": len(ranked) - 30,
                              "hits": sum(h for _, (h, _) in ranked[30:])})
    if len(files) <= 60:
        out["by_file"] = [{"file": rel, "hits": n} for rel, _, n in files]
    else:
        out["by_file"] = [{"file": rel, "hits": n} for rel, _, n in
                          sorted(files, key=lambda x: (-x[2], x[0]))[:20]]
        out["by_file_note"] = f"the 20 of {len(files)} files with most hits; by_dir has them all"
    fi, after = 0, 0
    if cursor:
        try:
            c_sid, fi_s, ln_s = str(cursor).split(":")
            fi, after = int(fi_s), int(ln_s)
        except ValueError:
            return {"error": f"cursor {cursor!r} is not one this search gave: use the `next` of a page as it came"}
        if c_sid != sid or fi < 0 or fi > len(files):
            return {"error": f"cursor {cursor!r} belongs to another search (path, query or file_pattern differ): use the `next` of THIS search's page"}
    cap = _tool_line_cap()
    tcap = _turn_line_cap()
    budget = (tcap - len(json.dumps(out, ensure_ascii=False)) - 700) if tcap else None
    per = max(0, int(per_scope or 0))
    functions, results, size, page_lines, lines_of = [], [], 0, 0, {}
    next_cursor = None
    i = fi
    while i < len(files) and next_cursor is None:
        batch, acc = [], 0
        for j in range(i, len(files)):
            batch.append(files[j])
            acc += files[j][2]
            if acc >= _SEARCH_PAGE_LINES:
                break
        got = _search_lines([ab for _, ab, _ in batch], query)
        for rel, ab, n in batch:
            lines = got.get(ab) or []
            scopes, how = _code_scopes(ab)
            groups, order = {}, []
            for no, text in lines:
                sc = _scope_at(scopes, no) if scopes else None
                k = (sc[0], sc[2], sc[3]) if sc else None
                if k not in groups:
                    groups[k] = []
                    order.append(k)
                groups[k].append((no, text))
            for k in order:
                allv = groups[k]
                mine = [x for x in allv if x[0] > after] if (i == fi and after) else allv
                if not mine:
                    continue
                entry = {"file": rel, "hits": len(allv)}
                entry.update(_scope_fields(ab, mine[0][0], cap, lines_of))
                entry["lines"] = (f"{allv[0][0]}-{allv[-1][0]}" if len(allv) > 1 else str(allv[0][0]))
                est = len(json.dumps(entry, ensure_ascii=False)) + 12
                if functions and ((budget is not None and size + est > budget)
                                  or page_lines >= _SEARCH_PAGE_LINES):
                    next_cursor = f"{sid}:{i}:{mine[0][0] - 1}"
                    break
                keep = mine if not per else mine[:per]
                room = None if budget is None else max(0, budget - size - est)
                rows = []
                for no, text in keep:
                    row = {"file": rel, "line": no, "scope": entry.get("scope"), "text": text}
                    rl = len(json.dumps(row, ensure_ascii=False)) + 2
                    if room is not None and rl > room and (rows or functions):
                        break
                    if budget is None and page_lines + len(rows) >= _SEARCH_PAGE_LINES and (rows or functions):
                        break
                    rows.append(row)
                    if room is not None:
                        room -= rl
                if not rows:
                    next_cursor = f"{sid}:{i}:{mine[0][0] - 1}"
                    break
                entry["shown"] = len(rows)
                functions.append(entry)
                results.extend(rows)
                size += est + sum(len(json.dumps(r_, ensure_ascii=False)) + 2 for r_ in rows)
                if len(rows) < len(keep):
                    page_lines += len(rows)
                    next_cursor = f"{sid}:{i}:{rows[-1]['line']}"
                    break
                page_lines += len(mine)
            if next_cursor is not None:
                break
            i += 1
            after = 0
    out["results"] = results
    out["functions"] = functions
    out["cap_chars"] = cap
    out["page"] = {"files": f"{fi + 1}-{min(i + (1 if next_cursor else 0), len(files))} of {len(files)}",
                   "lines": page_lines, "cursor": next_cursor}
    out["next"] = _search_call(path, query, file_pattern, next_cursor) if next_cursor else None
    if next_cursor:
        out["hint"] = (f"{total} hits in {len(files)} files; this page holds {page_lines} of them, "
                       f"grouped by function ({per or 'all'} lines each). Is this the text you are after? "
                       f"If so, `next` is the following page: call it until it is null. If not, narrow: "
                       f"path (by_dir says where the hits are), file_pattern, or a longer text.")
    else:
        out["hint"] = (f"every hit is here: {total} in {len(files)} files, grouped by function. "
                       f"Read a function by its read, not lines around a hit.")
    return out


_CODE_CHECKPOINTS = {}
_CODE_CHECKPOINT_MAX = 50


_GIT_VERBATIM = ["-c", "core.autocrlf=false", "-c", "core.safecrlf=false"]


def _git(args, cwd, env=None, raw=False):
    import hoplita_paths
    try:
        r = subprocess.run(["git"] + args, capture_output=True, text=True,
                           timeout=30, cwd=cwd,
                           env=dict(os.environ, **(env or {})),
                           **__import__("hoplita_paths").no_console())
        out = r.stdout or ""
        return r.returncode == 0, (out if raw else out.strip())
    except Exception:
        return False, ""


def _git_root(path):
    p = os.path.abspath(os.path.expanduser(path))
    d = p if os.path.isdir(p) else (os.path.dirname(p) or ".")
    while not os.path.isdir(d) and d != os.path.dirname(d):
        d = os.path.dirname(d)
    ok, out = _git(["rev-parse", "--show-toplevel"], d)
    if not (ok and out):
        return None
    a = d
    while True:
        try:
            if os.path.samefile(a, out):
                return a
        except OSError:
            pass
        if a == os.path.dirname(a):
            return out
        a = os.path.dirname(a)


def _git_checkpoint(root, label=""):
    if not root:
        return None
    ok, head = _git(["rev-parse", "HEAD"], root)
    if not ok or not head:
        return None
    tmp = None
    try:
        import tempfile
        fd, tmp = tempfile.mkstemp(prefix="hoplita-idx-")
        os.close(fd)
        os.unlink(tmp)
        env = {"GIT_INDEX_FILE": tmp}
        if not _git(_GIT_VERBATIM + ["read-tree", "HEAD"], root, env)[0]:
            return None
        if not _git(_GIT_VERBATIM + ["add", "-A"], root, env)[0]:
            return None
        ok, tree = _git(_GIT_VERBATIM + ["write-tree"], root, env)
        if not ok or not tree:
            return None
        ok, sha = _git(["commit-tree", tree, "-p", head,
                        "-m", f"hoplita checkpoint {label}".strip()], root, env)
        return sha if ok and sha else None
    except Exception:
        return None
    finally:
        if tmp and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except Exception:
                pass


_CODE_DROPPED = {}
_CODE_EDITED = {}
_CODE_PATCH_FAILED = {}


def _checkpoint_push(root, sha, files, created):
    _CODE_PATCH_FAILED.pop(root, None)
    st = _CODE_CHECKPOINTS.setdefault(root, [])
    st.append({"sha": sha, "ts": datetime.now().isoformat(),
               "files": list(files), "created": list(created)})
    extra = len(st) - _CODE_CHECKPOINT_MAX
    if extra > 0:
        del st[:extra]
        _CODE_DROPPED[root] = _CODE_DROPPED.get(root, 0) + extra


def tool_code_write_file(path, content):
    p = os.path.expanduser(path)
    root = _git_root(p)
    existed = os.path.exists(p)
    cp = _git_checkpoint(root, os.path.basename(p))
    try:
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        return {"error": f"Cannot write: {e}"}
    if root:
        rel = os.path.relpath(p, root)
        _CODE_EDITED.setdefault(root, set()).add(rel)
        if cp:
            _checkpoint_push(root, cp, [rel], [] if existed else [rel])
    return {"ok": True, "path": p, "bytes": len(content.encode("utf-8")),
            "created": not existed, "undo": bool(cp),
            "checkpoint": (cp or "")[:8]}


def tool_code_undo(path=None, steps=1):
    root = _git_root(path or os.getcwd())
    if not root:
        return {"error": "Not inside a git repository: there is no checkpoint "
                         "to go back to. Run 'git init' in the project."}
    stack = _CODE_CHECKPOINTS.get(root) or []
    if _CODE_PATCH_FAILED.pop(root, None):
        return {"error": (
            "Your last code_apply_patch FAILED and changed nothing: there is "
            "nothing of it to undo. code_undo would revert the edit BEFORE it, "
            + (f"to {', '.join(stack[-1]['files'])} at {stack[-1]['ts'][11:19]}, "
               if stack else "")
            + "which did apply. To fix the failed patch, read the exact lines "
            "with code_read_range and apply it again. If you really mean to "
            "undo that earlier edit, call code_undo again.")}
    if not stack:
        return {"error": f"No checkpoints recorded for {root} in this session."}
    steps = max(1, min(int(steps or 1), len(stack)))
    entry = stack[-steps]
    created = {f for e in stack[-steps:] for f in e["created"]}
    to_restore = sorted({f for e in stack[-steps:] for f in e["files"]}
                        - created)
    restored, failed = [], []
    for rel in to_restore:
        if _git(_GIT_VERBATIM + ["restore", "--source", entry["sha"],
                                 "--worktree", "--", rel], root)[0]:
            restored.append(rel)
        else:
            failed.append(rel)
    if to_restore and not restored:
        return {"error": f"Could not restore from {entry['sha'][:8]}."}
    removed = []
    for rel in created:
        victim = os.path.join(root, rel)
        if os.path.isfile(victim):
            try:
                os.unlink(victim)
                removed.append(rel)
            except Exception:
                pass
    undone = stack[-steps:]
    del stack[-steps:]
    out = {"ok": True, "undone": len(undone), "checkpoint": entry["sha"][:8],
           "files_restored": restored, "files_removed": sorted(removed),
           "remaining_checkpoints": len(stack)}
    if failed:
        out["files_failed"] = failed
    return out


def tool_code_checkpoints(path=None):
    root = _git_root(path or os.getcwd())
    if not root:
        return {"error": "Not inside a git repository."}
    dropped = _CODE_DROPPED.get(root, 0)
    out = {"root": root, "kept_at_most": _CODE_CHECKPOINT_MAX,
           "checkpoints": [{"sha": e["sha"][:8], "ts": e["ts"],
                            "files": e["files"], "created": e["created"]}
                           for e in reversed(_CODE_CHECKPOINTS.get(root) or [])]}
    if dropped:
        out["dropped_older"] = dropped
        out["warning"] = (f"{dropped} older undo point(s) have aged out "
                          f"(only the last {_CODE_CHECKPOINT_MAX} are kept). "
                          f"Anything before them can no longer be undone here "
                          f"— git history is the way back.")
    return out


_GIT_OUT_CAP = 12000


def _git_or_error(path):
    root = _git_root(path or os.getcwd())
    if not root:
        return None, {"error": "Not a git repository. Run 'git init' in the "
                               "project if you want history and undo."}
    return root, None


def _cap(text, cap=_GIT_OUT_CAP):
    if len(text) <= cap:
        return text, False
    return text[:cap], True


def tool_git_status(path=None):
    root, err = _git_or_error(path)
    if err:
        return err
    _, branch = _git(["branch", "--show-current"], root)
    _, porcelain = _git(["status", "--porcelain"], root, raw=True)
    changed, untracked, staged = [], [], []
    for line in porcelain.splitlines():
        if len(line) < 4:
            continue
        x, y, name = line[0], line[1], line[3:]
        if x == "?" and y == "?":
            untracked.append(name)
            continue
        if x != " ":
            staged.append(name)
        if y != " ":
            changed.append(name)
    _, ahead = _git(["rev-list", "--count", "@{u}..HEAD"], root)
    return {"root": root, "branch": branch or "(detached)",
            "staged": staged, "modified": changed, "untracked": untracked,
            "clean": not porcelain,
            "unpushed_commits": int(ahead) if ahead.isdigit() else None}


def tool_git_diff(path=None, files=None, staged=False, since_checkpoint=False,
                  stat_only=False, commit=""):
    root, err = _git_or_error(path)
    if err:
        return err
    args = ["diff"]
    if (commit or "").strip():
        sha = commit.strip()
        if not _git(["rev-parse", "--verify", "--quiet",
                     sha + "^{commit}"], root)[0]:
            return {"error": "unknown_commit",
                    "message": f"'{sha}' is not a commit in this repository."}
        args.append(sha)
    elif since_checkpoint:
        stack = _CODE_CHECKPOINTS.get(root) or []
        if not stack:
            return {"error": "no_checkpoints",
                    "message": "HOPLITA has not edited anything here yet."}
        if not _git(["cat-file", "-e", stack[0]["sha"] + "^{commit}"], root)[0]:
            _CODE_CHECKPOINTS.pop(root, None)
            return {"error": "checkpoint_lost",
                    "message": "The session's checkpoints no longer exist in "
                               "this repository (was it re-created?). Compare "
                               "without since_checkpoint."}
        now = _git_checkpoint(root, "now")
        if not now:
            return {"error": "Could not snapshot the current tree to compare."}
        _then = stack[0]["sha"] + "^"
        _ok, _names = _git(["diff", "--name-only", "-z", _then, "HEAD", "--"]
                           + (files or ["."]), root)
        committed = [n for n in (_names.split("\0") if _ok else []) if n]
        if committed:
            _st = ["--stat"] if stat_only else []
            ok1, out1 = _git(["diff"] + _st + [stack[0]["sha"], now, "--"]
                             + (files or ["."])
                             + [":(exclude,literal)" + n for n in committed], root)
            ok2, out2 = _git(["diff"] + _st + ["HEAD", now, "--"]
                             + [":(literal)" + n for n in committed], root)
            if not (ok1 and ok2):
                return {"error": "git diff failed"}
            out = "\n".join(x for x in (out1, out2) if x.strip())
            body, truncated = _cap(out)
            return {"root": root, "diff": body, "truncated": truncated,
                    "empty": not out.strip()}
        args += [stack[0]["sha"], now]
    elif staged:
        args.append("--cached")
    if stat_only:
        args.append("--stat")
    args.append("--")
    args += (files or ["."])
    ok, out = _git(args, root)
    if not ok:
        return {"error": "git diff failed"}
    body, truncated = _cap(out)
    return {"root": root, "diff": body, "truncated": truncated,
            "empty": not out.strip()}


def _split_hunks(diff_text):
    head, hunks, cur = [], [], None
    for line in (diff_text or "").splitlines(True):
        if line.startswith("@@"):
            cur = [line]
            hunks.append(cur)
        elif cur is None:
            head.append(line)
        else:
            cur.append(line)
    return head, hunks


def tool_code_reject_hunk(path, file, hunk, header="", patch=""):
    root, err = _git_or_error(path)
    if err:
        return err
    if (patch or "").strip():
        return _reverse_patch(root, file, patch)
    ok, out = _git(["diff", "--", file], root)
    if not ok:
        return {"error": "git diff failed"}
    head, hunks = _split_hunks(out)
    try:
        idx = int(hunk)
    except (TypeError, ValueError):
        return {"error": "hunk must be a number"}
    if not (0 <= idx < len(hunks)):
        return {"error": f"There is no hunk {idx} in {file} "
                         f"(it has {len(hunks)}). Refresh the diff."}
    shown = (header or "").strip()
    if shown and hunks[idx][0].strip() != shown:
        return {"error": "the diff moved since it was shown; refresh and retry",
                "expected": shown, "found": hunks[idx][0].strip()}
    return _reverse_patch(root, file, "".join(head + hunks[idx]), idx,
                          len(hunks) - 1)


def _reverse_patch(root, file, patch, idx=None, remaining=None):
    if not patch.lstrip().startswith("diff --git"):
        patch = (f"diff --git a/{file} b/{file}\n"
                 f"--- a/{file}\n+++ b/{file}\n") + patch.lstrip("\n")
    cp = _git_checkpoint(root, f"reject {file}")
    import tempfile
    fd, tmp = tempfile.mkstemp(prefix="hoplita-hunk-", suffix=".patch")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(patch if patch.endswith("\n") else patch + "\n")
        ok, msg = _git(["apply", "--reverse", "--recount", tmp], root)
        if not ok:
            return {"error": f"could not reverse that hunk: {msg[:200]}",
                    "hint": "the file changed since the diff was shown; refresh"}
    finally:
        try:
            os.unlink(tmp)
        except Exception:
            pass
    if cp:
        _checkpoint_push(root, cp, [file], [])
    out = {"ok": True, "file": file, "undo": bool(cp),
           "checkpoint": (cp or "")[:8]}
    if idx is not None:
        out["hunk"] = idx
    if remaining is not None:
        out["remaining_hunks"] = remaining
    return out


def tool_git_log(path=None, limit=15, files=None):
    root, err = _git_or_error(path)
    if err:
        return err
    args = ["log", f"-{max(1, min(int(limit or 15), 100))}",
            "--pretty=format:%h\x1f%an\x1f%ar\x1f%s"]
    if files:
        args += ["--"] + files
    ok, out = _git(args, root)
    if not ok:
        return {"root": root, "commits": []}
    commits = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            commits.append({"sha": parts[0], "author": parts[1],
                            "when": parts[2], "subject": parts[3]})
    return {"root": root, "commits": commits}


def tool_git_show(path=None, sha=""):
    root, err = _git_or_error(path)
    if err:
        return err
    sha = (sha or "").strip()
    if not sha:
        return {"error": "git_show needs a commit sha (see git_log)."}
    if not _git(["rev-parse", "--verify", "--quiet",
                 sha + "^{commit}"], root)[0]:
        return {"error": "unknown_commit",
                "message": f"'{sha}' is not a commit in this repository."}
    ok, meta = _git(["show", "--no-patch",
                     "--format=%h\x1f%an\x1f%ar\x1f%s", sha], root)
    parts = meta.split("\x1f") if ok else []
    ok, patch = _git(["show", "--format=", "--patch", sha], root)
    if not ok:
        return {"error": "git show failed"}
    body, truncated = _cap(patch)
    out = {"root": root, "diff": body, "truncated": truncated}
    if len(parts) == 4:
        out.update({"sha": parts[0], "author": parts[1],
                    "when": parts[2], "subject": parts[3]})
    return out


def tool_git_branch(path=None, name=None, base=None):
    root, err = _git_or_error(path)
    if err:
        return err
    if not name:
        _, out = _git(["branch", "--format=%(refname:short)"], root)
        _, cur = _git(["branch", "--show-current"], root)
        return {"root": root, "current": cur,
                "branches": [b for b in out.splitlines() if b]}
    ok, out = _git(["switch", "-c", name] + ([base] if base else []), root)
    if not ok:
        ok, out = _git(["checkout", "-b", name] + ([base] if base else []), root)
    if not ok:
        return {"error": f"Could not create branch '{name}'."}
    return {"ok": True, "root": root, "branch": name}


def tool_git_switch(path=None, name=""):
    root, err = _git_or_error(path)
    if err:
        return err
    name = (name or "").strip()
    if not name:
        return {"error": "git_switch needs the branch name."}
    ok, cur = _git(["branch", "--show-current"], root)
    if cur == name:
        return {"ok": True, "root": root, "branch": name, "already": True}
    ok, out = _git(["switch", name], root)
    if not ok:
        ok, out = _git(["checkout", name], root)
    if not ok:
        _, dirty = _git(["status", "--porcelain"], root, raw=True)
        return {"error": f"Could not switch to '{name}': "
                         f"{(out or '').strip()[:300]}",
                "dirty": [l[3:] for l in (dirty or "").splitlines()
                          if l.strip() and not l.startswith("??")][:20],
                "hint": "commit your edits on the current branch (git_commit) "
                        "or undo them (code_undo) and switch again."}
    return {"ok": True, "root": root, "branch": name, "from": cur}


def tool_git_merge(path=None, branch="", into="main", delete_branch=False):
    root, err = _git_or_error(path)
    if err:
        return err
    branch = (branch or "").strip()
    into = (into or "main").strip()
    if not branch:
        return {"error": "git_merge needs the work branch to merge."}
    if branch == into:
        return {"error": f"'{branch}' is the target itself; nothing to merge."}
    _, dirty = _git(["status", "--porcelain"], root, raw=True)
    dirty_files = [l[3:] for l in (dirty or "").splitlines()
                   if l.strip() and not l.startswith("??")]
    if dirty_files:
        return {"error": "the working tree has uncommitted changes; commit "
                         "them (git_commit) or undo them (code_undo) before "
                         "merging.", "dirty": dirty_files[:20]}
    for b_ in (branch, into):
        ok, _ = _git(["rev-parse", "--verify", "--quiet", f"refs/heads/{b_}"], root)
        if not ok:
            _, names = _git(["branch", "--format=%(refname:short)"], root)
            return {"error": f"no branch '{b_}' here.",
                    "branches": (names or "").splitlines()[:30]}
    _, cur = _git(["branch", "--show-current"], root)
    if cur != into:
        ok, out = _git(["switch", into], root)
        if not ok:
            ok, out = _git(["checkout", into], root)
        if not ok:
            return {"error": f"could not switch to '{into}': {(out or '').strip()[:300]}"}
    _, before = _git(["rev-parse", "HEAD"], root)
    ok, out = _git(["merge", "--no-edit", branch], root)
    if not ok:
        _, conflicted = _git(["diff", "--name-only", "--diff-filter=U"], root)
        _git(["merge", "--abort"], root)
        if cur and cur != into:
            _git(["switch", cur], root) or _git(["checkout", cur], root)
        return {"error": f"merging '{branch}' into '{into}' conflicts; the "
                         f"merge was aborted and the tree is as it was.",
                "conflicts": (conflicted or "").splitlines()[:30],
                "hint": "resolve on the work branch (merge the trunk into it, "
                        "fix, commit) and merge again."}
    _, after = _git(["rev-parse", "HEAD"], root)
    _, log = _git(["log", "--oneline", f"{before}..{after}"], root)
    res = {"ok": True, "root": root, "into": into, "branch": branch,
           "fast_forward": "Fast-forward" in (out or ""),
           "commits": (log or "").splitlines()[:20],
           "unchanged": before == after}
    if delete_branch and before != after:
        okd, _ = _git(["branch", "-d", branch], root)
        res["deleted_branch"] = bool(okd)
    return res


_WT_PREFIX = "hoplita/"


def _wt_main_root(root):
    ok, common = _git(["rev-parse", "--path-format=absolute", "--git-common-dir"], root)
    if not (ok and common):
        return None
    common = os.path.normpath(common)
    if os.path.basename(common) == ".git":
        return os.path.dirname(common)
    return None


def _wt_slug(text):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:32] or "tab"


def _wt_home(main):
    parent = os.path.dirname(main)
    home = os.path.join(parent, os.path.basename(main) + ".worktrees")
    if os.access(parent, os.W_OK):
        return home
    return os.path.join(hoplita_base(), "worktrees", os.path.basename(main))


def _wt_info(root):
    main = _wt_main_root(root)
    if not main or os.path.normpath(main) == os.path.normpath(root):
        return None
    _, branch = _git(["branch", "--show-current"], root)
    base = ""
    if branch:
        _, base = _git(["config", "--get", f"branch.{branch}.hoplitabase"], root)
    ahead = 0
    if base:
        ok, n = _git(["rev-list", "--count", f"{base}..HEAD"], root)
        ahead = int(n) if ok and n.isdigit() else 0
    _, st = _git(["status", "--porcelain"], root, raw=True)
    dirty = [l[3:] for l in (st or "").splitlines() if l.strip()]
    return {"path": root, "main": main, "branch": branch, "base": base,
            "ahead": ahead, "dirty": dirty[:30],
            "ours": branch.startswith(_WT_PREFIX)}


def tool_code_worktree(op="", path=None, name=None, others=None, force=False):
    op = (op or "").strip()
    if op not in ("claim", "info", "diff", "merge", "discard", "list"):
        return {"error": f"unknown op '{op}'; one of claim, info, diff, merge, discard, list."}
    p = os.path.abspath(os.path.expanduser(path or "."))
    if op == "claim":
        root = _git_root(p)
        if not root:
            return {"path": p, "worktree": False, "reason": "not a git repository"}
        main = _wt_main_root(root)
        if not main or os.path.normpath(root) != os.path.normpath(main):
            return {"path": p, "worktree": False, "reason": "already a worktree"}
        busy = False
        for o in (others or []):
            o_root = _git_root(str(o or "")) if o else None
            if o_root and os.path.normpath(o_root) == os.path.normpath(main):
                busy = True
                break
        if not busy:
            return {"path": p, "worktree": False, "reason": "the folder is free"}
        _, base = _git(["branch", "--show-current"], main)
        if not base:
            _, base = _git(["rev-parse", "HEAD"], main)
        branch = f"{_WT_PREFIX}{_wt_slug(name)}-{os.urandom(2).hex()}"
        where = os.path.join(_wt_home(main), branch.split("/", 1)[1])
        os.makedirs(os.path.dirname(where), exist_ok=True)
        ok, out = _git(["worktree", "add", "-b", branch, where, "HEAD"], main)
        if not ok:
            return {"error": f"git could not make the worktree: {(out or '').strip()[:300]}",
                    "path": p}
        _git(["config", f"branch.{branch}.hoplitabase", base], main)
        rel = os.path.relpath(p, main)
        return {"path": where if rel == "." else os.path.join(where, rel),
                "worktree": True, "branch": branch, "base": base, "main": main,
                "note": "made from the last commit; changes not committed in "
                        "the main folder are not in it"}
    root = _git_root(p)
    if not root:
        return {"error": "Not a git repository.", "path": p}
    if op == "list":
        main = _wt_main_root(root) or root
        _, out = _git(["worktree", "list", "--porcelain"], main)
        rows = []
        for block in (out or "").split("\n\n"):
            wp = next((l[9:] for l in block.splitlines() if l.startswith("worktree ")), "")
            if wp and os.path.normpath(wp) != os.path.normpath(main):
                i = _wt_info(wp) if os.path.isdir(wp) else None
                rows.append(i or {"path": wp, "missing": not os.path.isdir(wp)})
        return {"main": main, "worktrees": rows}
    info = _wt_info(root)
    if info is None:
        return {"error": "this folder is the repository's main checkout, not a worktree.",
                "path": root}
    if op == "info":
        return info
    base = info["base"]
    if op == "diff":
        if not base:
            return {"error": "the base this worktree was made from is not recorded.", **info}
        _, diffstat = _git(["diff", "--stat", f"{base}...HEAD"], root)
        _, diff = _git(["diff", f"{base}...HEAD"], root, raw=True)
        text, cut = _cap(diff or "")
        return {**info, "stat": diffstat, "diff": text, "truncated": cut}
    if op == "merge":
        if _is_off("git_merge"):
            return {"error": "merging is blocked by the firewall (git_merge)."}
        if info["dirty"]:
            return {"error": "the worktree has changes not committed; commit them "
                             "(git_commit) or drop them before merging.", **info}
        if not info["ahead"]:
            return {"error": "the worktree has no commits beyond its base; nothing to merge.", **info}
        main = info["main"]
        _, cur = _git(["branch", "--show-current"], main)
        if cur != base:
            return {"error": f"the main folder is on '{cur or 'a detached HEAD'}', not on "
                             f"'{base}', the branch this worktree came from; it is "
                             f"merged where that branch is checked out.", **info}
        _, st = _git(["status", "--porcelain"], main, raw=True)
        mdirty = [l[3:] for l in (st or "").splitlines() if l.strip() and not l.startswith("??")]
        if mdirty:
            return {"error": "the main folder has changes not committed; a merge "
                             "there would mix them in.", "main_dirty": mdirty[:20], **info}
        _, before = _git(["rev-parse", "HEAD"], main)
        ok, out = _git(["merge", "--no-edit", info["branch"]], main)
        if not ok:
            _, conflicted = _git(["diff", "--name-only", "--diff-filter=U"], main)
            _git(["merge", "--abort"], main)
            return {"error": f"merging '{info['branch']}' into '{base}' conflicts; the "
                             f"merge was aborted and the main folder is as it was.",
                    "conflicts": (conflicted or "").splitlines()[:30],
                    "hint": f"in the worktree, merge '{base}' into its branch, fix, "
                            f"commit, and merge again.", **info}
        _, after = _git(["rev-parse", "HEAD"], main)
        _, log = _git(["log", "--oneline", f"{before}..{after}"], main)
        return {"ok": True, "into": base, "branch": info["branch"], "main": main,
                "commits": (log or "").splitlines()[:20]}
    if op == "discard":
        if (info["dirty"] or info["ahead"]) and not force:
            _merged = False
            if info["ahead"]:
                ok_m, _ = _git(["merge-base", "--is-ancestor", "HEAD", base], root) if base else (False, "")
                _merged = ok_m
            if info["dirty"] or not _merged:
                return {"error": "the worktree holds work not merged; force=true "
                                 "throws it away.", **info}
        main = info["main"]
        ok, out = _git(["worktree", "remove", "--force", root], main)
        if not ok:
            return {"error": f"git could not remove the worktree: {(out or '').strip()[:300]}"}
        if info["ours"]:
            _git(["branch", "-D", info["branch"]], main)
        return {"ok": True, "removed": root, "branch_deleted": info["ours"] and info["branch"]}
    return {"error": f"unknown op '{op}'."}


_SUB_APPLY_LOCK = threading.Lock()
_SUB_IDENT = {"GIT_AUTHOR_NAME": "HOPLITA", "GIT_AUTHOR_EMAIL": "hoplita@localhost",
              "GIT_COMMITTER_NAME": "HOPLITA", "GIT_COMMITTER_EMAIL": "hoplita@localhost"}
_SUB_COPY_MAX = 20 * 1024 * 1024
_SUB_SCREEN_TOOLS = ("sticky_note", "render_html", "dashboard_render", "canvas_undo",
                     "canvas_see", "canvas_eval", "alert")


def _git_full(args, cwd):
    try:
        r = subprocess.run(["git"] + args, capture_output=True, text=True,
                           timeout=60, cwd=cwd,
                           **__import__("hoplita_paths").no_console())
        return r.returncode == 0, ((r.stdout or "") + (r.stderr or "")).strip()
    except Exception as e:
        return False, str(e)


def _sub_worktree_open(folder, tag):
    root = _git_root(folder)
    if not root:
        return None, "not a git repository"
    main = _wt_main_root(root) or root
    branch = f"{_WT_PREFIX}sub-{tag}"
    where = os.path.join(_wt_home(main), f"sub-{tag}")
    os.makedirs(os.path.dirname(where), exist_ok=True)
    ok, out = _git_full(["worktree", "add", "-b", branch, where, "HEAD"], root)
    if not ok:
        return None, out[:300]
    _, diff = _git(["diff", "HEAD", "--binary"], root, raw=True)
    if diff.strip():
        import tempfile as _tf
        with _tf.NamedTemporaryFile("w", suffix=".patch", delete=False,
                                    encoding="utf-8") as fh:
            fh.write(diff)
        okp, outp = _git_full(["apply", "--binary", "--whitespace=nowarn", fh.name], where)
        os.unlink(fh.name)
        if not okp:
            _git(["worktree", "remove", "--force", where], main)
            _git(["branch", "-D", branch], main)
            return None, f"the folder's changes did not carry over: {outp[:300]}"
    _, others = _git(["ls-files", "--others", "--exclude-standard", "-z"], root, raw=True)
    for rel in (others or "").split("\0"):
        if not rel:
            continue
        src = os.path.join(root, rel)
        try:
            if os.path.isfile(src) and os.path.getsize(src) <= _SUB_COPY_MAX:
                dst = os.path.join(where, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
        except OSError:
            pass
    _git(["add", "-A"], where)
    _git(["commit", "-q", "--allow-empty", "--no-verify", "-m", "the folder as the sub-task found it"],
         where, env=_SUB_IDENT)
    _, start = _git(["rev-parse", "HEAD"], where)
    rel = os.path.relpath(os.path.abspath(folder), root)
    return (where if rel == "." else os.path.join(where, rel)), {
        "root": root, "main": main, "where": where, "branch": branch, "start": start}


def _sub_remap(value):
    rm = getattr(_TURN_SESSION, "remap", None)
    if not rm or not isinstance(value, str) or not value:
        return value
    src, dst = rm
    if any(c.isspace() for c in value):
        return value
    v = os.path.expanduser(value)
    if v == src or v.startswith(src + os.sep):
        return dst + v[len(src):]
    return value


def _sub_remap_args(name, args):
    rm = getattr(_TURN_SESSION, "remap", None)
    if not rm:
        return args
    src, dst = rm
    out = {}
    for k, v in args.items():
        if isinstance(v, str):
            if k in ("command", "cmd", "script") and src in v:
                v = re.sub(re.escape(src) + r"(?=$|[/\\\s'\";:&|)])", dst.replace("\\", "\\\\"), v)
            else:
                v = _sub_remap(v)
        elif isinstance(v, list):
            v = [_sub_remap(x) for x in v]
        out[k] = v
    return out


def _sub_worktree_drop(st):
    _git(["worktree", "remove", "--force", st["where"]], st["main"])
    _git(["branch", "-D", st["branch"]], st["main"])


def _sub_worktree_close(st, label, keep=True):
    where = st["where"]
    _git(["add", "-A"], where)
    _, names = _git(["diff", "--cached", "--name-only", st["start"]], where)
    files = [f for f in (names or "").splitlines() if f]
    if not keep:
        _sub_worktree_drop(st)
        return {"dropped": files}
    if not files:
        _sub_worktree_drop(st)
        return {"applied": []}
    _, patch = _git(["diff", "--cached", "--binary", st["start"]], where, raw=True)
    import tempfile as _tf
    with _tf.NamedTemporaryFile("w", suffix=".patch", delete=False, encoding="utf-8") as fh:
        fh.write(patch)
    try:
        with _SUB_APPLY_LOCK:
            ok, out = _git_full(["apply", "--binary", "--whitespace=nowarn", fh.name], st["root"])
    finally:
        os.unlink(fh.name)
    if ok:
        _sub_worktree_drop(st)
        return {"applied": files}
    _git(["commit", "-q", "--no-verify", "-m", f"sub-task: {label}"[:200]], where, env=_SUB_IDENT)
    return {"kept": st["branch"], "where": where, "files": files, "why": out[:300]}


def tool_git_commit(path=None, message="", files=None, allow_main=False):
    root, err = _git_or_error(path)
    if err:
        return err
    if not (message or "").strip():
        return {"error": "A commit needs a message."}
    _, branch = _git(["branch", "--show-current"], root)
    if branch in ("main", "master") and not allow_main:
        return {"error": f"Refusing to commit on '{branch}'. The road: "
                         f"git_branch(name) → work → git_commit on that branch "
                         f"→ git_merge(branch, into='{branch}') brings it home. "
                         f"allow_main=true only if the user asked for a commit "
                         f"on '{branch}' explicitly."}
    if files is not None and not (isinstance(files, list)
                                  and all(isinstance(f, str) for f in files)):
        return {"error": "'files' is a list of paths, e.g. [\"<path>\"] — "
                         f"got {type(files).__name__}: {json.dumps(files, ensure_ascii=False)[:120]}"}
    touched = sorted({f for e in (_CODE_CHECKPOINTS.get(root) or [])
                      for f in e["files"]} | _CODE_EDITED.get(root, set()))
    targets = files or touched
    if not targets:
        return {"error": "HOPLITA has not edited anything here this session. "
                         "If the USER edited by hand and wants it committed, "
                         "look at git_status and pass 'files' with exactly "
                         "what they want in — their word is the selection."}
    if not _git(["add", "--"] + targets, root)[0]:
        return {"error": "git add failed"}
    _, staged = _git(["diff", "--cached", "--name-only"], root)
    if not staged.strip():
        return {"error": "Nothing staged: there is nothing to commit."}
    ok, out = _git(["commit", "-m", message], root)
    if not ok:
        return {"error": f"git commit failed: {out[:300]}"}
    _, sha = _git(["rev-parse", "--short", "HEAD"], root)
    try:
        fed_tools.code_autopush(root)
    except Exception:
        pass
    return {"ok": True, "root": root, "branch": branch, "sha": sha,
            "files": staged.splitlines(),
            "scope": "explicit" if files else "edits made this session"}


def _is_project_folder(cat):
    try:
        _sql = _get_sql()
        if _sql is not None and _sql.meta_get(f"code_path:{cat}"):
            return True
    except Exception:
        pass
    try:
        rows = (notes_mgr.data.get("categories", {}) or {}).get(cat, []) or []
        titles = {(n_.get("title", "") or "").strip().lower()
                  for n_ in rows if not n_.get("deleted")}
    except Exception:
        try:
            titles = {(n_.get("title", "") or "").strip().lower()
                      for n_ in (notes_mgr.get_notes(cat) or [])}
        except Exception:
            return False
    return bool(titles & {"rules", "journal"})


def _note_window_chars():
    try:
        cap = int(CONFIG.getint("AGENTIC", "tool_result_max_chars", fallback=8000)) if CONFIG else 8000
    except Exception:
        cap = 8000
    try:
        import fed_agent
        cap = max(cap, fed_agent.line_cap_for_tool())
    except Exception:
        pass
    return max(1000, cap - 600)


def _note_window(n_, category, start_line=None, end_line=None):
    body = n_.get("content", "") or ""
    lines = body.split("\n")
    total = len(lines)
    budget = _note_window_chars()
    out = {"category": category, "title": n_.get("title", ""),
           "id": n_.get("id"), "updated_at": n_.get("updated_at"),
           "total_lines": total, "total_chars": len(body)}
    s = 1
    if start_line is not None:
        try:
            s = max(1, int(start_line))
        except Exception:
            s = 1
    e = total
    if end_line is not None:
        try:
            e = min(total, max(s, int(end_line)))
        except Exception:
            e = total
    chosen = lines[s - 1:e]
    kept, size = [], 0
    for ln in chosen:
        if kept and size + len(ln) + 1 > budget and len(ln) <= budget:
            break
        kept.append(ln)
        size += len(ln) + 1
    last = s + len(kept) - 1
    out["content"] = "\n".join(kept)
    out["range"] = f"{s}-{last}"
    if last < e:
        out["cut"] = True
    if last < total:
        _nxt_end = min(total, last + max(1, len(kept)))
        _who = (f"note_id='{n_.get('id')}'" if n_.get("id") else
                f"title='{(n_.get('title', '') or '')}'")
        out["next"] = (f"read_note(category='{category}', {_who}, "
                       f"start_line={last + 1}, end_line={_nxt_end})")
        out["hint"] = (f"Lines {s}-{last} of {total}. The rest EXISTS and is "
                       f"not here: read it with the call in 'next' (and so on "
                       f"until the last line). Never fill it in from memory.")
    return out



PROJECT_NOTES = ("rules", "spec", "journal", "future")
_SPEC_ENTRY_CAP = 600
_SPEC_CAP = 12000
_FUTURE_CAP = 8000
_OPEN_TASKS_CAP = 7
_FUTURE_ITEM = re.compile(r"^\s*(?:[-*]|\d+[.)])\s*\S")
_FUTURE_MARK = re.compile(r"^\s*(?:[-*]|\d+[.)])\s*")


def _project_title_refusal(category, title, system=False):
    if system or not category or not _is_project_folder(category):
        return None
    t_ = (title or "").strip().lower()
    if t_ in PROJECT_NOTES or t_.startswith("skill:"):
        return None
    return {"error": "project_notes",
            "message": f"'{title}' is not one of this project's notes. A project "
                       f"folder holds exactly {', '.join(PROJECT_NOTES)} (plus your "
                       f"'skill: …' notes). A settled truth → project_write(note="
                       f"'spec'); something pending → a line of work on the board (add_line); "
                       f"what happened → project_journal. Nothing else is created."}


def _project_title_route(category, title, content):
    if not category or not _is_project_folder(category):
        return None
    t_ = (title or "").strip().lower()
    if t_ not in PROJECT_NOTES:
        return None
    if t_ == "rules":
        return {"added": False, "error": "project_notes",
                "message": "'rules' are the person's standing orders: read "
                           "them, never write them."}
    if t_ == "journal":
        r = tool_project_journal(category, content)
    else:
        r = tool_project_write(category, t_, content)
    if r.get("error"):
        return {"added": False, **r}
    out = {k: v for k, v in r.items() if k != "ok"}
    out.update({"added": True, "title": t_,
                "routed": "project_journal" if t_ == "journal" else "project_write"})
    return out


def _project_note(cat, title):
    for n_ in notes_mgr.get_notes(cat) or []:
        if (n_.get("title", "") or "").strip().lower() == title:
            return n_
    return None


def _fold_legacy_notes(cat):
    notes = list(notes_mgr.get_notes(cat) or [])
    by = {(n_.get("title", "") or "").strip(): n_ for n_ in notes}
    low = {k.lower(): v for k, v in by.items()}
    n_spec = n_change = 0
    if "spec" not in low and "project" in low:
        card = (low["project"].get("content") or "")
        tool_add_note(cat, "spec", (_tr("code.memory_tpl_spec") if _project_note_is_virgin(card)
                                    else card.strip() + "\n"), _system=True)
        notes_mgr.delete_note(cat, low["project"]["id"])
    pending = {"spec": [], "future": []}
    for k, n_ in sorted(by.items()):
        kl = k.lower()
        if kl.startswith("spec:"):
            pending["spec"].append((k.split(":", 1)[1].strip(), n_)); n_spec += 1
        elif kl.startswith("change:"):
            pending["future"].append((k.split(":", 1)[1].strip(), n_)); n_change += 1
    for target, items in pending.items():
        if not items:
            continue
        cur = _project_note(cat, target)
        prev = (cur.get("content") or "").rstrip() if cur else ""
        marker = "## Folded from the old design"
        chunk = "" if marker in prev else f"\n\n{marker}\n"
        chunk += "".join(f"\n### {ttl}\n{(n_.get('content') or '').strip()}\n" for ttl, n_ in items)
        body = (prev + chunk) if cur else (_tr("code.memory_tpl_spec" if target == "spec"
                                               else "code.memory_tpl_future").rstrip() + chunk)
        if cur is None:
            tool_add_note(cat, target, body, _system=True)
        else:
            notes_mgr.update_note(cat, cur["id"], content=body)
        for _ttl, n_ in items:
            notes_mgr.delete_note(cat, n_["id"])
    return n_spec, n_change


def _future_close(cat, path, text):
    cur = _project_note(cat, "future")
    lines = ((cur.get("content") or "") if cur else "").splitlines()
    needle = _FUTURE_MARK.sub("", (text or "").strip()).strip().lower()
    items = {i: _FUTURE_MARK.sub("", l).strip() for i, l in enumerate(lines)
             if _FUTURE_ITEM.match(l)}
    hits = [i for i, it in items.items() if needle and needle in it.lower()]
    exact = [i for i in hits if items[i].lower() == needle]
    if len(hits) > 1 and len(exact) == 1:
        hits = exact
    if len(hits) != 1:
        why = ("no pending line of 'future' says that" if not hits
               else f"{len(hits)} pending lines say that: name one whole")
        return {"error": f"{why}.", "pending": list(items.values())[:40]}
    item = items[hits[0]]
    del lines[hits[0]]
    body = "\n".join(lines).rstrip() + "\n"
    notes_mgr.update_note(cat, cur["id"], content=body)
    fed_tools.after_local_mutation("notes", "update_note", (cat,), {}, None)
    jr = tool_project_journal(path, f"Done: {item}")
    left = sum(1 for l in lines if _FUTURE_ITEM.match(l))
    return {"ok": True, "closed": item, "pending": left,
            "journal": "a dated line says it is done" if jr.get("ok") else jr}


def tool_project_write(path, note, text, replace=False, done=False):
    cat = _project_resolve(path)
    if not cat:
        return {"error": f"'{path}' is neither an open project directory "
                         f"nor a known project folder."}
    note = (note or "").strip().lower()
    if note not in ("spec", "future", "journal"):
        return {"error": f"note must be one of spec, future, journal (got '{note}'). "
                         f"'rules' are the user's own."}
    text = (text or "").strip()
    if not text:
        return {"error": "project_write needs the text."}
    if done:
        if note != "future":
            return {"error": "done=true closes a pending line of 'future'; "
                             "nothing else is closed."}
        return _future_close(cat, path, text)
    if note == "future":
        return {"error": "future_closed",
                "message": f"'future' takes no new lines: what is pending is a "
                           f"line of work on the board — add_line(title, goal, "
                           f"project='{cat}', state='planned', or 'future' for "
                           f"later) and each step as add_task(line=<its title>, "
                           f"project='{cat}'). done=true still closes an old "
                           f"line of 'future'."}
    if note == "journal":
        if replace:
            return {"error": "the journal is never rewritten: project_journal "
                             "adds a dated entry, and the person edits it in "
                             "Notes."}
        return tool_project_journal(path, text)
    if note == "spec" and not replace and len(text) > _SPEC_ENTRY_CAP:
        return {"error": f"a spec annotation is a line or a short paragraph "
                         f"(≤{_SPEC_ENTRY_CAP} chars; this one is {len(text)}). "
                         f"Say the truth in one breath; the story of how you got "
                         f"there goes to the journal."}
    cur = _project_note(cat, note)
    prev = (cur.get("content") or "").rstrip() if cur else ""
    if replace:
        body = text + "\n"
    else:
        if note == "future":
            bullet = "\n".join(
                l.rstrip() if (_FUTURE_ITEM.match(l) or l.lstrip().startswith("#"))
                else f"- {l.strip()}"
                for l in text.splitlines() if l.strip())
        else:
            bullet = text if text.startswith(("-", "*", "#")) else f"- {text}"
        body = (prev + "\n" if prev else "") + bullet + "\n"
    cap = _SPEC_CAP if note == "spec" else _FUTURE_CAP
    if replace and len(body) > cap:
        return {"error": f"a rewritten '{note}' must stay under {cap} chars "
                         f"(this one is {len(body)}): keep the truths, drop the "
                         f"story, and leave the folded legacy out or trim it."}
    if cur is None:
        tool_add_note(cat, note, body, _system=True)
    else:
        notes_mgr.update_note(cat, cur["id"], content=body)
        fed_tools.after_local_mutation("notes", "update_note", (cat,), {}, None)
    return {"ok": True, "category": cat, "note": note,
            "chars": len(body), "replaced": bool(replace)}


def tool_project_journal(path, entry, title=""):
    cat = _project_resolve(path)
    if not cat:
        return {"error": f"'{path}' is neither an open project directory "
                         f"nor a known project folder."}
    entry = (entry or "").strip()
    if not entry:
        return {"error": "project_journal needs the entry text."}
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = entry.splitlines()
    title = (title or "").strip()
    if not title and len(lines) == 1 and len(entry) <= 100:
        block = f"## {stamp} — {entry}\n"
    else:
        block = f"## {stamp} — {title or lines[0][:60]}\n{entry}\n"
    prev = ""
    journal = None
    try:
        for n_ in notes_mgr.get_notes(cat) or []:
            if (n_.get("title", "") or "").strip().lower() == "journal":
                journal = n_
                prev = n_.get("content") or ""
                break
    except Exception:
        pass
    text = (prev.rstrip() + "\n\n" if prev.strip() else "") + block
    if journal is not None:
        r = tool_update_note(cat, journal["id"], content=text)
        if not r.get("updated"):
            return {"error": "could not update the journal note"}
    else:
        tool_add_note(cat, "journal", text, _system=True)
    return {"ok": True, "category": cat,
            "entries": len(re.findall(r"^## ", text, re.M))}


def _journal_entries(cat):
    try:
        for n_ in notes_mgr.get_notes(cat) or []:
            if (n_.get("title", "") or "").strip().lower() == "journal":
                text = n_.get("content") or ""
                break
        else:
            return []
    except Exception:
        return []
    parts = re.split(r"(?m)^(?=## )", text)
    return [p.strip() for p in parts if p.strip().startswith("## ")]


def _journal_terms_match(entry, terms):
    low = entry.lower()
    for t in terms:
        t = t.lower()
        alts = {t}
        if "/" in t or "\\" in t:
            alts.add(re.split(r"[\\/]", t.rstrip("/\\"))[-1])
        if not any(a and a in low for a in alts):
            return False
    return True


_JOURNAL_SEARCH_MAX = 10
_JOURNAL_SEARCH_CHARS = 12000


def tool_project_journal_search(path, query):
    cat = _project_resolve(path)
    if not cat:
        return {"error": f"'{path}' is neither an open project directory "
                         f"nor a known project folder."}
    terms = [t for t in (query or "").split() if t.strip()]
    if not terms:
        return {"error": "project_journal_search needs a query: a file path "
                         "or name, or the words of a topic."}
    entries = _journal_entries(cat)
    hits = [e for e in entries if _journal_terms_match(e, terms)]
    hits.reverse()
    shown, size = [], 0
    for e in hits[:_JOURNAL_SEARCH_MAX]:
        if shown and size + len(e) > _JOURNAL_SEARCH_CHARS:
            break
        shown.append(e)
        size += len(e)
    out = {"query": query, "matches": len(hits), "entries": shown,
           "journal_entries": len(entries)}
    if len(hits) > len(shown):
        out["more"] = (f"{len(hits) - len(shown)} older matching entries not "
                       f"shown: narrow the query, or read_note(category="
                       f"'{cat}', title='journal') for the whole journal.")
    if not hits:
        out["note"] = ("No entry mentions all of these. Nothing recorded is "
                       "not the same as nothing happened: try the file name "
                       "alone, or other words for the topic.")
    return out


_JOURNAL_ON_READ_MAX = 3
_JOURNAL_ON_READ_CHARS = 1500
_JOURNAL_SHOWN = {}


def _journal_on_read(fn, scoped=True):
    def run(a):
        out = fn(a)
        try:
            root = _turn_project()
            p = (a or {}).get("path") if isinstance(a, dict) else None
            if not (root and p and isinstance(out, dict)) or out.get("error"):
                return out
            full = os.path.abspath(os.path.expanduser(
                _project_path(p) if scoped else p))
            rootp = os.path.abspath(root)
            if not full.startswith(rootp + os.sep):
                return out
            rel = os.path.relpath(full, rootp)
            tid = _turn_id_here() or "-"
            seen = _JOURNAL_SHOWN.setdefault(tid, set())
            if len(_JOURNAL_SHOWN) > 64:
                for k in list(_JOURNAL_SHOWN)[:-64]:
                    _JOURNAL_SHOWN.pop(k, None)
            if rel in seen:
                return out
            seen.add(rel)
            cat = _project_category(rootp)
            hits = [e for e in _journal_entries(cat)
                    if _journal_terms_match(e, [rel])]
            if not hits:
                return out
            hits.reverse()
            shown = []
            for e in hits[:_JOURNAL_ON_READ_MAX]:
                shown.append(e if len(e) <= _JOURNAL_ON_READ_CHARS
                             else e[:_JOURNAL_ON_READ_CHARS] + " …(cut)")
            out = dict(out)
            out["journal_on_this_file"] = shown
            if len(hits) > len(shown):
                out["journal_more"] = (f"{len(hits)} entries name this file: "
                                       f"project_journal_search(path='{rootp}', "
                                       f"query='{rel}') shows them all.")
        except Exception:
            pass
        return out
    return run


    kept, size = [], 0
    for ln in chosen:
        if kept and size + len(ln) + 1 > budget and len(ln) <= budget:
            break
        kept.append(ln)
        size += len(ln) + 1
    last = s + len(kept) - 1
    out["content"] = "\n".join(kept)
    out["range"] = f"{s}-{last}"
    if last < e:
        out["cut"] = True
    if last < total:
        _nxt_end = min(total, last + max(1, len(kept)))
        _who = (f"note_id='{n_.get('id')}'" if n_.get("id") else
                f"title='{(n_.get('title', '') or '')}'")
        out["next"] = (f"read_note(category='{category}', {_who}, "
                       f"start_line={last + 1}, end_line={_nxt_end})")
        out["hint"] = (f"Lines {s}-{last} of {total}. The rest EXISTS and is "
                       f"not here: read it with the call in 'next' (and so on "
                       f"until the last line). Never fill it in from memory.")
    return out


def tool_read_note(category, title="", note_id="", start_line=None, end_line=None):
    blocked = _outside_child_scope(category)
    if blocked:
        return blocked
    try:
        notes = list(notes_mgr.get_notes(category) or [])
    except Exception:
        notes = []
    if not notes:
        try:
            cats = list(notes_mgr.get_categories() or [])
        except Exception:
            cats = []
        return {"error": f"no notes in '{category}'",
                "categories": cats[:30]}

    def _payload(n_):
        return _note_window(n_, category, start_line, end_line)

    if note_id:
        for n_ in notes:
            if n_.get("id") == note_id:
                return _payload(n_)
        return {"error": f"no note with id '{note_id}' in '{category}'",
                "titles": [n_.get("title", "") for n_ in notes][:30]}
    tl = (title or "").strip().lower()
    if not tl:
        return {"error": "read_note needs a title or a note_id",
                "titles": [n_.get("title", "") for n_ in notes][:30]}
    exact = [n_ for n_ in notes
             if (n_.get("title", "") or "").strip().lower() == tl]
    if exact:
        return _payload(exact[0])
    subs = [n_ for n_ in notes
            if tl in (n_.get("title", "") or "").lower()]
    if len(subs) == 1:
        return _payload(subs[0])
    if subs:
        return {"error": f"'{title}' matches several notes — pick one",
                "titles": [n_.get("title", "") for n_ in subs][:30]}
    return {"error": f"no note titled '{title}' in '{category}'",
            "titles": [n_.get("title", "") for n_ in notes][:30]}


def tool_code_apply_patch(path, changes):
    out = _code_apply_patch(path, changes)
    if isinstance(out, dict) and out.get("error"):
        root = _git_root(os.path.expanduser(path))
        if root:
            _CODE_PATCH_FAILED[root] = True
    return out


def _code_apply_patch(path, changes):
    p = os.path.expanduser(path)
    root = _git_root(p)
    if not os.path.exists(p) and len(changes) == 1 and not changes[0].get("old"):
        try:
            cp = _git_checkpoint(root, os.path.basename(p))
            os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write(changes[0].get("new", ""))
            rel = os.path.relpath(p, root) if root else p
            if root:
                _CODE_EDITED.setdefault(root, set()).add(rel)
            if cp:
                _checkpoint_push(root, cp, [rel], [rel])
            return {"applied": 1, "path": p, "created": True,
                    "checkpoint": (cp or "")[:8], "undo": bool(cp)}
        except Exception as e:
            return {"error": f"Cannot create: {e}"}
    try:
        with open(p, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        return {"error": f"Cannot read: {e}"}
    counts = []
    for i, ch in enumerate(changes):
        old = ch.get("old", "")
        if not old:
            return {"error": f"Change {i}: empty 'old'"}
        want = ch.get("expected")
        if want is None:
            want = 1
        if isinstance(want, bool) or not isinstance(want, int) or want < 1:
            return {"error": f"Change {i}: 'expected' must be a whole number "
                             f"of 1 or more, got {want!r}. Nothing was applied."}
        c = content.count(old)
        if c == 0:
            return {"error": f"Change {i}: not found: '{old[:60]}'. 'old' must "
                             "match the file byte for byte (indentation, quotes "
                             "and blank lines included). Read the exact lines "
                             "with code_read_range first and copy them. Nothing "
                             "was applied."}
        if c != want and want == 1:
            return {"error": f"Change {i}: ambiguous ({c} matches): 'old' "
                             f"appears {c} times in the file. Add the lines "
                             "before or after it so it matches exactly once, "
                             f"or set expected: {c} to change every copy. "
                             "Nothing was applied."}
        if c != want:
            return {"error": f"Change {i}: 'old' appears {c} times in the "
                             f"file, expected {want}. Read the file again and "
                             "say the count it has. Nothing was applied."}
        counts.append(c)
    original = content
    replaced = 0
    for ch, c in zip(changes, counts):
        content = content.replace(ch["old"], ch.get("new", ""), c)
        replaced += c
    cp = _git_checkpoint(root, os.path.basename(p))
    try:
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception as e:
        with open(p, "w", encoding="utf-8") as f:
            f.write(original)
        return {"error": f"Write failed, rolled back: {e}"}
    if root:
        _CODE_EDITED.setdefault(root, set()).add(os.path.relpath(p, root))
    if cp:
        _checkpoint_push(root, cp, [os.path.relpath(p, root)], [])
    return {"applied": len(changes), "replaced": replaced, "path": p,
            "checkpoint": (cp or "")[:8], "undo": bool(cp)}


def _run_tool(cmd, parse_fn=None, label="", cwd="."):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                           cwd=cwd, **__import__("hoplita_paths").no_console())
        if parse_fn:
            return parse_fn(r)
        if r.returncode == 0:
            return []
        return [{"level": "error", "tool": label,
                 "message": (r.stderr + r.stdout).strip()[:2000]}]
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        return [{"level": "warn", "tool": label, "message": "timeout"}]
    except Exception:
        return None


_TOOLCHAIN = {
    ".py": {"lang": "Python",
            "lint": [("ruff", "ruff"), ("pyright", "pyright")],
            "lsp": [("pylsp", "'python-lsp-server[all]'")],
            "how": "{py} -m pip install {pkgs}",
            "builtin": "py_compile (ships with Python)"},
    ".go": {"lang": "Go",
            "lint": [("staticcheck", "honnef.co/go/tools/cmd/staticcheck@latest")],
            "lsp": [("gopls", "golang.org/x/tools/gopls@latest")],
            "how": "go install {pkgs}",
            "builtin": "go vet (ships with Go)"},
    ".ts": {"lang": "TypeScript", "lint": [("eslint", "eslint")],
            "lsp": [("typescript-language-server", "typescript-language-server typescript")],
            "how": "npm install -g {pkgs}", "builtin": ""},
    ".js": {"lang": "JavaScript", "lint": [("eslint", "eslint")],
            "lsp": [("typescript-language-server", "typescript-language-server typescript")],
            "how": "npm install -g {pkgs}", "builtin": "node --check"},
    ".php": {"lang": "PHP", "lint": [("php", "php-cli")],
             "lsp": [("intelephense", "intelephense")],
             "how": "npm install -g {pkgs}", "builtin": ""},
    ".rs": {"lang": "Rust", "lint": [("clippy-driver", "clippy")],
            "lsp": [("rust-analyzer", "rust-analyzer")],
            "how": "rustup component add {pkgs}", "builtin": ""},
    ".c": {"lang": "C", "lint": [("gcc", "gcc")], "lsp": [("clangd", "clangd")],
           "how": "your package manager: {pkgs}",
           "builtin": "gcc -fsyntax-only"},
    ".h": {"lang": "C/C++ headers", "lint": [("gcc", "gcc")],
           "lsp": [("clangd", "clangd")],
           "how": "your package manager: {pkgs}",
           "builtin": "gcc -fsyntax-only"},
    ".cpp": {"lang": "C++", "lint": [("g++", "gcc-c++")], "lsp": [("clangd", "clangd")],
             "how": "your package manager: {pkgs}",
             "builtin": "g++ -fsyntax-only"},
    ".cc": {"lang": "C++", "lint": [("g++", "gcc-c++")], "lsp": [("clangd", "clangd")],
            "how": "your package manager: {pkgs}",
            "builtin": "g++ -fsyntax-only"},
    ".hpp": {"lang": "C++ headers", "lint": [("g++", "gcc-c++")],
             "lsp": [("clangd", "clangd")],
             "how": "your package manager: {pkgs}",
             "builtin": "g++ -fsyntax-only"},
    ".java": {"lang": "Java", "lint": [("javac", "java-devel")],
              "lsp": [("jdtls", "eclipse.jdt.ls")],
              "how": "your package manager: {pkgs}", "builtin": ""},
    ".rb": {"lang": "Ruby", "lint": [("rubocop", "rubocop")],
            "lsp": [("solargraph", "solargraph")],
            "how": "gem install {pkgs}", "builtin": ""},
    ".sh": {"lang": "Shell", "lint": [("shellcheck", "ShellCheck")], "lsp": [],
            "how": "your package manager: {pkgs}", "builtin": "bash -n"},
}
_SOURCEY = {".py", ".go", ".ts", ".tsx", ".js", ".jsx", ".php", ".rs", ".c",
            ".h", ".cpp", ".cc", ".cxx", ".hpp", ".java", ".rb", ".sh", ".kt",
            ".swift", ".cs", ".scala", ".ex", ".erl", ".lua", ".pl", ".m",
            ".zig", ".dart", ".sql", ".vue", ".svelte"}


def tool_code_toolchain(path=None):
    root = _git_root(path or os.getcwd()) or os.path.abspath(
        os.path.expanduser(path or os.getcwd()))
    if not os.path.isdir(root):
        return {"error": f"Not a folder: {root}"}
    skip = {'.git', 'node_modules', '__pycache__', 'venv', '.venv', 'dist', 'build'}
    counts, unknown = {}, {}
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith('.')]
        for fn in files:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in _TOOLCHAIN:
                if ext in _SOURCEY:
                    unknown[ext] = unknown.get(ext, 0) + 1
                continue
            c = counts.setdefault(ext, {"files": 0, "lines": 0})
            c["files"] += 1
            try:
                with open(os.path.join(base, fn), "rb") as fh:
                    c["lines"] += fh.read().count(b"\n")
            except Exception:
                pass
    unknown_note = ("" if not unknown else
                    " Source this does not know how to check: " +
                    ", ".join(f"{n}x {e}" for e, n in
                              sorted(unknown.items(), key=lambda kv: -kv[1])) +
                    " — no linter and no language server will run on those.")
    if not counts:
        return {"root": root, "languages": [], "ready": not unknown,
                "unknown": unknown,
                "message": ("No source in a language this knows about."
                            + unknown_note)}

    def have(binary):
        if shutil.which(binary):
            return True
        try:
            import importlib.util as _iu
            return _iu.find_spec(binary.replace("-", "_")) is not None
        except Exception:
            return False

    out, degraded = [], []
    for ext, c in sorted(counts.items(), key=lambda kv: -kv[1]["lines"]):
        spec = _TOOLCHAIN[ext]
        missing_lint = [pkg for binary, pkg in spec["lint"] if not have(binary)]
        missing_lsp = [pkg for binary, pkg in spec["lsp"] if not have(binary)]
        present = [binary for binary, _ in spec["lint"] + spec["lsp"]
                   if have(binary)]
        entry = {"language": spec["lang"], "ext": ext, "files": c["files"],
                 "lines": c["lines"], "have": present,
                 "missing": missing_lint,
                 "missing_lsp": missing_lsp,
                 "lsp_note": ("A language server is not used yet: there is no "
                              "LSP client, so code_references is a TEXT search "
                              "whatever you install." if missing_lsp else ""),
                 "builtin_fallback": spec["builtin"]}
        if missing_lint:
            entry["install"] = spec["how"].format(
                pkgs=" ".join(missing_lint), py=sys.executable)
            degraded.append(spec["lang"])
        out.append(entry)
    return {"root": root, "languages": out,
            "ready": not degraded and not unknown,
            "degraded": degraded, "unknown": unknown, "unknown_note": unknown_note,
            "message": (("Every linter this project can use is installed."
                         if not degraded else
                         "code_lint is running on the language's built-ins for "
                         + ", ".join(degraded) + ". The commands above install "
                         "real linters and take effect immediately. Nothing is "
                         "installed automatically — they are for the user to "
                         "run or approve.") +
                        " Separately, and whatever you install: "
                        "code_references is a TEXT search, not a semantic one. "
                        "There is no LSP client yet, so it can miss (an "
                        "aliased import, a dynamic call) and over-match (the "
                        "same name in another scope). Do not treat it as "
                        "authoritative before a rename."
                        ) + unknown_note}


def tool_code_propose_verify(path=None):
    root = _git_root(path or os.getcwd()) or os.path.abspath(
        os.path.expanduser(path or os.getcwd()))
    if not os.path.isdir(root):
        return {"error": f"Not a folder: {root}"}
    marks, skip = [], {'.git', 'node_modules', '__pycache__', 'venv', '.venv'}
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith('.')]
        for fn in files:
            if fn in ("Makefile", "makefile", "CMakeLists.txt", "go.mod",
                      "pyproject.toml", "setup.py", "tox.ini", "pytest.ini",
                      "package.json", "Cargo.toml", "meson.build", "justfile"):
                marks.append(os.path.relpath(os.path.join(base, fn), root))
        if len(marks) > 40:
            break
    tc = tool_code_toolchain(root)
    langs = [L["language"] for L in tc.get("languages", [])]
    tests, runners = [], []
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith('.')]
        in_testdir = os.path.basename(base) in ("test", "tests", "spec", "t")
        for fn in files:
            rel = os.path.relpath(os.path.join(base, fn), root)
            if fn in ("run_all.sh", "runtests.sh", "run_tests.sh", "check.sh",
                      "Makefile", "makefile", "justfile", "tox.ini"):
                runners.append(rel)
            elif (fn.startswith(("test", "t_")) or in_testdir
                  or fn.endswith(("_test.go", "_test.py", "_spec.rb",
                                  ".test.ts", ".test.js"))):
                tests.append(rel)
        if len(tests) > 40:
            break
    return {
        "root": root, "languages": langs,
        "build_files": marks[:40], "test_files": sorted(tests)[:25],
        "existing_runners": sorted(set(runners))[:10],
        "instruction":
            "Propose ONE shell command that exits 0 while the project still "
            "works, to be used as the turn's definition of done. Rules: it must "
            "be a REGRESSION gate, not a quality judge — 'did you break it', "
            "not 'is it better'. Prefer what the project already has (a "
            "Makefile target, its test runner) over inventing one. It must be "
            "fast enough to run on every turn, and must not need the network, "
            "sudo or a running server. If the project has nothing that can "
            "answer the question, say so plainly and propose NOTHING: an empty "
            "definition of done is honest, a command that always passes is a "
            "green light nobody checked. Answer with the command alone, or "
            "with the single word NONE.",
        "note": "This is a SUGGESTION. Only the user puts it in the field.",
    }


def tool_code_lint(path):
    p = os.path.expanduser(path)
    ext = os.path.splitext(p)[1].lower()
    cwd = os.path.dirname(p) or "."
    diagnostics = []
    ran = []

    def _ran_tool(cmd, parse_fn=None, label="", cwd="."):
        out = _run_tool(cmd, parse_fn, label, cwd)
        if out is not None:
            ran.append(label or (cmd[0] if cmd else "?"))
        return out

    if ext == '.py':
        def _parse_pyright(r):
            diags = []
            try:
                data = json.loads(r.stdout)
                for d in data.get("generalDiagnostics", []):
                    diags.append({
                        "level": d.get("severity", "error"),
                        "line": d.get("range", {}).get("start", {}).get("line", 0),
                        "message": d.get("message", ""),
                        "rule": d.get("rule", ""),
                        "tool": "pyright"})
            except Exception:
                for line in (r.stdout + r.stderr).split("\n"):
                    m = re.match(r'.*:(\d+):\d+\s*-\s*(\w+):\s*(.*)', line)
                    if m:
                        diags.append({"level": m.group(2), "line": int(m.group(1)),
                                      "message": m.group(3), "tool": "pyright"})
            return diags

        result = _ran_tool(['pyright', '--outputjson', p], _parse_pyright, "pyright", cwd)
        if result is None:
            result = _ran_tool(['basedpyright', '--outputjson', p], _parse_pyright, "basedpyright", cwd)
        if result is not None:
            diagnostics.extend(result)

        def _parse_ruff(r):
            diags = []
            try:
                for d in json.loads(r.stdout):
                    diags.append({
                        "level": "warning",
                        "line": d.get("location", {}).get("row", 0),
                        "message": d.get("message", ""),
                        "rule": d.get("code", ""),
                        "tool": "ruff",
                        "fix": d.get("fix", {}).get("message", "")})
            except Exception:
                pass
            return diags

        ruff = _ran_tool(['ruff', 'check', '--output-format', 'json', p], _parse_ruff, "ruff", cwd)
        if ruff is not None:
            diagnostics.extend(ruff)

        if not diagnostics:
            r = _ran_tool([sys.executable, '-m', 'py_compile', p],
                          label="py_compile", cwd=cwd)
            if r is not None:
                diagnostics.extend(r)

    elif ext in ('.c', '.h', '.cpp', '.cc', '.cxx', '.hpp'):
        cc = 'g++' if ext in ('.cpp', '.cc', '.cxx', '.hpp') else 'gcc'

        def _parse_cc(r):
            diags = []
            for ln in (r.stderr or "").splitlines():
                m = re.match(r'^.*?:(\d+):(\d+):\s*(error|warning):\s*(.*)$', ln)
                if m:
                    diags.append({"level": m.group(3), "line": int(m.group(1)),
                                  "col": int(m.group(2)), "message": m.group(4),
                                  "tool": cc})
            return diags

        r = _ran_tool([cc, '-fsyntax-only', '-Wall', '-Wextra', p],
                      _parse_cc, cc, cwd)
        if r is not None:
            diagnostics.extend(r)

    elif ext == '.go':
        for cmd, label in ((['go', 'vet', './...'], "go vet"),
                           (['staticcheck', './...'], "staticcheck")):
            r = _ran_tool(cmd, label=label, cwd=cwd)
            if r is not None:
                diagnostics.extend(r)

    elif ext in ('.js', '.jsx'):
        for cmd, label in ((['node', '--check', p], "node"),
                           (['npx', 'eslint', '--format', 'json', p], "eslint")):
            r = _ran_tool(cmd, label=label, cwd=cwd)
            if r is not None:
                diagnostics.extend(r)

    elif ext in ('.ts', '.tsx'):
        r = _ran_tool(['npx', 'tsc', '--noEmit', '--pretty', 'false', p], label="tsc", cwd=cwd)
        if r is not None:
            diagnostics.extend(r)

    elif ext == '.rs':
        r = _ran_tool(['cargo', 'check', '--message-format', 'json'], label="cargo", cwd=cwd)
        if r is not None:
            diagnostics.extend(r)

    elif ext == '.json':
        r = _ran_tool([sys.executable, '-c',
                       'import json,sys;json.load(open(sys.argv[1]))', p],
                      label="json", cwd=cwd)
        if r is not None:
            diagnostics.extend(r)

    elif ext in ('.yaml', '.yml'):
        r = _ran_tool([sys.executable, '-c',
                       'import yaml,sys;yaml.safe_load(open(sys.argv[1]))', p],
                      label="yaml", cwd=cwd)
        if r is not None:
            diagnostics.extend(r)

    else:
        return {"info": f"No diagnostics for {ext}"}

    if not ran:
        return {"ok": None, "error": "no_linter",
                "message": f"No linter available for {ext} on this machine, so "
                           f"NOTHING was checked. This is not a clean result.",
                "hint": {".py": "pip install ruff pyright",
                         ".go": "go vet ships with Go; staticcheck: "
                                "go install honnef.co/go/tools/cmd/staticcheck@latest"
                         }.get(ext, ""),
                "path": p, "tools_used": []}
    ok = not any(d.get("level") in ("error", "Error") for d in diagnostics)
    return {"ok": ok, "diagnostics": diagnostics[:50], "path": p,
            "tools_used": sorted(set(ran))}


_REF_FILE_PATTERNS = {
    '.py': '*.py', '.go': '*.go', '.js': '*.js', '.ts': '*.ts',
    '.jsx': '*.jsx', '.tsx': '*.tsx', '.rs': '*.rs', '.java': '*.java',
    '.rb': '*.rb', '.php': '*.php', '.c': '*.[ch]', '.cpp': '*.[ch]pp',
}


def _lsp_positions(text, symbol):
    out, decl = [], []
    pat = re.compile(rf"\b{re.escape(symbol)}\b")
    for ln, line in enumerate(text.splitlines()):
        for m in pat.finditer(line):
            spot = (ln, m.start())
            head = line[:m.start()].strip()
            if head.endswith(("def", "class", "func", "type", "struct",
                              "fn", "const", "var", "let")):
                decl.append(spot)
            else:
                out.append(spot)
    return decl + out


_OUTLINE_PAT = {
    ".py": r"^\s*(?:async\s+)?(def|class)\s+([A-Za-z_]\w*)",
    ".go": r"^\s*(func|type)\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)",
    ".c": r"^\s*[A-Za-z_][\w \*]*?\b(\w+)\s*\([^;]*\)\s*\{",
    ".h": r"^\s*[A-Za-z_][\w \*]*?\b(\w+)\s*\([^;]*\)\s*[;{]",
    ".js": r"^\s*(?:export\s+)?(function|class)\s+([A-Za-z_$][\w$]*)",
    ".ts": r"^\s*(?:export\s+)?(function|class|interface|type)\s+([A-Za-z_$][\w$]*)",
    ".rs": r"^\s*(?:pub\s+)?(fn|struct|enum|trait|impl)\s+([A-Za-z_]\w*)",
    ".sh": r"^\s*(?:function\s+)?([A-Za-z_]\w*)\s*\(\)",
}
_OUTLINE_PAT[".cpp"] = _OUTLINE_PAT[".cc"] = _OUTLINE_PAT[".c"]
_OUTLINE_PAT[".hpp"] = _OUTLINE_PAT[".h"]
_OUTLINE_PAT[".jsx"] = _OUTLINE_PAT[".js"]
_OUTLINE_PAT[".tsx"] = _OUTLINE_PAT[".ts"]


_OUTLINE_CACHE = OrderedDict()


def _outline_store(key, result):
    _OUTLINE_CACHE[key] = dict(result)
    _OUTLINE_CACHE.move_to_end(key)
    while len(_OUTLINE_CACHE) > 64:
        _OUTLINE_CACHE.popitem(last=False)
    return result


def tool_code_outline(path, content=None):
    p = os.path.expanduser(path)
    if os.path.isdir(p):
        return {"error": f"'{p}' is a DIRECTORY and this outlines one "
                         f"file — code_index lists it, code_symbols "
                         f"maps its declarations."}
    if content is None:
        try:
            content = open(p, encoding="utf-8", errors="replace").read()
        except Exception as e:
            return {"error": str(e)}
    _ck = (p, hashlib.sha1(content.encode("utf-8",
                                          "replace")).hexdigest())
    _hit = _OUTLINE_CACHE.get(_ck)
    if _hit is not None and _hit.get("source") == "lsp":
        _OUTLINE_CACHE.move_to_end(_ck)
        return dict(_hit)
    try:
        import hoplita_lsp as _l
        lang = _l.language_of(p)
        root = _git_root(p) or os.path.dirname(p) or "."
        srv, why = _l.POOL.get(root, lang, start_timeout=25) if lang \
            else (None, "unsupported file type")
    except Exception as e:
        srv, why = None, str(e)
    if srv is not None:
        try:
            srv.open_file(p, content)
            syms = srv.document_symbols(p)
            if syms:
                for x in syms:
                    x["kind"] = _l.SYMBOL_KIND.get(x["kind"], str(x["kind"]))
                return _outline_store(_ck,
                                      {"source": "lsp", "server": srv.cmd[0],
                                       "symbols": syms, "total": len(syms)})
        except Exception:
            pass
    ext = os.path.splitext(p)[1].lower()
    pat = _OUTLINE_PAT.get(ext)
    if not pat:
        return {"source": "none", "symbols": [], "why": why,
                "note": f"no outline for {ext} without a language server"}
    rx = re.compile(pat)
    syms = []
    for i, line in enumerate(content.splitlines()):
        m = rx.match(line)
        if m:
            g = m.groups()
            kind, name = (g[0], g[1]) if len(g) > 1 else ("function", g[0])
            syms.append({"name": name, "kind": kind, "depth": 0,
                         "line": i + 1, "detail": ""})
    return {"source": "text scan", "symbols": syms, "total": len(syms),
            "why": why,
            "caveat": "A regex scan: no nesting, and it cannot see anything "
                      "declared at runtime. Install a language server for "
                      "the real outline."}


_DIAG_LINE = re.compile(
    r"^(?P<file>[^:\n]+):(?P<line>\d+)(?::(?P<col>\d+))?:\s*"
    r"(?:(?P<sev>error|warning|note|fatal error)[:,]?\s*)?(?P<msg>.+)$")


def _parse_tool_lines(text, source, only_file=None):
    out = []
    for ln in (text or "").splitlines():
        m = _DIAG_LINE.match(ln.strip())
        if not m:
            continue
        f = m.group("file")
        if only_file and os.path.basename(f) != only_file \
                and f != "<standard input>":
            continue
        line = int(m.group("line"))
        col = int(m.group("col") or 1)
        sev = (m.group("sev") or "error").split()[0]
        out.append({"line": line, "col": col, "end_line": line, "end_col": col,
                    "severity": "warning" if sev in ("warning", "note")
                                else "error",
                    "message": m.group("msg").strip(), "source": source})
    return out


def _diagnostics_fallback(path, lang, content, why):
    if content is None:
        try:
            content = open(path, encoding="utf-8",
                           errors="replace").read()
        except Exception as e:
            return {"available": False, "why": str(e), "diagnostics": []}
    try:
        disk = open(path, encoding="utf-8", errors="replace").read()
    except Exception:
        disk = None
    same = (disk is not None and content == disk)
    cwd = os.path.dirname(path) or "."
    base = os.path.basename(path)
    diags, used = [], []

    def _run(cmd, source, stdin=None, only_file=None):
        try:
            r = subprocess.run(cmd, input=stdin, capture_output=True,
                               text=True, timeout=30, cwd=cwd,
                               **__import__("hoplita_paths").no_console())
        except FileNotFoundError:
            return False
        except Exception:
            return False
        used.append(source)
        diags.extend(_parse_tool_lines(r.stderr + "\n" + r.stdout, source,
                                       only_file=only_file))
        return True

    if lang == "go":
        _run(["gofmt", "-e"], "gofmt", stdin=content)
        if same:
            _run(["go", "vet", "./..."], "go vet", only_file=base)
    elif lang in ("c", "cpp"):
        cc = "g++" if lang == "cpp" else "gcc"
        if same:
            _run([cc, "-fsyntax-only", "-Wall", "-Wextra", path], cc,
                 only_file=base)
    if not used:
        return {"available": False, "why": why, "diagnostics": []}
    seen, unique = set(), []
    for d_ in diags:
        k = (d_["line"], d_["message"])
        if k not in seen:
            seen.add(k)
            unique.append(d_)
    diags = unique
    note = None if same else \
        "buffer differs from disk: only syntax checks ran"
    out = {"available": True, "server": "+".join(used), "fallback": True,
           "why": why, "diagnostics": diags[:200]}
    if note:
        out["note"] = note
    return out


def tool_code_diagnostics(path, content=None):
    try:
        import hoplita_lsp as _l
    except Exception as e:
        return {"error": f"LSP client unavailable: {e}"}
    p = os.path.expanduser(path)
    root = _git_root(p) or os.path.dirname(p) or "."
    lang = _l.language_of(p)
    srv, why = _l.POOL.get(root, lang, start_timeout=25) if lang \
        else (None, "unsupported file type")
    if srv is None:
        return _diagnostics_fallback(p, lang, content, why)
    if content is None:
        try:
            content = open(p, encoding="utf-8", errors="replace").read()
        except Exception as e:
            return {"error": str(e)}
    uri = _l.path_to_uri(p)
    before = srv.diagnostics.get(uri)
    srv.open_file(p, content)
    deadline = time.time() + 2.0
    while time.time() < deadline:
        got = srv.diagnostics.get(uri)
        if got is not None and got is not before:
            break
        time.sleep(0.05)
    got = srv.diagnostics.get(uri)
    if got is None:
        return {"available": True, "server": srv.cmd[0], "diagnostics": [],
                "note": "the server has not published diagnostics yet"}
    return {"available": True, "server": srv.cmd[0], "diagnostics": [
        {"line": d["range"]["start"]["line"] + 1,
         "col": d["range"]["start"]["character"] + 1,
         "end_line": d["range"]["end"]["line"] + 1,
         "end_col": d["range"]["end"]["character"] + 1,
         "severity": {1: "error", 2: "warning", 3: "info",
                      4: "hint"}.get(d.get("severity", 2), "warning"),
         "message": d.get("message", ""), "source": d.get("source", "")}
        for d in got]}


def tool_code_lsp_status(path=None):
    try:
        import hoplita_lsp as _l
    except Exception as e:
        return {"error": f"LSP client unavailable: {e}"}
    root = _git_root(path or os.getcwd()) or os.path.abspath(
        os.path.expanduser(path or os.getcwd()))
    langs = {}
    for ext, lang in _l.EXT_LANG.items():
        cmd = _l.server_command(lang)
        langs.setdefault(lang, cmd[0] if cmd else None)
    return {"root": root, "running": _l.POOL.running(),
            "available": {k: v for k, v in langs.items() if v},
            "missing": sorted(k for k, v in langs.items() if not v)}


def tool_code_definition(path, symbol, project_path=None):
    try:
        import hoplita_lsp as _l
    except Exception as e:
        return {"error": f"LSP client unavailable: {e}"}
    p = os.path.expanduser(path)
    root = os.path.expanduser(project_path or "") or _git_root(p) or \
        os.path.dirname(p) or "."
    lang = _l.language_of(p)
    srv, why = _l.POOL.get(root, lang, start_timeout=25)
    if srv is None:
        return {"error": why, "hint": "code_references does a text search "
                                      "without a language server."}
    try:
        text = open(p, encoding="utf-8", errors="replace").read()
    except Exception as e:
        return {"error": str(e)}
    srv.open_file(p, text)
    for ln, col in _lsp_positions(text, symbol):
        res = srv.definition(p, ln, col)
        if res:
            items = res if isinstance(res, list) else [res]
            return {"symbol": symbol, "source": "lsp", "server": srv.cmd[0],
                    "definitions": [
                        {"file": os.path.relpath(_l.uri_to_path(r["uri"]), root),
                         "line": r["range"]["start"]["line"] + 1}
                        for r in items if r.get("uri")]}
    return {"symbol": symbol, "source": "lsp", "definitions": [],
            "note": "the server found no definition for that name here"}


def tool_code_references(path, symbol, project_path=None):
    p = os.path.expanduser(path)
    proj = os.path.expanduser(project_path or "") or _git_root(p) or \
        os.path.dirname(p) or "."
    try:
        import hoplita_lsp as _l
        lang = _l.language_of(p)
        srv, why = (_l.POOL.get(proj, lang, start_timeout=25) if lang
                    else (None, "unsupported file type"))
    except Exception as e:
        srv, why = None, f"LSP client unavailable: {e}"
    if srv is not None:
        try:
            text = open(p, encoding="utf-8", errors="replace").read()
            srv.open_file(p, text)
            for ln, col in _lsp_positions(text, symbol):
                res = srv.references(p, ln, col)
                if res:
                    return {"symbol": symbol, "source": "lsp",
                            "server": srv.cmd[0], "authoritative": True,
                            "references": [
                                {"file": os.path.relpath(
                                    _l.uri_to_path(r["uri"]), proj),
                                 "line": r["range"]["start"]["line"] + 1}
                                for r in res if r.get("uri")],
                            "total": len(res)}
        except Exception:
            pass
    ext = os.path.splitext(p)[1].lower()
    file_pat = _REF_FILE_PATTERNS.get(ext, '*')
    refs, _cur = [], None
    for _ in range(50):
        _r = tool_code_search(proj, symbol, file_pattern=file_pat, per_scope=0, cursor=_cur)
        refs.extend(_r.get("results") or [])
        _cur = (_r.get("page") or {}).get("cursor")
        if not _cur:
            break

    def_patterns = {
        '.py': rf'^\s*(def|class|async def)\s+{re.escape(symbol)}\b',
        '.go': rf'^(func|type|var|const)\s+.*{re.escape(symbol)}\b',
        '.js': rf'(function|class|const|let|var)\s+{re.escape(symbol)}\b',
        '.ts': rf'(function|class|const|let|var|interface|type)\s+{re.escape(symbol)}\b',
        '.rs': rf'(fn|struct|enum|trait|impl|pub fn)\s+{re.escape(symbol)}\b',
    }
    def_pat = def_patterns.get(ext)
    definitions, usages = [], []
    for r in refs:
        if def_pat and re.search(def_pat, r.get("text", "")):
            definitions.append(r)
        else:
            usages.append(r)
    return {"symbol": symbol, "source": "text search", "authoritative": False,
            "why_not_lsp": why,
            "caveat": "A text search MISSES aliased imports and dynamic calls, "
                      "and MATCHES the same name in unrelated scopes. Read the "
                      "hits before acting on the count.",
            "definitions": definitions, "usages": usages,
            "total": len(refs),
            "files_affected": sorted({r.get("file", "") for r in refs})}


def tool_code_deps(path):
    p = os.path.expanduser(path)
    if os.path.isdir(p):
        return {"error": f"'{p}' is a DIRECTORY and this reads one file — "
                         f"code_index lists it, code_search searches it."}
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception as e:
        return {"error": str(e)}
    ext = os.path.splitext(p)[1].lower()
    imports, exports = [], []
    if ext == '.py':
        for m in re.finditer(r'^(?:from\s+(\S+)\s+)?import\s+(.+)', content, re.MULTILINE):
            imports.append(m.group(1) or m.group(2).split(',')[0].strip().split(' as ')[0])
        for m in re.finditer(r'^(?:def|class|async def)\s+(\w+)', content, re.MULTILINE):
            exports.append(m.group(1))
    elif ext == '.go':
        for block in re.finditer(r'^import\s*\(([^)]*)\)', content,
                                 re.MULTILINE | re.DOTALL):
            for m in re.finditer(r'"([^"]+)"', block.group(1)):
                imports.append(m.group(1))
        for m in re.finditer(r'^import\s+(?:\w+\s+)?"([^"]+)"', content,
                             re.MULTILINE):
            imports.append(m.group(1))
        for m in re.finditer(r'^func\s+(\w+)', content, re.MULTILINE):
            if m.group(1)[0].isupper():
                exports.append(m.group(1))
    elif ext in ('.js', '.ts', '.jsx', '.tsx'):
        for m in re.finditer(r'(?:import|require)\s*\(?["\']([^"\']+)["\']', content):
            imports.append(m.group(1))
        for m in re.finditer(r'export\s+(?:default\s+)?(?:function|class|const|let|var)\s+(\w+)', content):
            exports.append(m.group(1))
    elif ext == '.rs':
        for m in re.finditer(r'use\s+([\w:]+)', content):
            imports.append(m.group(1))
        for m in re.finditer(r'pub\s+(?:fn|struct|enum|trait)\s+(\w+)', content):
            exports.append(m.group(1))
    return {"file": p, "imports": imports[:50], "exports": exports[:50]}



def tool_call_api(url, method="GET", headers=None, body=None, auth_type=None,
                  auth_token=None, auth_key_name=None, auth_key_value=None,
                  query_params=None, timeout=30, save_response=None,
                  auth_from=None):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        h.update(headers)

    if auth_from:
        _k = cred_mgr.get_api_key(auth_from) if cred_mgr else None
        if not _k:
            _c = cred_mgr.get_credential_safe(auth_from) if cred_mgr else None
            return {"error": (f"'{auth_from}' is stored as kind "
                              f"'{_c.get('kind')}', not 'apikey'"
                              if _c else
                              f"no API key stored for '{auth_from}'. Save it in "
                              f"the credential manager as kind 'apikey', or "
                              f"pass auth_key_value directly."),
                    "auth_from": auth_from}
        auth_key_value = _k
        auth_token = _k
        auth_type = auth_type or "api_key_query"

    if auth_type == "bearer" and auth_token:
        h["Authorization"] = f"Bearer {auth_token}"
    elif auth_type == "basic" and auth_token:
        h["Authorization"] = f"Basic {base64.b64encode(auth_token.encode()).decode()}"
    elif auth_type == "api_key_header" and auth_key_name and auth_key_value:
        h[auth_key_name] = auth_key_value
    elif auth_type == "api_key_query" and auth_key_name and auth_key_value:
        query_params = query_params or {}
        query_params[auth_key_name] = auth_key_value

    if query_params:
        from urllib.parse import urlencode, urlparse, parse_qs, urlunparse
        parsed = urlparse(url)
        existing = parse_qs(parsed.query)
        existing.update({k: [v] for k, v in query_params.items()})
        new_query = urlencode({k: (v[0] if isinstance(v, list) else v) for k, v in existing.items()})
        url = urlunparse(parsed._replace(query=new_query))

    data = None
    json_body = None
    if body:
        if isinstance(body, dict):
            json_body = body
        elif isinstance(body, str):
            try:
                json_body = json.loads(body)
            except json.JSONDecodeError:
                data = body
                if "json" in h.get("Content-Type", ""):
                    h["Content-Type"] = "text/plain"

    try:
        r = requests.request(method.upper(), url, headers=h, json=json_body,
                             data=data, timeout=timeout, stream=bool(save_response))

        if save_response:
            ct = r.headers.get("content-type", "").lower()
            is_binary = any(ct.startswith(t) for t in
                            ("image/", "audio/", "video/", "application/octet",
                             "application/pdf", "application/zip"))
            if is_binary or r.headers.get("content-length", "0") != "0":
                out_path = os.path.expanduser(save_response)
                with open(out_path, "wb") as f:
                    for chunk in r.iter_content(8192):
                        f.write(chunk)
                return {"status": r.status_code, "saved": out_path,
                        "size": os.path.getsize(out_path), "content_type": ct}

        ct = r.headers.get("content-type", "")
        if "json" in ct:
            try:
                resp_data = r.json()
                resp_str = json.dumps(resp_data, ensure_ascii=False)
                if len(resp_str) > 10_000:
                    return {"status": r.status_code, "data": resp_data,
                            "truncated": True, "note": "Response > 10KB"}
                return {"status": r.status_code, "data": resp_data}
            except ValueError:
                pass
        _ctl = ct.lower()
        if (any(_ctl.startswith(x) for x in ("image/", "audio/", "video/", "font/",
                                              "application/octet", "application/pdf",
                                              "application/zip"))
                or b"\x00" in r.content[:4096]):
            return {"status": r.status_code, "content_type": ct,
                    "size": len(r.content), "binary": True,
                    "note": "binary body, not shown: pass save_response with a "
                            "path to write it to a file"}
        return {"status": r.status_code, "body": r.text[:5000], "content_type": ct}

    except requests.exceptions.Timeout:
        return {"error": f"Timeout ({timeout}s)", "url": url}
    except Exception as e:
        return {"error": str(e), "url": url}



_PDF_FONT_CANDIDATES = {
    "Linux": [
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
        ("/usr/share/fonts/dejavu/DejaVuSans.ttf",
         "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/dejavu/DejaVuSansMono.ttf"),
        ("/usr/share/fonts/TTF/DejaVuSans.ttf",
         "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/TTF/DejaVuSansMono.ttf"),
        ("/usr/share/fonts/liberation-sans/LiberationSans-Regular.ttf",
         "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
         "/usr/share/fonts/liberation-mono/LiberationMono-Regular.ttf"),
        ("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
         "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"),
        ("/usr/share/fonts/noto/NotoSans-Regular.ttf",
         "/usr/share/fonts/noto/NotoSans-Bold.ttf",
         "/usr/share/fonts/noto/NotoSansMono-Regular.ttf"),
    ],
    "Darwin": [
        ("/Library/Fonts/Arial Unicode.ttf",
         "/Library/Fonts/Arial Unicode.ttf",
         "/System/Library/Fonts/Menlo.ttc"),
        ("/System/Library/Fonts/Supplemental/Arial.ttf",
         "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
         "/System/Library/Fonts/Menlo.ttc"),
    ],
    "Windows": [
        ("C:\\Windows\\Fonts\\arial.ttf",
         "C:\\Windows\\Fonts\\arialbd.ttf",
         "C:\\Windows\\Fonts\\consola.ttf"),
        ("C:\\Windows\\Fonts\\tahoma.ttf",
         "C:\\Windows\\Fonts\\tahomabd.ttf",
         "C:\\Windows\\Fonts\\consola.ttf"),
        ("C:\\Windows\\Fonts\\calibri.ttf",
         "C:\\Windows\\Fonts\\calibrib.ttf",
         "C:\\Windows\\Fonts\\consola.ttf"),
    ],
}

_PDF_EMOJI_REPLACEMENTS = {
    "✅": "[OK]", "❌": "[X]", "✗": "[X]",
    "⚠️": "[!]", "🔔": "[!]", "🚨": "[!!]",
    "🔴": "[H]", "🟡": "[M]", "🟢": "[L]", "🔵": "[N]",
    "🟠": "[M]", "⚪": "[ ]", "🟣": "[*]",
    "📋": "[#]", "📝": "[N]", "📅": "[D]", "📂": "[F]",
    "🌐": "[W]", "🔐": "[S]", "⏰": "[T]", "🛡": "[*]", "🛡️": "[*]",
    "🎯": "[*]", "💡": "[i]", "📊": "[#]", "📈": "[^]", "📉": "[v]",
    "🚀": "[!]", "⭐": "[*]", "🔥": "[!]", "💪": "[!]", "👍": "[+]", "👎": "[-]",
    "🤖": "[AI]", "💻": "[PC]", "📱": "[m]", "🖥": "[PC]",
}

_PDF_LATIN1_REPLACEMENTS = {
    "•": "-", "·": "-", "–": "-", "—": "-", "…": "...",
    "“": '"', "”": '"', "‘": "'", "’": "'",
    "✓": "[OK]", "⚠": "[!]",
    "→": "->", "←": "<-", "↑": "^", "↓": "v",
}


def _find_pdf_font():
    for paths in _PDF_FONT_CANDIDATES.get(platform.system(), []):
        if all(os.path.exists(p) for p in paths):
            return paths
    return None


def _strip_unrenderable(text, allow_unicode):
    out = text
    for src, dst in _PDF_EMOJI_REPLACEMENTS.items():
        out = out.replace(src, dst)
    if not allow_unicode:
        for src, dst in _PDF_LATIN1_REPLACEMENTS.items():
            out = out.replace(src, dst)
        out = "".join(c if ord(c) < 256 else "?" for c in out)
    else:
        out = "".join(c if ord(c) < 0x2600 or 0x2600 <= ord(c) < 0x2700 else "?" for c in out)
    return out


_PDF_CSS = """
:root { color: #1a1f26; }
* { box-sizing: border-box; }
body { font: 10.5pt/1.5 -apple-system, 'Segoe UI', Roboto, 'Noto Sans',
       'DejaVu Sans', sans-serif; margin: 0; }
main { max-width: 100%; }
h1 { font-size: 19pt; line-height: 1.25; margin: 0 0 10pt;
     padding-bottom: 6pt; border-bottom: 2px solid #1a1f26; }
h2 { font-size: 14pt; margin: 16pt 0 6pt; padding-bottom: 3pt;
     border-bottom: 1px solid #cfd6dd; page-break-after: avoid; }
h3 { font-size: 11.5pt; margin: 12pt 0 4pt; page-break-after: avoid; }
p { margin: 5pt 0; }
ul, ol { margin: 5pt 0; padding-left: 18pt; }
li { margin: 2.5pt 0; }
strong { color: #10141a; }
a { color: #1652a0; text-decoration: none; word-break: break-all; }
blockquote { margin: 6pt 0; padding: 4pt 10pt; border-left: 3px solid
             #9aa5b1; color: #3d4650; background: #f4f6f8; }
code { font: 8.5pt/1.4 'DejaVu Sans Mono', Menlo, Consolas, monospace;
       background: #f0f2f5; border: 1px solid #dde2e8; border-radius: 3px;
       padding: 0 3px; }
pre { background: #f6f8fa; border: 1px solid #dde2e8; border-radius: 4px;
      padding: 8pt; overflow-x: hidden; white-space: pre-wrap;
      word-wrap: break-word; page-break-inside: avoid; }
pre code { background: none; border: none; padding: 0; }
hr { border: none; border-top: 1px solid #cfd6dd; margin: 12pt 0; }
table { border-collapse: collapse; width: 100%; margin: 8pt 0;
        font-size: 9pt; page-break-inside: auto; }
th { background: #eef1f5; text-align: left; font-weight: 600; }
th, td { border: 1px solid #c7cfd8; padding: 4.5pt 6pt; vertical-align: top;
         word-wrap: break-word; overflow-wrap: anywhere; }
tbody tr:nth-child(even) { background: #f7f9fb; }
tr { page-break-inside: avoid; }
img { max-width: 100%; }
"""


def _generate_pdf_chromium(content, title, output_path):
    import html as _html
    body = content
    if not re.search(r"<\w+[^>]*>", content[:400]):
        import markdown as _md
        body = _md.markdown(content, extensions=["tables", "fenced_code",
                                                 "sane_lists"])
        if not content.lstrip().startswith("#") and title:
            body = f"<h1>{_html.escape(title)}</h1>\n" + body
    import hoplita_hands as _hands
    body = _hands.inline_local_images(body)
    page_html = (f"<!doctype html><html><head><meta charset='utf-8'>"
                 f"<title>{_html.escape(title or 'Document')}</title>"
                 f"<style>{_PDF_CSS}</style></head><body><main>{body}"
                 f"</main></body></html>")

    async def _run():
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            br = await pw.chromium.launch(headless=True)
            try:
                page = await br.new_page()
                await page.set_content(page_html, wait_until="load")
                await page.pdf(path=output_path, format="A4",
                               print_background=True,
                               margin={"top": "16mm", "bottom": "16mm",
                                       "left": "14mm", "right": "14mm"})
            finally:
                await br.close()
    try:
        asyncio.run(_run())
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(_run())
        finally:
            loop.close()
    pages = None
    try:
        r = subprocess.run(["pdfinfo", output_path], capture_output=True,
                           **__import__("hoplita_paths").no_console(),
                           text=True, timeout=10)
        m = re.search(r"Pages:\s+(\d+)", r.stdout)
        pages = int(m.group(1)) if m else None
    except Exception:
        pass
    return {"path": output_path, "pages": pages,
            "size": os.path.getsize(output_path), "engine": "chromium"}


def tool_generate_pdf(content, title="Document", output_path=None):
    if not output_path:
        safe = re.sub(r"[^\w\-]+", "_", title).strip("_") or "Document"
        output_path = os.path.join(_default_out_dir(), f"{safe}.pdf")
    output_path = os.path.expanduser(output_path)
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    try:
        return _generate_pdf_chromium(content, title, output_path)
    except Exception as e:
        print(f"[PDF] chromium engine failed ({e}) → fpdf2 fallback")
        return _generate_pdf_legacy(content, title, output_path)


def _generate_pdf_legacy(content, title="Document", output_path=None):
    try:
        from fpdf import FPDF
    except ImportError:
        return {"error": "fpdf2 no instalado. pip install fpdf2"}

    if not output_path:
        safe = re.sub(r"[^\w\-]+", "_", title).strip("_") or "Document"
        output_path = os.path.join(_default_out_dir(), f"{safe}.pdf")
    output_path = os.path.expanduser(output_path)

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_page()

    fonts = _find_pdf_font()
    unicode_ok = False
    if fonts:
        try:
            regular, bold, mono = fonts
            pdf.add_font("Body", "", regular)
            pdf.add_font("Body", "B", bold)
            pdf.add_font("Mono", "", mono)
            body_font, mono_font = "Body", "Mono"
            unicode_ok = True
        except Exception as e:
            print(f"[PDF] add_font failed ({e}); fallback to Helvetica with sanitizing")

    if not unicode_ok:
        if not fonts:
            print("[PDF] No Unicode font found; using Helvetica (sanitizing content)")
        body_font, mono_font = "Helvetica", "Courier"

    content = _strip_unrenderable(content, allow_unicode=unicode_ok)
    title = _strip_unrenderable(title, allow_unicode=unicode_ok)
    bullet = "• " if unicode_ok else "- "

    pdf.set_font(body_font, "B", 18)
    pdf.multi_cell(0, 12, title, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(4)
    pdf.set_font(body_font, "", 11)

    in_code = False
    for line in content.split("\n"):
        if line.strip().startswith("```"):
            in_code = not in_code
            if in_code:
                pdf.set_font(mono_font, "", 9)
                pdf.set_fill_color(240, 240, 240)
            else:
                pdf.set_font(body_font, "", 11)
            continue
        if in_code:
            pdf.multi_cell(0, 5, "  " + line, fill=True,
                           new_x="LMARGIN", new_y="NEXT")
            continue
        s = line.strip()
        if s.startswith("# "):
            pdf.ln(4); pdf.set_font(body_font, "B", 16)
            pdf.multi_cell(0, 10, s[2:], new_x="LMARGIN", new_y="NEXT")
            pdf.set_font(body_font, "", 11)
        elif s.startswith("## "):
            pdf.ln(3); pdf.set_font(body_font, "B", 14)
            pdf.multi_cell(0, 9, s[3:], new_x="LMARGIN", new_y="NEXT")
            pdf.set_font(body_font, "", 11)
        elif s.startswith("### "):
            pdf.ln(2); pdf.set_font(body_font, "B", 12)
            pdf.multi_cell(0, 8, s[4:], new_x="LMARGIN", new_y="NEXT")
            pdf.set_font(body_font, "", 11)
        elif s.startswith("- ") or s.startswith("* "):
            pdf.multi_cell(0, 6, "    " + bullet + s[2:],
                           new_x="LMARGIN", new_y="NEXT")
        elif s and s[0].isdigit() and len(s) > 1 and s[1] == ".":
            pdf.multi_cell(0, 6, "    " + s, new_x="LMARGIN", new_y="NEXT")
        elif s in ("---", "***"):
            pdf.ln(2)
            pdf.line(pdf.get_x(), pdf.get_y(), pdf.get_x() + 170, pdf.get_y())
            pdf.ln(4)
        elif not s:
            pdf.ln(4)
        else:
            pdf.multi_cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")

    try:
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        pdf.output(output_path)
    except Exception as e:
        return {"error": f"Could not write PDF: {e}"}

    return {"path": output_path, "pages": pdf.page_no(),
            "size": os.path.getsize(output_path),
            "font": "unicode" if unicode_ok else "latin1-fallback"}


_FOLDER_DEFAULT_EXTS = {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.pdf', '.txt', '.md', '.csv',
                        '.docx', '.xlsx', '.pptx'}
_FOLDER_IMG_MIMES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
                     '.gif': 'image/gif', '.webp': 'image/webp'}


def tool_read_folder(path, extensions=None):
    p = os.path.expanduser(path)
    if not os.path.isdir(p):
        return {"error": f"Not a directory: {p}"}
    allowed = ({e if e.startswith('.') else f'.{e}' for e in extensions}
               if extensions else _FOLDER_DEFAULT_EXTS)
    files = []
    for fn in sorted(os.listdir(p)):
        ext = os.path.splitext(fn)[1].lower()
        if ext not in allowed:
            continue
        fp = os.path.join(p, fn)
        if not os.path.isfile(fp):
            continue
        size = os.path.getsize(fp)
        if size > 20 * 1024 * 1024:
            files.append({"name": fn, "type": "skipped", "reason": "too large"})
            continue
        entry = {"name": fn, "size": size}
        if ext in _FOLDER_IMG_MIMES:
            entry["type"] = "image"
            entry["mime"] = _FOLDER_IMG_MIMES[ext]
            entry["path"] = fp
        elif ext == '.pdf':
            import hoplita_pdf
            _txt, _err = hoplita_pdf.plain_text(fp, 10_000)
            entry["content"] = _txt if not _err else f"(could not read the text: {_err})"
            entry["type"] = "pdf"
        elif ext in _hoplita_office().OFFICE_EXTS:
            entry["content"] = _hoplita_office().plain_text(fp, 10_000)
            entry["type"] = "office"
        else:
            try:
                with open(fp, 'r', encoding='utf-8', errors='replace') as f:
                    entry["content"] = f.read()[:10_000]
            except Exception:
                entry["content"] = "(error leyendo)"
            entry["type"] = "text"
        files.append(entry)
        if len(files) >= 50:
            break
    out = {"folder": p, "total": len(files), "files": files}
    if any(f.get("type") == "image" for f in files):
        out["images"] = ("Pictures are listed, not attached: look at the ones "
                         "you need with see_image(path).")
    return out



TOOLS: dict = {}
TOOL_PARAMS: dict = {}


def _chat_now_iso():
    import datetime as _d
    return _d.datetime.now().isoformat()


def _chat_sessions_rows():
    sql = _get_sql()
    return (sql.load("chat_sessions") if sql is not None else [])


def _said_text(m):
    if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
        return ""
    try:
        import fed_agent
        return (fed_agent.user_said(m) or "")[:20000]
    except Exception:
        c = m.get("content")
        return c.strip()[:20000] if isinstance(c, str) else ""


def tool_chat_session_save(args):
    sql = _get_sql()
    if sql is None:
        return {"error": "SQL store unavailable"}
    sess = dict(args.get("session") or {})
    import uuid as _u
    sid = sess.get("uuid") or sess.get("id") or _u.uuid4().hex
    prev = next((r for r in _chat_sessions_rows() if r.get("uuid") == sid), None)
    sess["uuid"] = sid
    sess.pop("deleted", None)
    if "starred" not in sess and prev is not None:
        sess["starred"] = bool(prev.get("starred"))
        if prev.get("starred_at"):
            sess["starred_at"] = prev["starred_at"]
    try:
        import hoplita_device as _hd
        sess["writer_device"] = _hd.device_id()
    except Exception:
        pass
    sess["rev"] = int((prev or {}).get("rev", 0)) + 1
    sess.setdefault("created_at", (prev or {}).get("created_at") or _chat_now_iso())
    sess["updated_at"] = _chat_now_iso()
    _key = str(sess.get("sync_id") or "").strip() or sid
    _known = {}
    try:
        if getattr(sql, "fts", False):
            _known = sql.said_in(_key)
            if _key != sid:
                for _k, _v in sql.said_in(sid).items():
                    _known.setdefault(_k, _v)
    except Exception as _e:
        print(f"[LOG] session save: {_e}", file=sys.stderr)
    _prev_had, _prev_ts = set(), {}
    for _m in ((prev or {}).get("history") or []):
        if isinstance(_m, dict):
            _pk = (_m.get("role"), _said_text(_m))
            _prev_had.add(_pk)
            if _m.get("ts"):
                _prev_ts.setdefault(_pk, _m["ts"])
    for _m in (sess.get("history") or []):
        if not isinstance(_m, dict) or _m.get("ts"):
            continue
        _pk = (_m.get("role"), _said_text(_m))
        if not _pk[1]:
            continue
        _ts = _prev_ts.get(_pk) or (_known.get(_pk) if _pk[1] else None)
        if not _ts and _pk not in _prev_had:
            _ts = sess["updated_at"]
        if _ts:
            _m["ts"] = _ts
    sql.upsert("chat_sessions", sid, sess)
    try:
        if getattr(sql, "fts", False):
            for _m in (sess.get("history") or []):
                if not isinstance(_m, dict):
                    continue
                _r, _w = _m.get("role", ""), _said_text(_m)
                if _r in sql.SAID_ROLES and _w and (_r, _w) not in _known:
                    _known[(_r, _w)] = _m.get("ts") or ""
                    sql.log_message(_key, _r, _w,
                                    ts=_m.get("ts") or (prev or {}).get("updated_at")
                                    or sess["updated_at"])
    except Exception as _e:
        print(f"[LOG] session save: {_e}", file=sys.stderr)
    try:
        _pin = sess.get("pinned_device") or {}
        if (isinstance(_pin, dict) and sess.get("sync_id")
                and _pin.get("id") == sess.get("writer_device")):
            import fed_session as _fs
            _fs.mirror_live(sess["sync_id"], {"event": "tab_saved", "uuid": sid,
                                              "sync_id": sess["sync_id"]})
    except Exception:
        pass
    return {"ok": True, "uuid": sid, "rev": sess["rev"]}


def tool_chat_session_list(args):
    out = []
    _review_state = {}
    try:
        import hoplita_review as _hr
        if _hr._cfg.get("sql"):
            for _it in sorted(_hr.items(), key=lambda x: x.get("created", "")):
                if _it.get("kind") == "conversation" and _it.get("session"):
                    _review_state[_it["session"]] = _it.get("state", "")
    except Exception:
        pass
    for r in _chat_sessions_rows():
        if r.get("deleted"):
            continue
        out.append({"uuid": r.get("uuid"), "title": r.get("title", ""),
                    "model": r.get("model", ""),
                    "created_at": r.get("created_at", ""),
                    "updated_at": r.get("updated_at", ""),
                    "pinned_device": r.get("pinned_device") or None,
                    "sync_id": r.get("sync_id") or "",
                    "starred": bool(r.get("starred")),
                    "review": _review_state.get(r.get("uuid"), ""),
                    "n": len(r.get("history") or [])})
    out.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    out.sort(key=lambda x: not x.get("starred"))
    return {"sessions": out}


def tool_chat_session_star(args):
    sql = _get_sql()
    if sql is None:
        return {"error": "SQL store unavailable"}
    sid = str(args.get("uuid") or "").strip()
    on = args.get("starred", True)
    if isinstance(on, str):
        on = on.strip().lower() in ("1", "true", "yes", "on")
    on = bool(on)
    row = next((r for r in _chat_sessions_rows()
                if r.get("uuid") == sid and not r.get("deleted")), None)
    if row is None:
        return {"error": f"no saved session {sid!r}"}
    row = dict(row)
    row["starred"] = on
    row["starred_at"] = _chat_now_iso() if on else ""
    row["rev"] = int(row.get("rev", 0)) + 1
    sql.upsert("chat_sessions", sid, row)
    return {"ok": True, "uuid": sid, "starred": on, "rev": row["rev"]}


def tool_chat_session_load(args):
    sid = args.get("uuid")
    for r in _chat_sessions_rows():
        if r.get("uuid") == sid and not r.get("deleted"):
            out = dict(r)
            hist = out.get("history") or []
            _head = next((str(m.get("content", "")) for m in hist[:1]
                          if m.get("role") == "system"
                          and str(m.get("content", "")).lstrip()
                          .startswith(_SUMMARY_MARK)), "")
            if _head:
                _since, _n = _summary_head_parse(_head)
                out["context_since"] = _since
                out["compacted_n"] = _n
                out["fresh_n"] = max(0, len(hist) - 1)
            return {"session": out}
    return {"error": "session not found"}


def tool_chat_session_delete(args):
    sql = _get_sql()
    if sql is None:
        return {"error": "SQL store unavailable"}
    sid = args.get("uuid")
    prev = next((r for r in _chat_sessions_rows() if r.get("uuid") == sid), None)
    return _chat_session_drop(sql, sid, prev, args.get("conv_ids"))


def _chat_session_drop(sql, sid, prev, conv_ids=(), rows=None):
    _sync = (prev or {}).get("sync_id") or ""
    if _sync and any(r.get("sync_id") == _sync and r.get("uuid") != sid
                     and not r.get("deleted")
                     for r in (rows if rows is not None else _chat_sessions_rows())):
        _sync = ""
    _ids = [i for i in ([sid, _sync] + list(conv_ids or [])) if i]
    if prev is not None:
        prev = {"uuid": sid,
                "deleted": True,
                "rev": int((prev or {}).get("rev", 0)) + 1,
                "editor": (prev or {}).get("editor", ""),
                "local_only": bool((prev or {}).get("local_only", False)),
                "updated_at": _chat_now_iso()}
        sql.upsert("chat_sessions", sid, prev)
    _wm = wm_forget(_ids)
    _msgs = 0
    for _sid in _ids:
        try:
            _msgs += sql.forget_messages(session=_sid)
        except Exception as e:
            print(f"[SESSION] could not purge the log of {_sid}: {e}")
    return {"ok": True, "working_memory_dropped": _wm,
            "messages_purged": _msgs}


def tool_chat_session_prune(args):
    sql = _get_sql()
    if sql is None:
        return {"error": "SQL store unavailable"}
    lo = str(args.get("from") or "").strip()[:10]
    hi = str(args.get("to") or "").strip()[:10]
    for d in (lo, hi):
        if d and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            return {"error": f"dates are YYYY-MM-DD, got {d!r}"}
    if not lo and not hi:
        return {"error": "give 'from', 'to' or both: a range with no ends "
                         "is every conversation"}
    keep = set(args.get("keep") or [])
    hit, rows = [], _chat_sessions_rows()
    for r in rows:
        day = str(r.get("updated_at") or r.get("created_at") or "")[:10]
        if (r.get("deleted") or r.get("uuid") in keep or r.get("starred")
                or not day or (lo and day < lo) or (hi and day > hi)):
            continue
        hit.append(r)
    out = {"sessions": [r.get("uuid") for r in hit], "n": len(hit),
           "messages": sum(len(r.get("history") or []) for r in hit)}
    if args.get("dry_run"):
        return out
    out["messages_purged"] = 0
    for r in hit:
        res = _chat_session_drop(sql, r.get("uuid"), r, rows=[
            x for x in rows if x not in hit])
        out["messages_purged"] += res.get("messages_purged", 0)
    out["ok"] = True
    return out



def _session_resolve(ref):
    ref = (ref or "").strip()
    if not ref:
        return None, "empty session reference"
    rows = [r for r in _chat_sessions_rows() if not r.get("deleted")]
    if not rows:
        return None, "no saved sessions"
    for r in rows:
        if r.get("uuid") == ref:
            return r, ""
    low = ref.lower()
    exact = [r for r in rows if (r.get("title") or "").strip().lower() == low]
    if len(exact) == 1:
        return exact[0], ""
    cands = exact or [r for r in rows if low in (r.get("title") or "").lower()]
    if not cands:
        return None, (f"no session named {ref!r}. Saved: "
                      + ", ".join(repr(r.get("title", "")) for r in rows[:12]))
    if len(cands) > 1:
        return None, (f"{ref!r} matches {len(cands)} sessions: "
                      + ", ".join(f"{r.get('title','')!r} ({r.get('uuid','')[:8]})"
                                  for r in cands[:8])
                      + ". Use the uuid.")
    return cands[0], ""


_SESSION_BRIEF_SYS = (
    "You are summarising a saved conversation so a scheduled task can inherit "
    "its context later. Reply ONLY with JSON:\n"
    '{"topic": "...", "situation": "...", "positions": ["..."], '
    '"watch_for": ["..."], "open_questions": ["..."]}\n'
    "situation: what was going on and WHY it mattered. positions: what the "
    "user concluded, decided or believed — their view, not yours. watch_for: "
    "what would change that view. Be concrete and short: names, figures, "
    "dates. Do NOT invent anything that is not in the conversation; leave a "
    "list empty rather than filling it."
)


def _session_brief_text(brief):
    if not isinstance(brief, dict):
        return str(brief or "")
    out = []
    if brief.get("topic"):
        out.append(f"Topic: {brief['topic']}")
    if brief.get("situation"):
        out.append(f"Situation: {brief['situation']}")
    for key, label in (("positions", "What the user concluded"),
                       ("watch_for", "What would change that"),
                       ("open_questions", "Left open")):
        vals = [v for v in (brief.get(key) or []) if str(v).strip()]
        if vals:
            out.append(label + ":\n" + "\n".join(f"  - {v}" for v in vals))
    return "\n".join(out)


def _session_extractive_brief(history, keep=12):
    turns = [m for m in (history or [])
             if m.get("role") in ("user", "assistant") and m.get("content")]
    if not turns:
        return ""
    first_user = next((m for m in turns if m["role"] == "user"), None)
    tail = turns[-keep:]
    chunk = ([first_user] if first_user is not None and first_user not in tail
             else []) + tail
    lines = []
    for m in chunk:
        who = "User" if m["role"] == "user" else "HOPLITA"
        txt = re.sub(r"\s+", " ", str(m.get("content", "")))[:400]
        lines.append(f"{who}: {txt}")
    return "\n".join(lines)


def tool_session_brief(args):
    row, err = _session_resolve(args.get("session"))
    if err:
        return {"error": err}
    refresh = bool(args.get("refresh"))
    rev = int(row.get("rev", 0))
    cached = row.get("brief")
    if cached and not refresh and int(row.get("brief_rev", -1)) == rev:
        return {"uuid": row.get("uuid"), "title": row.get("title", ""),
                "dated": row.get("updated_at", ""), "source": row.get("brief_source", "?"),
                "brief": cached, "text": _session_brief_text(cached),
                "cached": True}
    history = row.get("history") or []
    if not history:
        return {"error": f"session {row.get('title','')!r} has no history"}
    convo = "\n".join(
        f"{'User' if m.get('role') == 'user' else 'HOPLITA'}: "
        + re.sub(r"\s+", " ", str(m.get("content", "")))[:1500]
        for m in history if m.get("role") in ("user", "assistant"))
    brief = _distill_json(_SESSION_BRIEF_SYS, convo[:24000])
    source = "llm"
    if not isinstance(brief, dict) or not any(brief.get(k) for k in
                                              ("topic", "situation", "positions")):
        brief = {"topic": row.get("title", ""),
                 "situation": _session_extractive_brief(history)}
        source = "excerpt"
    sql = _get_sql()
    if sql is not None:
        upd = dict(row)
        upd["brief"] = brief
        upd["brief_rev"] = rev
        upd["brief_source"] = source
        sql.upsert("chat_sessions", row.get("uuid"), upd)
    return {"uuid": row.get("uuid"), "title": row.get("title", ""),
            "dated": row.get("updated_at", ""), "source": source,
            "brief": brief, "text": _session_brief_text(brief),
            "cached": False, "turns": len(history)}


def tool_session_recall(args):
    row, err = _session_resolve(args.get("session"))
    if err:
        return {"error": err}
    q = (args.get("query") or "").strip().lower()
    k = max(1, min(int(args.get("k") or 5), 20))
    history = [m for m in (row.get("history") or [])
               if m.get("role") in ("user", "assistant")]
    if not q:
        hits = list(enumerate(history))[-k:]
    else:
        terms = [w for w in re.split(r"\W+", q) if len(w) > 2] or [q]
        scored = []
        for i, m in enumerate(history):
            txt = str(m.get("content", "")).lower()
            sc = sum(txt.count(w) for w in terms)
            if sc:
                scored.append((sc, i, m))
        scored.sort(key=lambda x: (-x[0], -x[1]))
        hits = [(i, m) for _sc, i, m in scored[:k]]
        hits.sort()
    return {"title": row.get("title", ""), "dated": row.get("updated_at", ""),
            "scanned": len(history),
            "turns": [{"i": i, "role": m.get("role"),
                       "text": re.sub(r"\s+", " ", str(m.get("content", "")))[:1200]}
                      for i, m in hits]}


def _canvas_rows():
    sql = _get_sql()
    return (sql.load("canvases") if sql is not None else [])


def tool_canvas_save(args):
    sql = _get_sql()
    if sql is None:
        return {"error": "SQL store unavailable"}
    c = dict(args.get("canvas") or {})
    import uuid as _u
    cid = c.get("uuid") or c.get("id") or _u.uuid4().hex
    prev = next((r for r in _canvas_rows() if r.get("uuid") == cid), None)
    c["uuid"] = cid
    c.pop("deleted", None)
    c["rev"] = int((prev or {}).get("rev", 0)) + 1
    c.setdefault("created_at", (prev or {}).get("created_at") or _chat_now_iso())
    c["updated_at"] = _chat_now_iso()
    sql.upsert("canvases", cid, c)
    return {"ok": True, "uuid": cid, "rev": c["rev"]}


def tool_canvas_list(args):
    out = []
    for r in _canvas_rows():
        if r.get("deleted"):
            continue
        out.append({"uuid": r.get("uuid"), "title": r.get("title", ""),
                    "created_at": r.get("created_at", ""),
                    "updated_at": r.get("updated_at", ""),
                    "size": len(r.get("html") or "")})
    out.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return {"canvases": out}


def tool_canvas_load(args):
    cid = args.get("uuid")
    for r in _canvas_rows():
        if r.get("uuid") == cid and not r.get("deleted"):
            return {"canvas": r}
    return {"error": "canvas not found"}


def tool_canvas_delete(args):
    sql = _get_sql()
    if sql is None:
        return {"error": "SQL store unavailable"}
    cid = args.get("uuid")
    prev = next((r for r in _canvas_rows() if r.get("uuid") == cid), None)
    if prev is not None:
        prev = dict(prev)
        prev["deleted"] = True
        prev["rev"] = int(prev.get("rev", 0)) + 1
        prev["updated_at"] = _chat_now_iso()
        sql.upsert("canvases", cid, prev)
    return {"ok": True}


def _hoplita_pdf():
    import hoplita_pdf
    return hoplita_pdf


def _hoplita_office():
    import hoplita_office
    return hoplita_office


def register_tools():
    global TOOLS
    TOOLS = {
        "plan_and_orchestrate":   {"desc": "Breaks a task into sub-agents and runs them: you pass the whole task in 'task', it plans the sub-tasks (each with its role, its goal, its capabilities and its dependencies), runs the independent ones in parallel, and synthesises one answer. EACH SUB-TASK CAN NAME ITS OWN MODEL from the pool, and its own machine ('target': local, child:<handle> or friend:<handle>), which is what this can do that a single pass cannot. The plan is shown to the user for approval before it runs. 'task' must be the full description of what has to be achieved, self-contained: the planner sees it and not your conversation.",
                                   "fn": lambda a: tool_plan_and_orchestrate(a.get("task", ""), solo_single=True)},
        "call_council":           {"desc": "Puts one matter to several of the person's models and returns their DELIBERATED answer. The round: the first member answers, the others examine that answer on two criteria (are there errors in it? can it be done better?), the first reformulates with their feedback, and the others vote placet or not. You get back the agreed answer plus, signed, whoever did not agree. 'topic' must be self-contained: whoever sits down has not read your conversation, so state the matter, what you have tried and what you need decided. 'members' are pool aliases (empty = every pool model that sits on councils, except you: the model asking puts the matter and never sits, named as itself or as 'base'; a model marked as not sitting is refused), 'first' is who answers first (empty = the first of the list), and 'context' carries what they need that does not belong in the statement of the matter. Costs one call per member per phase.",
                                   "fn": lambda a: tool_call_council(
                                       a.get("topic", ""), a.get("members"),
                                       a.get("first", ""), a.get("context", ""))},
        "search_web":             {"desc": "For anything you need to know AND DO NOT ALREADY HAVE. If one of the user's saved SKILLS covers this, use that instead — a skill exists precisely because the generic web answer was not good enough, and a saved skill beats a search every time. Check the user's saved memory first — it is in front of you and it is authoritative about their world: who the people in their life are, what they decided, what they own. No web search can confirm those, and going to the web for them makes you answer 'I could not verify it' about something you were told. For everything else — who, what, when, how much, does it exist — this is the default. One request, and it usually comes back already written with citations. Returns 'kind':'answer' (an answer with sources) or 'kind':'sources' (raw sources you must synthesize yourself) — check the 'provider'/'kind' field. Try this BEFORE browse_web, which drives a real browser and costs minutes.",
                                   "fn": lambda a: tool_search_web(a["query"])},
        "run_command":            {"desc": f"Run a command ({platform.system()}) in a terminal of this conversation that the person sees (`tab`: its number or name, from terminal_tabs; the first when omitted, opened if there is none). A terminal held by a program (an ssh session inside a program, an editor, an interactive agent) refuses it: talk to that program with terminal_type. Pass `timeout` in SECONDS for anything that is not instant — an install, a build, a migration, a test suite. When it is cut short you get exit_code -1 with only part of the output: that is the clock running out, NOT the command failing, so re-run it with a bigger timeout instead of concluding anything from the fragment. In a tab whose commands are fenced the result says the fence (`fence`), and a write outside it is refused, here and by every other tool that writes files: that is the person's decision, not something to work around.",
                                   "fn": lambda a: tool_run_command(a["command"], a.get("cwd"), a.get("timeout", 60))},
        "terminal_tabs":          {"desc": "List the terminals of this conversation (the person's Terminal page shows them as tabs): each one's number, name, what holds it (shell, ssh, or the program running) and its last line. A terminal's number is its own for as long as it lives and is never given to another in the conversation. Other conversations' terminals are not reachable.",
                                   "fn": lambda a: _no_terminal()},
        "terminal_open":          {"desc": "Open a new terminal in this conversation, with an optional name and a first command typed into it (e.g. an ssh to a machine). Returns its number.",
                                   "fn": lambda a: _no_terminal()},
        "terminal_type":          {"desc": "Type into a terminal of this conversation as a person would: `text`, then named `keys` (enter, tab, esc, up, down, ctrl-c...), then Enter unless enter=false. For programs that hold a terminal: an interactive agent, an editor, a REPL, an ssh session. Returns the screen waiting at most `wait` seconds (default 2): it ends once the terminal has answered what you typed and that burst has landed; in a local terminal `ended` says it has run (its shell holds it again). While it keeps printing, it comes back after a few seconds of output with `still_printing`: the program is still running, in its terminal, whatever you do next.",
                                   "fn": lambda a: _no_terminal()},
        "terminal_screen":        {"desc": "Read what a terminal of this conversation shows right now, whatever program drew it, waiting at most `wait` seconds (default 0): it ends once the terminal has printed something new since the last screen you were handed and that burst has landed, so a screen with nothing new to show waits for it; in a local terminal `ended` says what was typed has run (its shell holds it again). While it keeps printing, it comes back after a few seconds of output with `still_printing`: the program is still running, in its terminal, whatever you do next. Use it to see what a program you typed into with terminal_type has printed.",
                                   "fn": lambda a: _no_terminal()},
        "exec_command":           {"desc": "Run a shell command ON ITS OWN, outside the shared terminal: nobody watches it, its whole output goes to a file (the tail comes back with exit_code, duration_s and output_path), and several can run at once. Use it for checks, builds, test suites and anything the person does not need to see run; run_command is the terminal the person watches and works in with you. For something long, start it with background_run(tool='exec_command', ...) and go on. In a tab whose commands are fenced the result says the fence (`fence`), and a write outside it is refused, here and by every other tool that writes files: that is the person's decision, not something to work around.",
                                   "fn": lambda a: tool_exec_command(a["command"], a.get("cwd"), a.get("timeout", 600))},
        "background_run":         {"desc": "Run ANY tool in the background: it answers at once with a job id and the tool runs on its own; its result reaches you as a message when it lands — in this turn if you are still working, or as this conversation's next turn if you ended it. Use it for anything that takes long (a test suite, a build, a slow fetch, a long browse) so you keep working, or end your turn and get woken. Never wait for it by polling. background_stop(job_id) cancels it.",
                                   "fn": lambda a: tool_background_run(a["tool"], a.get("arguments") or {}, a.get("label", ""))},
        "background_watch":       {"desc": "Watch something WITHOUT you: a file (it appears, disappears or changes), a shell command (its output or exit code changes), a tool (its result changes) or a terminal of this conversation (it comes to rest, it speaks after a silence, or it prints `text`: to know when a program you typed into has finished), by the machine alone: the file, command and tool are probed every few seconds, the terminal reports the moment it happens. You are told when it changes (wake='change', the default: before and after) or every round (wake='always'). The report arrives like a background_run result: in this turn if you are working, or it wakes this conversation. It keeps watching until background_stop(job_id), its time limit (until_s) or the tab closing; call it again with job_id to change its pace.",
                                   "fn": lambda a: tool_background_watch(a)},
        "background_stop":        {"desc": "End a background job (a run or a watch) you or the person no longer want: a run's process is killed and its result dropped; a watch stops probing. Use it when a result is no longer needed, when a watch has served its purpose, or when something is wedged on it.",
                                   "fn": lambda a: tool_background_stop(a["job_id"])},
        "background_list":        {"desc": "Your background jobs: live runs and watches (id, label, tool, state, age, rounds, last probe) and the recently ended ones.",
                                   "fn": lambda a: tool_background_list(bool(a.get("all")))},
        "render_html":            {"desc": "Render HTML/CSS/JS/SVG on this conversation's CANVAS (a Chromium page of its own beside the transcript; every chat tab has one, and nothing of it reaches another tab). To explain CODE — a flow, a call path, a data shape, a change — use the whiteboard (wb_*: diagrams anchored to the code) instead. It is a FREE canvas, not just for dashboards: use it for ANY other visual content — charts (Chart.js 4 already available, or D3/Plotly via CDN), SVG (diagrams, illustrations, icons, schematics), CSS/JS animations, canvas/WebGL (three.js via CDN), maps, UI mockups, tables, timelines, trees, graphs, or complete HTML pages. You can send just the <body> (it gets wrapped in a dark theme) or a complete HTML document (rendered as-is). If you need data, fetch it first (run_command, search_web...) and build the HTML with it. For a LONG document, split it across 2-4 calls with append=true — one giant call gets cut off by the output token limit.",
                                   "fn": lambda a: tool_dashboard_render(a.get("html", ""))},
        "dashboard_render":       {"desc": "[ALIAS of render_html] Render a dashboard/visualization in the GUI canvas. Same as render_html: accepts HTML/CSS/JS/SVG. Kept for compatibility; prefer render_html.",
                                   "fn": lambda a: tool_dashboard_render(a.get("html", ""))},
        "see_image":              {"desc": "LOOK at an image FILE on this machine (png/jpg/gif/webp): it is attached to the conversation as a picture you can actually see — screenshots, scans, evidence, diagrams. Use it instead of OCR through the shell. Needs a vision-capable chat model; two images per round at most.",
                                   "fn": lambda a: tool_see_image(a["path"], a.get("max_width", 1024))},
        "canvas_see":             {"desc": "LOOK at this conversation's canvas: a screenshot of what it shows RIGHT NOW, attached to the conversation as an image you can actually see. Use it after render_html or a batch of canvas_eval changes to judge what numbers cannot: composition, colour, overlap, whether the scene reads as intended. Console errors ride along. Needs a vision-capable chat model ([CHAT] vision); without one it says so and canvas_eval remains your instrument.",
                                   "fn": lambda a: tool_canvas_see(a.get("max_width"))},
        "canvas_eval":            {"desc": "Run JavaScript in this conversation's LIVE canvas page and get the value back (the last expression, JSON-serializable). The page KEEPS RUNNING: nothing re-renders, animations keep their state. This is how you BUILD something big — render the base once, then grow and fix it in increments — and how you CHECK your work: ask the page where a sprite actually is, whether a timer fired, what an element's position is, instead of guessing. Errors from the page's console ride back in the result. If your JS is async, set a global (window.x = ...) and read it in a second call.",
                                   "fn": lambda a: tool_canvas_eval(a.get("js", ""))},
        "read_file":              {"desc": "Read a file.",
                                   "fn": lambda a: tool_read_file(a["path"])},
        "list_dir":               {"desc": "List a directory.",
                                   "fn": lambda a: tool_list_dir(a.get("path", "."), a.get("recursive", False))},
        "list_experience":        {"desc": "List stored experiences (goal, verdict, tags, date), newest first. The third memory store next to facts and lessons: what was ATTEMPTED and how it went. Use it to review what has been tried, when a query for search_experience is not what you want.",
                                   "fn": lambda a: list_experience(a.get("limit", 100))},
        "search_experience":      {"desc": "Search past experiences.",
                                   "fn": lambda a: search_experience(a["query"], a.get("n_results", 3))},
        "search_lessons":         {"desc": "Search learned lessons ONLY (reusable statements distilled from past feedback). Useful for remembering WHAT WORKED and WHAT TO AVOID before planning. For anything the user RECORDED — facts, tasks, notes — use recall instead.",
                                   "fn": lambda a: _with_scope(
                                       search_lessons(a["query"], a.get("n_results", 3),
                                                      a.get("min_confidence", 0.0),
                                                      a.get("exclude_stale", True)),
                                       "lessons", "lessons")},
        "list_lessons":           {"desc": "List ALL lessons (not by query). For periodic consolidation: see the full set, detect redundancies and superseded rules.",
                                   "fn": lambda a: list_lessons(a.get("include_stale", False))},
        "add_lesson":             {"desc": "Add a new lesson (e.g. a CONSOLIDATED rule that merges several). For memory consolidation.",
                                   "fn": lambda a: add_lesson(a["text"], a.get("tags"), a.get("confidence", 0.7))},
        "deactivate_lesson":      {"desc": "Deactivate a lesson (marks it stale, does NOT delete it — recoverable). Use it when a rule is superseded by a more general one during consolidation.",
                                   "fn": lambda a: deactivate_lesson(a["id"])},
        "delete_lesson":          {"desc": "DELETE a lesson by id (permanent). For consolidation, prefer deactivate_lesson (recoverable). Use it only for clear junk (meta-comments, worthless lessons).",
                                   "fn": lambda a: delete_lesson(a["id"])},
        "list_facts":             {"desc": "List ALL the user's facts (not by query). For periodic consolidation: see the full set and detect redundancies or obsolete facts.",
                                   "fn": lambda a: list_facts()},
        "add_fact":               {"desc": "Save a FACT confirmed by the user about themselves or their world (name, mapping, personal detail, preference, equivalence). How the open code project works goes to its spec (project_write note='spec'), never here. Use it WHEN the user explicitly says 'learn that X', 'remember that Y', 'don't forget that Z'. A fact is PRINTER INK: everything said is already kept in the log and recall finds it, so a fact is only for WHO the person is (life=permanent: rides every future prompt) or something ONGOING to follow for weeks (life=relevant: found when its topic comes up, asked about after a silence). A moment of this conversation (a search, a troubleshooting step, a device detail) is NOT a fact — the log has it. Do NOT use this for technical documentation or notes — for that use add_note. Pass `kind` when it is not a permanent truth: an intention ('wants to', 'is going to') or a state ('right now X'), so it can be retired when it stops applying instead of being injected for ever. If the result lists RELATED existing facts, READ them: when the new fact supersedes one (moved cities, changed jobs), delete_fact or edit_fact the stale one NOW — two contradictory facts injected together poison every future turn.",
                                   "fn": lambda a: tool_add_fact_checked(a["text"], a.get("tags"), a.get("kind"), a.get("life"), a.get("until"))},
        "session_read":           {"desc": "Read the conversation log AROUND a marker: every message a log search returns (recall's conversation drawer, session_moments, session_search) carries its `at`, and a text cut short says so with the marker to read on from. Like reading a file from a line: one message after when a sentence stops half way, several before to see what started it. Whole messages, in order, with the markers to go earlier or later.",
                                   "fn": lambda a: tool_session_read(a["at"], a.get("before", 3), a.get("after", 3))},
        "session_moments":        {"desc": "Find the MOMENTS you talked about something, not the lines that match. A conversation is a burst of messages about one thing: two common words may each appear everywhere alone, but the few minutes where BOTH appear is the conversation you want — and the answer is usually two messages later. Ranked by how many DISTINCT query terms a block covers, weighted by how rare each is in the whole log. PREFER THIS over session_search when you are looking for a past conversation rather than a single quote.",
                                   "fn": lambda a: tool_session_moments(a["query"], a.get("limit", 4), a.get("window_min", 5))},
        "session_search":         {"desc": "Search everything ever SAID, verbatim, across all past conversations: the raw log, in milliseconds, no model. For 'what did we decide about X', 'why is this so', 'what was that command'. Each hit comes with the messages around it and its exchange: the message that opened it, the last answer before the next one, and that next one.",
                                   "fn": lambda a: tool_session_search(a["query"], a.get("limit", 6), a.get("session"), a.get("context", 1), a.get("include_machinery", False))},
        "propose_memory_change":  {"desc": "Propose retiring or rewriting one of the user's facts — you do NOT change it, you propose and they decide. For the weekly memory pass: an INTENTION they never came back to may have happened, been dropped, or still stand. REQUIRED: 'quotes', literal lines from the log (get them with session_moments) that show it. If you cannot find any, propose NOTHING — an old intention is not evidence that it happened, and 'I do not know' is the correct answer. action=retire when it no longer applies; action=replace with new_text when it became something else — an intention that was carried out is rewritten as the thing that happened, and stops being an intention.",
                                   "fn": lambda a: tool_propose_memory_change(
                                       a["target_id"], a["action"], a.get("why", ""),
                                       a.get("quotes") or [], a.get("new_text", ""))},
        "recall":                 {"desc": "Search EVERYTHING the user has recorded OR EVER SAID — facts, lessons, notes, tasks, appointments AND THE LOG OF EVERY PAST CONVERSATION — in one call. The log is searched by MOMENTS: the burst of messages where your terms meet, which is the conversation you are looking for. So for \"what did we decide about X\", \"what did I say about Y\", \"that command from the other day\" this is the tool; session_search then finds the exact words. Prefer it over the per-store searches: those look in ONE drawer, and a miss there reads as 'no record' when the record exists. It searches BY WORDS: ALWAYS pass 'terms' with the words the record would likely contain (synonyms, the category word, brands, proper names). A fact that changed comes with what it said before, dated; what no longer holds comes apart, as no longer true.",
                                   "fn": lambda a: tool_recall(a["query"], a.get("terms"), a.get("n_results", 4))},
        "search_facts":           {"desc": "Search the user's saved facts ONLY (tasks, notes, appointments and lessons are OTHER stores — use recall to cover all of them). Normally you do not need this: the relevant facts are injected automatically at the start of the chat.",
                                   "fn": lambda a: _with_scope(
                                       _facts_with_past(a["query"], a.get("n_results", 5)),
                                       "facts", "facts")},
        "delete_fact":            {"desc": "DELETE a saved user fact, by its id. Use it when the user asks to forget/delete/remove a fact. If you don't know the id, first call search_facts to find it and get its 'id', then delete with that id.",
                                   "fn": lambda a: ({"deleted": True} if _remove_fact_told(a["id"])
                                                    else {"deleted": False,
                                                          "why": "no fact with that id — already "
                                                                 "deleted or wrong id. Do NOT retry: "
                                                                 "re-check with search_facts if you "
                                                                 "must, or move on."})},
        "edit_fact":              {"desc": "EDIT/correct a saved fact, by its id. Use it when the user wants to correct a badly saved fact. If you don't know the id, first search_facts to find it. You can change 'text' and/or 'tags'.",
                                   "fn": lambda a: {"updated": _update_fact_told(a["id"], a.get("text"), a.get("tags")) is not None}},
        "search_notes":           {"desc": "Search the user's technical notes and documentation (config, commands, code) ONLY. Each hit is the PASSAGE where the words are, with a paragraph either side and its lines for read_note — not the note's top. Does NOT contain facts, tasks or appointments — to cover every store at once use recall.",
                                   "fn": lambda a: _with_scope(
                                       tool_search_notes(a["search_term"], a.get("category")),
                                       "results", "notes")},
        "use_skill":              {"desc": "Get a saved skill BY ITS TITLE. The titles you can ask for are listed in your context — pass the title, the part before the dash, as 'search_term'. Do NOT pass the description. 'category' is an optional FOLDER name; if you do not know one, leave it out.",
                                   "fn": lambda a: tool_use_skill(a["search_term"], a.get("category"))},
        "skill_folder":           {"desc": "Mark a note folder as SKILLS, or unmark it. Skills are not one fixed folder: the default one is always in, and the user adds any other — a folder a contact shared, one they subscribed to, a project's own. Marked folders join the skills index and use_skill searches them. Pass on=false to take one out. With no 'category', it just answers which folders are skills right now.",
                                   "fn": lambda a: tool_skill_folder(a.get("category"), a.get("on", True))},
        "list_categories":        {"desc": "List note categories.",
                                   "fn": lambda a: {"categories": notes_mgr.get_categories()}},
        "add_note":               {"desc": "Add a technical note/documentation to an existing user category. Do NOT use for personal facts or learnings — for that use add_fact.",
                                   "fn": lambda a: tool_add_note(a["category"], a["title"], a["content"])},
        "delete_note":            {"desc": "Delete a note by category and ID.",
                                   "fn": lambda a: tool_delete_note(a["category"], a["note_id"])},
        "update_note":            {"desc": "Edit a note IN PLACE (atomic, keeps the ID, doesn't delete-then-add). Pass 'content' to rewrite it, or 'changes': [{old, new}] to edit a LONG note without rewriting it — each 'old' must match exactly once.",
                                   "fn": lambda a: tool_update_note(a["category"], a["note_id"], a.get("title"), a.get("content"), a.get("changes"))},
        "get_credential":         {"desc": "What is stored for a site, WITHOUT the secret. "
                                    "Returns 'kind': web (username + whether there is a "
                                    "password/OTP), apikey (whether there is a key — ask for "
                                    "it with get_api_key) or card (brand tail and expiry, "
                                    "never the number). Check this first: it tells you "
                                    "whether you can do the job or have to ask the user.",
                                   "fn": lambda a: tool_get_credential_safe(a["site"])},
        "get_card":               {"desc": "FULL card details (number, expiry, CVV, holder) "
                                    "for a site saved as kind 'card'. The owner chose this "
                                    "deliberately: half a card completes no purchase. Use it "
                                    "only to complete a payment the user asked for, never "
                                    "print it in your answer and never write it into a note "
                                    "or a skill.",
                                   "fn": lambda a: tool_get_card(a["site"])},
        "get_api_key":            {"desc": "The API key IN CLEAR for a site stored as kind "
                                    "'apikey'. This is the one secret you are meant to "
                                    "handle: it goes in a header YOU write, there is no "
                                    "browser to type it for you. Do not print it in your "
                                    "answer and do not paste it into a note or a skill — "
                                    "read it from here each time.",
                                   "fn": lambda a: tool_get_api_key(a["site"])},
        "get_otp":                {"desc": "Current OTP/2FA code.",
                                   "fn": lambda a: tool_get_otp(a["site"])},
        "list_credentials":       {"desc": "List saved sites with their kind (web / apikey / "
                                    "card / mail), so you can tell what is available before asking "
                                    "the user for something they already gave you.",
                                   "fn": lambda a: {"sites": cred_mgr.list_sites()}},
        "fill_credentials":       {"desc": "Autofill creds in the active browser (use inside browse_web).",
                                   "fn": lambda a: {"info": "fill_credentials runs inside browse_web"}},
        "get_todo_context":       {"desc": "Every project's tasks with progress and dependencies (each marked READY or BLOCKED), plus the appointments. Read it before adding or planning: what exists, what is done, what waits on what.",
                                   "fn": lambda a: tool_get_todo_context()},
        "add_appointment":        {"desc": "Create an appointment. Optional 'project' param (default 'general'). Use list_todo_projects first to see the available ones.",
                                   "fn": lambda a: tool_add_appointment(a["date"], a["title"], a["description"], a.get("urgency", "Normal"), a.get("project"))},
        "add_task":               {"desc": "Add a task to a project. The PROJECTS tab draws it as a box with its % and its arrows. Optional 'project' (default 'general'; list_todo_projects shows them), 'depends_on': titles of tasks it waits for, and 'line': the title of the project's line of work it belongs to (add_line first). A task with no line is loose. 'parent': the title of a task of the project this one is a subtask of (it lives in that task's line); subtasks nest at any depth.",
                                   "fn": lambda a: tool_add_task(a["title"], a["description"], a.get("priority", "Media"), a.get("progress", 0), a.get("project"), a.get("depends_on"), a.get("line"), a.get("parent"))},
        "update_task_progress":   {"desc": "Set a task's progress, 0-100.",
                                   "fn": lambda a: tool_update_task_progress(a["task_title"], a["new_progress"])},
        "add_line":               {"desc": "Add a line of work to a project: a theme with a one-sentence goal and its own tasks (add_task with line). The board is a kanban of lines by state: future, planned, doing, review, done. A plan is a planned line with a task per step. An existing title is returned, not doubled.",
                                   "fn": lambda a: tool_add_line(a["title"], a.get("goal", ""), a.get("project"), a.get("state", "planned"))},
        "update_line":            {"desc": "Change a line's state (future, planned, doing, review, done), title or goal. Done once checked; done with tasks still open says which.",
                                   "fn": lambda a: tool_update_line(a["line"], a.get("state"), a.get("title"), a.get("goal"), a.get("project"))},
        "delete_line":            {"desc": "Delete a line of work. Its tasks stay in the project, loose.",
                                   "fn": lambda a: tool_delete_line(a["line"], a.get("project"))},
        "task_line":              {"desc": "Put an existing task in a line of its project, or leave it loose with line=''.",
                                   "fn": lambda a: tool_task_line(a["task_title"], a.get("line", ""), a.get("project"))},
        "task_depends":           {"desc": "Set which tasks a task waits for (replaces the whole list; [] clears it). Titles are matched within the task's project. The board reads it as READY vs BLOCKED.",
                                   "fn": lambda a: tool_task_depends(a["task_title"], a.get("depends_on", []), a.get("project"))},
        "list_todo_projects":     {"desc": "List the projects tasks and appointments are grouped in. 'general' always exists.",
                                   "fn": lambda a: tool_list_todo_projects()},
        "list_appointments":      {"desc": "List the calendar appointments (all, or filtered by 'project').",
                                   "fn": lambda a: tool_list_appointments(a.get("project"))},
        "delete_appointment":     {"desc": "Delete one appointment by its 'id' (as list_appointments gives it), or calendar appointments by 'title' (exact) and optionally 'date': 'YYYY-MM-DD HH:MM' for that moment, 'YYYY-MM-DD' for any time that day. Deletes ALL matching ones (useful for cleaning duplicates) and returns how many.",
                                   "fn": lambda a: tool_delete_appointment(a.get("title"), a.get("date"), a.get("id"))},
        "delete_all_appointments": {"desc": "Delete MULTIPLE appointments at once (clean up duplicates without enumerating titles). Optional combinable filters: 'contains' (title substring), 'date', 'project'. With NO filters it deletes the WHOLE calendar and requires 'confirm':true. Returns how many it deleted.",
                                   "fn": lambda a: tool_delete_all_appointments(a.get("contains"), a.get("date"), a.get("project"), a.get("confirm", False))},
        "add_todo_project":       {"desc": "Create a project to group tasks and appointments. Use it when the user wants a new group.",
                                   "fn": lambda a: tool_add_todo_project(a["name"])},
        "delete_todo_project":    {"desc": "Delete a project. The items that were in it are automatically moved to 'general' (they are not lost).",
                                   "fn": lambda a: tool_delete_todo_project(a["name"])},
        "list_cron":              {"desc": "List CRON jobs.",
                                   "fn": lambda a: tool_list_cron()},
        "add_cron":               {"desc": "Add a CRON job (agentic scheduled task). "
                                    "schedule_type: 'interval' (every interval_minutes), "
                                    "'daily' (daily_times, HH:MM), 'weekly', 'fixed' (once, "
                                    "fixed_datetime 'YYYY-MM-DD HH:MM') or 'startup' (every "
                                    "time HOPLITA starts — for a machine that is not on all "
                                    "day; a daily or weekly job whose hour passed while it "
                                    "was off also runs once at the next start). "
                                    "Optional 'target': 'local' (my agent, by default), "
                                    "'child:<handle>' (a child of mine) or 'friend:<handle>' (a "
                                    "friend). With a remote target, the scheduled task runs "
                                    "on the child's/friend's machine — local cron morphs into "
                                    "children's/friends' cron. own_tab=true gives a local job "
                                    "a tab of its own (a worker: a mail watcher, a feed "
                                    "follower): every run is a turn in that tab, the person can "
                                    "open it and talk to it between runs, and it runs in "
                                    "parallel with other tabs. With 'startup' it opens and "
                                    "starts working when HOPLITA starts.",
                                   "fn": lambda a: tool_add_cron(a["name"], a["instruction"], a["schedule_type"],
                                                                  a.get("interval_minutes", 0), a.get("fixed_datetime", ""),
                                                                  a.get("daily_times"), a.get("target", "local"),
                                                                  a.get("context_session", ""),
                                                                  a.get("model", ""),
                                                                  a.get("context_live", True),
                                                                  a.get("context_current", False),
                                                                  a.get("own_tab", False))},
        "load_tools":             {"desc": "Get the full schema (parameters) of tools you can see "
                                    "listed by name but not yet expanded. Pass the exact names. "
                                    "Call this the moment you know which tool you need — the list "
                                    "is complete, so if a name is there the tool exists and works. "
                                    "ASK FOR EVERY TOOL YOU WILL NEED IN ONE CALL: expanding a "
                                    "schema changes the tool set, which sits at the top of the "
                                    "prompt — so the server re-processes the whole context instead "
                                    "of reusing its cache. That price is paid once per expansion — two separate calls pay it twice.",
                                   "fn": lambda a: tool_load_tools(a.get("names") or [])},
        "pdf_info":               {"desc": "X-ray a PDF before shaping it: page count and sizes, "
                                    "outline, metadata, form fields, printed-folio LAYOUT detection "
                                    "(two-up scans, unnumbered preliminaries → the offset between "
                                    "printed and physical pages), text by page or by edge band, and "
                                    "page→PNG render to LOOK at a scan. Read-only.",
                                   "fn": lambda a: _hoplita_pdf().tool_pdf_info(a)},
        "pdf":                    {"desc": "The PDF clay: reshape any PDF with a PIPELINE of steps "
                                    "applied in order, then write to output. Verbs: split_two_up, "
                                    "select (physical or printed numbering with auto mapping), "
                                    "merge, rotate, crop, scale, n_up, stamp, watermark, "
                                    "page_numbers, overlay_pdf, fill_form, encrypt. One call is one "
                                    "whole recipe; the result narrates every step and every auto "
                                    "decision. Use pdf_info first when unsure of the layout.",
                                   "fn": lambda a: _hoplita_pdf().tool_pdf(a)},
        "mail_folders":           {"desc": "A mailbox's folders, each with its role (inbox, junk, trash, sent, "
                                    "archive, all, drafts) and its message and unread counts. 'account' is "
                                    "the name of a credential of kind 'mail' (list_credentials); with one "
                                    "mailbox stored it can be left out.",
                                   "fn": lambda a: tool_mail("folders", a)},
        "mail_list":              {"desc": "The newest messages of a mailbox folder (default INBOX), each with "
                                    "uid, from, subject, date, seen and a snippet of its text; searched by "
                                    "unseen, since/before (YYYY-MM-DD), from, to, subject, text. Reading "
                                    "never marks a message read. The uid belongs to that folder.",
                                   "fn": lambda a: tool_mail("list", a)},
        "mail_read":              {"desc": "One message whole: headers, its text (HTML turned to text), its "
                                    "attachments by name and size. Does not mark it read.",
                                   "fn": lambda a: tool_mail("read", a)},
        "mail_move":              {"desc": "Move messages (uids from mail_list, of 'folder', default INBOX) to "
                                    "another folder or to a role: 'junk', 'trash', 'inbox', 'archive'. "
                                    "This is how mail is taken out: there is no permanent delete, and a "
                                    "move is undone by moving the new_uids it returns back to 'inbox'. "
                                    "Report what you moved, sender and subject, so the user can ask for "
                                    "it back.",
                                   "fn": lambda a: tool_mail("move", a)},
        "mail_send":              {"desc": "Send an email from the mailbox's address, now: to/cc/bcc, a subject and a "
                                    "plain-text body (html optional), files on disk attached by path. To answer a "
                                    "message give reply_to_uid (and its folder): it is threaded, 'Re:' and the "
                                    "recipient are taken from it unless given. A copy is kept in Sent. There is no "
                                    "draft and no undo: send what the user or your task asks you to send.",
                                   "fn": lambda a: tool_mail("send", a)},
        "office_info":            {"desc": "Read a Word, Excel or PowerPoint file (.docx/.xlsx/.pptx and their macro "
                                    "twins): a document's blocks by index (paragraphs with their style, tables), a "
                                    "workbook's sheets and a cell range with values AND formulas, a deck's slides with "
                                    "each shape's id, name and text plus the notes. find='text' says where a text lives. "
                                    "view=true paints the whole file on the canvas as HTML (content faithful, layout "
                                    "approximate). Read-only. Legacy .doc/.xls/.ppt and OpenDocument are refused.",
                                   "fn": lambda a: _hoplita_office().tool_office_info(a)},
        "office":                 {"desc": "Edit a Word, Excel or PowerPoint file with a PIPELINE of steps applied in "
                                    "order, then written to output (which may be the source). A replace keeps the "
                                    "formatting, even across Word's split runs. Indexes come from office_info. A step "
                                    "that fails writes nothing; overwriting keeps a backup; and a part the library "
                                    "cannot carry (some charts, shapes…) is named, and the source is not overwritten "
                                    "unless accept_loss=true.",
                                   "fn": lambda a: _hoplita_office().tool_office(a)},
        "intent":                 {"desc": "Your working intent list for THIS turn — your thinking, "
                                    "visible to the user live. Open any multi-step task by setting "
                                    "it (set=[3-6 short goals]) and keep it honest while you work: "
                                    "mark ids done/failed as reality answers, point doing at what "
                                    "you attack next, and REWRITE the list the moment the plan "
                                    "changes. Costs nothing and takes no extra step. "
                                    "IT IS NOT YOUR ANSWER AND IT IS NEVER PART OF IT: the user "
                                    "watches this list live, so closing it, summarising it or "
                                    "reporting that its points are done tells them nothing they "
                                    "cannot already see. When the work is finished, answer the "
                                    "QUESTION — the list is scaffolding and scaffolding does not "
                                    "get delivered.",
                                   "fn": lambda a: json.dumps({"error": "intent only lives inside "
                                                               "an agentic turn"})},
        "cron_set_context":       {"desc": "Attach a saved conversation to an EXISTING cron job as "
                                    "inherited context (or pass no session to detach it).",
                                   "fn": lambda a: tool_cron_set_context(a["job_id"], a.get("session", ""))},
        "session_brief":          {"desc": "Summarise a saved conversation (by title or uuid) so a "
                                    "scheduled task can inherit its context. Cached per revision.",
                                   "fn": lambda a: tool_session_brief(a)},
        "session_recall":         {"desc": "Search INSIDE a saved conversation. Use when the inherited "
                                    "brief is not enough and you need the detail — a figure, who said "
                                    "what — without loading the whole thing.",
                                   "fn": lambda a: tool_session_recall(a)},
        "delete_cron":            {"desc": "Delete a CRON job.",
                                   "fn": lambda a: tool_delete_cron(a["job_id"])},
        "update_cron":            {"desc": "Change an existing CRON job: its task (instruction), name, "
                                    "schedule or model, or pause/resume it. Only the fields given "
                                    "change. In a job's own tab, job_id may be left out: it is that "
                                    "tab's job — when the person tells the worker to change what it "
                                    "does or how often, this is how.",
                                   "fn": lambda a: tool_update_cron(a)},
        "toggle_cron":            {"desc": "Enable/pause a CRON job.",
                                   "fn": lambda a: tool_toggle_cron(a["job_id"], a["enabled"])},
        "delete_current_cron_job":{"desc": "Delete the CRON job that is running now — ONLY when the "
                                    "task itself says it is one-shot and must never run again, or "
                                    "the user asked for its removal. NEVER as a routine closing "
                                    "step of a periodic job. When unsure, prefer "
                                    "disable_current_cron_job or do nothing.",
                                   "fn": lambda a: tool_delete_current_cron()},
        "set_cron_context":       {"desc": "Set the active CRON job (internal use).",
                                   "fn": lambda a: tool_set_cron_context(a["job_id"])},
        "disable_current_cron_job":{"desc": "Pause the CRON job that is running now — ONLY when the "
                                    "task itself says it must not run again (a one-shot that is now "
                                    "done, or the user asked to stop it). NEVER as a routine closing "
                                    "step: pausing a periodic job kills its schedule, and finishing "
                                    "one run is not a reason. If the task says nothing about "
                                    "stopping, do not touch this.",
                                    "fn": lambda a: tool_disable_current_cron()},
        "alert":                  {"desc": "Send an alert to the user.",
                                   "fn": lambda a: tool_alert(a.get("title", "🔔"), a.get("message", ""))},
        "get_agentic_config":     {"desc": "View the agent configuration.",
                                   "fn": lambda a: tool_get_agentic_config()},
        "see_my_config":          {"desc": "Your own configuration: where config.ini is, its sections and keys, and with `section` that section's values — secrets (keys, passwords, tokens) are covered, you see that they are set and how long they are, never what they are. For [MCP_SERVERS] it also says which external servers are connected and how many tools each brought. Look here BEFORE changing anything, and before telling the user where a setting lives.",
                                   "fn": lambda a: tool_see_my_config(a.get("section"))},
        "edit_my_config":         {"desc": "Change your own config.ini — one key (section+key+value), or several under `changes` when they belong together (a pool model is [MODELS] <alias> = true plus its [MODEL:<alias>] section: send them in ONE call) — and apply it at once (same hot reload as the Configuration dialog). The person is asked to approve the exact changes first, once per call; on a turn nobody can answer, or one that came from another machine, it refuses. Comments and every other key are kept, a .bak is left beside the file, and a change that would leave the file unreadable is not written. In [MCP_SERVERS] the server you add, change or remove is connected or dropped on the spot, and the answer lists its tools — usable in this same turn. Never write back a covered secret (••••): ask the person for the value. Read the manual's section for a key (read_my_docs) before writing it: do not invent keys.",
                                   "fn": lambda a: tool_edit_my_config(a.get("section"), a.get("key"), a.get("value"), a.get("delete", False), a.get("changes"))},
        "read_my_docs":           {"desc": "Your own manual — the one this install shipped with, so it describes the version that is running. No arguments: the outline (files and section titles). `query`: the sections where those words appear, with the matching lines. `section` (+ optional `file`): that one section's full text. Use it to know how a feature works or what a config key does instead of guessing; read one section, not the whole manual.",
                                   "fn": lambda a: tool_read_my_docs(a.get("query"), a.get("section"), a.get("file"))},
        "screenshot_web":         {"desc": "Capture a webpage as a PDF on disk.",
                                   "fn": lambda a: tool_screenshot_web(a["url"], a.get("headless"), a.get("output_path"))},
        "browse_web":             {"desc": ("EXPENSIVE — drives a real browser, step by step, with a model "
                                            "deciding every click. That is one page load and one model call PER "
                                            "STEP, so it costs orders of magnitude more than a search, on any "
                                            "machine. Use it ONLY for "
                                            "what a search cannot do: logging in, filling forms, clicking through "
                                            "an interface, reading something that only exists behind interaction. "
                                            "If the user just wants to KNOW something — who sang it, what it costs, "
                                            "when it happened — use search_web; if you need the text of a page you "
                                            "already know the URL of, use scrape_url. Renting a yacht to cross a "
                                            "puddle is not thoroughness, it is minutes of someone waiting. "
                                            "THE FLIP SIDE IS JUST AS BINDING: when the user hands you a SPECIFIC "
                                            "URL or asks for what only THAT page shows (a results table, a cart, live "
                                            "listings) and the cheap readers came back blocked or empty, the "
                                            "browser is not a yacht — it is the only tool left, so USE it instead "
                                            "of downgrading to a generic search. And never claim you used or "
                                            "tried it unless a browse_web call actually ran this turn. "
                                            "The 'task' field: say what to DO on the page; the user's own wording "
                                            "is appended as context, you do not need to copy it. CREDENTIALS: a "
                                            "secret boards the browser only for sites the task NAMES — when a "
                                            "login is expected, check get_credential first and name the site in "
                                            "the task; the rest travel as names only, never as secrets."),
                                   "fn": lambda a: tool_browse_web(a["task"], a.get("url", ""),
                                                                    a.get("headless"), a.get("max_steps"),
                                                                    endpoint=a.get("endpoint"))},
        "scrape_url":             {"desc": "Read a URL with a cascade: crawl4ai (renders JavaScript) → plain HTTP → browser-use driving the page if needed. Use it for any page; it does not give up on JS-heavy sites. Pass depth=1..3 to also follow links on the same domain (prospective crawl).",
                                   "fn": lambda a: tool_scrape_url(a["url"], a.get("max_chars", 10000),
                                                                   a.get("escalate", True), a.get("depth"))},
        "search_rag":             {"desc": "Search what is LOADED in this conversation's knowledge base: the attached documents (PDFs, files, URLs) and the notes and experience. When an attached document was cut («… do not fit here»), the rest of it is HERE — search it before saying something is not in the document. Returns the matching passages with their source.",
                                   "fn": lambda a: tool_search_rag(a["query"], a.get("top_k", 5))},
        "code_projects":          {"desc": "EVERY code project this machine knows: name, path, whether the folder still exists, how many notes its memory holds and who it is co-worked with. Read-only — the answer to «what do I even have?» without opening folders one by one.",
                                   "fn": lambda a: tool_code_projects()},
        "code_project_name":      {"desc": "What a code project is called here and whether it already HAS an identity (memory folder + task project). Read-only: the name is chosen by the user at birth, never by you.",
                                   "fn": lambda a: tool_code_name(a.get("path", "."))},
        "code_index":             {"desc": "Index a project: tree, languages, sizes. Use FIRST. `name` is the project's name when the USER chose one — never invent it: the folder's basename is the default and only a human renames it.",
                                   "fn": lambda a: tool_code_index(a.get("path", "."), a.get("name"))},
        "sticky_note":            {"desc": "REWRITE the conversation's sticky note — the working note the PERSON reads and edits, pinned above the chat. Not your progress (that is `intent`) and not memory: what is settled and what they still have to run. Typical contents: «we left it at this point», the exact command that turned out to be right, the four steps left to install something, a path or a version that cost work to find out. You do not need a tool to READ it: it rides at the top of every turn, with their edits already in it, and what is in there beats your memory of it. Max 15 lines — it is a sticky note, and what does not fit has to be distilled. You pass the WHOLE note every time: it is rewritten, never appended to, so drop what stopped mattering. Empty text clears it. Write it when something gets SETTLED, not while you are still finding out.",
                                   "fn": lambda a: {"error": "sticky_note is written by the client that owns the tab"}},
        "canvas_undo":            {"desc": "Put back the page this conversation's canvas held before the last render. One step. Use it when what you just rendered turned out worse than what it replaced — going back is cheaper and safer than rebuilding from memory, and the page you are trying to recover may be one you can no longer reproduce.",
                                   "fn": lambda a: {"error": "canvas_undo is executed by the client that owns the canvas"}},
        "code_symbols":           {"desc": "WHERE A NAME IS DECLARED, across the whole project, WITHOUT READING A FILE. One regex pass over the tree, cached until something changes: milliseconds, no language server, no model. THIS IS THE FIRST THING TO CALL when you need a function, class, type or method and you do not already know its line — not code_read_smart, which on a big file returns a structure so large it gets cut, taking the very map you were after with it. Empty query = the project's shape (how many symbols, in how many files, which files hold most). With a name = exact matches first, each with file:line and the declaration line itself. Each match says where its body ENDS and gives the exact code_read_range that reads it whole, split into the reads that fit when it is bigger than one result. Reading a whole file to find one function is the slow road and it does not scale: on a hundred files it is a hundred reads that hold nothing.",
                                   "fn": lambda a: tool_code_symbols(a.get("query", ""), a.get("path", ""), a.get("limit", 40))},
        "code_read_smart":        {"desc": "Smart file read: if it fits in context → whole, otherwise → structure + chunks. 'search' is LITERAL text (case-insensitive), not a regex.",
                                   "fn": lambda a: tool_code_read_smart(a["path"], a.get("search"))},
        "code_read_range":        {"desc": "Read a range of lines from a file. Ask for a FUNCTION by its span (code_search and code_symbols give it), not a window of N lines around a hit. A range bigger than one result may carry this turn comes back cut on a whole line, saying which lines these are, how many lines of this file fit, and the exact next call.",
                                   "fn": lambda a: tool_code_read_range(a["path"], a["start_line"], a["end_line"])},
        "code_search":            {"desc": "Search a LITERAL text (case-insensitive substring, NOT a regex) across the project, whatever its size: hits_total and files_total are exact, by_dir says where the hits are, and the hits come in PAGES grouped by function: `functions` (how many hits, the line span, the exact code_read_range that reads it whole), `results` (five lines per function). `next` is the call for the following page (cursor): call it until it is null, or narrow with path, file_pattern or a longer text. Read the function, not N lines around a hit. When the function cannot be told, the hit says so; the line may still sit inside one.",
                                   "fn": lambda a: tool_code_search(a.get("path", ""), a["query"], a.get("file_pattern"),
                                                                    per_scope=a.get("per_scope", 5), cursor=a.get("cursor"))},
        "code_apply_patch":       {"desc": "Apply multiple edits atomically: each change finds 'old' in the file and puts 'new' in its place. If one fails, none are applied. Each 'old' must occur exactly once; for identical copies, expected: N replaces all N and refuses any other count. Creates a new file when 'old' is empty. In a git repo it takes a checkpoint first, so code_undo can put it back.",
                                   "fn": lambda a: tool_code_apply_patch(a["path"], a["changes"])},
        "code_write_file":        {"desc": "Write a whole file at once, taking a checkpoint first so it can be undone. Use code_apply_patch for surgical edits — it validates what it replaces; this one is for creating a file or replacing it entirely.",
                                   "fn": lambda a: tool_code_write_file(a["path"], a["content"])},
        "code_undo":              {"desc": "Undo the last edit(s) you applied with code_apply_patch, from the checkpoint taken before each one. Restores what the snapshot held and removes the files the patch created; anything the USER changed meanwhile is left alone. Use it when an edit turned out wrong.",
                                   "fn": lambda a: tool_code_undo(a.get("path"), a.get("steps", 1))},
        "code_propose_verify":    {"desc": "Gather the evidence to PROPOSE a definition of done for a project (build files, test files, languages) plus the rules a good one follows. Use it when the user asks for a verification command, or before a substantial change with no gate set. It only proposes: you cannot set the definition of done yourself, and you should not want to — a model that picks its own exam passes every time.",
                                   "fn": lambda a: tool_code_propose_verify(a.get("path"))},
        "code_definition":        {"desc": "Where a symbol is DEFINED, semantically, via the language server. Resolves an aliased import — which a text search cannot do at all. Says so if no server is available.",
                                   "fn": lambda a: tool_code_definition(a["path"], a["symbol"], a.get("project_path"))},
        "code_outline":           {"desc": "What a file declares and on which line — functions, classes, methods — to navigate a long file. From the language server when there is one (with nesting and real kinds), from a per-language regex when not, saying which.",
                                   "fn": lambda a: tool_code_outline(a["path"], a.get("content"))},
        "code_diagnostics":       {"desc": "What the language server reports as wrong in a file RIGHT NOW, including unsaved edits if you pass 'content'. Different from code_lint, which reads the file from disk: this is what an editor underlines as you type. Says available=false with a reason when there is no server.",
                                   "fn": lambda a: tool_code_diagnostics(a["path"], a.get("content"))},
        "code_lsp_status":        {"desc": "Which language servers are running for this project and which are missing. 'Not installed' and 'installed but it died' need different answers and both look like an empty result from outside.",
                                   "fn": lambda a: tool_code_lsp_status(a.get("path"))},
        "code_toolchain":         {"desc": "Which languages a project is written in and which linters / language servers are MISSING for them, with the exact install command. Call it when you open a project: it tells you whether code_references is doing a real semantic search or falling back to text (which can miss and over-match), so you know how much to trust it. It NEVER installs anything — the user decides.",
                                   "fn": lambda a: tool_code_toolchain(a.get("path"))},
        "code_checkpoints":       {"desc": "List the undo points recorded in this session for a project, newest first. Use it to see what code_undo would revert.",
                                   "fn": lambda a: tool_code_checkpoints(a.get("path"))},
        "code_reject_hunk":       {"desc": "Throw away ONE hunk of a change and keep the rest. Reviewing is half a decision if it has to be all or nothing: of three fixes the user may want two. Pass the file, the hunk's index in ITS diff, and the '@@ ...' header exactly as it was shown — if the diff moved meanwhile this refuses instead of mangling the file. Takes a checkpoint, so code_undo brings it back.",
                                   "fn": lambda a: tool_code_reject_hunk(a.get("path"), a["file"], a["hunk"],
                                                                         a.get("header", ""), a.get("patch", ""))},
        "git_status":             {"desc": "What is modified, staged and untracked in the project right now, and on which branch. Use it BEFORE editing, to know what was already dirty and not blame yourself for it.",
                                   "fn": lambda a: tool_git_status(a.get("path"))},
        "git_diff":               {"desc": "The actual change as a patch. since_checkpoint=true compares against the snapshot taken before YOUR first edit, which is the honest answer to 'what have you changed' — as opposed to everything dirty in the tree. commit=<sha> compares the tree as it is NOW against that commit (the time-travel question). stat_only=true for a summary when the patch would be huge.",
                                   "fn": lambda a: tool_git_diff(a.get("path"), a.get("files"), a.get("staged", False),
                                                                 a.get("since_checkpoint", False), a.get("stat_only", False),
                                                                 a.get("commit", ""))},
        "git_log":                {"desc": "Recent commits, newest first, with author and age. Use it to answer what changed in a project and who did it.",
                                   "fn": lambda a: tool_git_log(a.get("path"), a.get("limit", 15), a.get("files"))},
        "git_show":               {"desc": "ONE commit, whole: its metadata and the patch it introduced. The half git_log cannot answer — the log says a commit exists, this says what it DID. For 'what has changed since then', use git_diff with commit=<sha>.",
                                   "fn": lambda a: tool_git_show(a.get("path"), a.get("sha", ""))},
        "git_branch":             {"desc": "List branches, or create one and switch to it when 'name' is given. Make a branch before a substantial change: it is what lets the work be reviewed and dropped as a unit.",
                                   "fn": lambda a: tool_git_branch(a.get("path"), a.get("name"), a.get("base"))},
        "git_switch":             {"desc": "Go to a branch that already exists — main included. git_branch creates and switches; this is the way back. Refuses with uncommitted edits in the way and names them.",
                                   "fn": lambda a: tool_git_switch(a.get("path"), a.get("name", ""))},
        "git_merge":              {"desc": "Merge your work branch INTO the trunk (main by default): how a branch opened with git_branch comes home once its work is committed and verified. Refuses with uncommitted changes or conflicts, saying which files; a conflicting merge is aborted clean. Ends on the trunk.",
                                   "fn": lambda a: tool_git_merge(a.get("path"), a.get("branch", ""), a.get("into", "main"), bool(a.get("delete_branch", False)))},
        "code_worktree":          {"desc": "The tab's own git worktree, when another tab has the folder: info, diff against its base, merge into it, discard, list; claim is the window's.",
                                   "fn": lambda a: tool_code_worktree(a.get("op"), a.get("path"), a.get("name"), a.get("others"), a.get("force", False))},
        "git_commit":             {"desc": "Record a commit. By default it commits ONLY the files you edited this session, not everything dirty in the tree — the user's work-in-progress is not yours to sign. NEVER pushes. Refuses to commit on main/master unless the user explicitly asked (allow_main), because the trunk is the user's decision, not the loop's.",
                                   "fn": lambda a: tool_git_commit(a.get("path"), a.get("message", ""),
                                                                   a.get("files"), a.get("allow_main", False))},
        "project_journal":        {"desc": "Append a dated entry to the open project's journal: what HAPPENED (a decision, a trap, what changed and why). One of the four notes of the project's memory, read at the start of the conversation and when it changes; never rewritten, so the next session starts knowing it.",
                                   "fn": lambda a: tool_project_journal(a["path"], a["entry"], a.get("title", ""))},
        "project_journal_search": {"desc": "Journal entries naming a file or topic, whole, newest first: what was already changed there and why. Look before a fix or a change.",
                                   "fn": lambda a: tool_project_journal_search(a["path"], a["query"])},
        "project_write":          {"desc": "Write one of the open project's notes: 'spec' (a settled truth), 'future' (an older list of pending lines; what is newly pending is a line of work on the board, add_line) or 'journal' (a dated entry, never rewritten). replace=true rewrites 'spec' or 'future' whole. done=true with note='future' closes the pending line that says `text`: it moves to the journal, dated. add_note with one of these titles goes the same way; any other title in a project folder is refused.",
                                   "fn": lambda a: tool_project_write(a.get("path", ""), a.get("note", ""), a.get("text", ""), bool(a.get("replace", False)), bool(a.get("done", False)))},
        "search_working_memory":  {"desc": "Search INSIDE the full texts of the large results digested in this conversation (its working memory): the digest you got is an extract, the original is here whole. Words, a name, a figure — whatever you think of — and it returns the passages that mention it with the paragraphs around them and their lines; regex=true is grep. Use it before re-calling a tool for something an earlier result may already hold.",
                                   "fn": lambda a: tool_search_working_memory(a.get("query", ""), a.get("title", ""), bool(a.get("regex")), a.get("context", 1), a.get("k", 5))},
        "search_conversation":    {"desc": "Search what was said in the conversation your task comes from, when you are a sub-agent of a plan: your brief is a summary, this is the original. Words, a name, a figure, a condition — it returns the passages of the conversation that mention them, with the paragraphs around them; regex=true is grep. Search before assuming what the person meant; where the brief and the conversation disagree, the conversation wins. From the turn itself there is nothing behind to search.",
                                   "fn": lambda a: tool_search_conversation(a.get("query", ""), bool(a.get("regex")), a.get("context", 1), a.get("k", 5))},
        "read_note":              {"desc": "One note, by title (forgiving: exact, then unique substring) or id — whole when it fits, else BY LINES like code_read_range: the first window plus 'next', the exact call for the following lines. search_notes previews 500 chars; this is the text itself. A miss answers with the titles that DO exist.",
                                   "fn": lambda a: tool_read_note(a["category"], a.get("title", ""), a.get("note_id", ""), a.get("start_line"), a.get("end_line"))},
        "code_lint":              {"desc": "Real diagnostics: type errors, unused imports, compile errors — from each language's own checker.",
                                   "fn": lambda a: tool_code_lint(a["path"])},
        "code_deps":              {"desc": "Extract imports/exports from a file (dependencies).",
                                   "fn": lambda a: tool_code_deps(a["path"])},
        "code_references":        {"desc": "Find where a symbol is used. Uses the language server when one is available (semantic, authoritative: source=\"lsp\") and falls back to a TEXT search when not, SAYING which you got. Check the 'source' field before trusting a count. The text fallback is not a semantic one: it can MISS a reference (an aliased import, a dynamic call, a name built at runtime) and can MATCH the same name in an unrelated scope. Useful to find candidates; NOT proof that you have them all. Before a rename, read what it returns instead of trusting the count, and say so to the user rather than claiming the rename is complete.",
                                   "fn": lambda a: tool_code_references(a["path"], a["symbol"], a.get("project_path"))},
        "generate_pdf":           {"desc": "Generate a PDF from markdown or HTML, rendered by a real browser: headings, code and REAL formatted tables. Pass markdown and it gets document styling; pass full HTML (e.g. exactly what you painted on the canvas with render_html) and it prints as-is — canvas → PDF.",
                                   "fn": lambda a: tool_generate_pdf(a["content"], a.get("title", "Document"), a.get("output_path"))},
        "call_api":               {"desc": "Call any REST API. Auth: bearer, api_key_header, "
                                    "api_key_query, basic. Pass 'auth_from' with a site saved "
                                    "as kind 'apikey' and the key is taken FROM THE VAULT — a "
                                    "skill then says WHICH key instead of carrying it in plain "
                                    "text inside its own body.",
                                   "fn": lambda a: tool_call_api(a["url"], a.get("method", "GET"), a.get("headers"), a.get("body"),
                                       a.get("auth_type"), a.get("auth_token"), a.get("auth_key_name"), a.get("auth_key_value"),
                                       a.get("query_params"), a.get("timeout", 30), a.get("save_response"),
                                       a.get("auth_from"))},
        "read_folder":            {"desc": "Read all files in a folder: text, PDFs and office files come with their text; pictures are LISTED with their path (look at one with see_image). For batch processing.",
                                   "fn": lambda a: tool_read_folder(a["path"], a.get("extensions"))},
    }
    for _n, _tool in TOOLS.items():
        if _n.startswith(("code_", "git_")):
            _tool["fn"] = _project_scoped(_tool["fn"])
    for _n in ("read_file", "code_read_smart", "code_read_range", "code_read_file"):
        if _n in TOOLS:
            TOOLS[_n]["fn"] = _spill_aware(_n, TOOLS[_n]["fn"])
    for _n in ("code_read_smart", "code_read_range", "read_file"):
        if _n in TOOLS:
            TOOLS[_n]["fn"] = _journal_on_read(TOOLS[_n]["fn"],
                                               scoped=_n.startswith("code_"))
    import wb_tools as _wbt
    TOOLS.update(_wbt.tools())
    import hoplita_ar_jobs as _arj
    TOOLS.update(_arj.tools())
    def _wb_journal(path, text, title=""):
        try:
            known = _project_category(path) in (notes_mgr.get_categories() or [])
        except Exception:
            known = False
        if not known:
            return {"skipped": "not a project"}
        return tool_project_journal(path, text, title)
    _wbt.set_project_hooks(_project_category, _wb_journal)
    try:
        import wb_sync as _wbs
        import wb_store as _wbst

        def _wb_handle():
            try:
                return (fed_tools._store().data.get("handle") or "")
            except Exception:
                return ""

        def _wb_checkout(project):
            sql = _get_sql()
            return (sql.meta_get(f"code_path:{project}") or "") if sql else ""
        _wbst.store().checkout_for_project = _wb_checkout
        _wbs.setup(_get_sql, _wb_handle,
                   lambda proj: fed_tools._autopush_schedule("whiteboard", proj))
        _wbs.reconcile()
    except Exception as e:
        print(f"[WB-SYNC] not travelling: {e}", file=sys.stderr)
    try:
        import wb_jobs as _wbj
        _wbj.set_runner(_wb_draw_run, _wbt._project_of)
    except Exception as e:
        print(f"[WB-DRAW] unavailable: {e}", file=sys.stderr)


def _wb_draw_run(job):
    import fed_agent
    import wb_jobs as _wbj
    import wb_tools as _wbt
    import wb_vcs as _wbv
    root = job["root"]
    if job["what"] == "changes":
        r = subprocess.run(["git", "-C", root, "status", "--porcelain"],
                           capture_output=True, text=True, timeout=30,
                           **__import__("hoplita_paths").no_console())
        if r.returncode != 0:
            raise _wbj.JobError(f"{root} is not a git repository.")
        if not r.stdout.strip():
            raise _wbj.JobError("no_changes")
    elif job["what"] == "commit":
        try:
            _wbv.resolve(root, (job.get("ref") or "HEAD") + "~1")
        except Exception:
            raise _wbj.JobError("no_parent")
    elif job["what"] == "history":
        import wb_history as _wbh0
        try:
            if not _wbh0.range_head(root, job.get("since"), job.get("until")):
                raise _wbj.JobError("no_history")
        except _wbj.JobError:
            raise
        except Exception as e:
            raise _wbj.JobError(str(e)[:200])
    elif job["what"] == "incoming":
        import wb_pipeline as _wbp0
        try:
            _wbp0.incoming_pins(root, job["ref"])
        except _wbp0.PipelineError:
            raise _wbj.JobError("nothing_incoming")
        except Exception:
            raise _wbj.JobError("incoming_gone")
    info = None
    if job["what"] == "redraw":
        import wb_store as _wbst
        if not _wbst.store().exists(job["whiteboardId"]):
            raise _wbj.JobError(f"Whiteboard {job['whiteboardId']} does not exist.")
    if job["what"] == "update":
        import wb_store as _wbst
        try:
            info = _wbst.store().staleness(job["whiteboardId"])
            info["title"] = _wbst.store().snapshot(job["whiteboardId"]).get("title") or ""
        except Exception as e:
            raise _wbj.JobError(str(e))
        if not info.get("updatable"):
            raise _wbj.JobError("not_updatable")
        if not info.get("stale"):
            raise _wbj.JobError("up_to_date")
    alias = job.get("alias") or "base"
    if alias not in ("base", "default") and alias not in _model_pool():
        raise _wbj.JobError("model_unknown")
    _b, _k, _m = _orch_model_endpoint(alias, OrchestrationCtx(endpoint={}))
    if not _m:
        raise _wbj.JobError("No model configured to draw with.")
    job["model"] = _m

    import wb_pipeline as _wbp
    job["usage"] = {"calls": 0, "prompt": 0, "completion": 0, "largest": 0, "tools": {}}
    _acc_lock = threading.Lock()

    def _count(u):
        u = u or {}
        with _acc_lock:
            acc = job["usage"]
            acc["calls"] += 1
            acc["prompt"] += int(u.get("prompt_tokens") or 0)
            acc["completion"] += int(u.get("completion_tokens") or 0)
            acc["largest"] = max(acc["largest"], int(u.get("prompt_tokens") or 0))

    def _chat(msgs, tools, max_tokens=None):
        raw = _llm_chat_with_tools(msgs, tools, base_url=_b, api_key=_k, model=_m,
                                   max_tokens=max_tokens)
        _count((raw.get("usage") if isinstance(raw, dict) else None))
        return raw
    lang = {"es": "Spanish", "en": "English"}.get(
        CONFIG.get("APP", "language", fallback="en"), "English")
    try:
        local = bool(fed_tools._is_local_only(job.get("project") or ""))
    except Exception:
        local = False
    if local and not job.get("remote_ok"):
        import hoplita_desktop as _hd
        from urllib.parse import urlparse as _up
        _extra = []
        if CONFIG and CONFIG.has_option("HANDS", "local_hosts"):
            _extra = [h for h in re.split(r"[,\s]+", CONFIG.get("HANDS", "local_hosts", fallback="")) if h]
        if not _hd.endpoint_is_local(_b, extra_hosts=_extra):
            job["gate"] = {"model": _m, "host": _up(_b if "://" in _b else "http://" + _b).hostname or _b}
            raise _wbj.JobError("remote_model")
    is_blocked, allowed = _turn_tool_policy(tab_blocked=job.get("blocked") or (),
                                            local_only=local)
    allowed = set(allowed if allowed is not None else _allowed_tools())

    _jail = os.path.realpath(root)
    job["trace"] = []

    def _inside(p_):
        p_ = os.path.expanduser(str(p_ or "").strip()) or _jail
        if not os.path.isabs(p_):
            p_ = os.path.join(_jail, p_)
        rp = os.path.realpath(p_)
        return rp if rp == _jail or rp.startswith(_jail.rstrip(os.sep) + os.sep) else None

    def _exec(call_id, name, args):
        args = dict(args or {})
        props = (TOOL_PARAMS.get(name) or {}).get("properties") or {}
        where, outside = "", None
        for key in ("path", "project_path"):
            if key in props:
                j_ = _inside(args.get(key))
                if j_ is None:
                    outside = str(args.get(key))
                    break
                args[key] = j_
                where = where or j_
        if outside is None and isinstance(args.get("files"), list):
            outside = next((str(f) for f in args["files"] if _inside(f) is None), None)
        with _acc_lock:
            if len(job["trace"]) < 1000:
                job["trace"].append({"tool": name, "path": outside or where,
                                     "refused": outside is not None})
        if outside is not None:
            return json.dumps({"error": f"outside this project: {outside}. "
                                        f"A whiteboard reads only {root}."}, ensure_ascii=False)
        return fed_agent._execute_tool(name, args)

    def _on_event(ev):
        if ev.get("event") == "tool_result":
            refused = "is not available to this agent" in str(ev.get("result_preview") or "")
            with _acc_lock:
                _tally = job["usage"].setdefault("refused" if refused else "tools", {})
                _tally[ev.get("tool") or "?"] = _tally.get(ev.get("tool") or "?", 0) + 1

    def _agent(prompt, tools, max_iter, label):
        res = fed_agent.run_agentic_turn(
            user_message=prompt, on_event=_on_event, llm_chat=_chat,
            cancel=job["cancel"].is_set, turn_id=f"wb-draw-{job['id']}-{label}",
            max_iterations=max_iter, is_blocked=is_blocked,
            allowed_tools=set(tools) & allowed, qa=False,
            delegate=_exec, delegate_names=("*",))
        return res.get("reply") or ""

    def _json(prompt, system=None):
        return _llm_call_json(prompt, system=system, endpoint=(_b, _k, _m),
                              usage_sink=_count, breaker=False, quiet=True,
                              timeout=CONFIG.getint("CHAT", "timeout", fallback=300))

    def _progress(stage, **args):
        job["stage"] = dict(args, key=stage)

    _focus_keys = {"planning": "wb.focus_planning", "exploring": "wb.focus_exploring",
                   "writing": "wb.focus_writing", "checking": "wb.focus_checking"}

    def _focus(stage, **args):
        from hoplita_i18n import t as _t
        return _t(_focus_keys.get(stage, "wb.focus_writing"), **args)

    ctx = _wbp.Ctx(_json, _agent, cancelled=job["cancel"].is_set, progress=_progress,
                   lang=lang, focus=_focus,
                   parallel=max(1, min(3, CONFIG.getint("CHAT", "multi_max_parallel", fallback=2))))
    try:
        if job["what"] == "update":
            _wbp.update(job, ctx, info)
        elif job["what"] == "redraw":
            _wbp.redraw(job, ctx)
        elif job["what"] == "history":
            import wb_history as _wbh
            _wbh.draw(job, ctx, project_of=_wbt._project_of)
        else:
            _wbp.draw(job, ctx, project_of=_wbt._project_of)
    except _wbp.PipelineError as e:
        raise _wbj.JobError(str(e))
    res = {"reply": ""}
    if job["what"] in ("changes", "commit", "overview", "incoming", "history") and job.get("whiteboardId") \
            and not job["cancel"].is_set():
        try:
            import wb_store as _wbst
            if not (_wbst.store().snapshot(job["whiteboardId"]).get("document") or []):
                job["failed"] = True
                job["error"] = "empty"
                _wbst.store().command({"type": "delete", "reviewId": job["whiteboardId"]})
        except Exception:
            pass
    if job["what"] == "update" and not job["cancel"].is_set():
        try:
            import wb_store as _wbst
            if _wbst.store().staleness(job["whiteboardId"]).get("stale"):
                job["failed"] = True
                job["error"] = job.get("error") or "still_behind"
        except Exception:
            pass
    u = job["usage"]
    return f"{u['calls']} calls, {job.get('explored', 0)} parts explored" + \
        (" — followed the code without a model" if job.get("modelFree") else "")


def register_tool_params():
    global TOOL_PARAMS, TOOLS
    TOOL_PARAMS = {
        "plan_and_orchestrate":   {"properties": {"task": {"type": "string"}}, "required": ["task"]},
        "call_council":           {"properties": {"topic": {"type": "string", "description": "The matter, stated so it stands on its own: nobody sitting down has read your conversation."}, "members": {"type": "array", "items": {"type": "string"}, "description": "Pool aliases that take a seat. Empty = every pool model that sits on councils except you. The model asking never sits: naming yourself, or 'base', seats nobody."}, "first": {"type": "string", "description": "Who answers first — the one the others examine. Empty = the first of the list."}, "context": {"type": "string", "description": "What they need that does not belong in the statement of the matter: what you already tried, what came back, the constraints."}}, "required": ["topic"]},
        "search_web":             {"properties": {"query": {"type": "string"}}, "required": ["query"]},
        "terminal_tabs":          {"properties": {}},
        "terminal_open":          {"properties": {"name": {"type": "string", "description": "What to call it (e.g. the machine it will reach)."}, "command": {"type": "string", "description": "A first command to type into it."}}},
        "terminal_type":          {"properties": {"tab": {"type": "string", "description": "The terminal's number or name (terminal_tabs)."}, "text": {"type": "string"}, "keys": {"type": "array", "items": {"type": "string"}, "description": "Keys pressed after the text, in order: enter, tab, esc, backspace, space, up, down, left, right, home, end, pageup, pagedown, delete, ctrl-<letter>, or a single character typed as itself (a chord is its keys in a row: [\"ctrl-b\", \"c\"])."}, "enter": {"type": "boolean", "description": "Press Enter at the end (default true)."}, "wait": {"type": "number", "description": "The most seconds before reading the screen back (default 2): it ends early once the terminal answers what you typed; with until_still or until_output, the most to wait (default 60, at most 240; as a background_run job, at most 21600)."}, "until_output": {"type": "boolean", "description": "Read the screen back the moment the terminal says anything in answer: whatever it prints that is not your typing coming back. For a program that works in silence and prints only when it is done (the prompt coming back counts)."}, "until_still": {"type": "number", "description": "Read the screen back once the terminal has printed nothing for this many seconds: the program has come to rest."}}, "required": ["tab"]},
        "terminal_screen":        {"properties": {"tab": {"type": "string", "description": "The terminal's number or name (terminal_tabs)."}, "wait": {"type": "number", "description": "The most seconds to wait before reading it (default 0): it ends early once the terminal has printed something new since the last screen you were handed; with until_still or until_output, the most to wait (default 60, at most 240; as a background_run job, at most 21600)."}, "until_output": {"type": "boolean", "description": "Read it the moment the terminal prints anything from now on: for a program that works in silence and prints only when it is done (the prompt coming back counts)."}, "until_still": {"type": "number", "description": "Read it once the terminal has printed nothing for this many seconds: the program has come to rest."}}, "required": ["tab"]},
        "run_command":            {"properties": {"command": {"type": "string"}, "tab": {"type": "string", "description": "Which terminal of this conversation: its number or name (terminal_tabs). The first when omitted."}, "cwd": {"type": "string"}, "timeout": {"type": "integer", "description": "Seconds to wait. Raise it well above the default for installs, builds, migrations and test suites — 300 or more."}}, "required": ["command"]},
        "exec_command":           {"properties": {"command": {"type": "string"}, "cwd": {"type": "string"}, "timeout": {"type": "integer", "description": "Seconds to wait (default 600). A cut returns exit_code -1 with the partial output and the file that holds it."}}, "required": ["command"]},
        "background_run":         {"properties": {"tool": {"type": "string", "description": "the tool's exact name (any tool you have, including the shelved ones)"}, "arguments": {"type": "object", "description": "its arguments", "additionalProperties": True}, "label": {"type": "string", "description": "a few words that say what this job is for; they come back with its result"}}, "required": ["tool"]},
        "background_watch":       {"properties": {"label": {"type": "string", "description": "what this watch is for"}, "every_s": {"type": "integer", "description": "seconds between probes (minimum 5, default 30); for a terminal with no `text`, the seconds of silence that count as rest"}, "file": {"type": "string", "description": "a path: fires when it appears, disappears or changes"}, "command": {"type": "string", "description": "a shell command: fires when its exit code or output changes"}, "cwd": {"type": "string", "description": "the directory the command runs in"}, "tool": {"type": "string", "description": "a tool to call each round: fires when its result changes"}, "arguments": {"type": "object", "description": "the tool's arguments", "additionalProperties": True}, "terminal": {"type": "string", "description": "a terminal's number or name (terminal_tabs): fires when it has printed nothing for every_s seconds, or, with `text`, when it prints it"}, "text": {"type": "string", "description": "with `terminal`: the text that fires it when the terminal prints it. Only what the terminal has printed since the last typing into it counts, and not the echo of the typed line: text printed before that, or present in the command you typed, does not fire it"}, "output": {"type": "boolean", "description": "with `terminal` and no `text`: fires when the terminal prints anything after being silent, in place of when it comes to rest. For a program that works in silence and prints only when it is done"}, "wake": {"type": "string", "enum": ["change", "always"], "description": "change (default) = only when the probe's answer differs from the last round; always = every round"}, "until_s": {"type": "integer", "description": "life limit in seconds (0 = none)"}, "job_id": {"type": "string", "description": "an existing watch to re-pace or re-label instead of starting one"}}, "required": []},
        "background_stop":        {"properties": {"job_id": {"type": "string", "description": "the job to end (from background_run, background_watch or background_list)"}}, "required": ["job_id"]},
        "background_list":        {"properties": {"all": {"type": "boolean", "description": "true = every conversation's jobs, not only this one's"}}, "required": []},
        "render_html":            {"properties": {"html": {"type": "string", "description": "HTML/CSS/JS/SVG to render. Chart.js 4 available; D3/Plotly/three.js via CDN. <body> fragment or complete document."}, "append": {"type": "boolean", "description": "true = ADD this chunk to what is already on the canvas. Use it to build a LARGE document in 2-4 calls: a single huge call gets truncated by the output token cap and the server rejects it."}}, "required": ["html"]},
        "see_image":              {"properties": {"path": {"type": "string", "description": "the image file"}, "max_width": {"type": "integer", "description": "downscale width in px (default 1024)"}}, "required": ["path"]},
        "canvas_see":             {"properties": {"max_width": {"type": "integer", "description": "Screenshot width in px (default 1024). Smaller = fewer tokens."}}, "required": []},
        "canvas_eval":            {"properties": {"js": {"type": "string", "description": "JavaScript to run in the live page. The value of the last expression comes back (must be JSON-serializable)."}}, "required": ["js"]},
        "dashboard_render":       {"properties": {"html": {"type": "string", "description": "HTML+JS/SVG. Chart.js 4 already available. Alias of render_html."}, "append": {"type": "boolean", "description": "true = ADD this chunk to what is already on the canvas, to build a LARGE document across 2-4 calls."}}, "required": ["html"]},
        "read_file":              {"properties": {"path": {"type": "string"}}, "required": ["path"]},
        "list_dir":               {"properties": {"path": {"type": "string"}, "recursive": {"type": "boolean"}}},
        "list_experience":        {"properties": {"limit": {"type": "integer", "description": "How many, newest first (default 100)."}}},
        "search_experience":      {"properties": {"query": {"type": "string"}, "n_results": {"type": "integer"}}, "required": ["query"]},
        "search_lessons":         {"properties": {"query": {"type": "string"}, "n_results": {"type": "integer"},
                                                  "min_confidence": {"type": "number"},
                                                  "exclude_stale": {"type": "boolean"}}, "required": ["query"]},
        "list_lessons":           {"properties": {"include_stale": {"type": "boolean"}}, "required": []},
        "add_lesson":             {"properties": {"text": {"type": "string"},
                                                  "tags": {"type": "array", "items": {"type": "string"}},
                                                  "confidence": {"type": "number"}}, "required": ["text"]},
        "deactivate_lesson":      {"properties": {"id": {"type": "string"}}, "required": ["id"]},
        "delete_lesson":          {"properties": {"id": {"type": "string"}}, "required": ["id"]},
        "list_facts":             {"properties": {}, "required": []},
        "add_fact":               {"properties": {"text": {"type": "string", "description": "The fact in a clear sentence, e.g. '<someone or something> is called <name>'"},
                                                  "kind": {"type": "string", "enum": ["durable", "intencion", "estado"], "description": "durable = true from now on (a name, a relationship, a machine). intencion = something they mean to do, which stops being true once done or dropped. estado = how things are right now, which changes. Default durable."},
                                                  "life": {"type": "string", "enum": ["permanent", "relevant"], "description": "permanent = who the person is: rides every future prompt. relevant = something ongoing: found when its topic comes up, asked about after a silence. A moment is not a fact at all."}, "until": {"type": "string", "description": "YYYY-MM-DD: the day it is over (an appointment, a trip, a deadline). It is forgotten after it."},
                                                  "tags": {"type": "array", "items": {"type": "string"}}}, "required": ["text"]},
        "session_read":           {"properties": {"at": {"type": "integer", "description": "A marker: the `at` a log search (recall, session_moments, session_search) returned."},
                                                  "before": {"type": "integer", "description": "Messages before it (0-20, default 3)."},
                                                  "after": {"type": "integer", "description": "Messages after it (0-20, default 3)."}},
                                   "required": ["at"]},
        "session_moments":        {"properties": {"query": {"type": "string"},
                                                  "limit": {"type": "integer"},
                                                  "window_min": {"type": "integer", "description": "Minutes of silence that end a moment. 5 by default."}},
                                   "required": ["query"]},
        "session_search":         {"properties": {"query": {"type": "string"},
                                                  "limit": {"type": "integer"},
                                                  "session": {"type": "string"},
                                                  "context": {"type": "integer", "description": "How many messages before/after each hit. 0 = just the hit."},
                                                  "include_machinery": {"type": "boolean", "description": "Also search what the tools did (tool, arguments, head of the result) and what compactions summarised. Off by default, so a word does not bring back file dumps; on for 'what command did I run', 'what did that call return'."}},
                                   "required": ["query"]},
        "propose_memory_change":  {"properties": {"target_id": {"type": "string"},
                                                  "action": {"type": "string", "enum": ["retire", "replace", "prune"]},
                                                  "new_text": {"type": "string"},
                                                  "why": {"type": "string"},
                                                  "quotes": {"type": "array", "items": {"type": "object"},
                                                             "description": "Literal lines from the log that support this. Without them the proposal is refused."}},
                                   "required": ["target_id", "action", "quotes"]},
        "recall":                 {"properties": {"query": {"type": "string"},
                                                  "terms": {"type": "array", "items": {"type": "string"},
                                                            "description": "Words the stored record would likely contain: synonyms, the category word, brands, proper names. Widens a word search that the question's own phrasing would miss."},
                                                  "n_results": {"type": "integer"}},
                                   "required": ["query"]},
        "search_facts":           {"properties": {"query": {"type": "string"},
                                                  "n_results": {"type": "integer"}},
                                   "required": ["query"]},
        "delete_fact":            {"properties": {"id": {"type": "string", "description": "The id of the fact to delete (obtained from search_facts)"}}, "required": ["id"]},
        "edit_fact":              {"properties": {"id": {"type": "string", "description": "The id of the fact to edit (obtained from search_facts)"},
                                                  "text": {"type": "string", "description": "New text of the fact"},
                                                  "tags": {"type": "array", "items": {"type": "string"}}}, "required": ["id"]},
        "search_notes":           {"properties": {"search_term": {"type": "string"}, "category": {"type": "string"}}, "required": ["search_term"]},
        "use_skill":              {"properties": {"search_term": {"type": "string"}, "category": {"type": "string"}}, "required": ["search_term"]},
        "skill_folder":           {"properties": {"category": {"type": "string", "description": "Folder to mark or unmark. Omit to only ask which ones are skills."}, "on": {"type": "boolean", "description": "true = it is skills (default); false = take it out."}}, "required": []},
        "list_categories":        {"properties": {}},
        "add_note":               {"properties": {"category": {"type": "string"}, "title": {"type": "string"}, "content": {"type": "string"}}, "required": ["category", "title", "content"]},
        "delete_note":            {"properties": {"category": {"type": "string"}, "note_id": {"type": "string"}}, "required": ["category", "note_id"]},
        "update_note":            {"properties": {"category": {"type": "string"}, "note_id": {"type": "string"}, "title": {"type": "string"}, "content": {"type": "string"}, "changes": {"type": "array", "items": {"type": "object", "properties": {"old": {"type": "string"}, "new": {"type": "string"}}, "required": ["old", "new"]}, "description": "Exact-match edits applied in order; each 'old' must occur exactly once."}}, "required": ["category", "note_id"]},
        "get_credential":         {"properties": {"site": {"type": "string"}}, "required": ["site"]},
        "get_card":               {"properties": {"site": {"type": "string"}}, "required": ["site"]},
        "get_api_key":            {"properties": {"site": {"type": "string"}}, "required": ["site"]},
        "mail_folders":           {"properties": {"account": {"type": "string", "description": "Credential name of kind 'mail'; optional with one mailbox."}},
                                   "required": []},
        "mail_list":              {"properties": {"account": {"type": "string", "description": "Credential name of kind 'mail'; optional with one mailbox."},
                                                  "folder": {"type": "string", "description": "Folder name or role (inbox, junk, trash, sent, archive). Default INBOX."},
                                                  "limit": {"type": "integer", "description": "How many, newest first (max 100). Default 25."},
                                                  "unseen": {"type": "boolean", "description": "Only unread messages."},
                                                  "since": {"type": "string", "description": "YYYY-MM-DD, on or after."},
                                                  "before": {"type": "string", "description": "YYYY-MM-DD, before."},
                                                  "from": {"type": "string", "description": "Sender contains."},
                                                  "to": {"type": "string", "description": "Recipient contains."},
                                                  "subject": {"type": "string", "description": "Subject contains."},
                                                  "text": {"type": "string", "description": "Headers or body contain."}},
                                   "required": []},
        "mail_read":              {"properties": {"account": {"type": "string", "description": "Credential name of kind 'mail'; optional with one mailbox."},
                                                  "uid": {"type": "integer", "description": "The uid mail_list gives."},
                                                  "folder": {"type": "string", "description": "The folder the uid belongs to. Default INBOX."},
                                                  "max_chars": {"type": "integer", "description": "Text cap. Default 20000."}},
                                   "required": ["uid"]},
        "mail_move":              {"properties": {"account": {"type": "string", "description": "Credential name of kind 'mail'; optional with one mailbox."},
                                                  "uids": {"type": "array", "items": {"type": "integer"}, "description": "uids from mail_list, of 'folder'."},
                                                  "to": {"type": "string", "description": "Destination: a folder name or a role (junk, trash, inbox, archive)."},
                                                  "folder": {"type": "string", "description": "Where the uids are now. Default INBOX."}},
                                   "required": ["uids", "to"]},
        "mail_send":              {"properties": {"account": {"type": "string", "description": "Credential name of kind 'mail'; optional with one mailbox."},
                                                  "to": {"type": "array", "items": {"type": "string"}, "description": "Recipients ('a@b.c' or 'Name <a@b.c>'). Optional with reply_to_uid."},
                                                  "subject": {"type": "string", "description": "One line. Optional with reply_to_uid ('Re: ' + the original)."},
                                                  "body": {"type": "string", "description": "The message, plain text."},
                                                  "cc": {"type": "array", "items": {"type": "string"}},
                                                  "bcc": {"type": "array", "items": {"type": "string"}},
                                                  "html": {"type": "string", "description": "An HTML version of the body, optional."},
                                                  "attachments": {"type": "array", "items": {"type": "string"}, "description": "Paths of files to attach."},
                                                  "reply_to_uid": {"type": "integer", "description": "uid (from mail_list) of the message this answers."},
                                                  "folder": {"type": "string", "description": "Folder of reply_to_uid. Default INBOX."},
                                                  "from_name": {"type": "string", "description": "Display name for the sender."},
                                                  "save_sent": {"type": "boolean", "description": "Keep a copy in Sent. Default true."}},
                                   "required": ["body"]},
        "get_otp":                {"properties": {"site": {"type": "string"}}, "required": ["site"]},
        "list_credentials":       {"properties": {}},
        "fill_credentials":       {"properties": {"site": {"type": "string"}}, "required": ["site"]},
        "get_todo_context":       {"properties": {}},
        "add_appointment":        {"properties": {"date": {"type": "string", "description": "'YYYY-MM-DD HH:MM', or 'YYYY-MM-DD' for a whole day. Nothing else is accepted."}, "title": {"type": "string"}, "description": {"type": "string"}, "urgency": {"type": "string"}, "project": {"type": "string", "description": "Optional TODO project. 'general' if not specified."}}, "required": ["date", "title", "description"]},
        "add_task":               {"properties": {"title": {"type": "string"}, "description": {"type": "string"}, "priority": {"type": "string"}, "progress": {"type": "integer"}, "project": {"type": "string", "description": "Optional TODO project. 'general' if not specified."}, "depends_on": {"type": "array", "items": {"type": "string"}, "description": "Titles of tasks in the same project this task depends on."}, "line": {"type": "string", "description": "Title of the project's line of work this task belongs to."}, "parent": {"type": "string", "description": "Title of the task this one is a subtask of."}}, "required": ["title", "description"]},
        "add_line":               {"properties": {"title": {"type": "string"}, "goal": {"type": "string"}, "project": {"type": "string"}, "state": {"type": "string", "enum": ["future", "planned", "doing", "review", "done"]}}, "required": ["title"]},
        "update_line":            {"properties": {"line": {"type": "string", "description": "The line's current title."}, "state": {"type": "string", "enum": ["future", "planned", "doing", "review", "done"]}, "title": {"type": "string"}, "goal": {"type": "string"}, "project": {"type": "string"}}, "required": ["line"]},
        "delete_line":            {"properties": {"line": {"type": "string"}, "project": {"type": "string"}}, "required": ["line"]},
        "task_line":              {"properties": {"task_title": {"type": "string"}, "line": {"type": "string", "description": "The line's title; '' leaves the task loose."}, "project": {"type": "string"}}, "required": ["task_title", "line"]},
        "update_task_progress":   {"properties": {"task_title": {"type": "string"}, "new_progress": {"type": "integer"}}, "required": ["task_title", "new_progress"]},
        "task_depends":           {"properties": {"task_title": {"type": "string"}, "depends_on": {"type": "array", "items": {"type": "string"}}, "project": {"type": "string"}}, "required": ["task_title", "depends_on"]},
        "list_appointments":      {"properties": {"project": {"type": "string", "description": "Optional: filter by project."}}, "required": []},
        "delete_appointment":     {"properties": {"id": {"type": "string", "description": "The appointment's id from list_appointments: deletes that one."}, "title": {"type": "string", "description": "Exact title, when no id is given."}, "date": {"type": "string", "description": "Optional, with title: 'YYYY-MM-DD HH:MM' (that moment) or 'YYYY-MM-DD' (that day)."}}, "required": []},
        "delete_all_appointments": {"properties": {"contains": {"type": "string", "description": "Title substring (optional)."}, "date": {"type": "string", "description": "Optional: 'YYYY-MM-DD HH:MM' (that moment) or 'YYYY-MM-DD' (that day)."}, "project": {"type": "string", "description": "Project (optional)."}, "confirm": {"type": "boolean", "description": "Mandatory true if you provide no filter (deletes everything)."}}, "required": []},
        "list_todo_projects":     {"properties": {}},
        "add_todo_project":       {"properties": {"name": {"type": "string"}}, "required": ["name"]},
        "delete_todo_project":    {"properties": {"name": {"type": "string"}}, "required": ["name"]},
        "list_cron":              {"properties": {}},
        "add_cron":               {"properties": {"name": {"type": "string"}, "instruction": {"type": "string"}, "schedule_type": {"type": "string"}, "interval_minutes": {"type": "integer"}, "fixed_datetime": {"type": "string"}, "daily_times": {"type": "array", "items": {"type": "string"}}, "target": {"type": "string", "description": "local | child:<handle> | friend:<handle>. A LOCAL child (child_list) is written the same way and is the most reliable target there is: a remote peer only runs the job when it happens to be online, a local child always does."}, "context_current": {"type": "boolean", "description": "true = attach THE CONVERSATION YOU ARE IN RIGHT NOW. This is the normal case: the user says «set up a cron with this conversation and follow it up yourself» and means the one you are both in. You do not need its title — you do not have it. Pair it with context_live=true when they ask you to keep working on it."}, "context_session": {"type": "string", "description": "ANOTHER conversation, by title or uuid, when they mean a different one than this. Leave empty and use context_current for the current one. Title or uuid of a saved conversation this job CONTINUES: each run loads the whole chat, follows the instruction as its next turn and writes its findings back into it."}, "context_live": {"type": "boolean", "description": "Default true: the job CONTINUES the attached conversation — every run reads the whole chat (compacted when it outgrows the window, like a tab), works, and appends its findings to it, so reopening the tab shows the whole watch. false = remember only a frozen summary taken at attach time, for a job that must never touch the conversation."}, "model": {"type": "string", "description": "The job's own model: empty = the router decides per run, 'base' = the [API] model pinned, or a pool alias."}, "own_tab": {"type": "boolean", "description": "true = the job gets a tab of its own: each run is a turn there, the person can talk to it between runs, and it runs in parallel. For standing workers (watch my mail, follow a feed)."}}, "required": ["name", "instruction", "schedule_type"]},
        "load_tools":             {"properties": {"names": {"type": "array", "items": {"type": "string"}, "description": "Exact tool names from the catalogue."}}, "required": ["names"]},
        "pdf_info":               {"properties": {"source": {"type": "string", "description": "Path to the PDF."},
                                                  "password": {"type": "string", "description": "To open an encrypted source."},
                                                  "pages": {"type": "string", "description": "Which pages for text extraction, e.g. '1,3-5'. Default all."},
                                                  "text": {"type": "string", "description": "'full' = text per page · 'bottom'/'top' = only the edge band (where printed folios live). Omit for structure only."},
                                                  "render": {"type": "integer", "description": "Render THIS page (1-based) to a PNG file next to the source — to look at a scan, or paste into the chat."},
                                                  "dpi": {"type": "integer", "description": "Render resolution (default 120)."}},
                                   "required": ["source"]},
        "pdf":                    {"properties": {"source": {"type": "string", "description": "Path to the source PDF."},
                                                  "output": {"type": "string", "description": "Path for the resulting PDF."},
                                                  "password": {"type": "string", "description": "To open an encrypted source."},
                                                  "metadata": {"type": "object", "description": "Optional {Title, Author, Subject...} written into the result."},
                                                  "steps": {"type": "array", "items": {"type": "object"},
                                                            "description": "Pipeline, applied in order; each step is ONE {verb: {params}}. "
                                                            "split_two_up:{order:'left-first'|'right-first'|'auto'} splits scanned double pages into halves · "
                                                            "select:{pages:'10,13', numbering:'physical'|'printed', offset:int, auto:bool} keeps pages (printed+auto reads the inked folios to find the offset) · "
                                                            "merge:{source, position:'end'|'start'|index} · rotate:{pages, degrees} · "
                                                            "crop:{pages, box:[x0,y0,x1,y1]} or {pages, half:'left'|'right'|'top'|'bottom'} · "
                                                            "scale:{pages, factor} · n_up:{per_page:2} composes 2 pages per sheet · "
                                                            "stamp:{text, pages, size, rotate, color, opacity} · watermark:{text,...} (diagonal translucent defaults) · "
                                                            "page_numbers:{start, format:'{n}' or '{n}/{total}', position} · overlay_pdf:{source, pages} · "
                                                            "fill_form:{fields:{name:value}} · encrypt:{password, owner_password}"}},
                                   "required": ["source", "output", "steps"]},
        "office_info":            {"properties": {"source": {"type": "string", "description": "Path to the .docx/.xlsx/.pptx."},
                                                  "range": {"type": "string", "description": "docx: block indexes '10-40' · pptx: slides '2-5' · xlsx: cells 'A1:F30'. Default: the start."},
                                                  "sheet": {"type": "string", "description": "xlsx: which sheet (default the active one)."},
                                                  "find": {"type": "string", "description": "Where this text occurs: blocks, cells or slides+shapes."},
                                                  "match_case": {"type": "boolean", "description": "For find; default true."},
                                                  "view": {"type": "boolean", "description": "true = also render the file as HTML on the canvas."}},
                                   "required": ["source"]},
        "office":                 {"properties": {"source": {"type": "string", "description": "Path to the .docx/.xlsx/.pptx."},
                                                  "output": {"type": "string", "description": "Where to write the result; the source path itself to edit in place."},
                                                  "accept_loss": {"type": "boolean", "description": "Overwrite the source even if parts the library cannot carry would be dropped (they are named first)."},
                                                  "steps": {"type": "array", "items": {"type": "object"},
                                                            "description": "Applied in order; each step is ONE {verb: {params}}. "
                                                            "DOCX — replace:{find, replace, match_case} (body, tables, headers, footers) · set_paragraph:{index, text, style} · "
                                                            "insert_before / insert_after:{index, text, style} · append:{text, style} · delete:{index} (a paragraph or a table) · "
                                                            "set_cell:{table, row, col, text} · add_row:{table, values} · add_table:{rows:[[...]], after, style}. "
                                                            "Indexes are block numbers from office_info and refer to the document AS IT IS at that step. "
                                                            "XLSX — set:{sheet, cell, value} (a value starting with '=' is a formula) · set_range:{sheet, start, rows:[[...]]} · "
                                                            "insert_rows / delete_rows:{sheet, at, count} · insert_cols / delete_cols:{sheet, at:'C', count} · "
                                                            "add_sheet:{name, index} · rename_sheet:{sheet, name} · delete_sheet:{sheet} · replace:{find, replace, sheet} (text cells only). "
                                                            "Moving rows/columns does not rewrite formulas. "
                                                            "PPTX — replace:{find, replace, notes} · set_text:{slide, shape (id or name), text} (one paragraph per line) · "
                                                            "add_slide:{layout, title, body (text or list), position} · delete_slide:{slide} · move_slide:{slide, to} · notes:{slide, text}. "
                                                            "Slides are 1-based."}},
                                   "required": ["source", "output", "steps"]},
        "intent":                 {"properties": {"set": {"type": "array", "items": {"type": "string"}, "description": "Replace the whole list with these goals (short, 3-8 words each), in order."},
                                                  "add": {"type": "array", "items": {"type": "string"}, "description": "Append goals without touching the rest."},
                                                  "done": {"type": "array", "items": {"type": "integer"}, "description": "Ids achieved — cross them out."},
                                                  "failed": {"type": "array", "items": {"type": "integer"}, "description": "Ids that did NOT work — mark them and move on."},
                                                  "doing": {"type": "integer", "description": "The single id you are attacking right now."}},
                                   "required": []},
        "cron_set_context":       {"properties": {"job_id": {"type": "string"}, "session": {"type": "string", "description": "Title or uuid; empty detaches."}}, "required": ["job_id"]},
        "session_brief":          {"properties": {"session": {"type": "string", "description": "Title or uuid."}, "refresh": {"type": "boolean"}}, "required": ["session"]},
        "session_recall":         {"properties": {"session": {"type": "string"}, "query": {"type": "string"}, "k": {"type": "integer"}}, "required": ["session"]},
        "delete_cron":            {"properties": {"job_id": {"type": "string"}}, "required": ["job_id"]},
        "toggle_cron":            {"properties": {"job_id": {"type": "string"}, "enabled": {"type": "boolean"}}, "required": ["job_id", "enabled"]},
        "update_cron":            {"properties": {"job_id": {"type": "string", "description": "Empty in a job's own tab = that tab's job."}, "instruction": {"type": "string", "description": "The new task, whole: it replaces the old one."}, "name": {"type": "string"}, "schedule_type": {"type": "string", "description": "interval | daily | weekly | fixed | startup"}, "interval_minutes": {"type": "integer"}, "daily_times": {"type": "array", "items": {"type": "string"}}, "weekdays": {"type": "array", "items": {"type": "integer"}}, "fixed_datetime": {"type": "string"}, "model": {"type": "string"}, "enabled": {"type": "boolean"}}},
        "delete_current_cron_job":{"properties": {}},
        "set_cron_context":       {"properties": {"job_id": {"type": "string"}}, "required": ["job_id"]},
        "disable_current_cron_job":{"properties": {}},
        "alert":                  {"properties": {"title": {"type": "string"}, "message": {"type": "string"}}, "required": ["title", "message"]},
        "get_agentic_config":     {"properties": {}},
        "see_my_config":          {"properties": {"section": {"type": "string", "description": "One section, e.g. 'MCP_SERVERS'. Omit for the map of every section and its keys."}}, "required": []},
        "edit_my_config":         {"properties": {"section": {"type": "string", "description": "Section name without brackets, e.g. 'MCP_SERVERS' or 'MODEL:fast'. Created if missing."}, "key": {"type": "string", "description": "The key to set or remove."}, "value": {"type": "string", "description": "The new value (omit with delete=true)."}, "delete": {"type": "boolean", "description": "true removes the key."}, "changes": {"type": "array", "items": {"type": "object", "properties": {"section": {"type": "string"}, "key": {"type": "string"}, "value": {"type": "string"}, "delete": {"type": "boolean"}}, "required": ["section", "key"]}, "description": "Several changes applied together under one approval, in order. Use instead of section/key/value."}}, "required": []},
        "read_my_docs":           {"properties": {"query": {"type": "string", "description": "Words to look for, e.g. 'MCP_SERVERS stdio'."}, "section": {"type": "string", "description": "A section title to read whole, as the outline or a search gave it."}, "file": {"type": "string", "description": "Narrow to one file, e.g. 'CONFIG.md'."}}, "required": []},
        "screenshot_web":         {"properties": {"url": {"type": "string"}, "headless": {"type": "boolean"}, "output_path": {"type": "string"}}, "required": ["url"]},
        "browse_web":             {"properties": {"task": {"type": "string"}, "url": {"type": "string"}, "headless": {"type": "boolean"}, "max_steps": {"type": "integer"}, "endpoint": {"type": "object", "description": "Which LLM drives the browser when [BROWSER] has no model: {base_url, api_key, model}. Faces attach their tab's pin; sub-agents inherit their own."}}, "required": ["task"]},
        "scrape_url":             {"properties": {"url": {"type": "string"}, "max_chars": {"type": "integer"}, "escalate": {"type": "boolean", "description": "Let it drive a real browser if scraping fails (default true)"}, "depth": {"type": "integer", "description": "0=this page only (default). 1-3=follow links on the SAME domain up to N levels, capped by max_pages"}}, "required": ["url"]},
        "search_rag":             {"properties": {"query": {"type": "string"}, "top_k": {"type": "integer"}}, "required": ["query"]},
        "code_projects":          {"properties": {}},
        "code_project_name":      {"properties": {"path": {"type": "string"}}},
        "code_index":             {"properties": {"path": {"type": "string"}, "name": {"type": "string", "description": "The project's name, ONLY when the user gave one. Names its memory folder, its task project and what a peer sees. Default: the folder's basename."}}},
        "sticky_note":            {"properties": {"text": {"type": "string", "description": "The WHOLE note as it must now read, at most 15 lines. Empty clears it."}}, "required": ["text"]},
        "canvas_undo":            {"properties": {}, "required": []},
        "code_symbols":           {"properties": {"query": {"type": "string", "description": "The name to locate. Empty = the project's shape."}, "path": {"type": "string", "description": "Project root. Defaults to the open project."}, "limit": {"type": "integer"}}, "required": []},
        "code_read_smart":        {"properties": {"path": {"type": "string"}, "search": {"type": "string"}}, "required": ["path"]},
        "code_read_range":        {"properties": {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"}}, "required": ["path", "start_line", "end_line"]},
        "code_search":            {"properties": {"path": {"type": "string", "description": "Directory to search — there is no sensible default (the daemon's cwd is HOPLITA itself). In code mode: the open project's path."}, "query": {"type": "string", "description": "LITERAL text, matched case-insensitively as a substring. Not a regex: metacharacters are searched as plain characters."}, "file_pattern": {"type": "string"}, "cursor": {"type": "string", "description": "The cursor of a page's `next`, for the following page of the same search."}, "per_scope": {"type": "integer", "description": "Lines kept per function in `results` (default 5; 0 = every line)."}}, "required": ["query", "path"]},
        "code_apply_patch":       {"properties": {"path": {"type": "string"}, "changes": {"type": "array", "items": {"type": "object", "properties": {"old": {"type": "string", "description": "The text to find, copied from the file byte for byte: indentation, quotes and blank lines included. Empty only to create a new file."}, "new": {"type": "string", "description": "What takes its place."}, "expected": {"type": "integer", "description": "How many times 'old' occurs in the file; every occurrence is replaced. Default 1. A count the file does not have applies nothing."}}, "required": ["old", "new"]}, "description": "Exact-match edits applied in order. Each 'old' must occur exactly once unless 'expected' says how many identical copies there are: when it occurs more than once, add the line before or after it so it matches once, or set 'expected' to change every copy."}}, "required": ["path", "changes"]},
        "code_write_file":        {"properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]},
        "code_undo":              {"properties": {"path": {"type": "string", "description": "Any path inside the project. Defaults to the current directory."}, "steps": {"type": "integer", "description": "How many edits to undo, newest first. Default 1."}}},
        "code_propose_verify":    {"properties": {"path": {"type": "string", "description": "Any path inside the project."}}},
        "code_definition":        {"properties": {"path": {"type": "string"}, "symbol": {"type": "string"}, "project_path": {"type": "string"}}, "required": ["path", "symbol"]},
        "code_outline":           {"properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path"]},
        "code_diagnostics":       {"properties": {"path": {"type": "string"}, "content": {"type": "string", "description": "The buffer as it is now, if it differs from disk."}}, "required": ["path"]},
        "code_lsp_status":        {"properties": {"path": {"type": "string"}}},
        "code_toolchain":         {"properties": {"path": {"type": "string", "description": "Any path inside the project. Defaults to the current directory."}}},
        "code_checkpoints":       {"properties": {"path": {"type": "string", "description": "Any path inside the project. Defaults to the current directory."}}},
        "code_reject_hunk":       {"properties": {"path": {"type": "string"}, "file": {"type": "string", "description": "Path relative to the repo root."}, "hunk": {"type": "integer", "description": "Index of the hunk within that file's diff, from 0."}, "header": {"type": "string", "description": "The '@@ ...' line as shown, to detect that the diff moved."}, "patch": {"type": "string", "description": "The hunk EXACTLY as it was displayed. Preferred: the index alone means different hunks in different views, and it cannot express a hunk that git merged with the user's own edit."}}, "required": ["file", "hunk"]},
        "git_status":             {"properties": {"path": {"type": "string", "description": "Any path inside the project."}}},
        "git_diff":               {"properties": {"path": {"type": "string"},
                                                  "files": {"type": "array", "items": {"type": "string"}, "description": "Limit the diff to these paths."},
                                                  "staged": {"type": "boolean", "description": "Diff the index instead of the working tree."},
                                                  "since_checkpoint": {"type": "boolean", "description": "Compare against the snapshot before YOUR first edit this session."},
                                                  "stat_only": {"type": "boolean", "description": "Summary of files and line counts instead of the full patch."},
                                                  "commit": {"type": "string", "description": "Compare the tree as it is NOW against this commit."}}},
        "git_log":                {"properties": {"path": {"type": "string"},
                                                  "limit": {"type": "integer", "description": "How many commits (default 15, max 100)."},
                                                  "files": {"type": "array", "items": {"type": "string"}, "description": "Only commits touching these paths."}}},
        "git_show":               {"properties": {"path": {"type": "string"},
                                                  "sha": {"type": "string", "description": "The commit to show (from git_log)."}},
                                   "required": ["sha"]},
        "git_switch":             {"properties": {"path": {"type": "string"}, "name": {"type": "string", "description": "An existing branch to go to (e.g. main)."}}, "required": ["name"]},
        "code_worktree":          {"properties": {"op": {"type": "string", "enum": ["claim", "info", "diff", "merge", "discard", "list"]}, "path": {"type": "string"}, "name": {"type": "string"}, "others": {"type": "array", "items": {"type": "string"}}, "force": {"type": "boolean"}}, "required": ["op"]},
        "git_merge":              {"properties": {"path": {"type": "string"}, "branch": {"type": "string", "description": "The work branch to merge."}, "into": {"type": "string", "description": "The target branch. Default main."}, "delete_branch": {"type": "boolean", "description": "Delete the work branch after a successful merge. Default false."}}, "required": ["branch"]},
        "git_branch":             {"properties": {"path": {"type": "string"},
                                                  "name": {"type": "string", "description": "Create this branch and switch to it. Omit to just list."},
                                                  "base": {"type": "string", "description": "Start point for the new branch."}}},
        "git_commit":             {"properties": {"path": {"type": "string"},
                                                  "message": {"type": "string"},
                                                  "files": {"type": "array", "items": {"type": "string"}, "description": "Only these paths. Default: everything changed."},
                                                  "allow_main": {"type": "boolean", "description": "Permit committing on main/master. Only when the user asked."}}, "required": ["message"]},
        "project_journal":        {"properties": {"path": {"type": "string", "description": "The open project's root path (its folder name is the project's notes folder)."},
                                                  "entry": {"type": "string", "description": "What to record: a decision, a trap, state worth keeping across sessions."},
                                                  "title": {"type": "string", "description": "Short header for the entry; default is its first line."}},
                                   "required": ["path", "entry"]},
        "project_journal_search": {"properties": {"path": {"type": "string"}, "query": {"type": "string", "description": "A file path or name, or topic words (all must appear)."}}, "required": ["path", "query"]},
        "project_write":          {"properties": {"path": {"type": "string", "description": "The open project's directory (or its folder name)."}, "note": {"type": "string", "enum": ["spec", "future", "journal"]}, "text": {"type": "string", "description": "spec: one short truth (≤600 chars). future: one pending line per item (done=true: the line to close). journal: the entry."}, "replace": {"type": "boolean", "description": "Rewrite 'spec' or 'future' whole (default false)."}, "done": {"type": "boolean", "description": "note='future' only: close the pending line that says `text`."}}, "required": ["path", "note", "text"]},
        "search_working_memory":  {"properties": {"query": {"type": "string", "description": "Words to look for (ranked by how many of the rarer ones a passage covers), or a pattern with regex=true."}, "title": {"type": "string", "description": "One stored text (its title, or part of it); empty searches all of this conversation's."}, "regex": {"type": "boolean"}, "context": {"type": "integer", "description": "Paragraphs before and after each hit (0-5, default 1)."}, "k": {"type": "integer", "description": "How many passages (default 5)."}}, "required": ["query"]},
        "search_conversation":    {"properties": {"query": {"type": "string", "description": "Words to look for (ranked by how many of the rarer ones a passage covers), or a pattern with regex=true."}, "regex": {"type": "boolean"}, "context": {"type": "integer", "description": "Paragraphs before and after each hit (0-5, default 1)."}, "k": {"type": "integer", "description": "How many passages (default 5)."}}, "required": ["query"]},
        "read_note":              {"properties": {"category": {"type": "string", "description": "The notes folder."},
                                                  "title": {"type": "string", "description": "The note's title (exact or unique substring)."},
                                                  "note_id": {"type": "string", "description": "Exact id, when you have it (wins over title)."},
                                                  "start_line": {"type": "integer", "description": "First line to return (1-based). Omit for the beginning."},
                                                  "end_line": {"type": "integer", "description": "Last line to return. Omit for as much as fits; the answer says the next call."}},
                                   "required": ["category"]},
        "code_lint":              {"properties": {"path": {"type": "string"}}, "required": ["path"]},
        "code_deps":              {"properties": {"path": {"type": "string"}}, "required": ["path"]},
        "code_references":        {"properties": {"path": {"type": "string"}, "symbol": {"type": "string"}, "project_path": {"type": "string"}}, "required": ["path", "symbol"]},
        "generate_pdf":           {"properties": {"content": {"type": "string"}, "title": {"type": "string"}, "output_path": {"type": "string"}}, "required": ["content"]},
        "call_api":               {"properties": {"auth_from": {"type": "string", "description": "Site saved as kind 'apikey'; the key is read from the vault instead of being passed here."}, "url": {"type": "string"}, "method": {"type": "string"}, "headers": {"type": "object"},
                                                  "body": {}, "auth_type": {"type": "string"}, "auth_token": {"type": "string"},
                                                  "auth_key_name": {"type": "string"}, "auth_key_value": {"type": "string"},
                                                  "query_params": {"type": "object"}, "timeout": {"type": "integer"},
                                                  "save_response": {"type": "string"}}, "required": ["url"]},
        "read_folder":            {"properties": {"path": {"type": "string"}, "extensions": {"type": "array", "items": {"type": "string"}}}, "required": ["path"]},
    }

    try:
        import fed_tools
        TOOLS.update(fed_tools.FED_TOOLS)
        TOOL_PARAMS.update(fed_tools.FED_TOOL_PARAMS)
    except Exception as _e:
        print(f"[MCP] ⚠ Federation tools not loaded: {_e}")

    TOOLS.update({
        "chat_session_save":   {"desc": "Save/overwrite a chat session (local tab) to the encrypted store.",
                                "fn": lambda a: tool_chat_session_save(a)},
        "chat_session_list":   {"desc": "List saved chat sessions (metadata, newest first).",
                                "fn": lambda a: tool_chat_session_list(a)},
        "chat_session_load":   {"desc": "Load a full chat session (with history) by uuid.",
                                "fn": lambda a: tool_chat_session_load(a)},
        "chat_session_delete": {"desc": "Delete a chat session (tombstone, syncs).",
                                "fn": lambda a: tool_chat_session_delete(a)},
        "chat_session_star":   {"desc": "Star or unstar a saved chat session: a starred one stands at the top of the list whatever its date, the prune leaves it alone, and the mark syncs.",
                                "fn": lambda a: tool_chat_session_star(a)},
        "chat_session_prune":  {"desc": "Delete every saved chat session last used between two dates (YYYY-MM-DD, inclusive; 'to' alone = older than). dry_run lists them first.",
                                "fn": lambda a: tool_chat_session_prune(a)},
        "working_memory_forget": {"desc": "Drop what a conversation left in a "
                                  "folder: its WORKING MEMORY (the full texts "
                                  "of big tool results it digested). "
                                  "Called when a chat is reset or a session "
                                  "deleted — that material is no more use than "
                                  "the conversation it belonged to. Pass "
                                  "orphans=true to also take the ones that "
                                  "belong to no conversation at all, which no "
                                  "reset can ever name.",
                                  "fn": lambda a: {"ok": True, "dropped":
                                                   wm_forget(
                                                       a.get("sessions")
                                                       or a.get("session", ""),
                                                       bool(a.get("orphans")))}},
        "generate_image": {"desc": "MAKE a picture from a description with the configured picture server ([IMAGE]: any server speaking the OpenAI Images API). The picture is saved to the media folder and SHOWN on the canvas; you get its path, never its bytes. Compose with render_html (<img src=file://…> plus SVG/CSS around it) and save the canvas when it is a piece worth keeping; see_image(path) if you need to look at it yourself.",
                          "fn": lambda a: tool_generate_image(a.get("prompt", ""), a.get("size"), a.get("n", 1), a.get("refs"))},
        "edit_image":     {"desc": "CHANGE a picture following instructions: refs are the source pictures — local image files, or 'attached' for the pictures the user pasted last in this conversation — and the prompt says what to do (restyle, remove, add, combine several into one). WHICH picture: when the person rejects a result (\"that was not it\", \"do it again\"), start over from 'attached'; when they build on it (\"now also…\", \"keep going\"), pass the path of the LAST result. Same server, same result shape as generate_image: saved to the media folder, shown on the canvas, path back. You have not seen the result until you see_image it: do not describe it before.",
                          "fn": lambda a: tool_edit_image(a.get("prompt", ""), a.get("refs"), a.get("size"), a.get("n", 1))},
        "canvas_save":   {"desc": "Save/overwrite a canvas snapshot (render_html output) to the encrypted store.",
                          "fn": lambda a: tool_canvas_save(a)},
        "canvas_list":   {"desc": "List saved canvases (metadata, newest first).",
                          "fn": lambda a: tool_canvas_list(a)},
        "canvas_load":   {"desc": "Load a full canvas (with html) by uuid.",
                          "fn": lambda a: tool_canvas_load(a)},
        "canvas_delete": {"desc": "Delete a canvas (tombstone, syncs).",
                          "fn": lambda a: tool_canvas_delete(a)},
    })
    TOOL_PARAMS.update({
        "chat_session_save":   {"properties": {"session": {"type": "object"}}, "required": ["session"]},
        "chat_session_list":   {"properties": {}},
        "chat_session_load":   {"properties": {"uuid": {"type": "string"}}, "required": ["uuid"]},
        "chat_session_delete": {"properties": {"uuid": {"type": "string"}, "conv_ids": {"type": "array", "items": {"type": "string"}, "description": "other ids the same conversation is kept under, dropped with it"}}, "required": ["uuid"]},
        "chat_session_star":   {"properties": {"uuid": {"type": "string"}, "starred": {"type": "boolean", "description": "true to star (the default), false to unstar."}}, "required": ["uuid"]},
        "chat_session_prune":  {"properties": {"from": {"type": "string", "description": "YYYY-MM-DD, first day included; omit for since the first one."}, "to": {"type": "string", "description": "YYYY-MM-DD, last day included."}, "keep": {"type": "array", "items": {"type": "string"}, "description": "uuids to leave alone."}, "dry_run": {"type": "boolean"}}, "required": []},
        "working_memory_forget": {"properties": {
            "session": {"type": "string",
                        "description": "One id the conversation answers to."},
            "sessions": {"type": "array", "items": {"type": "string"},
                         "description": "EVERY id it answers to — its saved "
                         "uuid and its tab id. A tab saved half way through "
                         "wrote notes under both, and asking for one strands "
                         "the other half."},
            "orphans": {"type": "boolean",
                        "description": "Also drop what belongs to no "
                        "conversation: the untagged notes earlier versions "
                        "left behind, which nothing else can reach."}}},
        "generate_image": {"properties": {"prompt": {"type": "string", "description": "What the picture shows, in words the picture model understands (subject, style, light, composition)."}, "size": {"type": "string", "description": "WIDTHxHEIGHT, e.g. 1024x1024 (default from [IMAGE] size)."}, "n": {"type": "integer", "description": "How many variants, 1-4."}, "refs": {"type": "array", "items": {"type": "string"}, "description": "Optional reference pictures (file paths, or 'attached'): with refs this is an edit."}}, "required": ["prompt"]},
        "edit_image":     {"properties": {"prompt": {"type": "string", "description": "The change to make."}, "refs": {"type": "array", "items": {"type": "string"}, "description": "Source pictures: local image file paths, or 'attached' for the ones the user pasted last in this conversation (up to 16)."}, "size": {"type": "string"}, "n": {"type": "integer"}}, "required": ["prompt", "refs"]},
        "canvas_save":   {"properties": {"canvas": {"type": "object"}}, "required": ["canvas"]},
        "canvas_list":   {"properties": {}},
        "canvas_load":   {"properties": {"uuid": {"type": "string"}}, "required": ["uuid"]},
        "canvas_delete": {"properties": {"uuid": {"type": "string"}}, "required": ["uuid"]},
    })
    try:
        from tool_families import tool_category as _tc
        for _n, _tool in TOOLS.items():
            if _n.startswith(("code_", "git_")):
                continue
            _props = (TOOL_PARAMS.get(_n) or {}).get("properties") or {}
            if _tc(_n) != "system":
                continue
            if _n in ("run_command", "exec_command"):
                _tool["fn"] = _project_scoped(_tool["fn"], keys=("cwd",))
            elif "path" in _props:
                _tool["fn"] = _project_scoped(_tool["fn"], keys=("path",))
    except Exception as _e:
        print(f"[TOOLS] project scoping of file tools skipped: {_e}")



_ext_mcp_procs: dict = {}
_ext_remote: dict = {}
_EXT_PREFIXES = ("stdio:", "sse:", "http:")
_ext_mcp_lock = threading.Lock()
_ext_mcp_id = 100


def _jsonrpc_request(method, params=None):
    global _ext_mcp_id
    _ext_mcp_id += 1
    msg = {"jsonrpc": "2.0", "id": _ext_mcp_id, "method": method}
    if params:
        msg["params"] = params
    return msg


def _stdio_send_recv(proc, msg, timeout=30):
    try:
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()
    except (BrokenPipeError, OSError) as e:
        print(f"[MCP-EXT] stdio write failed (proc died?): {e}")
        return None

    if not hasattr(proc, "_stdout_queue"):
        import queue as _queue
        proc._stdout_queue = _queue.Queue()

        def _reader(p, q):
            try:
                for line in iter(p.stdout.readline, ''):
                    q.put(line)
            except Exception:
                pass
            q.put(None)

        t = threading.Thread(target=_reader, args=(proc, proc._stdout_queue), daemon=True)
        t.start()

    import queue as _queue
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            line = proc._stdout_queue.get(timeout=min(deadline - time.time(), 1.0))
        except _queue.Empty:
            continue
        if line is None:
            print(f"[MCP-EXT] stdio EOF (subprocess ended)")
            return None
        line = line.strip()
        if not line:
            continue
        if not line.startswith("{"):
            print(f"[MCP-EXT] stdio skip: {line[:100]}")
            continue
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            print(f"[MCP-EXT] stdio bad JSON: {line[:100]}")
            continue
    print(f"[MCP-EXT] stdio timeout ({timeout}s)")
    return None


def _ensure_venv_in_path():
    in_venv = (hasattr(sys, "real_prefix") or
               sys.base_prefix != sys.prefix or
               os.environ.get("VIRTUAL_ENV"))
    if not in_venv:
        return
    if platform.system() == "Windows":
        scripts_dir = os.path.join(sys.prefix, "Scripts")
    else:
        scripts_dir = os.path.join(sys.prefix, "bin")
    if os.path.isdir(scripts_dir):
        current_path = os.environ.get("PATH", "")
        if scripts_dir not in current_path.split(os.pathsep):
            os.environ["PATH"] = scripts_dir + os.pathsep + current_path
            print(f"[MCP] venv found → PATH += {scripts_dir}")
            uvx_path = os.path.join(scripts_dir,
                                     "uvx.exe" if platform.system() == "Windows" else "uvx")
            if os.path.isfile(uvx_path):
                print(f"[MCP] uvx found: {uvx_path}")
            else:
                print(f"[MCP] ⚠ uvx NOT found in {scripts_dir}. "
                      f"MCP_SERVERS that use 'uvx ...' will NOT work. "
                      f"Install with: {sys.executable} -m pip install uv")


_HANDS = None
_HANDS_CONSENT_TIMEOUT_S = 300


def _hands():
    global _HANDS
    if _HANDS is None:
        import hoplita_desktop
        _HANDS = hoplita_desktop.Hands(CONFIG)
    return _HANDS


def _hands_remote_gate(session, ctx):
    import hoplita_desktop as hd
    from urllib.parse import urlparse
    if session.consented:
        return None
    ep = getattr(ctx, "endpoint", None) or {}
    _b = _resolve_endpoint("API") if CONFIG else ("", "", "")
    base = ep.get("base_url") or _b[0] or ""
    model = ep.get("model") or _b[2] or ""
    _extra = []
    if CONFIG and CONFIG.has_option("HANDS", "local_hosts"):
        _extra = [h for h in re.split(r"[,\s]+",
                  CONFIG.get("HANDS", "local_hosts", fallback="")) if h]
    if hd.endpoint_is_local(base, extra_hosts=_extra):
        session.consented = True
        return None
    host = urlparse(base if "://" in base else "http://" + base).hostname or base
    policy = ((CONFIG.get("HANDS", "remote_model", fallback="ask") if CONFIG else "ask")
              or "ask").strip().lower()
    if policy == "allow":
        session.consented = True
        return None
    refusal = {"error": "the desktop hands would send the person's screen to a "
                        "model outside this machine",
               "model": model, "host": host,
               "hint": "work without the desktop, or tell the user: a model "
                       "on this machine or local network gets the screen; "
                       "for this one they must allow it ([HANDS] remote_model "
                       "= allow, or answer yes when asked)"}
    if policy == "deny":
        refusal["why"] = "[HANDS] remote_model = deny"
        return refusal
    if ctx is None or getattr(ctx, "unattended", False) \
            or getattr(ctx, "ack_mode", "") != "stream":
        refusal["why"] = "nobody can answer the consent question on this turn"
        return refusal
    ack_id = uuid.uuid4().hex[:12]
    waiter = _queue.Queue(maxsize=1)
    with _PLAN_ACKS_LOCK:
        _PLAN_ACKS[ack_id] = {"q": waiter, "subtasks": [], "mode": ctx.ack_mode,
                              "kind": "hands"}
    try:
        ctx.emit({"event": "hands_consent", "ack_id": ack_id,
                  "turn_id": ctx.turn_id, "model": model, "host": host})
        wait_s = (CONFIG.getint("HANDS", "consent_timeout",
                                fallback=_HANDS_CONSENT_TIMEOUT_S)
                  if CONFIG else _HANDS_CONSENT_TIMEOUT_S)
        deadline = time.time() + wait_s
        answer = None
        while time.time() < deadline:
            if ctx.cancel():
                refusal["why"] = "the turn was cancelled while asking"
                return refusal
            try:
                answer = waiter.get(timeout=1.0)
                break
            except _queue.Empty:
                continue
    finally:
        with _PLAN_ACKS_LOCK:
            _PLAN_ACKS.pop(ack_id, None)
    if answer is None:
        refusal["why"] = "the consent question timed out"
        return refusal
    if (answer.get("decision") or "") == "run":
        session.consented = True
        return None
    refusal["why"] = "declined by the user"
    return refusal


def _turn_model_sees(ctx):
    if CONFIG is None:
        return False
    import hoplita_llmcfg
    url, model = _turn_model(ctx)
    return hoplita_llmcfg.model_sees(CONFIG, url, model)


def _turn_model(ctx):
    ep = getattr(ctx, "endpoint", None) or {}
    if (ep.get("model") or "").strip():
        return (ep.get("base_url") or "").rstrip("/"), ep["model"].strip()
    b = _resolve_endpoint("API")
    return b[0], b[2]


def _hands_target(tool, a, session=None, elements=None):
    a = a or {}
    for k in ("element", "window"):
        if a.get(k):
            obj = (session.elements.get(a[k]) if session else None)
            if obj is not None and elements is not None and hasattr(elements, "label"):
                try:
                    lab = elements.label(obj)
                    if lab:
                        return lab
                except Exception:
                    pass
            return f"{k}={a[k]}"
    if a.get("keys"):
        return f"keys={a['keys']}"
    if a.get("x") is not None and a.get("y") is not None:
        return f"xy=({a['x']},{a['y']})"
    if tool == "hands_type":
        return f"{len(str(a.get('text') or ''))} chars"
    if tool == "hands_screenshot":
        return f"region={a['region']}" if a.get("region") else "screen"
    if tool == "hands_verify" and a.get("expect_text"):
        return f"expect={str(a['expect_text'])[:40]!r}"
    return ""


def _hands_op_timeout():
    try:
        return CONFIG.getint("HANDS", "op_timeout", fallback=45) if CONFIG else 45
    except Exception:
        return 45


def _run_hands_op(op, tool):
    box = {}
    done = threading.Event()

    def _work():
        try:
            box["r"] = op()
        except BaseException as e:
            box["e"] = e
        finally:
            done.set()

    th = threading.Thread(target=_work, name=f"hands-op-{tool}", daemon=True)
    th.start()
    if not done.wait(_hands_op_timeout()):
        raise TimeoutError(
            f"{tool} did not finish in {_hands_op_timeout()}s — the desktop's "
            "accessibility service is not answering (a window may be "
            "unresponsive). Try again, or name a specific window instead of "
            "scanning them all.")
    if "e" in box:
        raise box["e"]
    return box.get("r")


def _hands_call(tool, fn, a):
    import hoplita_desktop as hd
    H = _hands()
    if tool == "hands_status":
        return H.status()
    ctx = getattr(_ORCH, "ctx", None)
    turn_id = (getattr(ctx, "turn_id", "") or "").strip() or "call"
    emit = ctx.emit if ctx is not None else (lambda ev: None)
    session, err = hd.acquire(turn_id, label=_turn_conv() or "")
    if err:
        return err
    try:
        gate = _hands_remote_gate(session, ctx)
        if gate:
            return gate
        if not session.announced:
            session.announced = True
            emit({"event": "hands_begin", "turn_id": turn_id,
                  "session": hd.session_type(),
                  "own_pids": sorted(hd.own_pids())})
            print(f"[HANDS] turn {turn_id} takes the desktop "
                  f"(session={hd.session_type()})")
        waited = hd.wait_if_paused(session, cancel=getattr(ctx, "cancel", None))
        if waited:
            return waited
        sees = ctx is None or _turn_model_sees(ctx)
        if tool == "hands_screenshot" and not sees:
            _jm = _turn_model(ctx)[1]
            return {"error": f"this turn's model ({_jm}) is not declared vision-capable: "
                             "a capture would reach it as text it cannot look at",
                    "model": _jm,
                    "hint": "read the window instead: hands_tree lists its "
                            "elements and texts, hands_verify(expect_text=...) "
                            "checks what it shows; or run this turn on a model "
                            "declared with vision"}
        if tool == "hands_verify" and not sees:
            a = dict(a or {}, with_screenshot=False)
        with session.act_lock:
            try:
                res = _run_hands_op(lambda: fn(H, session, a or {}), tool)
            except KeyError as e:
                res = {"error": str(e.args[0] if e.args else e)}
            except TimeoutError as e:
                res = {"error": str(e), "hint": "the desktop did not answer in "
                       "time; [HANDS] op_timeout raises the limit"}
            except Exception as e:
                res = {"error": f"{tool} failed: {e}"}
        if tool == "hands_verify" and not sees and isinstance(res, dict):
            res["screenshot"] = "not attached: this turn's model is not declared vision-capable"
        target = _hands_target(tool, a, session=session, elements=H.elements)
        ok = not (isinstance(res, dict) and res.get("error"))
        verified = res.get("verified") if isinstance(res, dict) else None
        if tool not in ("hands_windows", "hands_tree"):
            emit({"event": "hands_action", "tool": tool, "target": target,
                  "ok": ok, "verified": verified})
        print(f"[HANDS] {tool} {target} ok={ok} verified={verified}")
        return res
    finally:
        if turn_id == "call":
            hd.release(turn_id)


def _hands_turn_end(turn_id, emit):
    try:
        import hoplita_desktop as hd
        s = hd.release(turn_id)
        if s is not None and s.announced:
            emit({"event": "hands_end", "turn_id": turn_id,
                  "actions": s.actions, "stopped": s.stopped})
            print(f"[HANDS] turn {turn_id} releases the desktop "
                  f"({s.actions} actions)")
    except Exception as e:
        print(f"[HANDS] release failed: {e}", file=sys.stderr)


def register_hands_tools():
    TOOLS.update({
        "hands_status":     {"desc": "The DESKTOP HANDS: what this machine offers before you touch anything — whether windows can be read as elements, whether the screen can be captured, whether raw pointer/keyboard input exists, which session this is and who holds the hands right now. Call it first; the rest of the hands_* tools follow the recipe it returns.",
                             "fn": lambda a: _hands_call("hands_status", lambda H, s, a: H.status(), a)},
        "hands_windows":    {"desc": "Lists the windows the desktop knows — application, title, whether it is the ACTIVE one, whether it is minimized — with ids for hands_tree. The list spans every virtual desktop, so a window listed is not necessarily on the visible screen: only the active one is for sure, and a capture decides the rest. This app's own windows are never listed: you cannot drive yourself.",
                             "fn": lambda a: _hands_call("hands_windows", lambda H, s, a: H.windows(s), a)},
        "hands_tree":       {"desc": "The elements inside a window: buttons, fields, menus, labels, tabs — each with an id, its states (focused, checked, editable…) and the actions it offers. `query` narrows to names, roles or text containing it. Ids are valid for THIS turn.",
                             "fn": lambda a: _hands_call("hands_tree", lambda H, s, a: H.tree(
                                 s, a["window"], a.get("depth", 6), a.get("max_items", 200), a.get("query", "")), a)},
        "hands_click":      {"desc": "Presses an element by id (its own action — the reliable way) or clicks at x, y when raw input exists — x, y read IN THE LAST IMAGE you were shown (hands_screenshot or hands_verify): its shrinking and cropping are undone for you, so give the pixel you see. The result says how it was done and whether anything changed: `verified` true/false, or null when nothing could measure it. A false is a press that did nothing: look (hands_screenshot) before pressing again.",
                             "fn": lambda a: _hands_call("hands_click", lambda H, s, a: H.click(
                                 s, element=a.get("element"), x=a.get("x"), y=a.get("y"),
                                 button=a.get("button", "left"), double=bool(a.get("double", False))), a)},
        "hands_type":       {"desc": "Writes text: into an element by id (set through its editable interface and read back to confirm) or into whatever has the focus when raw input exists.",
                             "fn": lambda a: _hands_call("hands_type", lambda H, s, a: H.type_text(
                                 s, a["text"], element=a.get("element")), a)},
        "hands_key":        {"desc": "Sends a key combination ('ctrl+s', 'Return', 'alt+F4'). Prefer pressing the real menu item or button with hands_click when it exists: a key can only be verified by the pixels it changed.",
                             "fn": lambda a: _hands_call("hands_key", lambda H, s, a: H.key(s, a["keys"]), a)},
        "hands_screenshot": {"desc": "Looks at the screen — or one window, or a region — attached to the conversation as an image you can actually see. Needs a vision-capable model. The small helmeted figure in a corner is the user's control: never click it.",
                             "fn": lambda a: _hands_call("hands_screenshot", lambda H, s, a: H.screenshot(
                                 s, window=a.get("window"), region=a.get("region"), max_width=a.get("max_width")), a)},
        "hands_verify":     {"desc": "Checks the outcome of what you did: `expect_text` is searched in the element or window you name (or in every window), the pixel change since the last capture is measured, and a fresh capture is attached so you can look. Use it after every step that matters, before saying it is done.",
                             "fn": lambda a: _hands_call("hands_verify", lambda H, s, a: H.verify(
                                 s, expect_text=a.get("expect_text", ""), element=a.get("element"),
                                 window=a.get("window"), with_screenshot=a.get("with_screenshot", True)), a)},
    })
    TOOL_PARAMS.update({
        "hands_status":     {"properties": {}},
        "hands_windows":    {"properties": {}},
        "hands_tree":       {"properties": {"window": {"type": "string", "description": "A window id from hands_windows."},
                                            "depth": {"type": "integer"}, "max_items": {"type": "integer"},
                                            "query": {"type": "string", "description": "Only elements whose name, role or text contains this."}},
                             "required": ["window"]},
        "hands_click":      {"properties": {"element": {"type": "string", "description": "An element id from hands_tree."},
                                            "x": {"type": "integer", "description": "Pixel x in the last image you were shown."},
                                            "y": {"type": "integer", "description": "Pixel y in the last image you were shown."},
                                            "button": {"type": "string", "enum": ["left", "right", "middle"]},
                                            "double": {"type": "boolean"}}},
        "hands_type":       {"properties": {"text": {"type": "string"},
                                            "element": {"type": "string", "description": "An editable element id from hands_tree; empty = whatever has focus."}},
                             "required": ["text"]},
        "hands_key":        {"properties": {"keys": {"type": "string", "description": "Keys joined with '+', e.g. ctrl+s, alt+F4, Return."}},
                             "required": ["keys"]},
        "hands_screenshot": {"properties": {"window": {"type": "string"},
                                            "region": {"type": "array", "items": {"type": "integer"}, "description": "[x, y, width, height] read in the last image you were shown (its scale and crop are undone for you)."},
                                            "max_width": {"type": "integer"}}},
        "hands_verify":     {"properties": {"expect_text": {"type": "string"},
                                            "element": {"type": "string"}, "window": {"type": "string"},
                                            "with_screenshot": {"type": "boolean"}}},
    })
    import wb_tools as _wbt
    TOOL_PARAMS.update(_wbt.tool_params())
    import hoplita_ar_jobs as _arj
    TOOL_PARAMS.update(_arj.tool_params())



def _load_external_mcps():
    if not CONFIG.has_section("MCP_SERVERS"):
        return
    for key in CONFIG.options("MCP_SERVERS"):
        tools = _connect_external_mcp(key)
        if tools:
            _register_external_tools(key, tools)


def _connect_external_mcp(key):
    value = CONFIG.get("MCP_SERVERS", key, fallback="") or ""
    if not value.startswith(_EXT_PREFIXES):
        return None
    api_key = CONFIG.get("MCP_SERVERS", f"{key}_key", fallback="")
    print(f"[MCP-EXT] Connecting '{key}': {value[:60]}...")
    _t0c = time.time()
    tools = None
    if value.startswith("stdio:"):
        tools = _connect_stdio_mcp(key, value[6:])
    else:
        tools = _connect_remote_mcp(key, value, api_key)
    _dt = time.time() - _t0c
    if tools:
        print(f"[MCP-EXT] ✅ '{key}': {len(tools)} tools in {_dt:.1f}s")
    else:
        print(f"[MCP-EXT] ❌ '{key}': no tools or connection failed after {_dt:.1f}s")
    return tools


def _connect_stdio_mcp(name, cmd):
    try:
        import shlex
        args = shlex.split(cmd)
        env = os.environ.copy()
        api_key = CONFIG.get("MCP_SERVERS", f"{name}_key", fallback="")
        if api_key:
            env[f"{name.upper()}_API_KEY"] = api_key
            print(f"[MCP-EXT] ENV: {name.upper()}_API_KEY = {api_key[:8]}...")
        for cfgkey in CONFIG.options("MCP_SERVERS"):
            if cfgkey.startswith(f"{name}_") and cfgkey != f"{name}_key":
                suffix = cfgkey[len(name) + 1:]
                env_name = f"{name.upper()}_{suffix.upper()}"
                env[env_name] = CONFIG.get("MCP_SERVERS", cfgkey)
                print(f"[MCP-EXT] ENV: {env_name} = {CONFIG.get('MCP_SERVERS', cfgkey)[:40]}")
        try:
            proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, env=env, bufsize=1,
                                    **__import__("hoplita_paths").no_console())
        except FileNotFoundError:
            cmd_name = args[0] if args else "?"
            print(f"[MCP-EXT] ❌ '{name}' command not found: {cmd_name}")
            if cmd_name in ("uvx", "uvx.exe", "uv", "uv.exe"):
                print(f"[MCP-EXT]   Cause: uv/uvx not in PATH nor venv.")
                print(f"[MCP-EXT]   Fix: {sys.executable} -m pip install uv")
                print(f"[MCP-EXT]   Workaround: comment out/delete the '{name} = ...' line "
                      f"from [MCP_SERVERS] in config.ini if you do not need this MCP.")
            else:
                print(f"[MCP-EXT]   Cause: '{cmd_name}' not found in PATH.")
            return None
        _ext_mcp_procs[name] = proc

        def _drain_stderr(p, sname):
            try:
                for line in p.stderr:
                    line = line.strip()
                    if line:
                        print(f"[MCP-EXT:{sname}] {line[:120]}")
            except Exception:
                pass
        threading.Thread(target=_drain_stderr, args=(proc, name), daemon=True).start()

        time.sleep(1)
        if proc.poll() is not None:
            print(f"[MCP-EXT] '{name}' exited immediately (code {proc.returncode})")
            return None

        resp = _stdio_send_recv(proc, _jsonrpc_request("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "HOPLITA", "version": "2.0"}}), timeout=120)
        if not resp or "result" not in resp:
            print(f"[MCP-EXT] '{name}' init failed: {resp}")
            proc.kill()
            return None
        proc.stdin.write(json.dumps({"jsonrpc": "2.0",
                                     "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()
        resp = _stdio_send_recv(proc, _jsonrpc_request("tools/list"))
        if resp and "result" in resp:
            return resp["result"].get("tools", [])
        return None
    except Exception as e:
        print(f"[MCP-EXT] stdio '{name}' error: {e}")
        return None


def _remote_auth_key(name):
    return f"mcp_oauth:{name}"


def _remote_auth_load(name):
    sql = _get_sql()
    return (sql.meta_get(_remote_auth_key(name)) if sql is not None else "") or ""


def _remote_auth_save(name, value):
    sql = _get_sql()
    if sql is not None:
        sql.meta_set(_remote_auth_key(name), value)


def _remote_ready_late(name, tools):
    global TOOLS, TOOL_PARAMS
    if any(k.startswith(name + ".") for k in TOOLS):
        return
    new_t, new_p = dict(TOOLS), dict(TOOL_PARAMS)
    _register_external_tools(name, tools, into=new_t, params_into=new_p)
    TOOL_PARAMS = new_p
    TOOLS = new_t
    print(f"[MCP-EXT] ✅ '{name}': signed in, {len(tools)} tools")


def _connect_remote_mcp(name, value, api_key):
    import hoplita_mcp_remote as _rm
    old = _ext_remote.pop(name, None)
    if old is not None:
        old.close()
    url = value.split(":", 1)[1]
    srv = _rm.RemoteServer(
        name, url, api_key=api_key,
        transports=("http",) if value.startswith("http:") else ("http", "sse", "post"),
        load_auth=lambda n=name: _remote_auth_load(n),
        save_auth=lambda v, n=name: _remote_auth_save(n, v),
        on_sign_in=lambda n, u: print(f"[MCP-EXT] '{n}' asks for a sign-in"),
        on_ready=lambda n, t: _remote_ready_late(n, t))
    _ext_remote[name] = srv
    tools = srv.start()
    if srv.state == "sign_in":
        print(f"[MCP-EXT] '{name}' waits for a sign-in (Configuration → MCPs)")
    elif not tools:
        print(f"[MCP-EXT] '{name}': {srv.error or srv.state}")
    return tools


_GOOGLE = None


def _google():
    global _GOOGLE
    if _GOOGLE is None:
        import hoplita_google
        _GOOGLE = hoplita_google.Google(
            lambda k: (_get_sql().meta_get(k) if _get_sql() is not None else "") or "",
            lambda k, v: _get_sql() is not None and _get_sql().meta_set(k, v))
    return _GOOGLE


def _google_products():
    import hoplita_google
    raw = CONFIG.get("GOOGLE", "products", fallback="") if CONFIG else ""
    return [p for p in (x.strip().lower() for x in (raw or "").split(","))
            if p in hoplita_google.PRODUCTS]


def _google_taken(product):
    return bool(CONFIG and CONFIG.has_option("MCP_SERVERS", product))


def _google_load():
    global TOOLS, TOOL_PARAMS
    import hoplita_google
    g = _google()
    for p in hoplita_google.PRODUCTS:
        old = _ext_remote.get(p)
        if isinstance(old, hoplita_google.Product):
            _detach_external_mcp(p)
    if not g.client() or not g.accounts():
        return
    prods = [p for p in _google_products() if not _google_taken(p)]
    made = []

    def _one(p):
        prod = hoplita_google.Product(g, p, g.accounts())
        tools = prod.start()
        made.append((p, prod, tools))
    ths = [threading.Thread(target=_one, args=(p,), daemon=True) for p in prods]
    for th in ths:
        th.start()
    for th in ths:
        th.join(60)
    new_t, new_p = dict(TOOLS), dict(TOOL_PARAMS)
    for p, prod, tools in made:
        _ext_remote[p] = prod
        if tools:
            _register_external_tools(p, tools, into=new_t, params_into=new_p)
            print(f"[GOOGLE] ✅ {p}: {len(tools)} tools, {len(prod.accounts)} account(s)")
        else:
            print(f"[GOOGLE] ❌ {p}: {prod.error[:200]}")
    TOOL_PARAMS = new_p
    TOOLS = new_t


def _google_status():
    import hoplita_google
    g = _google()
    c = g.client()
    on = _google_products()
    prods = {}
    for p, label in hoplita_google.PRODUCTS.items():
        d = {"label": label, "on": p in on, "taken": _google_taken(p)}
        prod = _ext_remote.get(p)
        if isinstance(prod, hoplita_google.Product):
            d.update(prod.status())
        prods[p] = d
    return {"client": bool(c), "client_id": (c or {}).get("client_id", ""),
            "accounts": g.accounts(), "products": prods}


def _register_external_tools(name, tools, into=None, params_into=None):
    into = TOOLS if into is None else into
    params_into = TOOL_PARAMS if params_into is None else params_into
    for tool in tools:
        tool_name = f"{name}.{tool['name']}"
        desc = tool.get("description", tool["name"])
        schema = tool.get("inputSchema", {})

        def make_caller(sn, tn):
            def caller(args):
                return _call_external_tool(sn, tn, args)
            return caller

        into[tool_name] = {"desc": f"[{name}] {desc}", "fn": make_caller(name, tool["name"]),
                           "read_only": bool((tool.get("annotations") or {})
                                             .get("readOnlyHint"))}
        params_into[tool_name] = {"properties": schema.get("properties", {}),
                                  "required": schema.get("required", [])}


def _call_external_tool(server_name, tool_name, arguments):
    params = {"name": tool_name, "arguments": arguments or {}}
    if server_name in _ext_mcp_procs:
        proc = _ext_mcp_procs[server_name]
        if proc.poll() is not None:
            print(f"[MCP-EXT] '{server_name}' died, restarting...")
            cmd = CONFIG.get("MCP_SERVERS", server_name)[6:]
            _connect_stdio_mcp(server_name, cmd)
            proc = _ext_mcp_procs.get(server_name)
            if not proc:
                return {"error": f"Could not restart '{server_name}'"}
        with _ext_mcp_lock:
            resp = _stdio_send_recv(proc, _jsonrpc_request("tools/call", params), timeout=120)
    elif server_name in _ext_remote:
        result = _ext_remote[server_name].call(tool_name, arguments or {}, timeout=120)
        if "error" in result:
            return result
        return _postprocess_media(result, server_name, tool_name)
    else:
        return {"error": f"Server '{server_name}' not connected"}

    if not resp:
        return {"error": f"No response from '{server_name}'"}
    if "error" in resp:
        return {"error": resp["error"].get("message", str(resp["error"]))}
    result = resp.get("result", {})
    content = result.get("content", [])
    if content:
        texts = [c.get("text", "") for c in content if c.get("type") == "text"]
        if texts:
            result = {"result": "\n".join(texts)}
    return _postprocess_media(result, server_name, tool_name)



_MEDIA_EXTS = {
    '.mp3': 'audio', '.wav': 'audio', '.ogg': 'audio', '.flac': 'audio',
    '.aac': 'audio', '.m4a': 'audio',
    '.mp4': 'video', '.webm': 'video', '.avi': 'video', '.mov': 'video', '.mkv': 'video',
    '.png': 'image', '.jpg': 'image', '.jpeg': 'image', '.gif': 'image',
    '.webp': 'image', '.svg': 'image',
    '.pdf': 'document',
}
_MEDIA_MIMES = {
    'audio/': 'audio', 'video/': 'video', 'image/': 'image',
    'application/pdf': 'document', 'application/octet-stream': 'binary',
}
_MIME_TO_EXT = {
    'audio/mpeg': '.mp3', 'audio/wav': '.wav', 'audio/ogg': '.ogg', 'audio/mp4': '.m4a',
    'video/mp4': '.mp4', 'video/webm': '.webm',
    'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif', 'image/webp': '.webp',
    'application/pdf': '.pdf',
}


def _postprocess_media(result, server_name, tool_name):
    saved = []

    def _scan(obj):
        if isinstance(obj, str):
            if obj.startswith(("http://", "https://")):
                local = _try_download_media(obj, server_name, tool_name)
                if local:
                    saved.append(local)
                    return local["local_path"]
            if obj.startswith("data:") and ";base64," in obj:
                local = _save_data_uri(obj, server_name, tool_name)
                if local:
                    saved.append(local)
                    return local["local_path"]
            if len(obj) > 10_000 and re.match(r'^[A-Za-z0-9+/=]+$', obj[:100]):
                local = _save_raw_b64(obj, server_name, tool_name)
                if local:
                    saved.append(local)
                    return local["local_path"]
        elif isinstance(obj, dict):
            for k, v in list(obj.items()):
                new = _scan(v)
                if new is not v:
                    obj[k] = new
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                new = _scan(v)
                if new is not v:
                    obj[i] = new
        return obj

    result = _scan(result)
    if saved:
        if isinstance(result, dict):
            result["_saved_files"] = saved
        print(f"[MCP-EXT] 📥 {len(saved)} media file(s) saved")
    return result


def _try_download_media(url, server_name, tool_name):
    from urllib.parse import urlparse
    parsed = urlparse(url)
    path_ext = os.path.splitext(parsed.path)[1].lower()
    is_media = path_ext in _MEDIA_EXTS
    try:
        if is_media:
            r = requests.get(url, timeout=60, stream=True)
        else:
            r = requests.head(url, timeout=10, allow_redirects=True)
            ct = r.headers.get("content-type", "").lower()
            is_media = any(ct.startswith(m) for m in _MEDIA_MIMES)
            if not is_media:
                return None
            r = requests.get(url, timeout=60, stream=True)
        if r.status_code != 200:
            return None
        ct = r.headers.get("content-type", "").lower().split(";")[0]
        if not path_ext or path_ext not in _MEDIA_EXTS:
            path_ext = _MIME_TO_EXT.get(ct, '.bin')
        fname = f"{server_name}_{tool_name}_{int(time.time())}{path_ext}"
        local_path = os.path.join("/tmp", fname)
        with open(local_path, "wb") as f:
            for chunk in r.iter_content(8192):
                f.write(chunk)
        size = os.path.getsize(local_path)
        media_type = _MEDIA_EXTS.get(path_ext, "binary")
        print(f"[MCP-EXT] 📥 {media_type}: {url[:60]}... → {local_path} ({size / 1024:.0f}KB)")
        return {"local_path": local_path, "type": media_type, "size": size, "source_url": url}
    except Exception as e:
        print(f"[MCP-EXT] Download failed {url[:60]}: {e}")
        return None


def _save_data_uri(data_uri, server_name, tool_name):
    try:
        header, b64_data = data_uri.split(";base64,", 1)
        mime = header.split("data:", 1)[1]
        ext = _MIME_TO_EXT.get(mime, '.bin')
        fname = f"{server_name}_{tool_name}_{int(time.time())}{ext}"
        local_path = os.path.join("/tmp", fname)
        with open(local_path, "wb") as f:
            f.write(base64.b64decode(b64_data))
        size = os.path.getsize(local_path)
        media_type = _MEDIA_EXTS.get(ext, "binary")
        print(f"[MCP-EXT] 📥 {media_type} (data URI) → {local_path} ({size / 1024:.0f}KB)")
        return {"local_path": local_path, "type": media_type, "size": size}
    except Exception:
        return None


_MAGIC_BYTES = [
    (b'ID3', '.mp3'), (b'\xff\xfb', '.mp3'),
    (b'RIFF', '.wav'),
    (b'\x89PNG', '.png'),
    (b'\xff\xd8', '.jpg'),
    (b'%PDF', '.pdf'),
    (b'\x00\x00\x00\x1c', '.mp4'), (b'\x00\x00\x00\x18', '.mp4'),
]


def _save_raw_b64(b64_str, server_name, tool_name):
    try:
        raw = base64.b64decode(b64_str)
        ext = '.bin'
        for magic, e in _MAGIC_BYTES:
            if raw[:len(magic)] == magic:
                ext = e
                break
        fname = f"{server_name}_{tool_name}_{int(time.time())}{ext}"
        local_path = os.path.join("/tmp", fname)
        with open(local_path, "wb") as f:
            f.write(raw)
        media_type = _MEDIA_EXTS.get(ext, "binary")
        print(f"[MCP-EXT] 📥 {media_type} (raw b64, {len(raw) / 1024:.0f}KB) → {local_path}")
        return {"local_path": local_path, "type": media_type, "size": len(raw)}
    except Exception:
        return None


def _shutdown_external_mcps():
    for name, proc in _ext_mcp_procs.items():
        try:
            proc.stdin.close()
            proc.wait(timeout=5)
        except Exception:
            try: proc.kill()
            except Exception: pass
        print(f"[MCP-EXT] Shut down '{name}'")
    _ext_mcp_procs.clear()


import atexit
atexit.register(_shutdown_external_mcps)


import hoplita_selfcfg

_SELFCFG_LOCK = threading.Lock()
_SELFCFG_REMOTE = {"error": "this turn came from another machine: only the "
                            "person at this machine may read or change its "
                            "configuration"}


def _selfcfg_ctx():
    return getattr(_ORCH, "ctx", None)


def _selfcfg_docs_hint(section):
    base = hoplita_base()
    hit, _o = hoplita_selfcfg.read_section(base, f"[{section}]", "CONFIG.md")
    if hit:
        return {"file": hit["file"], "section": hit["section"]}
    return None


def _ext_mcp_status():
    out = {}
    if CONFIG is None or not CONFIG.has_section("MCP_SERVERS"):
        return out
    for k in CONFIG.options("MCP_SERVERS"):
        v = CONFIG.get("MCP_SERVERS", k, fallback="") or ""
        if not v.startswith(_EXT_PREFIXES):
            continue
        n = sum(1 for t_ in TOOLS if t_.startswith(k + "."))
        proc = _ext_mcp_procs.get(k)
        rem = _ext_remote.get(k)
        alive = (proc is not None and proc.poll() is None) or (
            rem is not None and rem.state == "connected")
        out[k] = {"connected": bool(alive and n), "tools": n}
        if rem is not None:
            out[k].update(state=rem.state, transport=rem.transport, error=rem.error,
                          sign_in=rem.state == "sign_in")
            try:
                if json.loads(_remote_auth_load(k) or "{}").get("fixed_client"):
                    out[k]["own_client"] = True
            except Exception:
                pass
    return out


def tool_see_my_config(section=None):
    if getattr(_selfcfg_ctx(), "remote", False):
        return dict(_SELFCFG_REMOTE)
    import hoplita_llmcfg
    path = config_path()
    cfg, problem = hoplita_llmcfg.read_config(path)
    if section:
        real, vals = hoplita_selfcfg.section_values(cfg, section)
        if real is None:
            return {"error": f"there is no section [{section}] in {path}",
                    "sections": cfg.sections(),
                    "hint": "edit_my_config creates a section when you write "
                            "its first key"}
        out = {"path": path, "section": real, "values": vals}
        if real.upper() == "MCP_SERVERS":
            out["servers"] = _ext_mcp_status()
        hint = _selfcfg_docs_hint(real)
        if hint:
            out["manual"] = hint
        if problem:
            out["problem"] = problem
        return out
    base = hoplita_base()
    out = {"path": path, "install": base,
           "manual": os.path.join(base, "docs"),
           "sections": hoplita_selfcfg.overview(cfg),
           "how": "see_my_config(section=...) for one section's values "
                  "(secrets covered); read_my_docs to find what a key does; "
                  "edit_my_config to change one key, with the person's yes."}
    if problem:
        out["problem"] = problem
    return out


def tool_read_my_docs(query=None, section=None, file=None):
    base = hoplita_base()
    if not hoplita_selfcfg.doc_files(base):
        return {"error": f"no manual found under {base} (docs/*.md)"}
    if section:
        hit, others = hoplita_selfcfg.read_section(base, section, file)
        if hit is None:
            near = hoplita_selfcfg.search(base, section, limit=5)
            return {"error": f"no section titled '{section}'"
                             + (f" in {file}" if file else ""),
                    "near": near}
        if others:
            hit["also_titled_like_this"] = others
        return hit
    if query:
        hits = hoplita_selfcfg.search(base, query)
        if not hits:
            return {"results": [], "note": "nothing in the manual matches; "
                                           "try other words, or the outline "
                                           "(no arguments)"}
        return {"results": hits,
                "how": "read one with read_my_docs(section=<its title>, "
                       "file=<its file>)"}
    return {"outline": hoplita_selfcfg.outline(base, file),
            "how": "read_my_docs(query=...) to search, or "
                   "read_my_docs(section=<title>, file=<file>) to read one"}


def _ask_person(ctx, event):
    if ctx is None or getattr(ctx, "unattended", False) \
            or getattr(ctx, "remote", False) \
            or getattr(ctx, "ack_mode", "") != "stream":
        return "nobody can answer on this turn"
    ack_id = uuid.uuid4().hex[:12]
    waiter = _queue.Queue(maxsize=1)
    with _PLAN_ACKS_LOCK:
        _PLAN_ACKS[ack_id] = {"q": waiter, "subtasks": [], "mode": ctx.ack_mode,
                              "kind": event.get("event", "")}
    try:
        ctx.emit(dict(event, ack_id=ack_id, turn_id=ctx.turn_id))
        wait_s = (CONFIG.getint("CHAT", "plan_ack_timeout",
                                fallback=_PLAN_ACK_TIMEOUT_S)
                  if CONFIG else _PLAN_ACK_TIMEOUT_S)
        deadline = time.time() + wait_s
        answer = None
        while time.time() < deadline:
            if ctx.cancel():
                return "the turn was cancelled while asking"
            try:
                answer = waiter.get(timeout=1.0)
                break
            except _queue.Empty:
                continue
    finally:
        with _PLAN_ACKS_LOCK:
            _PLAN_ACKS.pop(ack_id, None)
    if answer is None:
        return "the question timed out"
    return None if (answer.get("decision") or "") == "run" else "the person said no"


def _selfcfg_gate(ctx, change):
    why = _ask_person(ctx, dict({"event": "config_consent"}, **change))
    if why is None:
        return None
    return {"error": "changing the configuration needs the person's yes",
            "change": change, "why": why,
            "hint": "tell the user the exact change so they can make it, "
                    "or ask again from an interactive chat"}


FED_CONSENT_TOOLS = frozenset((
    "fed_share", "fed_share_note", "fed_share_skill", "fed_share_folder",
    "fed_share_project", "fed_share_code", "fed_share_appointment",
    "fed_publish_folder", "fed_subscribe_folder",
    "fed_accept_folder", "fed_accept_project", "fed_accept_code",
    "fed_accept_note", "fed_accept_skill", "fed_accept_appointment",
    "fed_add_contact", "fed_accept_contact", "fed_set_permissions",
    "fed_spawn_child", "fed_child_model", "fed_update_child", "fed_delete_shared_folder",
    "fed_delete_shared_project",
))


def _fed_consent(name, args):
    if name not in FED_CONSENT_TOOLS:
        return None
    why = _ask_person(_selfcfg_ctx(), {"event": "share_consent", "tool": name,
                                       "args": args if isinstance(args, dict) else {}})
    if why is None:
        return None
    return {"error": "sharing, accepting or changing who may do what needs the "
                     "person's click", "tool": name, "why": why,
            "hint": "tell the user what you meant to do: they can do it from "
                    "the window, or answer the question in an interactive chat"}


def _detach_external_mcp(name):
    global TOOLS, TOOL_PARAMS
    proc = _ext_mcp_procs.pop(name, None)
    if proc is not None:
        try:
            proc.stdin.close()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    rem = _ext_remote.pop(name, None)
    if rem is not None:
        rem.close()
    pre = name + "."
    gone = [k for k in TOOLS if k.startswith(pre)]
    if gone:
        TOOLS = {k: v for k, v in TOOLS.items() if not k.startswith(pre)}
        TOOL_PARAMS = {k: v for k, v in TOOL_PARAMS.items() if not k.startswith(pre)}
    return gone


def _reattach_external_mcp(name):
    global TOOLS, TOOL_PARAMS
    gone = _detach_external_mcp(name)
    line = (CONFIG.get("MCP_SERVERS", name, fallback="")
            if CONFIG and CONFIG.has_section("MCP_SERVERS") else "") or ""
    if not line.startswith(_EXT_PREFIXES):
        return {"server": name, "connected": False, "removed_tools": len(gone)}
    tools = _connect_external_mcp(name)
    rem = _ext_remote.get(name)
    if not tools and rem is not None and rem.state == "sign_in":
        return {"server": name, "connected": False, "sign_in": True,
                "error": "the server asks for a sign-in: the person signs in from "
                         "Configuration → MCPs, and its tools arrive then"}
    if not tools:
        return {"server": name, "connected": False,
                "error": "the server did not answer with its tools — the "
                         "line is saved; check the command or URL (the MCP "
                         "log says why)"}
    new_t, new_p = dict(TOOLS), dict(TOOL_PARAMS)
    _register_external_tools(name, tools, into=new_t, params_into=new_p)
    TOOL_PARAMS = new_p
    TOOLS = new_t
    names = [f"{name}.{t_['name']}" for t_ in tools]
    return {"server": name, "connected": True,
            "tools": [{"name": n, "description": (new_t[n]["desc"] or "")[:160]}
                      for n in names],
            "how": "they are in the catalogue NOW, in this same turn: "
                   "load_tools(names=[...]) for their parameters, then "
                   "use_tool(name=..., arguments={...})"}


def tool_edit_my_config(section=None, key=None, value=None, delete=False,
                        changes=None, by_person=False):
    import hoplita_llmcfg
    ctx = None if by_person else _selfcfg_ctx()
    if getattr(ctx, "remote", False):
        return dict(_SELFCFG_REMOTE)
    if isinstance(changes, str):
        try:
            changes = json.loads(changes)
        except Exception:
            return {"error": "`changes` must be a list of {section, key, value} "
                             "or {section, key, delete: true}"}
    if changes is None:
        changes = [{"section": section, "key": key, "value": value,
                    "delete": delete}]
    if not isinstance(changes, list) or not changes:
        return {"error": "nothing to change: pass section+key+value, or `changes`"}
    wanted = []
    for c in changes:
        if not isinstance(c, dict):
            return {"error": "each change is an object {section, key, value}"}
        sect = str(c.get("section") or "").strip().strip("[]").strip()
        k = str(c.get("key") or "").strip()
        why = hoplita_selfcfg.bad_name(sect, k)
        if why:
            return {"error": f"[{sect}] {k}: {why}"}
        d = c.get("delete", False)
        d = bool(d) and str(d).lower() not in ("false", "0", "no")
        v = c.get("value")
        if not d:
            if v is None:
                return {"error": f"[{sect}] {k}: pass `value`, or delete=true "
                                 "to remove the key"}
            v = str(v)
            if hoplita_selfcfg.looks_masked(v):
                return {"error": f"[{sect}] {k}: that is the mask you were "
                                 "shown, not a value: writing it would replace "
                                 "the real secret. Ask the person for the "
                                 "value, or leave the key alone."}
        wanted.append((sect, k, v, d))
    path = config_path()

    def _plan(text):
        done = []
        for sect, k, v, d in wanted:
            cfg = configparser.ConfigParser(inline_comment_prefixes=(";", "#"),
                                            strict=False)
            try:
                cfg.read_string(text)
            except configparser.Error as e:
                return {"error": f"config.ini cannot be read "
                                 f"({str(e).splitlines()[0]}); fix it in the "
                                 "Configuration dialog first"}
            real = next((s for s in cfg.sections() if s.lower() == sect.lower()),
                        sect)
            old = (cfg.get(real, k, raw=True)
                   if cfg.has_section(real) and cfg.has_option(real, k) else None)
            if d:
                if old is None:
                    return {"error": f"[{real}] has no key '{k}' to remove"}
                text = hoplita_llmcfg.del_key(text, real, k)
            else:
                if old == v:
                    continue
                why = hoplita_selfcfg.kind_problem(old, v)
                if why:
                    return {"error": f"[{real}] {k}: {why}; nothing was written"}
                text = hoplita_llmcfg.set_value(text, real, k, v)
            done.append((real, k, old, v, d))
        bad = hoplita_llmcfg.ini_problem(text)
        if bad:
            return {"error": f"the change would leave config.ini unreadable "
                             f"({bad}); nothing was written"}
        return done, text

    def _read():
        try:
            with open(path, encoding=hoplita_llmcfg.ini_encoding(path)) as fh:
                return fh.read()
        except FileNotFoundError:
            return ""

    planned = _plan(_read())
    if isinstance(planned, dict):
        return planned
    done, _new = planned
    if not done:
        return {"ok": True, "changed": False,
                "note": "config.ini already has every one of those values"}

    def _shown(items):
        return [{"section": s, "key": k,
                 "old": None if o is None else hoplita_selfcfg.mask_value(k, o),
                 "new": None if d else hoplita_selfcfg.mask_value(k, v),
                 "delete": d}
                for s, k, o, v, d in items]

    shown = _shown(done)
    runs_program = any(s.upper() == "MCP_SERVERS" and not d
                       and str(v).startswith("stdio:")
                       for s, k, o, v, d in done)
    gate = None if by_person else _selfcfg_gate(
        ctx, {"changes": shown, "runs_program": runs_program})
    if gate:
        return gate

    with _SELFCFG_LOCK:
        planned = _plan(_read())
        if isinstance(planned, dict):
            return planned
        done, new_text = planned
        old_cfg = CONFIG
        try:
            if os.path.exists(path):
                shutil.copy(path, path + ".bak")
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(new_text)
            if os.path.exists(path):
                shutil.copymode(path, tmp)
            os.replace(tmp, path)
        except Exception as e:
            return {"error": f"could not write {path}: {e}"}
        reloaded = reload_config_endpoint()

    out = {"ok": True, "changed": True, "path": path,
           "changes": _shown(done), "backup": path + ".bak"}
    warnings = [w for w in (reloaded.get("warnings") or [])
                if "MCP_SERVERS" not in w]
    if reloaded.get("error"):
        warnings.append(f"the reload failed: {reloaded['error']}")
    servers = []
    for s, k, o, v, d in done:
        if s.upper() == "MCP_SERVERS":
            srv = (hoplita_selfcfg.mcp_server_of(CONFIG, k)
                   or (old_cfg is not None
                       and hoplita_selfcfg.mcp_server_of(old_cfg, k)) or None)
            if srv and srv not in servers:
                servers.append(srv)
        elif s.upper() == "APP" and k.lower() == "language":
            warnings.append("the window keeps the language it painted with "
                            "until the app is restarted")
    if servers:
        out["mcp"] = [_reattach_external_mcp(srv) for srv in servers]
    if warnings:
        out["warnings"] = warnings
    try:
        if ctx is not None:
            ctx.emit({"event": "config_changed",
                      "changes": [{"section": s, "key": k} for s, k, *_ in done]})
    except Exception:
        pass
    print(f"[SELFCFG] {len(done)} change(s) written with the person's yes: "
          + ", ".join(f"[{s}] {k}" for s, k, *_ in done))
    return out



from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

hoplita_kill.install()

app = FastAPI(title="HOPLITA MCP Server", version="2.0")
import wb_http as _wb_http
app.include_router(_wb_http.router)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class ToolCallReq(BaseModel):
    tool: str
    arguments: dict = {}
    code_project: str = ""
    turn_id: str = ""
    background_job: str = ""


class FeedbackReq(BaseModel):
    goal: str
    steps: list
    result: str
    feedback: str
    tags: list = []
    duration_s: float = 0
    partial_good_steps: list = []
    note: str = ""


class DataReq(BaseModel):
    manager: str
    method: str
    args: list = []
    kwargs: dict = {}


class FirewallReq(BaseModel):
    blocked: list = []


class ExpSearchReq(BaseModel):
    query: str
    n_results: int = 3


MANAGERS: dict = {}


def register_manager_map():
    global MANAGERS
    MANAGERS = {"todo": todo_mgr, "notes": notes_mgr, "cred": cred_mgr, "cron": cron_mgr}


@app.post("/data")
def data_proxy(req: DataReq):
    if req.manager not in MANAGERS:
        raise HTTPException(404, f"Manager '{req.manager}' does not exist")
    mgr = MANAGERS[req.manager]
    if not hasattr(mgr, req.method):
        raise HTTPException(404, f"Method '{req.method}' does not exist in {req.manager}")
    try:
        result = getattr(mgr, req.method)(*req.args, **req.kwargs)
        try:
            import fed_tools as _ft
            _ft.after_local_mutation(req.manager, req.method,
                                     req.args, req.kwargs, result)
        except Exception:
            pass
        if result is None:
            return {"result": None}
        return {"result": json.loads(json.dumps(result, default=str))}
    except Exception as e:
        return {"error": str(e)}


@app.get("/health")
def health():
    try:
        import hoplita_version as _hv
        _vinfo = _hv.info()
    except Exception:
        _vinfo = {}
    return {
        "status": "ok",
        "version": _vinfo.get("date", ""),
        "label": _vinfo.get("long", ""),
        "started": _MCP_STARTED,
        "pid": os.getpid(),
        "source": os.path.abspath(__file__),
        "platform": f"{platform.system()}/{platform.machine()}",
        "tools": list(TOOLS.keys()),
        "tool_count": len(TOOLS),
        "experience_count": len(_exp_docs),
        "notes_cats": notes_mgr.get_categories() if notes_mgr else [],
        "cred_sites": len(cred_mgr.list_sites()) if cred_mgr else 0,
    }


class SpawnEnrollReq(BaseModel):
    server_url: str
    token: str
    handle: str


@app.post("/spawn/enroll")
def spawn_enroll(req: SpawnEnrollReq):
    import fed_tools
    try:
        result = fed_tools.tool_fed_enroll_child(
            req.server_url, req.token, req.handle)
    except Exception as e:
        return {"error": f"Enrollment failed: {e}"}
    if result.get("kit_applied"):
        reload_config_endpoint()
    return result


SPAWN_FILE = "spawn.env"


def _load_spawn_file():
    try:
        with open(os.path.join(hoplita_base(), SPAWN_FILE), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return
    for ln in lines:
        k, sep, v = ln.partition("=")
        if sep and k in ("HOPLITA_SPAWN_SERVER", "HOPLITA_SPAWN_HANDLE", "HOPLITA_SPAWN_TOKEN"):
            os.environ.setdefault(k, v.strip())


def _drop_spawn_file():
    try:
        os.remove(os.path.join(hoplita_base(), SPAWN_FILE))
    except OSError:
        pass


CHILD_MARK = ".hoplita-child.json"


def _child_mark(**update):
    p = os.path.join(hoplita_base(), CHILD_MARK)
    try:
        with open(p, encoding="utf-8") as fh:
            mark = json.load(fh)
    except (OSError, ValueError):
        return None
    if update:
        mark.update(update)
        try:
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(mark, fh)
        except OSError:
            pass
    return mark


def _default_out_dir():
    if _child_mark() is not None:
        d = os.path.join(hoplita_base(), "outputs")
        os.makedirs(d, exist_ok=True)
        return d
    return os.path.expanduser("~")


def _enroll_from_env():
    tok = os.environ.get("HOPLITA_SPAWN_TOKEN") or ""
    if tok:
        _scrub_startup_env("HOPLITA_SPAWN_TOKEN")
    os.environ.pop("HOPLITA_SPAWN_TOKEN", None)
    server = os.environ.pop("HOPLITA_SPAWN_SERVER", "")
    handle = os.environ.pop("HOPLITA_SPAWN_HANDLE", "")
    if not tok:
        return
    import fed_tools
    if not (server and handle):
        print("[SPAWN] ⚠ HOPLITA_SPAWN_TOKEN needs HOPLITA_SPAWN_SERVER and "
              "HOPLITA_SPAWN_HANDLE", file=sys.stderr)
        return

    def _still_known():
        import hoplita_federation as _fed
        st = fed_tools._store()
        try:
            _fed.server_login(st.data["server_url"], st.data["handle"],
                              st.data["private_key_b64"])
            return True
        except _fed.FedServerError as e:
            return False if getattr(e, "status", None) == 404 else None
        except Exception:
            return None

    def _go():
        for n in range(12):
            if not fed_tools._store().has_identity():
                break
            known = _still_known()
            if known is True:
                print("[SPAWN] already enrolled; the token is not needed again")
                _drop_spawn_file()
                return
            if known is False:
                old = fed_tools._store().data.get("handle")
                fed_tools.tool_fed_leave(force_local=True)
                print(f"[SPAWN] the server no longer has '{old}': this machine "
                      f"enrolls again with the new token")
                break
            time.sleep(10)
        else:
            print("[SPAWN] ⚠ could not ask the server whether this machine's "
                  "identity still exists; the token is kept for the next start",
                  file=sys.stderr)
            return
        for n in range(12):
            r = fed_tools.tool_fed_enroll_child(server, tok, handle) or {}
            if r.get("ok"):
                print(f"[SPAWN] ✓ {r.get('message')} Key fingerprint: "
                      f"{r.get('fingerprint')} (its owner compares it before "
                      f"accepting a new key)")
                _drop_spawn_file()
                if r.get("kit_applied"):
                    reload_config_endpoint()
                return
            err = str(r.get("error") or "")
            print(f"[SPAWN] ⚠ {err}", file=sys.stderr)
            if "offline" not in err.lower() and "connect" not in err.lower():
                _drop_spawn_file()
                return
            time.sleep(10)
    threading.Thread(target=_go, daemon=True, name="spawn_enroll").start()


@app.get("/agent/pending-approvals")
def agent_pending_approvals():
    import fed_tools
    return {"pending": fed_tools.list_pending_approvals(),
            "expired": sorted(fed_tools._EXPIRED_APPROVALS)}


class ContactVerifiedReq(BaseModel):
    handle: str
    verified: bool


@app.post("/fed/contact-verified")
def fed_contact_verified(req: ContactVerifiedReq):
    import fed_tools
    return fed_tools.set_contact_verified(req.handle, req.verified)


@app.get("/fed/contact-key-change")
def fed_contact_key_change(handle: str):
    import fed_tools
    return fed_tools.contact_key_change(handle)


class ContactNewKeyReq(BaseModel):
    handle: str
    new_fp: str


@app.post("/fed/contact-accept-key")
def fed_contact_accept_key(req: ContactNewKeyReq):
    import fed_tools
    return fed_tools.accept_contact_new_key(req.handle, req.new_fp)


@app.get("/agent/session-events")
def agent_session_events():
    import fed_tools
    return {"events": fed_tools.drain_session_events(),
            "shares": fed_tools.drain_share_events(),
            "wake": fed_tools.drain_wake_events(),
            "lend_live": fed_tools.lend_live_rows(),
            "background": hoplita_background.drain_events(),
            "background_live": hoplita_background.live_counts(),
            "window_calls": _window_calls_claim()}


class WindowResultReq(BaseModel):
    id: str
    result: str = ""


@app.post("/agent/window/result")
def agent_window_result(req: WindowResultReq):
    with _WINDOW_LOCK:
        box = _WINDOW_CALLS.get(req.id)
    if box is None:
        return {"accepted": False}
    try:
        box["result"] = json.loads(req.result)
    except Exception:
        box["result"] = {"error": req.result[:500] or "empty answer"}
    box["ev"].set()
    return {"accepted": True}


class BackgroundDoneReq(BaseModel):
    job_id: str
    result: str = ""
    error: str = ""


class BackgroundStopReq(BaseModel):
    job_id: str = ""
    conv: str = ""
    tab: str = ""


@app.get("/agent/background/events")
def agent_background_events(conv: str = "", tab: str = ""):
    if not (conv or tab):
        return {"events": [], "error": "name the conversation (conv or tab)"}
    return {"events": hoplita_background.drain_events(conv=conv, tab=tab),
            "live": hoplita_background.live_for_conv(conv, tab)}


@app.get("/agent/background")
def agent_background_list(conv: str = "", tab: str = ""):
    return {"jobs": hoplita_background.list_jobs(conv=conv, tab=tab),
            "ceiling": hoplita_background.ceiling()}


@app.post("/agent/background/done")
def agent_background_done(req: BackgroundDoneReq):
    j = hoplita_background.finish(req.job_id, req.result,
                                  error=(req.error or None))
    if j is None:
        return {"accepted": False,
                "error": f"no live job '{req.job_id}' (stopped, or already ended)"}
    return {"accepted": True, "state": j.get("state")}


class BackgroundWatchReq(BaseModel):
    conv: str = ""
    tab: str = ""
    label: str = ""
    every_s: int = 30
    file: str = ""
    command: str = ""
    cwd: str = ""
    tool: str = ""
    arguments: dict = {}
    terminal: str = ""
    text: str = ""
    output: bool = False
    wake: str = "change"
    until_s: int = 0


@app.post("/agent/background/watch")
def agent_background_watch(req: BackgroundWatchReq):
    if req.file.strip():
        probe = {"kind": "file", "path": req.file.strip()}
    elif req.command.strip():
        probe = {"kind": "command", "command": req.command.strip(),
                 "cwd": req.cwd.strip()}
    elif req.terminal.strip():
        probe = {"kind": "terminal", "terminal": req.terminal.strip(),
                 "text": req.text, "output": bool(req.output)}
    elif req.tool.strip():
        probe = {"kind": "tool", "tool": req.tool.strip(),
                 "arguments": req.arguments or {}}
    else:
        probe = {}
    out = hoplita_background.new_watch(
        req.conv, req.tab, "", req.label.strip(), probe, every_s=req.every_s,
        wake=req.wake or "change", until_s=req.until_s,
        blocked=lambda n: n not in _allowed_tools())
    if out.get("error"):
        return out
    j = out["job"]
    return {"job_id": j["id"], "label": j.get("label"), "every_s": j.get("every_s"),
            "wake": j.get("wake"), "now": out.get("baseline", "")}


@app.post("/agent/background/stop")
def agent_background_stop(req: BackgroundStopReq):
    if req.job_id:
        j = hoplita_background.stop(req.job_id, "stopped by the person")
        return {"stopped": [j["id"]] if j else [], "found": j is not None}
    return {"stopped": hoplita_background.stop_conv(req.conv, req.tab)}


class SessionSendReq(BaseModel):
    peer: str
    message: str


@app.post("/agent/session-send")
def agent_session_send(req: SessionSendReq):
    import fed_tools
    return fed_tools.start_outbound_session(req.peer, req.message)


class SessionChatOpenReq(BaseModel):
    peer: str
    uuid: str


@app.post("/agent/session-chat-open")
def agent_session_chat_open(req: SessionChatOpenReq):
    import fed_tools
    return fed_tools.session_chat_open(req.peer, req.uuid)


class SessionStopReq(BaseModel):
    peer: str


@app.post("/agent/session-stop")
def agent_session_stop(req: SessionStopReq):
    import fed_tools
    return fed_tools.stop_outbound_session(req.peer)


@app.post("/agent/session-inject")
def agent_session_inject(req: SessionSendReq):
    import fed_tools
    return fed_tools.inject_local_session_turn(req.peer, req.message)


@app.post("/agent/session-close-inbound")
def agent_session_close_inbound(req: SessionStopReq):
    import fed_tools
    return fed_tools.close_inbound_session(req.peer)


class ApprovalDecisionReq(BaseModel):
    peer: str
    approved: bool
    id: str = ""


@app.post("/agent/resolve-approval")
def agent_resolve_approval(req: ApprovalDecisionReq):
    import fed_tools
    return fed_tools.resolve_approval(req.peer, req.approved, approval_id=req.id)


@app.post("/reload-config")
def reload_config_endpoint():
    global CONFIG
    try:
        def _section_dict(cfg, sec):
            if not cfg or not cfg.has_section(sec):
                return {}
            return {k: cfg.get(sec, k) for k in cfg.options(sec)}

        old_mcp_servers = _section_dict(CONFIG, "MCP_SERVERS")
        new_cfg = load_config()
        new_mcp_servers = _section_dict(new_cfg, "MCP_SERVERS")

        CONFIG = new_cfg

        try:
            import fed_agent
            fed_agent.set_max_iter(CONFIG.getint("CHAT", "agentic_max_iterations",
                                                 fallback=8))
            fed_agent.set_result_cap(CONFIG.getint(
                "AGENTIC", "tool_result_max_chars", fallback=8000))
        except Exception as _e:
            print(f"[RELOAD] ⚠ max_iter: {_e}", file=sys.stderr)
        try:
            import fed_agent
            fed_agent.set_metacog(
                enabled=CONFIG.getboolean("CHAT", "metacog", fallback=True),
                stall_seconds=CONFIG.getint("CHAT", "metacog_stall_seconds",
                                            fallback=120),
                stall_tools=CONFIG.getint("CHAT", "metacog_stall_tools",
                                          fallback=4),
                heavy_cut=CONFIG.getint("CHAT", "heavy_sterile_cut",
                                        fallback=3))
        except Exception as _e:
            print(f"[RELOAD] ⚠ metacog knobs: {_e}", file=sys.stderr)

        try:
            import fed_agent
            if CONFIG.getboolean("AGENTIC", "defer_tool_schemas", fallback=True):
                _load_tool_uses()
                fed_agent.configure_deferred(hot=hot_tools,
                                             catalogue=tool_catalogue,
                                             on_tool_used=_tool_used)
                print(f"[RELOAD] schemas on demand ON "
                      f"(hot: {len(hot_tools())})")
            else:
                fed_agent.configure_deferred(hot=None, catalogue=None,
                                             on_tool_used=None)
                print("[RELOAD] schemas on demand OFF")
        except Exception as _e:
            print(f"[RELOAD] ⚠ defer_tool_schemas: {_e}", file=sys.stderr)

        warnings = []
        if old_mcp_servers != new_mcp_servers:
            warnings.append(
                "Changes detected in [MCP_SERVERS] — restart the MCP server "
                "(running stdio/SSE processes are not hot-reloaded)."
            )

        api_url, _k, api_model = _resolve_endpoint("API")
        print(f"[MCP] Config hot-reloaded. API: {api_model} @ {api_url}")
        return {
            "reloaded": True,
            "api_model": api_model,
            "api_url": api_url,
            "warnings": warnings,
        }
    except Exception as e:
        import traceback; traceback.print_exc()
        return {"error": str(e)}



_blocked_tools: set = set()


def _load_firewall():
    global _blocked_tools
    try:
        sql = _get_sql()
        if sql is None:
            _blocked_tools = set()
            return
        row = next(iter(sql.load("firewall")), {})
        _blocked_tools = set(row.get("blocked", []))
        print(f"[FIREWALL] Blocked: {sorted(_blocked_tools) or 'none'}")
    except Exception as e:
        print(f"[FIREWALL] Error loading: {e}")
        _blocked_tools = set()


_TOOL_USES = {}
_TOOL_USES_DIRTY = False
_TOOL_USES_KEY = "uses_model_v2"


_TOOL_USES_SAVE_EVERY = 25
_tool_uses_since_save = 0


def _tool_used(name):
    global _TOOL_USES_DIRTY, _tool_uses_since_save
    if not name:
        return
    _TOOL_USES[name] = _TOOL_USES.get(name, 0) + 1
    _TOOL_USES_DIRTY = True
    _tool_uses_since_save += 1
    if _tool_uses_since_save >= _TOOL_USES_SAVE_EVERY:
        _tool_uses_since_save = 0
        try:
            _save_tool_uses()
        except Exception:
            pass


def _load_tool_uses():
    global _TOOL_USES
    try:
        sql = _get_sql()
        if sql is None:
            return
        row = next((r for r in sql.load("tool_uses")
                    if r.get("uuid") == _TOOL_USES_KEY), {})
        _TOOL_USES = {k: int(v) for k, v in (row.get("uses") or {}).items()}
        if _TOOL_USES:
            print(f"[TOOLS] previous use of {len(_TOOL_USES)} tool(s)")
    except Exception as e:
        print(f"[TOOLS] could not read the previous use: {e}", file=sys.stderr)


def _save_tool_uses():
    global _TOOL_USES_DIRTY
    if not _TOOL_USES_DIRTY:
        return
    try:
        sql = _get_sql()
        if sql is None:
            return
        sql.upsert("tool_uses", _TOOL_USES_KEY,
                   {"uuid": _TOOL_USES_KEY, "uses": _TOOL_USES,
                    "updated_at": datetime.now().isoformat()})
        _TOOL_USES_DIRTY = False
    except Exception:
        pass


_ALWAYS_HOT = ("add_fact", "edit_fact", "delete_fact",
               "plan_and_orchestrate", "call_council",
               "search_working_memory", "recall", "session_search", "search_web")


_STARTER_HOT = ("run_command", "read_file", "list_dir", "search_web",
                "scrape_url", "see_image", "exec_command", "background_run",
                "background_watch")

_HOT_FROZEN = {}


def hot_tools(n=None):
    _key = (n, bool(_turn_project()), bool(_turn_rag()), frozenset(_blocked_tools))
    if _key in _HOT_FROZEN:
        return list(_HOT_FROZEN[_key])
    _out = _hot_tools_compute(n)
    _HOT_FROZEN[_key] = list(_out)
    return _out


_CODE_HOT = frozenset((
    "code_index", "code_search", "code_symbols", "code_outline",
    "code_references", "code_definition", "code_deps",
    "code_read_smart", "code_read_range",
    "code_apply_patch", "code_write_file", "code_undo",
    "code_diagnostics", "code_lint", "code_propose_verify",
    "git_status", "git_diff", "git_log", "git_show",
    "git_branch", "git_switch", "git_commit", "git_merge",
))


def _hot_tools_compute(n=None):
    if n is None:
        n = CONFIG.getint("AGENTIC", "hot_tools", fallback=12) if CONFIG else 12
    if n <= 0:
        return []
    allowed = set(_allowed_tools())
    base = [k for k in _ALWAYS_HOT if k in allowed]
    if _turn_rag() and "search_rag" in allowed and "search_rag" not in base:
        base.append("search_rag")
    _proj = []
    if _turn_project():
        _proj = sorted(k for k in allowed
                       if (k in _CODE_HOT
                           or k in ("fed_code_incoming", "fed_code_take",
                                    "add_task", "task_depends",
                                    "update_task_progress",
                                    "add_line", "update_line",
                                    "add_note", "update_note", "read_note",
                                    "project_journal", "project_write",
                                    "project_journal_search"))
                       and k not in _ALWAYS_HOT)
    ranked = sorted(((v, k) for k, v in _TOOL_USES.items()
                     if k in allowed and k not in _ALWAYS_HOT
                     and k not in set(_proj)),
                    reverse=True)
    used = [k for _v, k in ranked[:max(0, n - len(base))]]
    starter = [k for k in _STARTER_HOT
               if k in allowed and k not in base and k not in used and k not in set(_proj)]
    used += starter[:max(0, n - len(base) - len(used))]
    return base + _proj + used


_FAMILY_BLURB = {
    "system": "shell, files on disk, PDFs and alerts — and yourself: your own config.ini (read, and change with the person's yes) and your own manual",
    "code": "read/edit/search code in the open project, and git",
    "web": "search and browse the internet",
    "mail": "the user's mailboxes: folders, list, read, move to junk/trash and back (no permanent delete), send",
    "desktop": "the person's screen: windows, elements, clicks, keys, captures",
    "notes": "the user's saved notes and skills",
    "memory": "the user's facts, lessons, experience and recall",
    "tasks": "todo tasks and task projects",
    "calendar": "appointments",
    "cron": "scheduled jobs",
    "background": "work that goes on without you: run any tool in the background, watch a file, a command or a tool for a change, and be told when it lands",
    "chat": "saved chat sessions and the conversation log",
    "canvas": "the HTML canvas and dashboards",
    "whiteboard": "a live whiteboard anchored to code: explain a change or how code works with diagrams and code peeks that open the code (start with wb_get_instructions)",
    "creds": "stored credentials, API keys, cards and OTP",
    "agents": "delegate to other models, council, children",
    "device": "this device's federated identity",
    "fedaccount": "your federation account",
    "fedcontacts": "your federated contacts",
    "fedshare": "share notes/folders/projects/appointments with contacts",
    "fedcode": "share code with contacts",
    "fedsync": "sync between your devices, inbox and notices",
    "other": "everything else",
}

_SHELF_KEEP_DESC = {
    "recall", "intent", "use_skill", "skill_folder", "search_rag",
    "session_moments", "session_brief", "session_recall", "session_search", "session_read",
    "browse_web", "scrape_url", "call_api", "screenshot_web",
    "render_html", "canvas_eval", "canvas_see", "dashboard_render",
    "pdf", "pdf_info", "generate_pdf", "alert", "office", "office_info",
    "propose_memory_change", "working_memory_forget", "search_working_memory",
    "project_journal", "project_write", "project_journal_search",
    "get_agentic_config",
    "cron_set_context", "set_cron_context", "fed_ask_agent", "fed_share",
    "fill_credentials", "get_otp", "exec_command", "background_list",
}


def _shelf_first_sentence(name, cap=90):
    d = (TOOLS.get(name, {}).get("desc") or "").strip()
    first = d.split(". ")[0].strip().rstrip(".")
    return first[:cap]


def tool_catalogue(expanded=()):
    from tool_families import tool_category, group_tools
    skip = set(expanded) | {"load_tools"}
    names = [n for n in _allowed_tools() if n not in skip]
    out = []
    for cat, ns in group_tools(names):
        blurb = _FAMILY_BLURB.get(cat) or (
            f"tools from the external server '{cat[4:]}'"
            if cat.startswith("mcp:") else cat)
        inner = []
        for n in ns:
            if n in _SHELF_KEEP_DESC or "." in n:
                d = _shelf_first_sentence(n)
                inner.append(f"{n} ({d})" if d else n)
            else:
                inner.append(n)
        out.append(f"[{cat} — {blurb}]: " + ", ".join(inner))
    return out


def tool_load_tools(names):
    if isinstance(names, str):
        names = [names]
    allowed = _allowed_tools()
    found, missing = [], []
    for n in (names or []):
        n = (n or "").strip()
        if n in allowed:
            p = TOOL_PARAMS.get(n, {"properties": {}, "required": []})
            found.append({"name": n, "description": allowed[n].get("desc", ""),
                          "parameters": {"type": "object",
                                         "properties": p.get("properties", {}),
                                         "required": p.get("required", [])}})
        elif n:
            missing.append(n)
    out = {"tools": found, "loaded": [f["name"] for f in found]}
    if missing:
        pool = list(allowed)
        import difflib
        out["not_found"] = {m: difflib.get_close_matches(m, pool, 3, 0.5)
                            for m in missing}
        try:
            titles = _skill_titles()
        except Exception:
            titles = []
        son, served = {}, []
        for m in missing:
            cand = difflib.get_close_matches(m, titles, 1, 0.6) or \
                difflib.get_close_matches(m.split(" — ")[0].strip(), titles, 1, 0.6)
            if not cand:
                continue
            son[m] = cand[0]
            sk = tool_use_skill(cand[0])
            if sk.get("content"):
                served.append({"title": sk.get("skill", cand[0]),
                                 "content": sk["content"]})
        if son:
            out["these_are_skills"] = son
            if served:
                out["skills"] = served
                out["note"] = ("Not tools — SKILLS, and here they are, in "
                               "full. FOLLOW what they say: a saved skill "
                               "exists because the generic answer was not good "
                               "enough. Do not search for what it already "
                               "tells you. To pull another one, use_skill is "
                               "now loaded.")
            else:
                out["note"] = ("Not tools — SKILLS. Fetch one with "
                               "use_skill(search_term=\"<title>\").")
            if "use_skill" in allowed and not any(f["name"] == "use_skill"
                                                  for f in found):
                p = TOOL_PARAMS.get("use_skill", {"properties": {}, "required": []})
                found.append({"name": "use_skill",
                              "description": allowed["use_skill"].get("desc", ""),
                              "parameters": {"type": "object",
                                             "properties": p.get("properties", {}),
                                             "required": p.get("required", [])}})
                out["loaded"] = [f["name"] for f in found]
    return out


_PICTURE_TOOLS = ("generate_image", "edit_image")


def _unavailable_tools():
    return set(_PICTURE_TOOLS) if not _image_cfg()[0] else set()


_SAME_DOOR = {"exec_command": "run_command", "code_worktree": "git_branch",
              "terminal_open": "terminal_type"}


def _door_of(name):
    return _SAME_DOOR.get(name, name)


def _is_off(name, extra=()):
    door = _door_of(name)
    return (name in _blocked_tools or name in extra
            or door in _blocked_tools or door in extra)


def _allowed_tools():
    _unav = _unavailable_tools()
    if not _blocked_tools and not _unav:
        return TOOLS
    return {k: v for k, v in TOOLS.items() if k not in _unav and not _is_off(k)}


def _turn_tool_policy(tab_blocked=(), local_only=False):
    tab = frozenset(str(n) for n in (tab_blocked or ()) if n)

    def is_blocked(name):
        return _is_off(name, tab)

    if local_only:
        allowed = {n for n in _local_only_toolset() if not _is_off(n, tab)}
    elif tab:
        allowed = {n for n in _allowed_tools() if not _is_off(n, tab)}
    else:
        allowed = None
    return is_blocked, allowed


def _save_firewall():
    try:
        sql = _get_sql()
        if sql is None:
            print("[FIREWALL] ⚠ no SQLCipher store — policy NOT saved")
            return
        prev = next(iter(sql.load("firewall")), {})
        sql.upsert("firewall", "policy", {
            "uuid": "policy",
            "blocked": sorted(_blocked_tools),
            "rev": int(prev.get("rev", 0)) + 1,
            "updated_at": datetime.now().isoformat()})
    except Exception as e:
        print(f"[FIREWALL] Error saving: {e}")


@app.get("/fence/state")
def fence_state():
    import hoplita_fence
    return hoplita_fence.state()


@app.get("/firewall")
def get_firewall():
    return {"blocked": sorted(_blocked_tools),
            "all_tools": {name: t.get("desc", "") for name, t in TOOLS.items()}}


@app.post("/firewall")
def set_firewall(req: FirewallReq):
    global _blocked_tools
    _blocked_tools = set(req.blocked)
    _save_firewall()
    print(f"[FIREWALL] Updated: {_blocked_tools or 'none blocked'}")
    return {"blocked": sorted(_blocked_tools)}


@app.get("/tools")
def get_tools():
    defs = []
    for name, t in TOOLS.items():
        if _is_off(name):
            continue
        params = TOOL_PARAMS.get(name, {"properties": {}})
        defs.append({
            "type": "function",
            "function": {
                "name": name,
                "description": t["desc"],
                "parameters": {
                    "type": "object",
                    "properties": params.get("properties", {}),
                    "required": params.get("required", []),
                },
            },
        })
    return {"tools": defs}


class CodeJudgeReq(BaseModel):
    command: str = ""
    expect: str
    output: str = ""


_TREE_SKIP = {".git", "node_modules", "__pycache__", "venv", ".venv",
              "dist", "build", ".mypy_cache", ".pytest_cache", "target"}


@app.get("/code/tree")
def code_tree_ep(root: str, limit: int = 4000):
    root = os.path.expanduser(root or "")
    if not root or not os.path.isdir(root):
        return {"root": root, "exists": False, "dirs": [], "files": [], "truncated": False}
    dirs, files, cut = [], [], False
    for base, ds, fs in os.walk(root):
        ds[:] = sorted(d for d in ds if d not in _TREE_SKIP and not d.startswith("."))
        rel = os.path.relpath(base, root)
        for d in ds:
            dirs.append(os.path.normpath(os.path.join(rel, d)))
        for f in sorted(fs):
            if f.startswith(".") or f.endswith((".pyc", ".so", ".o")):
                continue
            files.append(os.path.normpath(os.path.join(rel, f)))
            if len(files) >= limit:
                cut = True
                break
        if cut:
            break
    return {"root": root, "exists": True, "dirs": dirs, "files": files, "truncated": cut}


@app.get("/code/file")
def code_file_ep(path: str):
    import base64 as _b64
    p = os.path.expanduser(path or "")
    try:
        raw = open(p, "rb").read()
        return {"path": p, "b64": _b64.b64encode(raw).decode(),
                "mtime": os.path.getmtime(p)}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=404)


class CodeStatReq(BaseModel):
    paths: list = []


@app.post("/code/stat")
def code_stat_ep(req: CodeStatReq):
    out = {}
    for p in req.paths[:500]:
        q = os.path.expanduser(p or "")
        try:
            out[p] = {"exists": True, "isdir": os.path.isdir(q), "mtime": os.path.getmtime(q),
                      "empty": os.path.isdir(q) and not any(True for _ in os.scandir(q))}
        except OSError:
            out[p] = {"exists": False, "isdir": False, "mtime": None, "empty": False}
    return {"stat": out}


class CodePathReq(BaseModel):
    path: str
    action: str = ""


@app.post("/code/mkdir")
def code_mkdir_ep(req: CodePathReq):
    p = os.path.expanduser(req.path or "")
    try:
        os.makedirs(p, exist_ok=True)
        return {"ok": True, "path": p}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/code/git")
def code_git_ep(req: CodePathReq):
    import subprocess as _sp
    p = os.path.expanduser(req.path or "")
    if not os.path.isdir(p):
        return JSONResponse({"error": f"no such folder: {p}"}, status_code=404)
    nc = __import__("hoplita_paths").no_console()
    try:
        if req.action == "init":
            r = _sp.run(["git", "-C", p, "init"], capture_output=True, text=True, timeout=30, **nc)
            return {"ok": r.returncode == 0, "out": (r.stdout + r.stderr).strip()}
        r = _sp.run(["git", "-C", p, "rev-parse", "--git-dir"], capture_output=True,
                    text=True, timeout=10, **nc)
        return {"is_git": r.returncode == 0}
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)


@app.post("/code/judge")
def code_judge(req: CodeJudgeReq):
    import fed_agent
    v = fed_agent.judge_output(
        lambda m, tl: _llm_chat_with_tools(m, tl),
        req.expect, req.output or "", command=req.command)
    if v is None:
        return {"judged": False, "ok": None, "why": ""}
    return {"judged": True, "ok": bool(v[0]), "why": v[1]}


@app.post("/call")
def call_tool(req: ToolCallReq):
    if req.tool == "use_tool":
        _a = req.arguments if isinstance(req.arguments, dict) else {}
        _real = str(_a.get("name", "") or "").strip()
        import fed_agent as _fa
        _inner, _bad = _fa.call_args_or_complaint(_a.get("arguments", {}), _real or "use_tool")
        if _bad:
            return {"tool": _real or req.tool, "duration_s": 0, "result": _bad}
        if not _real or _real == "use_tool":
            return {"tool": req.tool, "duration_s": 0,
                    "result": _fa.bad_arguments(
                        "use_tool", "`name` must be the exact name of the tool to run, "
                                    "and `arguments` its arguments", _a)}
        req.tool = _real
        req.arguments = _inner if isinstance(_inner, dict) else {}
    if _is_off(req.tool):
        print(f"[FIREWALL] 🛡 Blocked: {req.tool}")
        return {"tool": req.tool,
                "result": {"error": f"🛡 FIREWALL: '{req.tool}' blocked"},
                "duration_s": 0}
    if req.tool not in TOOLS:
        raise HTTPException(404, f"Tool '{req.tool}' does not exist. Do not guess "
                                 "names: use one from the catalogue.")
    t0 = time.time()
    try:
        _prev = {k: getattr(_TURN_SESSION, k, None) for k in _TURN_SNAPSHOT_FIELDS}
        _snap = _TURN_SNAPSHOTS.get((getattr(req, "turn_id", "") or "").strip())
        if _snap:
            for k, v in _snap.items():
                setattr(_TURN_SESSION, k, v)
        _req_proj = (getattr(req, "code_project", "") or "").strip()
        if _req_proj:
            _TURN_SESSION.project = _req_proj
        with _AGENT_TURNS_LOCK:
            _turn_cancel = _AGENT_TURNS.get((getattr(req, "turn_id", "") or "").strip())
        hoplita_background.CURRENT.job = (getattr(req, "background_job", "") or "").strip()
        _kill_key = ((getattr(req, "turn_id", "") or "").strip()
                     if _turn_cancel is not None and not hoplita_background.CURRENT.job
                     else "")
        try:
            with hoplita_kill.enter(_kill_key), _orchestration_ctx(OrchestrationCtx(
                    cancel=_turn_cancel.is_set if _turn_cancel is not None else None,
                    turn_id=(getattr(req, "turn_id", "") or "").strip())):
                import fed_agent as _fa
                result = (_fa.args_contract_complaint(req.tool, req.arguments,
                                                   TOOL_PARAMS.get(req.tool))
                          or TOOLS[req.tool]["fn"](req.arguments))
        finally:
            hoplita_background.CURRENT.job = ""
            for k, v in _prev.items():
                setattr(_TURN_SESSION, k, v)
    except KeyError as e:
        import fed_agent as _fa
        _k = e.args[0] if e.args else None
        _spec = TOOL_PARAMS.get(req.tool) or {}
        if isinstance(_k, str) and _k in (_spec.get("properties") or {}):
            result = _fa.args_complaint(req.tool, req.arguments, e, _spec)
        else:
            import traceback; traceback.print_exc()
            result = {"error": str(e)}
    except Exception as e:
        import traceback; traceback.print_exc()
        result = {"error": str(e)}
    dur = time.time() - t0
    print(f"[MCP] {req.tool}({json.dumps(req.arguments, ensure_ascii=False)[:80]}) → {dur:.1f}s")
    try:
        json.dumps(result)
    except (TypeError, ValueError):
        result = {"error": f"Resultado no serializable: {str(result)[:200]}"}
    return {"tool": req.tool, "result": result, "duration_s": round(dur, 2)}



import queue as _queue
import contextlib as _contextlib


def _tr(key, **kwargs):
    try:
        from hoplita_i18n import t as _t
        return _t(key, **kwargs)
    except Exception:
        return key


_MEM_SNAPSHOTS = {}


def _snapshot_key():
    ids = _turn_conv_ids()
    return ids[0] if ids else ""


def memory_snapshot_reset(key):
    n = 0
    for k in {key, *_turn_conv_ids()}:
        if k and _MEM_SNAPSHOTS.pop(k, None) is not None:
            n += 1
    return n


class MemorySnapshotReq(BaseModel):
    session: str = ""
    action: str = "reset"


@app.post("/agent/memory_snapshot")
def agent_memory_snapshot(req: MemorySnapshotReq):
    return {"reset": memory_snapshot_reset((req.session or "").strip()),
            "held": len(_MEM_SNAPSHOTS)}


def _inject_block(messages, block, stable=True):
    out = list(messages)
    import fed_agent as _fa_tag
    glued = _fa_tag.HARNESS_TAG + "\n" + block
    if not stable:
        u = next((i for i in range(len(out) - 1, -1, -1)
                  if out[i].get("role") == "user"), -1)
        if u < 0:
            return _inject_block(messages, block, stable=True)
        prev = out[u].get("content", "")
        if isinstance(prev, str):
            out[u] = {**out[u], "content": glued + "\n\n---\n\n" + prev}
            return out
        if isinstance(prev, list):
            out[u] = {**out[u], "content": [{"type": "text",
                                             "text": glued + "\n\n---\n\n"}]
                      + list(prev)}
            return out
        return messages
    sys_i = next((i for i, m in enumerate(out) if m.get("role") == "system"), -1)
    idx, sep_before = (sys_i, True) if sys_i >= 0 else (
        next((i for i, m in enumerate(out) if m.get("role") == "user"), -1), False)
    if idx < 0:
        return messages
    existing = out[idx].get("content", "")
    if isinstance(existing, str):
        out[idx] = {**out[idx],
                    "content": ((existing + "\n\n" + block) if existing else block)
                    if sep_before else (glued + "\n\n---\n\n" + existing)}
    elif isinstance(existing, list):
        part = {"type": "text",
                "text": ("\n\n" + block) if sep_before else (glued + "\n\n---\n\n")}
        out[idx] = {**out[idx],
                    "content": (list(existing) + [part]) if sep_before
                    else ([part] + list(existing))}
    else:
        return messages
    return out


def _prepend_system(messages, directive):
    out = list(messages)
    if out and out[0].get("role") == "system":
        existing = out[0].get("content", "")
        if isinstance(existing, str):
            out[0] = {**out[0], "content": (directive + "\n\n" + existing)
                      if existing else directive}
            return out
    out.insert(0, {"role": "system", "content": directive})
    return out


_SKILL_WHEN = re.compile(r"^\s*hoplita-when:\s*(\S.*?)\s*$", re.M | re.I)
_SKILL_DECL_PROSE = 200


def _skill_declaration(note):
    title_ = (note.get("title", "") or "").strip()
    cuerpo = note.get("content", "") or ""
    m = _SKILL_WHEN.search(cuerpo)
    if m:
        return f"{title_} {m.group(1)}"[:400]
    said = []
    for line_ in cuerpo.splitlines():
        l = line_.strip().lstrip("#").strip()
        if len(l) > 15:
            said.append(l)
            if sum(len(x) for x in said) >= _SKILL_DECL_PROSE:
                break
    return f"{title_} {' '.join(said)}"[:400]


WORKING_MEMORY = "working-memory"
_CONV_SCOPED = (WORKING_MEMORY,)
_WM_TAG = "[conversation: "


def _wm_tag_line(ids=None):
    return _WM_TAG + " ".join(ids if ids is not None else _turn_conv_ids()) + "]"


def _wm_sessions_of(note):
    c = (note.get("content") or "")
    if not c.startswith(_WM_TAG):
        return None
    end = c.find("\n")
    raw = c[len(_WM_TAG):(end if end > 0 else len(c))].rstrip("]").strip()
    return {i for i in raw.split() if i}


def _wm_body(note):
    c = (note.get("content") or "")
    return c.split("\n", 1)[1] if c.startswith(_WM_TAG) and "\n" in c else c


def _wm_text(note):
    c = note.get("content") or ""
    return ("\n" + c.split("\n", 1)[1]) if c.startswith(_WM_TAG) and "\n" in c else c


def _passage_rows(found, category_of):
    return [{"category": category_of(p_["doc"]), "title": p_["doc"]["title"],
             "lines": f"{p_['from']}-{p_['to']}", "matched": p_["matched"],
             "text": p_["text"]} for p_ in found["passages"]]


def tool_search_working_memory(query, title="", regex=False, context=1, k=5):
    if notes_mgr is None:
        return {"error": "notes store not ready"}
    if not (query or "").strip():
        return {"error": "query is empty: say what to look for (words, a "
                         "name, a figure; or a pattern with regex=true)"}
    try:
        context = max(0, min(5, int(context)))
    except Exception:
        context = 1
    try:
        k = max(1, min(20, int(k)))
    except Exception:
        k = 5
    ids_now = set(_turn_conv_ids())
    notes = [n_ for n_ in (notes_mgr.get_notes(WORKING_MEMORY) or [])
             if ids_now and (_wm_sessions_of(n_) or set()) & ids_now]
    if title:
        _want = title.strip().lower()
        exact = [n_ for n_ in notes if (n_.get("title") or "").strip().lower() == _want]
        notes = exact or [n_ for n_ in notes
                          if _want in (n_.get("title") or "").strip().lower()]
    if not notes:
        return {"results": [], "count": 0,
                "note": ("no full text by that title in this conversation's "
                         "working memory" if title else
                         "this conversation's working memory is empty: no "
                         "large result was digested here")}
    from hoplita_search import find_passages
    found = find_passages(query, [{"title": n_.get("title", ""), "text": _wm_text(n_)}
                                  for n_ in notes],
                          regex=bool(regex), context=context, k=k,
                          budget=_note_window_chars() - 400)
    out = [{k_: v for k_, v in r_.items() if k_ != "category"}
           for r_ in _passage_rows(found, lambda d: WORKING_MEMORY)]
    if not out:
        return {"results": [], "count": 0,
                "note": "nothing matches in the stored text"
                        + (" (try other words, or regex=true for a pattern)"
                           if not regex else " (try words without regex)")}
    return {"results": out, "count": len(out),
            **({"more": f"{found['total'] - len(out)} more passage(s): narrow "
                        f"the query, context=0, or title= one text"}
               if found["total"] > len(out) else {}),
            "read_more": "read_note(category='working-memory', title=<title>, "
                         "start_line, end_line) around a passage's lines"}


def tool_search_conversation(query, regex=False, context=1, k=5):
    if not (query or "").strip():
        return {"error": "query is empty: say what to look for (words, a "
                         "name, a figure; or a pattern with regex=true)"}
    try:
        context = max(0, min(5, int(context)))
    except Exception:
        context = 1
    try:
        k = max(1, min(20, int(k)))
    except Exception:
        k = 5
    tid = _turn_id_here()
    if "~" not in (tid or ""):
        return {"results": [], "count": 0,
                "note": "you are the turn itself: the conversation is your "
                        "own context, there is nothing behind it to search"}
    docs = []
    for i, m in enumerate(_turn_messages_of(tid)):
        if not isinstance(m, dict):
            continue
        c = m.get("content")
        if isinstance(c, list):
            c = "\n".join(p.get("text", "") for p in c
                          if isinstance(p, dict) and p.get("type") == "text")
        if not isinstance(c, str) or not c.strip():
            continue
        docs.append({"title": f"message {i + 1} ({m.get('role') or '?'})",
                     "text": c})
    if not docs:
        return {"results": [], "count": 0,
                "note": "no conversation is filed behind this task"}
    from hoplita_search import find_passages
    found = find_passages(query, docs, regex=bool(regex), context=context,
                          k=k, budget=_note_window_chars() - 400)
    out = [{k_: v for k_, v in r_.items() if k_ != "category"}
           for r_ in _passage_rows(found, lambda d: "conversation")]
    if not out:
        return {"results": [], "count": 0,
                "note": "nothing in the conversation matches"
                        + (" (try other words, or regex=true for a pattern)"
                           if not regex else " (try words without regex)")}
    return {"results": out, "count": len(out),
            **({"more": f"{found['total'] - len(out)} more passage(s): narrow "
                        f"the query, context=0, or fewer words"}
               if found["total"] > len(out) else {})}


def wm_forget(session_uuid, orphans=False):
    if notes_mgr is None:
        return 0
    want = ({session_uuid} if isinstance(session_uuid, str)
            else set(session_uuid or ()))
    want = {(i or "").strip() for i in want}
    gone = 0
    for cat in _CONV_SCOPED:
        try:
            for n_ in list(notes_mgr.get_notes(cat) or []):
                ids = _wm_sessions_of(n_)
                hit = (ids & want) if ids else (
                    orphans if not ids else False)
                if hit:
                    notes_mgr.delete_note(cat, n_["id"])
                    gone += 1
        except Exception:
            pass
    return gone


_WINDOW_TAB_ID = re.compile(r"^local(:\d+)?$")


def wm_sweep_window_ids():
    if notes_mgr is None:
        return 0
    gone = 0
    for cat in _CONV_SCOPED:
        try:
            for n_ in list(notes_mgr.get_notes(cat) or []):
                ids = _wm_sessions_of(n_)
                if ids and all(_WINDOW_TAB_ID.match(i) for i in ids):
                    notes_mgr.delete_note(cat, n_["id"])
                    gone += 1
        except Exception:
            pass
    return gone


def _skills_category():
    return (CONFIG.get("BROWSER", "default_skill_category", fallback="skills")
            if CONFIG else "skills")


def _skills_categories():
    _child = hoplita_children.skills_scope()
    if _child:
        return list(_child)
    out = [_skills_category()]
    try:
        for cat, on in (notes_mgr.get_skill_cats() or {}).items():
            if on and cat and cat not in out:
                out.append(cat)
    except Exception:
        pass
    return out


def pick_skill_for(query, tail=None, extra=None):
    return pick_for_turn(query, tail, extra, lessons=False)[0]


LESSON_PICK_FLOOR = 0.6
LESSON_PICK_BUDGET = 16000


def _picked_blocks(picked):
    if not picked:
        return []
    return ["\n".join([_tr("inject.lessons_header")]
                      + [f"  • {l.get('text', '')}" for l in picked])]


def _lessons_to_pick():
    floor, budget = LESSON_PICK_FLOOR, LESSON_PICK_BUDGET
    with _lessons_lock:
        live = [l for l in _lessons_data if not l.get("stale")
                and (l.get("text") or "").strip()
                and float(l.get("confidence", 0.5)) >= floor]
    live.sort(key=lambda l: float(l.get("confidence", 0.5)), reverse=True)
    out, used = [], 0
    for l in live:
        n = len(l["text"][:400]) + 8
        if used + n > budget and out:
            break
        out.append(l)
        used += n
    if len(out) < len(live):
        print(f"[LESSONS] {len(live) - len(out)} lesson(s) past pick_budget_chars "
              f"were not offered to the picker this turn", file=sys.stderr)
    return out


def pick_for_turn(query, tail=None, extra=None, skill=True, lessons=True):
    if not (query or "").strip():
        return None, []
    idx = skills_index(extra, query=query) if skill else ""
    pool = _lessons_to_pick() if lessons else []
    if not idx and not pool:
        return None, []
    _lines = []
    for m in (tail or [])[-6:]:
        _c = m.get("content", "")
        if isinstance(_c, list):
            _c = " ".join(p_.get("text", "") for p_ in _c
                          if isinstance(p_, dict) and p_.get("type") == "text")
        _c = str(_c or "").strip().replace("\n", " ")
        if _c and m.get("role") in ("user", "assistant"):
            _lines.append(f"  {m['role']}: {_c[:240]}")
    r = _llm_call_json(_PICK_SKILL_PROMPT.format(
        query=query[:600],
        skills=_PICK_SKILLS_PART.format(index=idx) if idx else "",
        lessons=_PICK_LESSONS_PART.format(lessons="\n".join(
            f"  {n}. {l['text'][:400]}" for n, l in enumerate(pool, 1))) if pool else "",
        answer=_PICK_ANSWER[(bool(idx), bool(pool))].replace("{{", "{").replace("}}", "}"),
        tail="\n".join(_lines) or "  (nothing yet: this is the first message)"),
        max_tokens=400, timeout=30, breaker=False, quiet=True)
    picked = []
    for v in ((r or {}).get("lessons") or []) if pool else []:
        try:
            k = int(v)
        except (TypeError, ValueError):
            continue
        if 1 <= k <= len(pool) and pool[k - 1] not in picked:
            picked.append(pool[k - 1])
    return (_resolve_picked_skill(r, extra) if idx else None), picked


def _resolve_picked_skill(r, extra):
    title_ = str((r or {}).get("skill", "") or "").strip()
    if not title_ or title_.upper() == "NONE":
        return None
    for s_ in (extra or []):
        if (s_.get("title", "").strip().lower() == title_.lower()
                and s_.get("content")):
            return {"title": s_["title"], "content": s_["content"]}
    try:
        sk = tool_use_skill(title_)
    except Exception:
        return None
    if not sk.get("content"):
        return None
    return {"title": sk.get("skill", title_), "content": sk["content"]}


def _skill_titles():
    try:
        return [(n.get("title", "") or "").strip()
                for n in (notes_mgr.get_notes(_skills_category()) or [])
                if (n.get("title", "") or "").strip()]
    except Exception:
        return []


def skills_index(extra=None, query=None):
    notas = []
    for _cat in _skills_categories():
        try:
            notas.extend(list(notes_mgr.get_notes(_cat) or []))
        except Exception:
            pass
    rows, _seen = [], set()
    for n_ in list(notas) + list(extra or []):
        t_ = (n_.get("title", "") or "").strip()
        if not t_ or t_ in _seen:
            continue
        _seen.add(t_)
        d = _skill_declaration(n_)[len(t_):].strip(" —-:")
        rows.append({"title": t_,
                      "line": f"{t_}" + (f" — {d[:_SKILL_DECL_PROSE]}" if d else "")})
    rows.sort(key=lambda f: f["line"])
    whole = "; ".join(f["line"] for f in rows)

    _tope = (CONFIG.getint("BROWSER", "skills_index_budget", fallback=6000)
             if CONFIG else 6000)
    if _tope <= 0 or len(whole) <= _tope:
        return whole
    _k = max(1, int(_tope * len(rows) / len(whole)))
    _sel = []
    if (query or "").strip():
        import hoplita_search as _hs
        _sel = [h["line"] for h in
                _hs.rank_by_words(query, rows, lambda f: f["line"], k=_k)]
    if not _sel:
        _sel = [f["line"] for f in rows[:_k]]
    return ("; ".join(_sel) + " "
            + _tr("inject.skills_index_partial",
                  shown=len(_sel), total=len(rows)))


_SKILL_VERIFY = re.compile(r"^\s*hoplita-verify:\s*(\S.*?)\s*$", re.M)


def _skill_verify(pinned_skills):
    for sk in (pinned_skills or []):
        m = _SKILL_VERIFY.search(sk.get("content", "") or "")
        if m:
            return m.group(1)
    return ""


def _injected_names(items, limit=6, width=64):
    out = []
    for it in items:
        one = " ".join(str(it).split())
        out.append(one[:width] + "…" if len(one) > width else one)
        if len(out) >= limit:
            out.append("…")
            break
    return " · ".join(out)


_PROJECT_MD_CAP = 3000
_JOURNAL_TAIL_CAP = 2500
_RULES_CAP = 4000
_USER_NOTE_CAP = 2000
_USER_NOTES_CAP = 6000


def _project_category(root):
    root = (root or "").strip().rstrip("/\\")
    if not root:
        return ""
    try:
        sql = _get_sql()
        if sql is not None:
            alias = sql.meta_get(f"code_name_for:{os.path.abspath(root)}")
            if alias:
                return str(alias)
    except Exception:
        pass
    main = _worktree_main_of(root)
    if main:
        return _project_category(main)
    return os.path.basename(root)


def _worktree_main_of(root):
    try:
        with open(os.path.join(root, ".git"), encoding="utf-8") as f:
            line = f.readline().strip()
    except (OSError, UnicodeDecodeError):
        return None
    if not line.startswith("gitdir:"):
        return None
    gd = os.path.normpath(os.path.join(root, line[7:].strip()))
    parts = gd.split(os.sep)
    if len(parts) >= 3 and parts[-3] == ".git" and parts[-2] == "worktrees":
        return os.sep.join(parts[:-3]) or None
    return None


def _project_notes(root):
    cat = _project_category(root)
    if not cat or notes_mgr is None:
        return "", []
    try:
        return cat, list(notes_mgr.get_notes(cat) or [])
    except Exception:
        return cat, []


def _project_resolve(path):
    raw = (path or "").strip()
    tp = _turn_project()
    if tp:
        tp_abs = os.path.abspath(os.path.expanduser(tp))
        if raw in ("", ".", "./"):
            return _project_category(tp_abs)
        rx = os.path.expanduser(raw)
        if os.path.isabs(rx):
            rx = os.path.abspath(rx)
            if rx == tp_abs or rx.startswith(tp_abs.rstrip(os.sep) + os.sep):
                return _project_category(tp_abs)
        else:
            try:
                if (not os.path.exists(os.path.join(tp_abs, rx))
                        and notes_mgr is not None
                        and raw in (notes_mgr.get_categories() or [])):
                    return raw
            except Exception:
                pass
            return _project_category(tp_abs)
    if not raw:
        return ""
    _rawx = os.path.expanduser(raw)
    if os.path.isabs(_rawx) and os.path.isdir(_rawx):
        return _project_category(os.path.abspath(_rawx))
    cat = _project_category(raw)
    try:
        if notes_mgr is not None and cat in (notes_mgr.get_categories() or []):
            return cat
    except Exception:
        pass
    return ""


def _project_memory_ensure(root):
    cat, notes = _project_notes(root)
    if not cat or notes_mgr is None:
        return False
    born = False
    if not notes:
        tool_add_note(cat, "rules", _tr("code.memory_tpl_rules"), _system=True)
        tool_add_note(cat, "spec", _tr("code.memory_tpl_spec"), _system=True)
        born = True
    else:
        _ns = _nc = 0
        try:
            _ns, _nc = _fold_legacy_notes(cat)
        except Exception as _e:
            print(f"[PROJECT] fold of legacy notes: {_e}", file=sys.stderr)
        if _project_note(cat, "spec") is None:
            tool_add_note(cat, "spec", _tr("code.memory_tpl_spec"), _system=True)
        if _ns or _nc:
            try:
                tool_project_journal(root, f"Memory brought to the four notes: "
                                           f"{_ns} spec note(s) folded into 'spec', "
                                           f"{_nc} change note(s) into 'future'.")
            except Exception:
                pass
    try:
        notes_mgr.set_realm(cat, "dev")
    except Exception:
        pass
    try:
        sql = _get_sql()
        if sql is not None and (root or "").strip():
            sql.meta_set(f"code_path:{cat}",
                         os.path.abspath(root.strip()))
    except Exception:
        pass
    if todo_mgr is not None:
        try:
            todo_mgr.add_project(cat)
        except Exception:
            pass
    return born


def _project_local_only(root):
    cat = _project_category(root)
    try:
        return bool(cat and notes_mgr is not None
                    and (notes_mgr.get_local_only() or {}).get(cat))
    except Exception:
        return False


def _turn_local_only(tab_local_only, code_project):
    return bool(tab_local_only) or _project_local_only(code_project)


def _engine_target_label(target):
    import hoplita_claude_engine as _ce
    eng, model = _ce.plan_target(target)
    if not eng:
        return None
    return "Claude Code" + (f" · {model}" if model else "")


def _subagent_engine(prompt, profile, model, ctx, terminal=False, project=None):
    import hoplita_claude_engine as _ce
    if getattr(ctx, "local_only", False):
        return ("[sub-agent error: this conversation is local-only, and Claude Code "
                "sends what it is given to Anthropic]")
    if not _ce.sdk_available():
        return "[sub-agent error: the Claude Code engine is not installed]"
    try:
        from hoplita_orchestrator import current_subtask_id
        _card = current_subtask_id()
    except Exception:
        _card = ""
    _blocked, allowed = _sub_agent_wall(ctx, set(_profile_tool_names(profile, terminal)))

    def emit(ev):
        et = ev.get("event")
        if et == "tool_call" and _card:
            ctx.emit({"event": "orch", "orch": {
                "type": "step", "id": _card, "tool": ev.get("tool", ""),
                "args": str(ev.get("args_preview") or "")[:120], "background": ""}})
        elif et == "tool_result" and _card:
            ctx.emit({"event": "orch", "orch": {
                "type": "step_done", "id": _card, "tool": ev.get("tool", ""),
                "duration_s": ev.get("duration_s") or 0,
                "ok": not str(ev.get("result_preview") or "").lstrip().startswith('{"error"')}})
        elif et == "intent" and _card:
            ctx.emit({"event": "orch", "orch": {
                "type": "intent", "id": _card,
                "items": [dict(it) for it in (ev.get("items") or []) if isinstance(it, dict)]}})
        elif et in ("llm_call", "thought", "tokens"):
            ctx.emit({"event": "orch", "orch": {"type": "tick", "id": _card or "claude"}})

    r = _ce.run_turn(prompt, emit, ctx.cancel,
                     cwd=(project or getattr(ctx, "code_project", "") or "").strip(),
                     door_blocked=lambda d: d not in allowed, model=model)
    if r.get("error") and not r.get("reply"):
        return f"[sub-agent error: Claude Code: {r['error']}]"
    return r.get("reply") or "[sub-agent error: Claude Code gave no answer]"


def _sub_agent_wall(ctx, names):
    tab = ctx.blocked
    lock = bool(getattr(ctx, "local_only", False))

    def is_blocked(n):
        return _is_off(n, tab) or (lock and n.startswith("fed_"))
    allowed = {n for n in names if not _is_off(n, tab)
               and not (lock and n.startswith("fed_"))}
    return is_blocked, allowed


_MEMORY_WRITE_TOOLS = frozenset(("add_note", "update_note", "add_task",
                                 "task_depends", "update_task_progress",
                                 "add_line", "update_line", "task_line",
                                 "project_journal", "project_write"))
_CODE_WRITE_TOOLS = frozenset(("code_apply_patch", "code_write_file",
                               "code_reject_hunk", "git_commit", "git_branch",
                               "run_command"))
_CODE_EDIT_TOOLS = frozenset(("code_apply_patch", "code_write_file",
                              "git_commit"))
_LIST_LINE = re.compile(r"^\s*(?:[-*•]|\d+[.)]|#{1,6}\s)\s*\S")


_TOUCH_SNAPSHOT_MAX = 3000
_TOUCHED_LISTED_MAX = 40


def _worktree_state(root):
    import hashlib
    top = _git_root(root)
    if not top:
        return None
    ok, head = _git(["rev-parse", "HEAD"], top)
    ok2, st = _git(["status", "--porcelain=v1", "-z", "--untracked-files=all"],
                   top, raw=True)
    if not ok2:
        return None
    files = {}
    for rec in [r for r in st.split("\0") if r][:_TOUCH_SNAPSHOT_MAX]:
        if len(rec) < 4 or rec[2] != " ":
            continue
        full = os.path.join(top, rec[3:])
        rel = os.path.relpath(full, root)
        if rel.startswith(".."):
            continue
        try:
            st_ = os.stat(full)
            if st_.st_size > 5_000_000:
                files[rel] = f"{st_.st_size}:{st_.st_mtime_ns}"
            else:
                with open(full, "rb") as f:
                    files[rel] = hashlib.sha1(f.read()).hexdigest()
        except Exception:
            files[rel] = None
    return (head if ok else ""), files


def _touched_since(root, before):
    if before is None:
        return set()
    now = _worktree_state(root)
    if now is None:
        return set()
    (h0, f0), (h1, f1) = before, now
    out = {p for p in set(f0) | set(f1) if f0.get(p, "-") != f1.get(p, "-")}
    if h0 and h1 and h0 != h1:
        top = _git_root(root)
        ok, names = _git(["diff", "--name-only", h0, h1], top)
        for n_ in (names.splitlines() if ok else []):
            rel = os.path.relpath(os.path.join(top, n_), root)
            if not rel.startswith(".."):
                out.add(rel)
    return out


def _trace_edit_paths(trace, root):
    out = set()
    for s in trace or []:
        if not isinstance(s, dict) or str(s.get("tool")) not in _CODE_EDIT_TOOLS:
            continue
        a = s.get("args")
        p = a.get("path") if isinstance(a, dict) else None
        if p and isinstance(p, str):
            full = os.path.abspath(os.path.join(root, os.path.expanduser(p))) \
                if root else p
            out.add(os.path.relpath(full, root) if root else p)
    return out


def _journal_written(trace):
    for s in trace or []:
        if not isinstance(s, dict):
            continue
        t = str(s.get("tool"))
        a = s.get("args") if isinstance(s.get("args"), dict) else {}
        if t == "project_journal" or (t == "project_write"
                                      and str(a.get("note", "")) == "journal"):
            return True
    return False


def _looks_like_steps(text):
    return sum(1 for l in (text or "").splitlines() if _LIST_LINE.match(l)) >= 3


def _fenced_share(text):
    text = text or ""
    if not text.strip() or "```" not in text:
        return 0.0
    inside, total, i = 0, len(text), 0
    parts = text.split("```")
    for k, part in enumerate(parts):
        if k % 2 == 1:
            inside += len(part) + 6
    return min(1.0, inside / max(1, total))


def _plan_gate_for(cat, root=None):
    if not cat:
        return None
    import fed_agent as _fa
    try:
        before = _worktree_state(root) if root else None
    except Exception:
        before = None
    _need = {"files": None}

    def _touched(trace):
        out = set()
        try:
            out |= _touched_since(root, before) if root else set()
        except Exception:
            pass
        out |= _trace_edit_paths(trace, root)
        return sorted(out)

    def gate(reply, trace):
        names = {str(s.get("tool")) for s in (trace or []) if isinstance(s, dict)}
        files = _touched(trace)
        if files:
            rows = ([] if names & {"update_task_progress", "delete_task", "add_task",
                                   "update_line", "task_line"}
                    else _project_open_task_rows(cat, cap=8))
            if not _journal_written(trace):
                _need["files"] = files
                listed = files[:_TOUCHED_LISTED_MAX]
                more = len(files) - len(listed)
                nudge = _tr("inject.journal_gate", cat=cat,
                            files="\n".join(f"- {f}" for f in listed)
                            + (f"\n- …and {more} more" if more > 0 else ""))
                if rows:
                    nudge += "\n\n" + _tr("inject.journal_gate_tasks",
                                          tasks="\n".join(rows))
                return nudge
            if rows:
                return _tr("inject.progress_gate", cat=cat,
                           token=_fa.PROGRESS_GATE_KEEP, tasks="\n".join(rows))
            return None
        if names & _MEMORY_WRITE_TOOLS:
            return None
        if names & _CODE_WRITE_TOOLS:
            return None
        if not _looks_like_steps(reply):
            return None
        if "\n@@ " in reply or "diff --git" in reply:
            return None
        if _fenced_share(reply) > 0.5:
            return None
        return _tr("inject.plan_gate", cat=cat, token=_fa.PLAN_GATE_KEEP)

    def settle(trace, request=""):
        files = _need["files"]
        if not files or _journal_written(trace):
            return None
        listed = files[:_TOUCHED_LISTED_MAX]
        more = len(files) - len(listed)
        entry = ("Files changed with no explanation from the model: "
                 + ", ".join(listed)
                 + (f" and {more} more" if more > 0 else "")
                 + ".\nRequest: " + " ".join((request or "").split())[:400])
        try:
            return tool_project_journal(root or cat, entry,
                                        title="unexplained change")
        except Exception:
            return None

    gate.settle = settle
    return gate

def _known_project_roots():
    out = {}
    sql = _get_sql()
    if sql is None or notes_mgr is None:
        return out
    try:
        for cat in (notes_mgr.get_categories() or []):
            p_ = sql.meta_get(f"code_path:{cat}")
            if p_:
                out[os.path.abspath(os.path.expanduser(str(p_))).rstrip(os.sep)] = cat
    except Exception:
        pass
    return out


_PATH_IN_TEXT = re.compile(r"(?:^|[\s'\"=(])((?:~|/)[^\s;&|'\"()<>]+)")


def _arg_paths(args):
    out = []

    def take(v, key=""):
        if isinstance(v, str):
            v_ = v.strip()
            if key in ("command", "cmd", "script", "code"):
                out.extend(m.group(1) for m in _PATH_IN_TEXT.finditer(v_))
            elif v_.startswith(("/", "~")) and "\n" not in v_ and len(v_) < 1024:
                out.append(v_)
        elif isinstance(v, (list, tuple)):
            for x in v[:20]:
                take(x, key)
        elif isinstance(v, dict):
            for k, x in list(v.items())[:30]:
                take(x, k)

    take(args if isinstance(args, dict) else {})
    return [os.path.abspath(os.path.expanduser(p_)) for p_ in out]


def _git_root_of(path):
    d = path if os.path.isdir(path) else os.path.dirname(path)
    while d and d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, ".git")):
            return d
        d = os.path.dirname(d)
    return ""


class _ProjectSense:

    def __init__(self, root, emit):
        self.root = (root or "").strip()
        self._emit = emit
        self._unknown = set()

    def __call__(self, name, args, result):
        if self.root:
            return ""
        known = None
        for p_ in _arg_paths(args):
            if known is None:
                known = _known_project_roots()
            hit = max((r for r in known
                       if p_ == r or p_.startswith(r + os.sep)),
                      key=len, default="")
            if hit:
                return self._adopt(hit, known[hit])
            g = _git_root_of(p_)
            if g and g not in self._unknown:
                self._unknown.add(g)
                self._emit({"event": "code_project_unknown", "path": g})
        return ""

    def _adopt(self, root, cat):
        self.root = root
        _TURN_SESSION.project = root
        self._emit({"event": "code_project", "path": root, "name": cat})
        parts = [f"\n\n[HOPLITA] This turn is working in the code project "
                 f"'{cat}' ({root}): from here on it is the turn's project."]
        try:
            parts.append(_code_project_note(root))
            _project_memory_ensure(root)
        except Exception:
            pass
        try:
            pm, _st = _project_memory_block(root)
            if pm:
                parts.append(pm)
        except Exception:
            pass
        try:
            rows = _project_open_task_rows(cat)
            if rows:
                parts.append("── the board: open tasks ──\n" + "\n".join(rows))
        except Exception:
            pass
        return "\n\n".join(p_ for p_ in parts if p_)


class _SensedGate:

    def __init__(self, sense):
        self._sense = sense
        self._for = None
        self._gate = None

    def _current(self):
        r = self._sense.root
        if not r:
            return None
        if r != self._for:
            self._for, self._gate = r, _plan_gate_for(_project_category(r), r)
        return self._gate

    def __call__(self, reply, trace):
        g = self._current()
        return g(reply, trace) if g else None

    def settle(self, *a, **k):
        s = getattr(self._current(), "settle", None)
        return s(*a, **k) if callable(s) else None



def _local_only_toolset():
    return {k for k in _allowed_tools() if not k.startswith("fed_")}


def _project_skills(root):
    _, notes = _project_notes(root)
    out = []
    for n_ in notes:
        t_ = (n_.get("title", "") or "").strip()
        if not t_.lower().startswith("skill:"):
            continue
        body = (n_.get("content") or "").strip()
        if not body:
            continue
        out.append({"title": t_.split(":", 1)[1].strip() or t_,
                    "content": body[:8000]})
        if len(out) >= 20:
            break
    return out


def _project_note_is_virgin(text):
    t_ = (text or "").strip()
    if not t_:
        return True
    fields = []
    for line in t_.splitlines():
        line = line.strip()
        if line.startswith("-") and ":" in line:
            fields.append(line.partition(":")[2].strip())
    if len(fields) < 2:
        return False
    return not any(fields)


def _project_memory_block(root):
    cat, notes = _project_notes(root)
    stats = {"blocks": 0, "pending": 0, "sections": {}}
    if not cat or not notes:
        return "", stats

    def _one(title):
        for n_ in notes:
            if (n_.get("title", "") or "").strip().lower() == title:
                return (n_.get("content") or "").strip()
        return ""

    parts = []
    rules = _one("rules")
    if rules:
        if len(rules) > _RULES_CAP:
            rules = (rules[:_RULES_CAP]
                     + "\n…(cut)\nWARNING: the 'rules' note exceeds the "
                       "budget and arrived cut. Ask the user to shorten it: "
                       "a rule not shown is not held.")
        parts.append("── 'rules' — STANDING ORDERS from the user for this "
                     "project. They override your defaults; when one applies, "
                     "obey it without being reminded ──\n" + rules)
        stats["sections"]["rules"] = parts[-1]
    spec = _one("spec")
    if spec:
        if _project_note_is_virgin(spec):
            parts.append(
                "── 'spec' — STILL THE EMPTY TEMPLATE ──\n"
                "Nobody has written what this project is. BEFORE (or alongside) "
                "whatever this turn asks, look at the repo (code_index, git_log, "
                "the README; distill any agent-instructions file it has) and "
                f"write the truth in short lines: project_write('{root}', "
                "note='spec', text=<what it is / how it builds / how it is "
                "tested / status>, replace=true). Tell the user you are doing it. "
                "And whenever the user tells you how this system works or "
                "corrects you about it, write that line to 'spec' in the same "
                "turn (project_write('.', note='spec', text=<the truth>)) — "
                "not add_fact: this spec is what you will still know after the "
                "conversation is compacted.")
            stats["virgin"] = True
            stats["sections"]["spec"] = parts[-1]
        else:
            _legacy = ""
            if "## Folded from the old design" in spec:
                live, _, rest = spec.partition("## Folded from the old design")
                spec = live.rstrip()
                _legacy = (f"\n…plus {rest.count(chr(10) + '### ')} section(s) folded "
                           f"from the old design (read_note(category='{cat}', "
                           f"title='spec') for them; search_notes finds inside).")
            if len(spec) > _PROJECT_MD_CAP:
                spec = (spec[:_PROJECT_MD_CAP]
                        + "\n…(truncated — read_note for the rest; and the spec "
                          "is too long: rewrite it shorter with project_write "
                          "replace=true)")
            spec += _legacy
            parts.append("── 'spec' — the CURRENT TRUTH: what this is and how "
                         "it must behave, in short annotations. Read before "
                         "changing behaviour; when a change alters a truth, "
                         "fix the line. Whenever the user tells you how this "
                         "system works or corrects you about it, write that "
                         "line here in the same turn (project_write('.', "
                         "note='spec', text=<the truth>)) — not add_fact: this "
                         "is what you still know after a compaction ──\n" + spec)
            stats["sections"]["spec"] = parts[-1]
    fut = _one("future")
    if fut and not _project_note_is_virgin(fut):
        stats["pending"] = len(re.findall(r"^\s*(?:[-*]|\d+[.)]|##)\s*\S", fut, re.M))
        if len(fut) > _FUTURE_CAP:
            fut = fut[:_FUTURE_CAP] + "\n…(truncated — read_note for the rest)"
        parts.append("── 'future' — an older list of pending lines. Nothing new "
                     "is written here: what is newly pending is a line of work "
                     "on the board (add_line). When one of these is done, close "
                     "it: project_write(note='future', text=<its line>, "
                     "done=true) takes it into the journal, dated ──\n" + fut)
        stats["sections"]["future"] = parts[-1]
    jr = _one("journal")
    if jr:
        if len(jr) > _JOURNAL_TAIL_CAP:
            cut = jr[-_JOURNAL_TAIL_CAP:]
            j = cut.find("\n## ")
            jr = ("…(older entries trimmed — read_note for the past)\n"
                  + (cut[j + 1:] if j >= 0 else cut))
        parts.append("── 'journal' — what HAPPENED, dated, latest at the end; "
                     "project_journal adds an entry, nothing here is rewritten; "
                     "what it says about a file or a topic, older entries "
                     "included: project_journal_search ──\n"
                     + jr)
        stats["sections"]["journal"] = parts[-1]
    mine, room = [], _USER_NOTES_CAP
    for n_ in notes:
        t_ = (n_.get("title", "") or "").strip()
        tl = t_.lower()
        if not t_ or tl in PROJECT_NOTES or tl.startswith("skill:"):
            continue
        body = (n_.get("content") or "").strip()
        head_ = f"### {t_} (note_id {n_.get('id')})"
        if room <= 0:
            mine.append(f"{head_}\n…(not shown: read_note(category='{cat}', title='{t_}'))")
            continue
        cap = min(_USER_NOTE_CAP, room)
        if len(body) > cap:
            body = body[:cap] + f"\n…(cut — read_note(category='{cat}', title='{t_}') for the rest)"
        room -= len(body)
        mine.append(f"{head_}\n{body or '(empty)'}")
    if mine:
        parts.append("── the user's own notes in this folder — written by the "
                     "person, not by you. Read them as from the user: one may "
                     "ask for something to be done. You may edit them "
                     "(update_note, same title) or delete them (delete_note) when "
                     "the user asks or the note says so; you do not create others ──\n" + "\n\n".join(mine))
        stats["sections"]["user_notes"] = parts[-1]
    if not parts:
        return "", stats
    stats["blocks"] = len(parts)
    head = (
        f"[PROJECT MEMORY] Folder '{cat}' is this project's memory across "
        "sessions and faces (a shared folder shares it). You write FOUR notes "
        "and nothing else: rules (the user's, read only), spec (settled truths, "
        "short lines — project_write note='spec'; what the user tells you about "
        "how the system works, or corrects you on, goes there in that turn: "
        "it is what you still know once the conversation is compacted), "
        "future (an older list of pending lines, only closed now — done=true), "
        "journal (what HAPPENED — project_journal). Any other note there is the "
        "user's own. What is planned or pending lives on the board, as lines "
        "of work with their tasks (add_line, add_task with line).")
    return head + "\n\n" + "\n\n".join(parts), stats


_OPEN_TASK_ROWS_CAP = 15


def _project_open_task_rows(cat, cap=_OPEN_TASK_ROWS_CAP):
    if not cat or todo_mgr is None:
        return []
    try:
        tasks = list(todo_mgr.get_tasks(cat) or [])
    except Exception:
        return []
    by_uuid = {tk.get("uuid"): tk for tk in tasks if tk.get("uuid")}
    rows = []
    for tk in tasks:
        title = (tk.get("title") or "").strip()
        if not title or title.lower().startswith("change:"):
            continue
        prog = int(tk.get("progress") or 0)
        if prog >= 100:
            continue
        deps = [d for d in (tk.get("deps") or []) if d in by_uuid]
        blocked = [by_uuid[d] for d in deps
                   if int(by_uuid[d].get("progress") or 0) < 100]
        state = (f"BLOCKED by {', '.join((b.get('title') or '')[:40] for b in blocked[:3])}"
                 if blocked else "READY")
        ln = todo_mgr.get_line(tk.get("line")) if tk.get("line") else None
        where = (f" · line: {(ln.get('title') or '')[:50]} [{ln.get('state')}]"
                 if ln else " · loose")
        rows.append(f"- {title[:90]} — {prog}% · {state}{where}")
    if len(rows) > cap:
        more = len(rows) - cap
        rows = rows[:cap] + [f"…and {more} more (get_todo_context lists them all)"]
    return rows


def _code_project_note(path):
    if not (path or "").strip():
        return ""
    cat = ""
    try:
        cat = _project_category(path) or ""
    except Exception:
        pass
    memo = ""
    if cat:
        memo = (
            f"\nITS MEMORY IS YOURS TO WRITE — folder and task project are both "
            f"'{cat}'. FOUR notes, no others (add_note refuses anything else):\n"
            f"- 'rules': the user's standing orders. Read them; never write them.\n"
            f"- 'spec': what this project IS and how it must behave, in short "
            f"annotations — project_write(note='spec', text=<one truth, one "
            f"breath>). When a change alters a truth, fix that line (replace=true "
            f"rewrites the whole spec shorter). Never an essay: the how and why "
            f"go to the journal.\n"
            f"- 'future': an older list of pending lines, if the project has "
            f"one. When one of them is done, close it: project_write("
            f"note='future', text=<the line>, done=true) — it lands in the "
            f"journal. What is newly pending is a line of work on the board, "
            f"not a line here.\n"
            f"- 'journal': what HAPPENED — project_journal(entry=<for each "
            f"file touched, named by its path: what was wrong or missing, what "
            f"changed, why>), dated by the tool, never rewritten. Every turn "
            f"that changes files writes one. BEFORE proposing or making a fix, "
            f"a change or a next step, look at what it says about those files "
            f"and that topic: project_journal_search(path, query=<file or "
            f"topic>) — what was already tried, fixed or decided there.\n"
            f"THE PLAN IS ON THE BOARD, AS LINES OF WORK — a kanban of lines by "
            f"state: future, planned, doing, review, done. A line is a theme "
            f"with a one-sentence goal and its own tasks. What the user asked "
            f"for or agreed to: add_line(title, goal, project='{cat}', "
            f"state='planned') and one task per step: add_task(line=<its "
            f"title>, project='{cat}'); order between them → task_depends "
            f"(the board shows BLOCKED or READY). "
            f"What they decided to do later: a line in 'future'. An idea of "
            f"yours or an option you offered is said, not filed. As the work "
            f"goes: update_line state='doing' when it starts, 'review' when it "
            f"is built, 'done' once checked (it builds, its tests pass); each "
            f"task update_task_progress, 100 when done. Being worked at once: "
            f"at most {_OPEN_TASKS_CAP} open tasks loose or in a doing/review "
            f"line (add_task refuses beyond); a planned line is as long as its "
            f"plan. At the end of EVERY turn look at the board: what is done is "
            f"marked, what is no longer wanted is deleted.\n"
            f"A fact about THE PROJECT (machines, versions, paths) goes to 'spec' "
            f"or the journal — NEVER add_fact: that is the person's memory, in "
            f"every conversation.\n"
            f"To SHOW the user a change (a review, a design walk-through) write a "
            f"whiteboard (wb_get_instructions): it reads these notes, holds no "
            f"specs or tasks of its own, and journals itself when finished.\n"
            f"ENGINEERING JUDGMENT, not bookkeeping: few words, few tasks, and "
            f"read the project's 'rules' first — if they ask for confirmation "
            f"before creating, ask and wait.\n"
            f"PLAN vs DO: an order («do X», «fix Y») is done now, in one go, no "
            f"tasks — Never turn an order into a plan. Asked to PLAN («let us "
            f"think about…», an architecture, a change of scale): write it into "
            f"'future' BEFORE you answer, then a short reply that says so. The "
            f"board draws the graph — no canvas, no HTML, no ASCII boxes.")
    try:
        import fed_agent as _fa
        _cap = int(_fa.line_cap(_fa.last_window()))
    except Exception:
        _cap = 8000
    return (f"[CODE MODE] Project open: {path} — the default path for the "
            f"code_* and git_* tools; ask only if the user names another.\n"
            f"- One tool result carries up to about {_cap} characters this "
            f"turn; past that it is cut on a whole line and says which lines "
            f"these are. code_search and code_symbols say which function "
            f"holds each hit, its span and the code_read_range that fits: "
            f"read a function WHOLE by its span, never a window of N lines "
            f"around a hit, and when a hit says the function could not be "
            f"told, read around it before concluding anything.\n"
            f"- A tree bigger than your window is read by PLACING the question, "
            f"not by reading on: first whether the thing exists and where it "
            f"lives (the spec, code_index, code_symbols on its names), then the "
            f"functions that hold it, then who calls them (code_references). "
            f"Search identifiers, not words. A search answers with exact totals "
            f"and where the hits are (by_dir): use that to decide where NOT to "
            f"go, and page on (`next`) only inside a scope you narrowed, or when "
            f"the task is to see every hit. Keep the tally as you go, in your "
            f"intent list within the turn and in the project's 'change' note "
            f"across turns: what you confirmed is not re-read.\n"
            f"- Edit with code_apply_patch (validated, undoable with code_undo), "
            f"not shell redirection. Before a substantial change, git_branch; "
            f"commit there; when the work is done and verified, git_merge it "
            f"into main — the trunk is the user's, and that is how work "
            f"reaches it.\n"
            f"- Shared project: a peer's commits wait in QUARANTINE, never on "
            f"the user's branch. fed_code_incoming lists them, fed_code_take "
            f"integrates when the user says so, fed_code_push sends theirs, "
            f"fed_code_state reports. Never raw git over refs/hoplita.\n"
            f"- What the project IS: its 'spec' above IS the GPS — "
            f"answer from it first. Only what it lacks, or looks stale against "
            f"the code, gets the SURVEY: README/*.md, the dependency manifest, "
            f"the entry point, outlines of the biggest sources (code_index "
            f"lists by size). Never from memory of OTHER projects, never ask "
            f"which file.\n"
            f"- Before adding: read the code that CONSUMES it — its accepted "
            f"values are the constraints. Re-read LIQUID data (versions, sizes, "
            f"counts) before stating or editing them; when the spec lies, "
            f"fix the line (project_write note='spec')."
            + memo)

def prepare_turn_messages(messages, pinned_skills=None, emit=None,
                          code_project="", local_only=False):
    _given = []
    emit = emit or (lambda ev: None)

    def note(key, **args):
        full = args.pop("_full", None)
        ev = {"event": "prep", "note": {"key": key, "args": args}}
        if full:
            ev["note"]["full"] = list(full)
        emit(ev)

    query = ""
    for m in reversed(messages or []):
        if m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, str):
                query = c
            elif isinstance(c, list):
                query = " ".join(p.get("text", "") for p in c
                                 if isinstance(p, dict) and p.get("type") == "text")
            break

    out = list(messages or [])

    if out and out[0].get("role") != "system":
        out.insert(0, {"role": "system", "content": ""})
    out = _inject_block(out, _tr("inject.order"), stable=True)
    if _unavailable_tools() & set(_PICTURE_TOOLS):
        out = _inject_block(out, _tr("inject.no_pictures"), stable=True)

    _skey = _snapshot_key()
    _snap = _MEM_SNAPSHOTS.get(_skey) if _skey else None
    _new_snap = {} if (_skey and _snap is None) else None


    skills = [dict(s) for s in (pinned_skills or []) if s.get("content")]
    pinned_titles = {s.get("title", "") for s in skills}
    _pskills = _project_skills(code_project)
    _ask_skill = CONFIG is None or CONFIG.getboolean("SKILLS", "ask_which", fallback=True)
    _ask_less = not CONFIG or CONFIG.getboolean("LESSONS", "inject_on_chat", fallback=True)
    if _ask_skill or _ask_less:
        try:
            _chosen, _picked_less = pick_for_turn(query, messages, extra=_pskills,
                                                  skill=_ask_skill, lessons=_ask_less)
        except Exception as _e:
            print(f"[SKILLS] could not pick: {_e}", file=sys.stderr)
            _chosen, _picked_less = None, []
        if _chosen and _chosen["title"] not in pinned_titles:
            skills.append(_chosen)
        for _blk in _picked_blocks(_picked_less):
            out = _inject_block(out, _blk, stable=False)
            _given.append(_blk)
        if _picked_less:
            note("msg.lessons_injected", n=len(_picked_less),
                 _full=[l.get("text", "") for l in _picked_less])
    _idx = skills_index(_pskills, query=query)
    if _idx:
        out = _inject_block(out, _tr("inject.skills_index", titles=_idx))
    if skills:
        block = "\n".join([_tr("inject.skills_header")] +
                          [f"\n### {s.get('title','')}"
                           f"{' 📌' if s.get('title') in pinned_titles else ''}\n"
                           f"{s.get('content','')}" for s in skills])
        out = _inject_block(out, block, stable=not any(
            s.get("title") not in pinned_titles for s in skills))
        note("msg.skills_injected",
             what=_injected_names(
                 s.get("title", "?") + (" 📌" if s.get("title") in pinned_titles
                                        else " " + _tr("msg.skill_chosen_mark"))
                 for s in skills),
             _full=[s.get("title", "?") for s in skills],
             pinned=len(pinned_titles),
             auto=len(skills) - len(pinned_titles))

    if _snap is not None and "facts" in _snap:
        cat, inside, outside_n = _snap["facts"]
    else:
        try:
            cat, inside, outside_n = facts_catalogue()
        except Exception:
            cat, inside, outside_n = "", 0, 0
        if _new_snap is not None:
            _new_snap["facts"] = (cat, inside, outside_n)
            _new_snap["facts_ts"] = datetime.now().isoformat()
    if cat:
        head = _tr("inject.facts_header")
        if outside_n:
            head += "\n" + _tr("inject.facts_truncated", n=outside_n)
        out = _inject_block(out, head + "\n" + cat, stable=bool(_skey))
        _given.append(head + "\n" + cat)
        _live_n = len(_live_facts())
        note("msg.facts_all" if not outside_n else "msg.facts_all_cut",
             n=inside, outside_n=outside_n, live=_live_n,
             rest=max(0, _live_n - inside - outside_n),
             _full=[l.strip(" •") for l in cat.split("\n")])
    try:
        _shown = set(re.findall(r"• \[([^\]]+)\]", cat or ""))
        _since = ((_snap or {}).get("facts_ts") or (_new_snap or {}).get("facts_ts") or "") if _skey else ""
        _rel = facts_relevant(query, _shown, since=_since)
        if _rel:
            _rb = _tr("inject.facts_relevant") + "\n" + "\n".join(_rel)
            out = _inject_block(out, _rb, stable=False)
            _given.append(_rb)
    except Exception as _e:
        print(f"[FACTS] relevant block: {_e}", file=sys.stderr)

    try:
        _ids_now = set(_turn_conv_ids())
        _spills = [n_ for n_ in (notes_mgr.get_notes(WORKING_MEMORY) or [])
                   if _ids_now and (_wm_sessions_of(n_) or set()) & _ids_now]
    except Exception:
        _spills = []
    if _spills:
        _sp_lines = [f"  • '{n_.get('title', '?')}' — {len(_wm_body(n_))} chars"
                     for n_ in _spills[-8:][::-1]]
        _sp_block = _tr("inject.spill_index") + "\n" + "\n".join(_sp_lines)
        out = _inject_block(out, _sp_block, stable=False)
        _given.append(_sp_block)
        note("msg.spill_index", n=len(_spills))

    out = _prepend_system(out, _tr("prompts.language_directive"))

    out = _prepend_system(out, _tr("prompts.no_false_claims"))
    out = _prepend_system(out, _tr("prompts.background"))

    out = _prepend_system(out, _tr("prompts.identity"))
    out = _inject_block(out, _tr("prompts.today",
                                 date=datetime.now().strftime("%Y-%m-%d")),
                        stable=False)
    out = _inject_block(out, _tr("prompts.machine", **_machine_facts()), stable=False)

    pool = _model_pool()
    if pool:
        lines = [_tr("chat.pool_note_header")]
        for name, m in pool.items():
            prof = m.get("profile") or _tr("planner.pool_no_profile")
            mid = f" [{m.get('model')}]" if m.get("model") else ""
            off = "" if m.get("council", True) else " " + _tr("chat.pool_no_council")
            lines.append(f'  - "{name}"{mid}: {prof}{off}')
        lines.append(_tr("chat.pool_note_rule"))
        out = _inject_block(out, "\n".join(lines))

    _cp = _code_project_note(code_project)
    if _cp:
        out = _inject_block(out, _cp)
        note("msg.code_project_injected", path=code_project)
        if _project_memory_ensure(code_project):
            note("msg.project_born", name=_project_category(code_project))
        _pm_changed = ""
        if _snap is not None and "pm" in _snap:
            _pm, _pmstats = _snap["pm"]
            try:
                _now_pm, _now_stats = _project_memory_block(code_project)
                _then = (_pmstats or {}).get("sections") or {}
                _now = (_now_stats or {}).get("sections") or {}
                _diff = [_now[k] for k in ("rules", "spec", "future", "journal", "user_notes")
                         if _now.get(k) and _now.get(k) != _then.get(k)]
                _gone = [k for k in _then if k not in _now]
                if _diff or _gone:
                    _pm_changed = "\n\n".join(
                        [_tr("inject.project_changed")] + _diff
                        + [f"── '{k}' — now empty or removed ──" for k in _gone])
            except Exception as _e:
                print(f"[PROJECT] could not compare the project memory: {_e}", file=sys.stderr)
        else:
            _pm, _pmstats = _project_memory_block(code_project)
            if _new_snap is not None:
                _new_snap["pm"] = (_pm, _pmstats)
        if _pm:
            out = _inject_block(out, _pm, stable=bool(_skey))
            _given.append(_pm)
            note("msg.project_memory",
                 blocks=_pmstats.get("blocks", 0),
                 changes=_pmstats.get("changes", 0), skills=len(_pskills))
        if _pm_changed:
            out = _inject_block(out, _pm_changed, stable=False)
            _given.append(_pm_changed)
        _board_rows = _project_open_task_rows(_project_category(code_project))
        if _board_rows:
            out = _inject_block(
                out, "[PROJECT BOARD] open tasks of this project — move each "
                     "one THE MOMENT it lands: update_task_progress('<title>', "
                     "100); partial work is not done\n" + "\n".join(_board_rows),
                stable=False)
        if _turn_local_only(local_only, code_project):
            _by_project = _project_local_only(code_project)
            out = _inject_block(out, (
                ("[LOCAL-ONLY PROJECT] This project is marked local-only: "
                 if _by_project else
                 "[LOCAL-ONLY CONVERSATION] This conversation is locked to "
                 "this machine: ")
                + "federation tools are not available this turn, and nothing "
                "of this work (its folder, its sessions) rides the device "
                "snapshot. Do not try to send, share or publish any of it; "
                "everything local — memory, search, journal, changes — works "
                "as always."))
            note("msg.project_local_only" if _by_project
                 else "msg.tab_local_only")

    meta = {"given": "\n\n".join(_given)}
    verify = _skill_verify(pinned_skills)
    if verify:
        meta["verify"] = verify
        note("verify.from_skill", cmd=verify)
    if _new_snap is not None:
        _MEM_SNAPSHOTS[_skey] = _new_snap
    _lu = next((i for i in range(len(out) - 1, -1, -1)
                if out[i].get("role") == "user"), -1)
    _lu0 = next((i for i in range(len(messages) - 1, -1, -1)
                 if messages[i].get("role") == "user"), -1)
    if _lu >= 0 and _lu0 >= 0 and out[_lu].get("content") != messages[_lu0].get("content"):
        meta["last_user_sent"] = out[_lu].get("content")
    return out, meta


def _last_user_said(messages):
    import fed_agent
    users = [m.get("content") for m in (messages or [])
             if m.get("role") == "user" and isinstance(m.get("content"), str)]
    for c in reversed(users):
        said = fed_agent.user_said({"role": "user", "content": c})
        if said:
            return said
    return users[-1] if users else ""


def route_turn_model(user_query, emit=None, local_only=False):
    emit = emit or (lambda ev: None)
    pool = _model_pool()
    if not pool or not user_query:
        return None
    if CONFIG and not CONFIG.getboolean("CHAT", "auto_route_models", fallback=True):
        return None

    def note(key, **args):
        emit({"event": "prep", "note": {"key": key, "args": args}})

    import fed_tools as _fed_tools
    for _n, _m in list(pool.items()):
        if _m.get("via"):
            if local_only:
                note("router.local_only", name=_n)
                pool.pop(_n)
            elif not _fed_tools.contact_online(_m["via"]):
                note("router.owner_offline", name=_n, handle=_m["via"])
                pool.pop(_n)
            continue
        if _server_says_no_tools(_m.get("base_url") or "", _m.get("api_key") or "",
                                 _m.get("model") or ""):
            note("router.no_tools", name=_n)
            pool.pop(_n)
    if not pool:
        return None
    note("router.evaluating", models=", ".join(pool))
    options = "\n".join(
        f'  - "{n}"{" [" + m.get("model") + "]" if m.get("model") else ""}: '
        f'{m.get("profile") or _tr("planner.pool_no_profile")}'
        for n, m in pool.items())
    try:
        raw = _llm_chat_with_tools(
            [{"role": "system", "content": _tr("router.system", options=options)},
             {"role": "user", "content": user_query[:500]}], None,
            temperature=0.0)
        answer = _strip_think((raw.get("message") or {}).get("content", "") or "").lower()
    except Exception as e:
        note("router.error", e=str(e))
        return None
    note("router.decided", ans=answer[:40])
    for name in pool:
        if name.lower() in answer:
            note("router.routed", name=name)
            m = pool[name]
            return m["base_url"], m["api_key"], m["model"]
    return None



TOOL_PROFILES = {
    "full":    None,
    "none":    set(),
    "browse":  {"browse_web", "scrape_url", "screenshot_web", "search_web",
                "alert", "delete_current_cron_job", "disable_current_cron_job",
                "get_credential", "search_notes", "search_rag"},
    "read":    {"search_web", "scrape_url", "search_notes", "search_rag",
                "search_experience", "search_facts", "list_dir", "read_file",
                "alert", "code_index", "code_read_smart", "code_read_range",
                "code_search", "code_deps", "code_references", "code_lint"},
    "monitor": {"browse_web", "scrape_url", "search_web", "alert",
                "delete_current_cron_job", "disable_current_cron_job"},
}
TOOL_PROFILES["browse_read"] = TOOL_PROFILES["browse"] | TOOL_PROFILES["read"]

_SUBAGENT_BANNED_TOOLS = {"plan_and_orchestrate", "call_council"}

_ALWAYS_IN_PROFILE = {"intent"}

_BACKGROUND_IN_PROFILE = {"background_run", "background_watch",
                          "background_stop", "background_list"}

_RETRIEVAL_IN_PROFILE = {"search_conversation", "search_working_memory"}

_SHELF_IN_PROFILE = {"load_tools", "use_tool"}

_PROJECT_TOOLS = {"get_todo_context", "list_todo_projects", "add_task",
                  "update_task_progress", "task_depends",
                  "add_line", "update_line", "delete_line", "task_line"}

_SUBAGENT_SHARED_SURFACE_TOOLS = {"render_html", "dashboard_render",
                                  "canvas_eval"}


def _profile_tool_names(profile, terminal=False, may_orchestrate=False):
    allowed = TOOL_PROFILES.get(profile, None)
    _all = set(_allowed_tools())
    names = _all if allowed is None else set(allowed)
    if may_orchestrate:
        names |= (_SUBAGENT_BANNED_TOOLS & _all)
    else:
        names -= _SUBAGENT_BANNED_TOOLS
    if not terminal:
        names -= _SUBAGENT_SHARED_SURFACE_TOOLS
    names |= (_ALWAYS_IN_PROFILE & _all)
    if names - _ALWAYS_IN_PROFILE:
        names |= ((_BACKGROUND_IN_PROFILE | _RETRIEVAL_IN_PROFILE
                   | _SHELF_IN_PROFILE) & _all)
    return names


def _pack_tool_names(pack, terminal=True, may_orchestrate=False):
    from hoplita_orchestrator import capabilities_to_profile
    chosen = [x for x in (pack.get("tools") or []) if x]
    if chosen:
        names = set(chosen) & set(_allowed_tools())
        names -= _SUBAGENT_BANNED_TOOLS
        if not terminal:
            names -= _SUBAGENT_SHARED_SURFACE_TOOLS
        names |= (_ALWAYS_IN_PROFILE & set(_allowed_tools()))
        return names
    names = _profile_tool_names(
        capabilities_to_profile(pack.get("capabilities") or []),
        terminal=terminal, may_orchestrate=may_orchestrate)
    if pack.get("projects"):
        names |= (_PROJECT_TOOLS & set(_allowed_tools()))
    return names


def model_section(cfg, name):
    import hoplita_llmcfg
    return hoplita_llmcfg.model_section(cfg, name)


def _model_pool():
    import hoplita_llmcfg
    pool = {}
    if not CONFIG or not CONFIG.has_section("MODELS"):
        return pool
    for name, active in CONFIG.items("MODELS"):
        if str(active).strip().lower() not in ("1", "true", "yes", "on"):
            continue
        sec = model_section(CONFIG, name)
        if not sec:
            continue
        base_url, api_key, model = _resolve_endpoint(sec)
        pool[name] = {"base_url": base_url, "api_key": api_key, "model": model,
                      "profile": CONFIG.get(sec, "profile", fallback="").strip(),
                      "council": _sits_on_council(CONFIG, sec),
                      "via": hoplita_llmcfg.lent_from(CONFIG, sec)}
    return pool


def _sits_on_council(cfg, sec):
    return (cfg.get(sec, "council", fallback="") or "").strip().lower() \
        not in ("false", "0", "no", "off")


def _council_pool():
    return {n: m for n, m in _model_pool().items() if m.get("council", True)}


class OrchestrationCtx:

    def __init__(self, emit=None, cancel=None, delegate=None, delegate_names=(),
                 endpoint=None, ack_mode="", unattended=False, turn_id="",
                 code_project="", blocked=(), local_only=False, remote=False):
        self.emit = emit or (lambda ev: None)
        self.remote = bool(remote)
        self.local_only = _turn_local_only(local_only, code_project)
        self.blocked = frozenset(str(n) for n in (blocked or ()) if n)
        self.cancel = cancel or (lambda: False)
        self.delegate = delegate
        self.delegate_names = tuple(delegate_names or ())
        self.endpoint = endpoint or {}
        self.code_project = (code_project or "").strip()
        self.ack_mode = (ack_mode or "").strip().lower()
        self.unattended = bool(unattended)
        self.turn_id = turn_id or ""
        self.plan_denied = False
        self.plan_solo = False

    @property
    def can_paint(self):
        return self.delegate is not None


_ORCH = threading.local()


def _current_turn_cancel():
    ctx = getattr(_ORCH, "ctx", None)
    return getattr(ctx, "cancel", None)


fed_tools.TURN_STOP_PROBE = _current_turn_cancel


def _current_turn_emitter():
    ctx = getattr(_ORCH, "ctx", None)
    return getattr(ctx, "emit", None)


fed_tools.TURN_EMITTER = _current_turn_emitter


@_contextlib.contextmanager
def _orchestration_ctx(ctx):
    prev = getattr(_ORCH, "ctx", None)
    _ORCH.ctx = ctx
    try:
        yield ctx
    finally:
        _ORCH.ctx = prev


@_contextlib.contextmanager
def _plan_subtask(ctx):
    prev = getattr(_ORCH, "in_plan", False)
    _ORCH.in_plan = True
    try:
        with _orchestration_ctx(ctx):
            yield ctx
    finally:
        _ORCH.in_plan = prev


def _orch_base_endpoint(ctx):
    ep = ctx.endpoint or {}
    if ep.get("base_url") and ep.get("model"):
        return ep["base_url"], ep.get("api_key", ""), ep["model"]
    return _resolve_endpoint("API")


def _others_credited(messages, endpoint):
    try:
        import hoplita_council
        ep = endpoint or {}
        if ep.get("base_url") and ep.get("model"):
            _bu, _bm = ep["base_url"], ep["model"]
        else:
            _bu, _, _bm = _resolve_endpoint("API")
        return hoplita_council.credit(messages, set(_model_pool()),
                                      str(_pool_label_of(_bu, _bm) or ""))
    except Exception as e:
        print(f"[COUNCIL] replies of other models left as they are: {e}", file=sys.stderr)
        return messages


def _pool_alias(name):
    n = str(name or "").strip()
    if n.lower() in ("", "base", "default"):
        return ""
    pool = _model_pool()
    if n in pool:
        return n
    low = n.lower()
    for alias, m in pool.items():
        if alias.lower() == low or str(m.get("model") or "").lower() == low:
            return alias
    return None


def _pool_label_of(base_url, model):
    for alias, m in _model_pool().items():
        if (str(m.get("model") or "") == str(model or "")
                and str(m.get("base_url") or "").rstrip("/") == str(base_url or "").rstrip("/")):
            return alias
    return model


def _orch_model_endpoint(alias, ctx):
    alias = _pool_alias(alias)
    if alias:
        m = _model_pool()[alias]
        return m["base_url"], m["api_key"], m["model"]
    return _orch_base_endpoint(ctx)


def _orch_role_endpoint(role, ctx):
    alias = (CONFIG.get("CHAT", f"{role}_model", fallback="").strip()
             if CONFIG else "")
    if alias and alias not in ("base", "default") and alias not in _model_pool():
        print(f"[ORCH] '{alias}' is not in the pool; {role} uses the base")
    return _orch_model_endpoint(alias, ctx)


def _orch_local_children():
    out = []
    for p in hoplita_children.load_all():
        role = " ".join((p.get("role") or "").split())[:220]
        scope = []
        if p.get("notes_folders"):
            scope.append("notes: " + ", ".join(p["notes_folders"][:4]))
        if p.get("projects"):
            scope.append("projects: " + ", ".join(p["projects"][:4]))
        tail = f" [{'; '.join(scope)}]" if scope else ""
        out.append(f"child:{p['name']}" + (f" — {role}" if role else "") + tail)
    return out


def _orch_remote_targets():
    names = []
    try:
        for ch in (fed_tools.tool_fed_list_children() or {}).get("children", []):
            h = ch.get("handle") if isinstance(ch, dict) else str(ch)
            if h and f"child:{h}" not in names:
                names.append(f"child:{h}")
    except Exception:
        pass
    try:
        for c in (fed_tools.tool_fed_list_contacts() or {}).get("contacts", []):
            if not isinstance(c, dict):
                c = {"handle": str(c)}
            if c.get("local"):
                continue
            h = c.get("handle")
            if h and f"child:{h}" not in names:
                names.append(f"friend:{h}")
    except Exception:
        pass
    return names


def _orch_planner_block(ctx=None):
    block = ""
    pool = _model_pool()
    if pool:
        lines = [_tr("planner.pool_header")]
        for name, m in pool.items():
            prof = m.get("profile") or _tr("planner.pool_no_profile")
            mid = f" [{m.get('model')}]" if m.get("model") else ""
            lines.append(f'  - "{name}"{mid}: {prof}')
        lines.append(_tr("planner.pool_rules"))
        block += "\n\n" + "\n".join(lines)
    kids = _orch_local_children()
    if kids:
        block += "\n\n" + "\n".join([_tr("planner.children_header")]
                                    + [f"  - {n}" for n in kids]
                                    + [_tr("planner.children_rules")])
    try:
        import hoplita_claude_engine as _ce
        _engine = (not getattr(ctx, "local_only", False)) and _ce.ready()
    except Exception:
        _engine = False
    if _engine:
        block += "\n\n" + "\n".join(
            [_tr("planner.engines_header")]
            + [f'  - "{_ce.TARGET}" / ' + " / ".join(f'"{_ce.TARGET}:{m}"' for m in _ce.MODEL_ALIASES)]
            + [_tr("planner.engines_rules")])
    targets = _orch_remote_targets()
    if targets:
        block += "\n\n" + "\n".join([_tr("planner.targets_header")]
                                    + [f"  - {n}" for n in targets]
                                    + [_tr("planner.targets_rules")])
    return block


_PLAN_ACKS = {}
_PLAN_ACKS_LOCK = threading.Lock()
_PLAN_ACK_TIMEOUT_S = 900

_COUNCIL_ACKS = {}
_COUNCIL_ACKS_LOCK = threading.Lock()


def _plan_ack_policy(subtasks, unattended=False):
    def _is_remote(target):
        t_ = str(target or "local").strip() or "local"
        if t_ == "local":
            return False
        if t_.startswith("child:"):
            try:
                return hoplita_children.find(t_) is None
            except Exception:
                return True
        return True

    has_remote = any(_is_remote(s.get("target")) for s in subtasks)
    if unattended:
        return ("cancel" if has_remote else "run"), {}
    mode = (CONFIG.get("CHAT", "plan_approval", fallback="always").strip().lower()
            if CONFIG else "always")
    if mode in ("off", "false", "no"):
        return "run", {}
    limit = CONFIG.getint("CHAT", "plan_auto_limit", fallback=3) if CONFIG else 3
    if mode == "auto" and not has_remote and len(subtasks) <= limit:
        return "run", {}
    return "ask", None


def _request_plan_ack(subtasks, ctx):
    if ctx.ack_mode != "stream":
        decision, opts = _plan_ack_policy(subtasks, unattended=True)
        ctx.emit({"event": "orch", "orch": {
            "type": "note",
            "key": ("plan.ack_unattended" if decision == "run"
                    else "plan.ack_unattended_remote")}})
        return decision, None, opts

    ack_id = uuid.uuid4().hex[:12]
    waiter = _queue.Queue(maxsize=1)
    with _PLAN_ACKS_LOCK:
        _PLAN_ACKS[ack_id] = {"q": waiter, "subtasks": subtasks,
                              "mode": ctx.ack_mode}
    try:
        ctx.emit({"event": "plan_ack", "ack_id": ack_id, "turn_id": ctx.turn_id,
                  "subtasks": subtasks})
        answer = None
        wait_s = (CONFIG.getint("CHAT", "plan_ack_timeout",
                                fallback=_PLAN_ACK_TIMEOUT_S)
                  if CONFIG else _PLAN_ACK_TIMEOUT_S)
        deadline = time.time() + wait_s
        while time.time() < deadline:
            if ctx.cancel():
                return "cancel", None, {}
            try:
                answer = waiter.get(timeout=1.0)
                break
            except _queue.Empty:
                continue
        if answer is None:
            ctx.emit({"event": "orch", "orch": {"type": "note",
                                                "key": "plan.ack_timeout"}})
            return "cancel", None, {}
    finally:
        with _PLAN_ACKS_LOCK:
            _PLAN_ACKS.pop(ack_id, None)

    edited = answer.get("subtasks")
    if isinstance(edited, list):
        subtasks[:] = [dict(x) for x in edited if isinstance(x, dict)]
    return (str(answer.get("decision") or "cancel"),
            (str(answer.get("feedback") or "").strip() or None),
            {"allow_expand": bool(answer.get("allow_expand")),
             "goal": str(answer.get("goal") or "").strip()})


def _subagent_remote(target, prompt, terminal=False, ctx=None):
    handle = target.split(":", 1)[1].strip() if ":" in target else target.strip()
    if not handle:
        return f"[invalid target '{target}']"
    with (_plan_subtask(ctx) if ctx is not None else _contextlib.nullcontext()):
        try:
            res = fed_tools.tool_fed_ask_agent(handle, prompt, terminal=terminal)
        except Exception as e:
            return f"[remote {target} failed: {e}]"
    if not isinstance(res, dict) or res.get("error"):
        return f"[remote {target} failed: {(res or {}).get('error', '?')}]"
    return ((res.get("reply") or res.get("result") or "").strip()
            or f"[remote {target}: empty]")


def _subagent_local(prompt, profile, model_name, ctx, sid, terminal=False,
                    messages=None, given="", event_sink=None, tool_names=None,
                    seat=False, project=None, remap=None, code_mode=False):
    import fed_agent
    base_url, api_key, model = _orch_model_endpoint(model_name, ctx)
    qa_url, qa_key, qa_model = _orch_role_endpoint("qa", ctx)
    qa_mode = (CONFIG.get("CHAT", "qa_review", fallback="off").strip().lower()
               if CONFIG else "off")
    max_iter = (CONFIG.getint("CHAT", "agentic_max_iterations", fallback=5)
                if CONFIG else 5)

    def chat(msgs, tools, max_tokens=None):
        return _llm_chat_with_tools(msgs, tools, base_url=base_url,
                                    api_key=api_key, model=model,
                                    max_tokens=max_tokens)

    def qa_chat(msgs, tools):
        return _llm_chat_with_tools(msgs, tools, base_url=qa_url,
                                    api_key=qa_key, model=qa_model)

    delegate = None
    if ctx.delegate is not None:
        def delegate(call_id, name, args, _sid=sid):
            return ctx.delegate(f"{_sid}~{call_id}", name, args)

    try:
        from hoplita_orchestrator import current_subtask_id
        _card = current_subtask_id()
    except Exception:
        _card = ""

    def on_event(ev):
        et = ev.get("event")
        if event_sink is not None:
            try:
                event_sink(ev)
            except Exception:
                pass
        if _card:
            _raw = None
            if et == "thought" and ev.get("text"):
                _raw = ("thought", str(ev.get("text"))[:6000])
            elif et == "tool_call":
                _raw = ("call", f"{ev.get('tool', '')}({str(ev.get('args_preview') or '')[:400]})")
            elif et == "client_tool_call":
                _raw = ("call", f"{ev.get('tool', '')}({str(ev.get('args') or '')[:400]})")
            elif et == "tool_result":
                _p = str(ev.get("result_preview") or "")
                _raw = ("error" if _p.lstrip().startswith(('{"error"', "❌")) else "result",
                        f"{ev.get('tool', '')} → {_p[:800]}")
            if _raw is not None:
                ctx.emit({"event": "orch", "orch": {"type": "sub_line", "id": _card,
                                                    "kind": _raw[0], "text": _raw[1]}})
        if et == "client_tool_call":
            ev = dict(ev)
            ev["call_id"] = f"{sid}~{ev.get('call_id')}"
            ctx.emit(ev)
            if _card:
                ctx.emit({"event": "orch", "orch": {
                    "type": "step", "id": _card, "tool": ev.get("tool", ""),
                    "args": str(ev.get("args") or "")[:120],
                    "background": ev.get("background") or ""}})
        elif et == "tool_call" and _card:
            ctx.emit({"event": "orch", "orch": {
                "type": "step", "id": _card, "tool": ev.get("tool", ""),
                "args": str(ev.get("args_preview") or "")[:120],
                "background": ev.get("background") or ""}})
        elif et == "tool_result" and _card:
            _prev = str(ev.get("result_preview") or "").lstrip()
            _ok = not _prev.startswith(('{"error"', "❌"))
            ctx.emit({"event": "orch", "orch": {
                "type": "step_done", "id": _card, "tool": ev.get("tool", ""),
                "duration_s": ev.get("duration_s") or 0, "ok": _ok,
                **({} if _ok else {"error": _prev[:300]})}})
        elif et in ("llm_call", "llm_done"):
            ctx.emit({"event": "orch", "orch": {"type": "tick", "id": sid}})
        elif et == "tokens" and ev.get("prompt_tokens"):
            ctx.emit({"event": "orch", "orch": {
                "type": "tokens", "id": sid, "member": model_name or "",
                "model": model or "",
                "prompt_tokens": ev.get("prompt_tokens"),
                "cached_tokens": ev.get("cached_tokens"),
                "completion_tokens": ev.get("completion_tokens"),
                "duration_s": ev.get("duration_s"),
                **{f: ev.get(f) for f in TIMING_FIELDS if ev.get(f) is not None},
                "context_limit": _window_known(base_url, api_key, model)}})
        elif et == "intent" and _card:
            ctx.emit({"event": "orch", "orch": {
                "type": "intent", "id": _card,
                "items": [dict(it) for it in (ev.get("items") or [])
                          if isinstance(it, dict)]}})

    _snap = _TURN_SNAPSHOTS.get((getattr(ctx, "turn_id", "") or "").strip()) or {}
    _prev = {k_: getattr(_TURN_SESSION, k_, None) for k_ in _TURN_SNAPSHOT_FIELDS}
    for k_, v_ in _snap.items():
        setattr(_TURN_SESSION, k_, v_)
    _deleg_names = ctx.delegate_names
    _TURN_SESSION.remap = None
    if project:
        _TURN_SESSION.project = project
        if isinstance(remap, tuple):
            _TURN_SESSION.remap = remap
        _deleg_names = _SUB_SCREEN_TOOLS if ctx.delegate_names else ()
    _has_conv = bool(_turn_messages_of(
        (getattr(ctx, "turn_id", "") or "").strip()))
    _names = set(tool_names if tool_names is not None
                 else _profile_tool_names(profile, terminal))
    if not _has_conv:
        _names.discard("search_conversation")
    _brief = bool(_has_conv and not messages)
    _code = (getattr(ctx, "code_project", "") or "").strip() if code_mode else ""
    try:
        _sub_is_blocked, _sub_allowed = _sub_agent_wall(ctx, _names)
        res = fed_agent.run_agentic_turn(
            user_message=None if messages else prompt, messages=messages,
            system=(None if messages else
                    ((_tr("prompts.subagent_brief") + "\n\n") if _brief else "")
                    + _tr("prompts.background")
                    + (("\n\n" + _code_project_note(_code)) if _code else "")),
            plan_gate=(_plan_gate_for(_project_category(_code), _code)
                       if _code else None),
            given=given, max_iterations=max_iter,
            on_event=on_event, cancel=ctx.cancel,
            turn_id=f"{ctx.turn_id}~{sid}", llm_chat=chat,
            delegate=delegate, delegate_names=_deleg_names,
            is_blocked=_sub_is_blocked,
            qa=qa_mode, qa_chat=qa_chat, qa_max_rounds=1,
            qa_self=(qa_model or "").strip() == (model or "").strip(),
            allowed_tools=_sub_allowed,
            expanded_extra=(("search_conversation",) if _brief else None))
    except Exception as e:
        return f"[sub-agent error: {e}]"
    finally:
        fed_agent.forget_turn(f"{ctx.turn_id}~{sid}")
        for k_, v_ in _prev.items():
            setattr(_TURN_SESSION, k_, v_)
        _TURN_SESSION.remap = None
    try:
        _n_tools = len([t for t in (res.get("tool_trace") or [])
                        if (t.get("tool") or "") != "intent"])
        ctx.emit({"event": "orch", "orch": {"type": "subtask_acted",
                                            "id": sid, "tools": _n_tools,
                                            "seat": bool(seat)}})
    except Exception:
        pass
    if res.get("cancelled"):
        return "[stopped by the user]"
    if res.get("error"):
        return f"[sub-agent error: {res['error']}]"
    return res.get("reply") or ""


def _child_run_local(pack, message, terminal=True, event_sink=None, history=None):
    ctx = getattr(_ORCH, "ctx", None) or OrchestrationCtx()
    if ctx.delegate is None and event_sink is not None:
        _CANVAS_TOOLS = ("render_html", "dashboard_render")

        def _child_delegate(call_id, name, args, _sink=event_sink):
            if name in _CANVAS_TOOLS:
                a_ = args or {}
                html = a_.get("html", "")
                _sink({"event": "canvas", "html": html, "tool": name,
                       "append": bool(a_.get("append"))})
                return json.dumps({"rendered": True, "chars": len(html),
                                   "appended": bool(a_.get("append"))},
                                  ensure_ascii=False)
            if name == "alert":
                a_ = args or {}
                _sink({"event": "alert", "title": a_.get("title", "🔔"),
                       "message": a_.get("message", "")})
                return json.dumps({"ok": True}, ensure_ascii=False)
            return json.dumps(
                {"error": f"'{name}' needs a client and this child has none"},
                ensure_ascii=False)

        ctx = OrchestrationCtx(
            emit=ctx.emit, cancel=ctx.cancel, delegate=_child_delegate,
            delegate_names=_CANVAS_TOOLS + ("alert",),
            endpoint=ctx.endpoint, ack_mode=ctx.ack_mode,
            unattended=ctx.unattended, turn_id=ctx.turn_id,
            code_project=ctx.code_project, blocked=ctx.blocked,
            local_only=ctx.local_only, remote=getattr(ctx, "remote", False))
    msgs = ([{"role": "system", "content": hoplita_children.system_block(pack)
              + "\n\n" + _tr("prompts.background")}]
            + _session_history_fit(history, 0 if not history else _ctx_window_now())
            + [{"role": "user", "content": message}])
    given = ""
    try:
        msgs, _meta = prepare_turn_messages(msgs, emit=ctx.emit)
        given = _meta.get("given", "")
    except Exception as e:
        print(f"[CHILD] memory prep failed for '{pack['name']}': {e}",
              file=sys.stderr)
    sid = f"child-{uuid.uuid4().hex[:4]}"
    from hoplita_orchestrator import capabilities_to_profile
    card = {"id": sid, "goal": message[:200], "role": pack["name"],
            "capabilities": list(pack.get("capabilities") or []),
            "profile": capabilities_to_profile(pack.get("capabilities") or []),
            "model": pack.get("model", ""),
            "target": f"child:{pack['name']}", "deps": [],
            "status": "running", "result": None, "error": None, "attempts": 1}

    def _board(**over):
        ctx.emit({"event": "orch", "orch": {"type": "snapshot",
                                            "subtasks": [{**card, **over}]}})

    ctx.emit({"event": "orch", "orch": {
        "type": "note", "key": "child.local_turn",
        "args": {"name": pack["name"], "model": pack.get("model") or "base"}}})
    _board()
    ctx.emit({"event": "orch", "orch": {
        "type": "subtask_start", "id": sid, "goal": message[:200],
        "role": pack["name"], "model": pack.get("model", "")}})
    out = ""
    try:
        out = _subagent_local(message, None, pack.get("model", ""), ctx,
                              sid, terminal=terminal, messages=msgs,
                              given=given, event_sink=event_sink,
                              tool_names=_pack_tool_names(pack, terminal))
        return out
    finally:
        _failed = not out or out.startswith("[sub-agent error")
        _board(status="failed" if _failed else "done", result=out[:400] or None)
        if _failed:
            ctx.emit({"event": "orch", "orch": {
                "type": "subtask_failed", "id": sid,
                "error": (out or "empty")[:200]}})
        else:
            ctx.emit({"event": "orch", "orch": {"type": "subtask_done",
                                                "id": sid, "attempts": 1}})
        if not getattr(_ORCH, "in_plan", False):
            ctx.emit({"event": "orch", "orch": {"type": "complete"}})


def tool_plan_and_orchestrate(task, solo_single=False):
    task = (task or "").strip()
    if not task:
        return {"error": _tr("err.task_empty")}
    try:
        from hoplita_orchestrator import Orchestrator
    except Exception as e:
        return {"error": f"orchestrator unavailable (hoplita_orchestrator.py): {e}"}

    ctx = getattr(_ORCH, "ctx", None) or OrchestrationCtx()
    if ctx.plan_denied:
        return {"orchestrated": False, "result": _tr("msg.plan_cancelled")}
    if solo_single and ctx.plan_solo:
        return {"orchestrated": False, "result": _tr("msg.plan_single_solo")}

    planner_block = _orch_planner_block(ctx)

    def llm_fn(system, user):
        base_url, api_key, model = _orch_role_endpoint("planner", ctx)
        try:
            raw = _llm_chat_with_tools(
                [{"role": "system", "content": system + planner_block},
                 {"role": "user", "content": user}], None,
                base_url=base_url, api_key=api_key, model=model,
                temperature=0.3)
        except Exception as e:
            print(f"[ORCH] llm_fn error: {e}", file=sys.stderr)
            return ""
        return _strip_think((raw.get("message") or {}).get("content", "") or "")

    def agent_fn(goal, profile, deps_ctx, model_name="", target="local",
                 terminal=False):
        prompt = goal
        if deps_ctx:
            prompt = (f"{goal}\n\n[Context from previous tasks you must use]:"
                      f"\n{deps_ctx}")
        import hoplita_claude_engine as _ce
        _eng, _eng_model = _ce.plan_target(target)
        if target and target != "local" and not _eng:
            _local_child = hoplita_children.find(target) is not None
            ctx.emit({"event": "orch", "orch": {
                "type": "note",
                "key": ("multi.local_child_subtask" if _local_child
                        else "multi.remote_subtask"),
                "args": {"target": target}}})
            out = _subagent_remote(target, prompt, terminal, ctx)
        else:
            _sid = uuid.uuid4().hex[:6]
            _sub_path, _st = (None, None)
            if _wt_parallel:
                _sub_path, _st = _sub_worktree_open(
                    _ctx_proj, f"{_wt_slug(getattr(ctx, 'turn_id', '') or 'plan')[:12]}-{_sid}")
                if _sub_path:
                    ctx.emit({"event": "orch", "orch": {
                        "type": "note", "key": "orch.sub_worktree",
                        "args": {"goal": goal[:70]}}})
                else:
                    ctx.emit({"event": "orch", "orch": {
                        "type": "note", "key": "orch.sub_no_worktree",
                        "args": {"goal": goal[:70], "why": str(_st)[:200]}}})
                    _st = None
            _ok_sub = False
            if _st:
                prompt = (f"{prompt}\n\n[You work in {_sub_path}, a git worktree of the "
                          f"project made for this sub-task: read, edit and run there. "
                          f"The project's folder {_st['root']} is shared with the other "
                          f"sub-tasks; your changes reach it when you finish.]")
            try:
                if _eng:
                    out = _subagent_engine(prompt, profile, _eng_model, ctx, terminal,
                                           project=_sub_path)
                else:
                    out = _subagent_local(prompt, profile, model_name, ctx, _sid,
                                          terminal, project=_sub_path,
                                          remap=((_st["root"], _st["where"]) if _st else None))
                _ok_sub = bool(out) and not out.startswith(
                    ("[sub-agent error", "[stopped by the user]"))
            finally:
                if _st:
                    _home = _sub_worktree_close(_st, goal[:120], keep=_ok_sub)
                    if _home.get("dropped"):
                        ctx.emit({"event": "orch", "orch": {
                            "type": "note", "key": "orch.sub_dropped",
                            "args": {"goal": goal[:70], "n": len(_home["dropped"])}}})
                    elif _home.get("kept"):
                        ctx.emit({"event": "orch", "orch": {
                            "type": "note", "key": "orch.sub_kept",
                            "args": {"goal": goal[:70], "branch": _home["kept"],
                                     "where": _home["where"],
                                     "files": ", ".join(_home["files"][:8])}}})
                        out = (out or "") + (
                            f"\n\n[Its changes did not apply over the project folder "
                            f"as it is now ({_home['why'][:160]}); they are committed on "
                            f"the branch {_home['kept']}, in {_home['where']}: "
                            f"{', '.join(_home['files'][:8])}.]")
                    elif _home.get("applied"):
                        ctx.emit({"event": "orch", "orch": {
                            "type": "note", "key": "orch.sub_applied",
                            "args": {"goal": goal[:70], "n": len(_home["applied"])}}})
                        out = (out or "") + (
                            f"\n\n[Its changes are in the project folder: "
                            f"{', '.join(_home['applied'][:12])}.]")
        if not out or out.startswith("[sub-agent error") \
                or out.startswith("[stopped by the user]"):
            raise RuntimeError(out or "empty result")
        return out

    def progress_fn(event):
        ctx.emit({"event": "orch", "orch": event})

    def approve_fn(plan_dicts):
        decision, opts = _plan_ack_policy(plan_dicts, ctx.unattended)
        if decision != "ask":
            if ctx.unattended:
                ctx.emit({"event": "orch", "orch": {
                    "type": "note",
                    "key": ("plan.ack_unattended" if decision == "run"
                            else "plan.ack_unattended_remote")}})
            return (decision, None, opts)
        decision, feedback, opts = _request_plan_ack(plan_dicts, ctx)
        if opts.get("goal") and getattr(ctx, "turn_id", None):
            import fed_agent as _fedagent
            _fedagent.set_turn_goal(ctx.turn_id, opts["goal"])
        return decision, feedback, opts

    def on_expand(proposals):
        for p in proposals:
            ctx.emit({"event": "orch", "orch": {
                "type": "note", "key": "plan.grew",
                "args": {"id": p.get("id", "?"),
                         "goal": str(p.get("goal", ""))[:70]}}})
        return proposals

    _int = ((lambda k, d: CONFIG.getint("CHAT", k, fallback=d)) if CONFIG
            else (lambda k, d: d))
    _par = _int("multi_max_parallel", 4)
    _ctx_proj = getattr(ctx, "code_project", "")
    _wt_parallel = False
    if _ctx_proj and _par > 1:
        if _git_root(_ctx_proj):
            _wt_parallel = True
        else:
            progress_fn({"type": "note", "key": "orch.serial_code", "args": {"n": _par}})
            _par = 1
    orch = Orchestrator(
        llm_fn, agent_fn, progress_fn,
        max_parallel=_par,
        max_retries=_int("multi_max_retries", 2),
        max_expansions=_int("plan_max_expansions", 2),
        max_subtasks=_int("plan_max_subtasks", 12),
        solo_single=solo_single,
        model_alias=_pool_alias,
        target_label=_engine_target_label,
        subtask_timeout=_int("subtask_timeout", 1800),
        should_stop=ctx.cancel,
        base_model_label=_pool_label_of(
            (ctx.endpoint or {}).get("base_url") or _resolve_endpoint("API")[0],
            (ctx.endpoint or {}).get("model") or _resolve_endpoint("API")[2]))
    try:
        final, _subs = orch.execute(task, approve_fn=approve_fn,
                                    on_expand=on_expand)
    except Exception as e:
        print(f"[ORCH] error: {e}", file=sys.stderr)
        return {"error": _tr("msg.orch_error", e=e)}

    if final == "__SOLO__":
        ctx.plan_solo = True
        ctx.emit({"event": "orch", "orch": {"type": "note", "key": "plan.solo"}})
        return {"orchestrated": False, "result": _tr("msg.plan_single_solo")}
    if final == "__CANCELLED__":
        ctx.plan_denied = True
        return {"orchestrated": False, "result": _tr("msg.plan_cancelled")}
    if final is None:
        ctx.plan_denied = True
        return {"orchestrated": False, "result": _tr("msg.plan_failed_solo")}
    out = {"orchestrated": True, "result": final or "[no result]"}
    if ctx.can_paint:
        out["canvas"] = ("The sub-agents did not draw anything. If this result "
                         "is worth showing visually (a comparison, "
                         "a table, a chart), render it NOW with render_html "
                         "using the complete result. If it is not, just answer.")
    return out


_COUNCIL_MAX_ROUNDS = 4
_COUNCIL_GATE_TIMEOUT_S = 900


def _is_child_seat(name):
    return str(name or "").lower().startswith("child:")


def _child_seat(name):
    return f"child:{name}"


def _child_of_seat(seat):
    try:
        import hoplita_children
        return hoplita_children.find(str(seat).split(":", 1)[1])
    except Exception:
        return None


def _council_members(names, first=""):
    pool = _model_pool()
    members, unknown, benched = [], [], []
    for raw in (names or []):
        n = (raw or "").strip()
        if not n:
            continue
        if _is_child_seat(n):
            _p = _child_of_seat(n)
            if _p is None:
                unknown.append(raw)
            elif _child_seat(_p["name"]) not in members:
                members.append(_child_seat(_p["name"]))
            continue
        if n.lower() in ("base", "default"):
            n = "base"
        elif n not in pool:
            n = next((k for k in pool if k.lower() == n.lower()), None) or n
        if n != "base" and n not in pool:
            unknown.append(raw)
            continue
        if n != "base" and not pool[n].get("council", True):
            benched.append(n)
            continue
        if n not in members:
            members.append(n)
    f = (first or "").strip()
    if f:
        f = "base" if f.lower() in ("base", "default") else \
            next((m for m in members if m.lower() == f.lower()), f)
    return (members, (f if f in members else (members[0] if members else "")),
            unknown, benched)


def _council_gate(state, ctx):
    if ctx.ack_mode != "stream" or ctx.unattended:
        ctx.emit({"event": "council", "council": {
            "type": "note", "key": "council.gate_unattended"}})
        return "stop"
    ack_id = uuid.uuid4().hex[:12]
    waiter = _queue.Queue(maxsize=1)
    with _COUNCIL_ACKS_LOCK:
        _COUNCIL_ACKS[ack_id] = {"q": waiter}
    try:
        ctx.emit({"event": "council_ack", "ack_id": ack_id,
                  "turn_id": ctx.turn_id, "round": state.get("round", 1),
                  "answer": str(state.get("answer") or "")[:4000],
                  "dissent": [{"member": d.get("member"),
                               "verdict": d.get("verdict"),
                               "why": str(d.get("why") or "")[:600]}
                              for d in (state.get("dissent") or [])]})
        wait_s = (CONFIG.getint("CHAT", "council_gate_timeout",
                                fallback=_COUNCIL_GATE_TIMEOUT_S)
                  if CONFIG else _COUNCIL_GATE_TIMEOUT_S)
        deadline = time.time() + wait_s
        while time.time() < deadline:
            if ctx.cancel():
                return "stop"
            try:
                answer = waiter.get(timeout=1.0)
                break
            except _queue.Empty:
                continue
        else:
            ctx.emit({"event": "council", "council": {
                "type": "note", "key": "council.gate_timeout"}})
            return "stop"
    finally:
        with _COUNCIL_ACKS_LOCK:
            _COUNCIL_ACKS.pop(ack_id, None)
    return "again" if str(answer.get("decision") or "") == "again" else "stop"


def _council_seating(members, first, ctx, by_model=False):
    seats, first, unknown, benched = _council_members(members, first)
    if unknown:
        return {"error": _tr("council.err_unknown", names=", ".join(unknown),
                             avail=", ".join(sorted(_council_pool())) or "—")}
    if benched:
        return {"error": _tr("council.err_benched", names=", ".join(benched),
                             avail=", ".join(sorted(_council_pool())) or "—")}
    if not seats:
        return {"error": _tr("council.err_no_members")}

    where, clash, asker = {}, {}, ""
    for m in seats:
        if _is_child_seat(m):
            _p = _child_of_seat(m) or {}
            _url, _key, _mdl = _orch_model_endpoint(_p.get("model") or "base", ctx)
        else:
            _url, _key, _mdl = _orch_model_endpoint(m, ctx)
        where[m] = {"base_url": _url, "model": _mdl}
    if by_model:
        _au, _ak, _am = _orch_base_endpoint(ctx)
        asker = _pool_label_of(_au, _am)
        _me = (str(_au or "").rstrip("/"), str(_am or ""))
        seats = [m for m in seats
                 if (str(where[m]["base_url"] or "").rstrip("/"),
                     str(where[m]["model"] or "")) != _me]
        if not seats:
            return {"error": _tr("council.err_only_self", member=asker)}
        if first not in seats:
            first = seats[0]
        where = {m: where[m] for m in seats}
    for m in seats:
        if _is_child_seat(m):
            continue
        clash.setdefault((where[m]["base_url"], where[m]["model"]), []).append(m)
    _dupes = [ms for ms in clash.values() if len(ms) > 1]
    if _dupes:
        return {"error": _tr(
            "council.err_same_endpoint",
            pairs="; ".join(
                _tr("council.err_same_endpoint_item", who=" + ".join(ms),
                    url=where[ms[0]]["base_url"] or "?",
                    model=where[ms[0]]["model"] or "?") for ms in _dupes))}
    return seats, first, where, asker


def _hc_phase_chat():
    import hoplita_council
    return hoplita_council.PHASE_CHAT


def _council_speaker(ctx):
    def speak(member, phase, prompt, rnd):
        import fed_agent as _fa
        if _is_child_seat(member):
            import hoplita_children
            _p = _child_of_seat(member)
            if _p is None:
                return {"text": "", "ok": False}
            with _plan_subtask(ctx):
                text = hoplita_children.run(_p, prompt, terminal=False)
            return {"text": text, "ok": not _fa.produced_nothing(text)}
        sid = f"{member}·{phase}{rnd}·{uuid.uuid4().hex[:4]}"
        with _plan_subtask(ctx):
            text = _subagent_local(prompt, "full", member, ctx, sid,
                                   terminal=False, seat=True,
                                   code_mode=(phase == _hc_phase_chat()))
        return {"text": text, "ok": not _fa.produced_nothing(text)}

    return speak


def _run_council(topic, members, first="", context="", ctx=None,
                 by_model=False):
    ctx = ctx or getattr(_ORCH, "ctx", None) or OrchestrationCtx()
    try:
        from hoplita_council import Council
    except Exception as e:
        return {"error": f"council unavailable (hoplita_council.py): {e}"}
    members = [m for m in (members or []) if not _is_child_seat(m)]
    if _is_child_seat(first):
        first = ""
    seated = _council_seating(members, first, ctx, by_model=by_model)
    if isinstance(seated, dict):
        return seated
    seats, first, where, asker = seated
    speak = _council_speaker(ctx)

    def progress(ev):
        ctx.emit({"event": "council", "council": ev})

    council = Council(
        speak_fn=speak, progress_fn=progress,
        gate_fn=(lambda st: _council_gate(st, ctx)),
        cancel_fn=ctx.cancel,
        max_parallel=(CONFIG.getint("CHAT", "multi_max_parallel", fallback=4)
                      if CONFIG else 4),
        max_rounds=(CONFIG.getint("CHAT", "council_max_rounds",
                                  fallback=_COUNCIL_MAX_ROUNDS)
                    if CONFIG else _COUNCIL_MAX_ROUNDS))
    return council.deliberate(topic, seats, first, context=context, where=where,
                              asked_by=asker)


def _run_council_chat(message, thread, members, first="", context="",
                      ctx=None):
    ctx = ctx or getattr(_ORCH, "ctx", None) or OrchestrationCtx()
    try:
        import hoplita_council as _hc
    except Exception as e:
        return {"error": f"council unavailable (hoplita_council.py): {e}"}
    members = [str(m) for m in (members or []) if m]
    _cands = {n: n for n in set(_model_pool()) | {"base"} | set(members)}
    for m in members:
        if _is_child_seat(m):
            _cands[m.split(":", 1)[1]] = m
    named = _hc.addressed(message, _cands)
    seated = _council_seating(members + [n for n in named if n not in members],
                              first, ctx)
    if isinstance(seated, dict):
        return seated
    seats, first, where, _asker = seated
    first = first if first in members else (members[0] if members else first)
    _thread = [{"who": str(e.get("who") or ""), "text": str(e.get("text") or "")}
               for e in (thread or []) if isinstance(e, dict)]

    def progress(ev):
        ctx.emit({"event": "council", "council": ev})

    names = {}
    if "base" in seats:
        _bu, _bk, _bm = _orch_base_endpoint(ctx)
        names["base"] = _pool_label_of(_bu, _bm) or "base"
    for m in seats:
        if _is_child_seat(m):
            names[m] = "🧒 " + m.split(":", 1)[1]
    council = _hc.Council(speak_fn=_council_speaker(ctx), progress_fn=progress,
                          cancel_fn=ctx.cancel)
    return council.converse(message, _thread,
                            [m for m in members if m in seats], first,
                            context=context, where=where, named=named,
                            names=names)


def tool_call_council(topic, members=None, first="", context=""):
    import hoplita_council
    topic = (topic or "").strip()
    if not topic:
        return {"error": _tr("council.err_no_topic")}
    if not members:
        members = sorted(_council_pool())
    res = _run_council(topic, members, first, context, by_model=True)
    if res.get("error"):
        return res
    return {"_verbatim": _council_verdict_line(res),
            "council": True, "placet": bool(res.get("placet")),
            "members": res.get("members") or [], "first": res.get("first", ""),
            "asked_by": res.get("asked_by", ""),
            "rounds": len(res.get("rounds") or []),
            "dissent": res.get("dissent") or [],
            "deliberation": hoplita_council.render_record(res),
            "result": hoplita_council.format_result(res)}


def _council_verdict_line(res):
    members = list(res.get("members") or [])
    first = res.get("first", "")
    rounds = res.get("rounds") or []
    others = [m for m in members if m != first]
    parts = [f"COUNCIL FACTS (exact; report these, do not recount): "
             f"{len(members)} seats: {', '.join(members)}. "
             f"{first} answered and reformulated; "
             f"{', '.join(others) or 'nobody'} examined and voted."]
    if res.get("asked_by"):
        parts.append(f"{res['asked_by']} put the matter and did not sit.")
    if rounds:
        last = rounds[-1]
        votes = ", ".join(f"{v.get('member', '?')} "
                          f"{v.get('verdict') or 'unreadable'}"
                          for v in last.get("votes") or [])
        parts.append(f"Round {last.get('n', len(rounds))} of {len(rounds)}, "
                     f"votes: {votes or 'none'}.")
    if res.get("cancelled"):
        parts.append("The council was stopped before it finished.")
    elif rounds:
        parts.append("Unanimous placet." if res.get("placet") else
                     "No unanimous placet: " + ", ".join(
                         d.get("member", "?") for d in res.get("dissent") or [])
                     + " did not agree.")
    return " ".join(parts)


def _strip_think(text):
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text,
                     flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"^.*?</think>", "", cleaned,
                     flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()



from fastapi.responses import JSONResponse, StreamingResponse
from typing import Optional, List, Dict, Any

_AGENT_TURNS = {}
_AGENT_TURNS_LOCK = threading.Lock()
_AGENT_TOOL_WAITS = {}
_AGENT_TOOL_WAITS_LOCK = threading.Lock()


class AgentTurnReq(BaseModel):
    messages: Optional[List[Dict[str, Any]]] = None
    message: Optional[str] = None
    history: List[Dict[str, Any]] = []
    system: Optional[str] = None
    max_iterations: Optional[int] = None
    verify: Optional[str] = None
    goal: Optional[str] = None
    verify_goal: Optional[str] = None
    qa: Optional[str] = None
    qa_endpoint: Optional[Dict[str, Any]] = None
    turn_id: Optional[str] = None
    session: Optional[str] = ""
    session_uuid: Optional[str] = ""
    job_id: Optional[str] = ""
    mirror_tab: Optional[str] = ""
    conv: Optional[str] = ""
    conv_author: Optional[str] = ""
    log: bool = True
    endpoint: Optional[Dict[str, Any]] = None
    compact: bool = False
    delegate: List[str] = []
    client_tool_timeout: int = 900
    ack_mode: str = ""
    unattended: bool = False
    orchestrate: Optional[str] = None
    council: Optional[Dict[str, Any]] = None
    inject: bool = False
    pinned_skills: List[Dict[str, Any]] = []
    code_project: str = ""
    blocked_tools: List[str] = []
    fence: Optional[Dict[str, Any]] = None
    engine: str = ""
    engine_session: str = ""
    engine_model: str = ""
    local_only: bool = False
    rag_docs: int = 0
    window: bool = True


class AgentQAReq(BaseModel):
    request: str = ""
    reply: str = ""
    tool_trace: List[Dict[str, Any]] = []
    endpoint: Optional[Dict[str, Any]] = None
    prior: List[Dict[str, Any]] = []
    given: str = ""
    asides: List[Dict[str, Any]] = []


@app.post("/agent/qa")
def agent_qa(req: AgentQAReq):
    import fed_agent
    ep = req.endpoint or {}
    if ep.get("base_url") and ep.get("model"):
        chat = (lambda m, tl: _llm_chat_with_tools(
            m, tl, base_url=ep["base_url"], api_key=ep.get("api_key"),
            model=ep["model"]))
    else:
        chat = fed_agent._llm_chat
    if chat is None:
        return {"ok": True, "why": "", "next": ""}
    ok, why, nxt, mode = fed_agent._run_qa(
        req.request, req.tool_trace, req.reply, chat,
        given=req.given, prior=req.prior, asides=req.asides)
    return {"ok": ok, "why": why, "next": nxt, "mode": mode}


@app.post("/agent/turn")
def agent_turn(req: AgentTurnReq):
    return StreamingResponse(_agent_turn_events(req),
                             media_type="application/x-ndjson")


def _agent_turn_events(req):
    if not req.window:
        req.blocked_tools = list(req.blocked_tools or []) + [
            n for n in WINDOW_TOOLS if n not in (req.blocked_tools or [])]
    import fed_agent

    turn_id = req.turn_id or uuid.uuid4().hex[:12]
    if req.messages:
        req.messages = _msgs_without_ts(req.messages)
        if not req.council:
            req.messages = _others_credited(req.messages, req.endpoint)
    if req.compact:
        req.log = False
        req.qa = "off"
        req.max_iterations = 1
    _sess = (req.session or "").strip()
    _said = req.message or ""
    if not _said and req.messages:
        _said = _last_user_said(req.messages)
    if not _said:
        _said = (req.orchestrate or ""
                 or str((req.council or {}).get("topic") or ""))
    if _said and req.log:
        log_turn_message(_sess, "user", _said)
    cancel_ev = threading.Event()
    with _AGENT_TURNS_LOCK:
        _AGENT_TURNS[turn_id] = cancel_ev

    events = _queue.Queue()

    class _LoggedQueue:
        def __init__(self, q):
            self._q = q

        def put(self, ev):
            try:
                if req.log and isinstance(ev, dict) \
                        and ev.get("event") == "reply":
                    log_turn_message(_sess, "assistant", ev.get("reply", ""))
                    _rec = ev.get("turn_record") or ""
                    if _rec:
                        log_turn_message(_sess, "tool", _rec)
            except Exception:
                pass
            return self._q.put(ev)

        def __getattr__(self, n):
            return getattr(self._q, n)

    events = _LoggedQueue(events)

    if (req.engine or "").strip() == "claude_code":
        def _engine_scoped():
            with hoplita_kill.enter(turn_id):
                _engine_turn_worker(req, turn_id, events.put, cancel_ev, _said)
        threading.Thread(target=_engine_scoped,
                         daemon=True, name=f"engine-turn-{turn_id}").start()
        return _turn_stream(req, events, turn_id, cancel_ev, _said)

    ep = req.endpoint or {}
    _conv_key = (req.session or req.session_uuid or "").strip()
    _lock = _turn_local_only(req.local_only, req.code_project)
    if req.compact and not (ep.get("base_url") and ep.get("model")):
        ep = dict(_LAST_TURN_EP.get(_conv_key) or {})
    elif req.orchestrate or req.council:
        pass
    elif not (ep.get("base_url") and ep.get("model")):
        route_q = req.message or ""
        if not route_q and req.messages:
            route_q = _last_user_said(req.messages)
        routed = route_turn_model(route_q, events.put, local_only=_lock) if route_q else None
        if routed:
            ep = {"base_url": routed[0], "api_key": routed[1], "model": routed[2]}
    if not req.compact:
        ep = _lend_gate(ep, _lock, events.put)
    if _conv_key and not req.compact:
        _LAST_TURN_EP[_conv_key] = dict(ep)

    llm_override = None
    if req.compact:
        _cb, _ck, _cm = ((ep["base_url"], ep.get("api_key"), ep["model"])
                         if ep.get("base_url") and ep.get("model") else _resolve_endpoint("API"))
        llm_override = (lambda m, tl, max_tokens=None: _llm_chat_with_tools(
            m, tl, base_url=_cb, api_key=_ck, model=_cm, max_tokens=max_tokens))
    elif ep.get("base_url") and ep.get("model"):
        llm_override = (lambda m, tl, max_tokens=None: _llm_chat_with_tools(
            m, tl, base_url=ep["base_url"], api_key=ep.get("api_key"),
            model=ep["model"], max_tokens=max_tokens))

    _qe = req.qa_endpoint or {}
    if not (_qe.get("base_url") and _qe.get("model")):
        _b, _k, _m = _orch_role_endpoint("qa", OrchestrationCtx(endpoint=ep))
        _qe = {"base_url": _b, "api_key": _k, "model": _m}
    qa_override = (lambda m, tl: _llm_chat_with_tools(
        m, tl, base_url=_qe["base_url"], api_key=_qe.get("api_key"),
        model=_qe["model"])) if _qe.get("base_url") and _qe.get("model") else None
    _qa_self = ((_qe.get("model") or "").strip()
                == ((ep.get("model") or _resolve_endpoint("API")[2]) or "").strip())

    _turn_is_blocked, _turn_allowed = _turn_tool_policy(
        req.blocked_tools,
        local_only=_turn_local_only(req.local_only, req.code_project))
    if req.compact:
        _turn_is_blocked = lambda _n: True

    def _delegate(call_id, name, args):
        _hit = _spill_path_intercept(name, args)
        if _hit is not None:
            return _hit
        if _turn_is_blocked(name):
            print(f"[FIREWALL] 🛡 Blocked (delegated): {name}")
            return json.dumps({"error": f"🛡 FIREWALL: '{name}' is blocked"},
                              ensure_ascii=False)
        waiter = _queue.Queue(maxsize=1)
        with _AGENT_TOOL_WAITS_LOCK:
            _AGENT_TOOL_WAITS[(turn_id, call_id)] = waiter
        try:
            deadline = time.time() + max(req.client_tool_timeout, 30)
            _t0 = time.time()
            _said = False
            while time.time() < deadline:
                if cancel_ev.is_set():
                    return None
                try:
                    return waiter.get(timeout=1.0)
                except _queue.Empty:
                    if not _said and time.time() - _t0 >= 20.0:
                        _said = True
                        events.put({"event": "client_tool_slow", "tool": name,
                                    "call_id": call_id,
                                    "waited": int(time.time() - _t0),
                                    "ceiling": int(req.client_tool_timeout)})
                    continue
            raise TimeoutError(f"{req.client_tool_timeout}s with no response from the client")
        finally:
            with _AGENT_TOOL_WAITS_LOCK:
                _AGENT_TOOL_WAITS.pop((turn_id, call_id), None)

    orch_ctx = OrchestrationCtx(
        emit=events.put, cancel=cancel_ev.is_set,
        delegate=_delegate if req.delegate else None,
        delegate_names=tuple(req.delegate),
        endpoint=ep, ack_mode=req.ack_mode,
        unattended=req.unattended, turn_id=turn_id,
        code_project=req.code_project, blocked=req.blocked_tools,
        local_only=req.local_only)

    def _worker():
        _set_turn_session(req.session_uuid or "", req.code_project or "",
                          conv=req.session or "", rag_docs=req.rag_docs,
                          images=_attached_images_of(req.messages),
                          job=req.job_id or "", fence=req.fence)
        _turn_snapshot_file(turn_id)
        _turn_messages_file(turn_id, req.messages)
        try:
            with _orchestration_ctx(orch_ctx):
                if req.orchestrate:
                    events.put({"event": "turn_start", "turn_id": turn_id,
                                "tools": 0, "max_iterations": 1})
                    out = tool_plan_and_orchestrate(req.orchestrate)
                    _hands_turn_end(turn_id, events.put)
                    if cancel_ev.is_set():
                        events.put({"event": "cancelled", "iterations": 1})
                    elif out.get("error"):
                        events.put({"event": "error", "error": out["error"],
                                    "iterations": 1})
                    else:
                        _synth = out.get("result") or ""
                        if any(s in _synth
                               for s in fed_agent.RECORD_SENTINELS):
                            _synth = fed_agent._rtr("chat.turn_echo_dead")
                        events.put({"event": "reply", "iterations": 1,
                                    "reply": _synth,
                                    "orchestrated": out.get("orchestrated", False)})
                    return
                if req.council:
                    import hoplita_council
                    _c = req.council or {}
                    events.put({"event": "turn_start", "turn_id": turn_id,
                                "tools": 0, "max_iterations": 1})
                    if str(_c.get("mode") or "") == "chat":
                        res = _run_council_chat(str(_c.get("message") or ""),
                                                _c.get("thread") or [],
                                                _c.get("members") or [],
                                                str(_c.get("first") or ""),
                                                str(_c.get("context") or ""),
                                                ctx=orch_ctx)
                        _hands_turn_end(turn_id, events.put)
                        if res.get("error"):
                            events.put({"event": "error", "error": res["error"],
                                        "iterations": 1})
                        elif cancel_ev.is_set() and not res.get("replies"):
                            events.put({"event": "cancelled", "iterations": 1})
                        else:
                            _txt = hoplita_council.render_chat(res)
                            if any(s_ in _txt for s_ in fed_agent.RECORD_SENTINELS):
                                _txt = fed_agent._rtr("chat.turn_echo_dead")
                            events.put({"event": "reply", "iterations": 1,
                                        "reply": _txt, "chatted": True,
                                        "table": [
                                            {"member": r.get("member"),
                                             "name": r.get("name") or r.get("member"),
                                             "text": r.get("text", ""),
                                             "produced": bool(r.get("produced")),
                                             "passed": bool(r.get("passed"))}
                                            for r in res.get("replies") or []]})
                        return
                    res = _run_council(str(_c.get("topic") or ""),
                                       _c.get("members") or [],
                                       str(_c.get("first") or ""),
                                       str(_c.get("context") or ""),
                                       ctx=orch_ctx)
                    _hands_turn_end(turn_id, events.put)
                    if cancel_ev.is_set():
                        events.put({"event": "cancelled", "iterations": 1})
                    elif res.get("error"):
                        events.put({"event": "error", "error": res["error"],
                                    "iterations": 1})
                    else:
                        _txt = hoplita_council.format_result(res)
                        if any(s in _txt for s in fed_agent.RECORD_SENTINELS):
                            _txt = fed_agent._rtr("chat.turn_echo_dead")
                        events.put({"event": "reply", "iterations": 1,
                                    "reply": _txt,
                                    "deliberated": True,
                                    "placet": bool(res.get("placet")),
                                    "turn_record":
                                        hoplita_council.render_record(res)})
                    return
                _messages, _verify = req.messages, req.verify
                _given = ""
                _last_user_sent = None
                if req.inject and _messages is not None:
                    _messages, _meta = prepare_turn_messages(
                        _messages, req.pinned_skills, events.put,
                        code_project=req.code_project,
                        local_only=req.local_only)
                    _verify = _verify or _meta.get("verify")
                    _given = _meta.get("given", "")
                    _last_user_sent = _meta.get("last_user_sent")
                    _turn_messages_file(turn_id, _messages)

                _lim_box = {}

                def _put_with_sent(ev, _p=events.put, _s=_last_user_sent):
                    if ev.get("event") == "tokens":
                        if "limit" not in _lim_box:
                            try:
                                _eb, _ek, _em = ((ep.get("base_url"), ep.get("api_key", ""), ep.get("model"))
                                                 if ep.get("base_url") and ep.get("model")
                                                 else _resolve_endpoint("API"))
                                _lim_box["limit"] = int(agent_context_limit(_eb, _ek or "", _em or "")
                                                        .get("limit", 0) or 0)
                                _lim_box["model"] = _em or ""
                            except Exception:
                                _lim_box["limit"], _lim_box["model"] = 0, ""
                        ev = dict(ev, context_limit=_lim_box["limit"], model=_lim_box["model"])
                    if ev.get("event") in fed_agent.TERMINAL_EVENTS:
                        _hands_turn_end(turn_id, _p)
                    if _s is not None and ev.get("event") in (
                            "reply", "cancelled", "iteration_limit", "error"):
                        ev = dict(ev, last_user_sent=_s)
                    _p(ev)
                _sense = _ProjectSense(req.code_project, _put_with_sent)
                _res = fed_agent.run_agentic_turn(
                    user_message=req.message, history=req.history,
                    system=req.system, max_iterations=req.max_iterations,
                    on_event=_put_with_sent, cancel=cancel_ev.is_set,
                    after_tool=_sense,
                    turn_id=turn_id, messages=_messages,
                    llm_chat=llm_override, given=_given,
                    is_blocked=_turn_is_blocked,
                    shelf_key=_turn_conv(),
                    allowed_tools=_turn_allowed,
                    model_label=(ep.get("model")
                                 or _resolve_endpoint("API")[2]),
                    delegate=_delegate if req.delegate else None,
                    delegate_names=tuple(req.delegate),
                    verify=_verify, qa=req.qa, qa_chat=qa_override,
                    plan_gate=_SensedGate(_sense),
                    goal=req.goal, verify_goal=req.verify_goal,
                    escalate=_build_escalator(ep),
                    qa_self=_qa_self,
                    council=_council_available(_turn_is_blocked, _turn_allowed,
                                               ep),
                    qa_max_rounds=(CONFIG.getint("CHAT", "qa_max_rounds",
                                                 fallback=2) if CONFIG else 2))
                _queue_detour(_res, _messages, req)
        except Exception as e:
            events.put({"event": "error", "error": f"loop crash: {e}",
                        "iterations": 0})
        finally:
            _hands_turn_end(turn_id, events.put)
            _turn_snapshot_drop(turn_id)
            _set_turn_session("", "")

    def _worker_scoped():
        with hoplita_kill.enter(turn_id):
            _worker()
    threading.Thread(target=_worker_scoped, daemon=True,
                     name=f"agent-turn-{turn_id}").start()
    return _turn_stream(req, events, turn_id, cancel_ev, _said)


def _turn_stream(req, events, turn_id, cancel_ev, _said):
    import fed_agent
    _hb_stop = threading.Event()

    def _heartbeat():
        while not _hb_stop.wait(30):
            events.put({"event": "tick"})
    threading.Thread(target=_heartbeat, daemon=True,
                     name=f"hb-{turn_id}").start()

    _mirror = (req.mirror_tab or "").strip() if not req.compact else ""
    if _mirror:
        try:
            import fed_session as _fs
        except Exception:
            _mirror = ""

    _conv = (req.conv or "").strip() if not req.compact else ""
    if _conv:
        try:
            import fed_conv as _fc
        except Exception:
            _conv = ""

    def _stream():
        _ended = False
        try:
            if _mirror and _said:
                _fs.mirror_live(_mirror, {"event": "user_message", "text": _said})
            _conv_said = _said or str((req.council or {}).get("message") or "")
            if _conv and _conv_said:
                _fc.tee(_conv, {"event": "user_message", "text": _conv_said,
                                "author": req.conv_author or ""})
            while True:
                ev = events.get()
                if _mirror:
                    try:
                        _fs.mirror_live(_mirror, ev)
                    except Exception:
                        pass
                if _conv:
                    try:
                        _fc.tee(_conv, ev)
                    except Exception:
                        pass
                yield json.dumps(ev, ensure_ascii=False) + "\n"
                if ev.get("event") in fed_agent.TERMINAL_EVENTS:
                    _ended = True
                    break
        finally:
            _hb_stop.set()
            if not _ended:
                hoplita_kill.kill(turn_id)
            hoplita_kill.release(turn_id)
            cancel_ev.set()
            with _AGENT_TURNS_LOCK:
                _AGENT_TURNS.pop(turn_id, None)
            fed_agent.forget_turn(turn_id)

    return _stream()


ENGINE_MEMORY_TOOLS = ("recall", "search_facts", "search_notes", "read_note",
                       "session_moments", "session_search", "search_lessons")


def _engine_memory(query, code_project=""):
    skey = _snapshot_key()
    snap = _MEM_SNAPSHOTS.get(skey) if skey else None
    new = {} if (skey and snap is None) else None
    top, tail = [], []
    try:
        if not CONFIG or CONFIG.getboolean("LESSONS", "inject_on_chat", fallback=True):
            tail += _picked_blocks(pick_for_turn(query, None, skill=False)[1])
    except Exception as e:
        print(f"[ENGINE] lessons picked: {e}", file=sys.stderr)
    cat = ""
    try:
        if snap is not None and "facts" in snap:
            cat, _inside, outside_n = snap["facts"]
        else:
            cat, _inside, outside_n = facts_catalogue()
            if new is not None:
                new["facts"] = (cat, _inside, outside_n)
                new["facts_ts"] = datetime.now().isoformat()
        if cat:
            head = _tr("inject.facts_header")
            if outside_n:
                head += "\n" + _tr("inject.facts_truncated", n=outside_n)
            top.append(head + "\n" + cat)
        since = ((snap or new or {}).get("facts_ts") or "") if skey else ""
        rel = facts_relevant(query, set(re.findall(r"• \[([^\]]+)\]", cat or "")),
                             since=since)
        if rel:
            tail.append(_tr("inject.facts_relevant") + "\n" + "\n".join(rel))
    except Exception as e:
        print(f"[ENGINE] facts: {e}", file=sys.stderr)
    if code_project:
        try:
            if snap is not None and "pm" in snap:
                pm, then = snap["pm"]
                _now_pm, now = _project_memory_block(code_project)
                a = (then or {}).get("sections") or {}
                b = (now or {}).get("sections") or {}
                diff = [b[k] for k in ("rules", "spec", "future", "journal", "user_notes")
                        if b.get(k) and b.get(k) != a.get(k)]
                gone = [k for k in a if k not in b]
                if diff or gone:
                    tail.append("\n\n".join(
                        [_tr("inject.project_changed")] + diff
                        + [f"── '{k}' — now empty or removed ──" for k in gone]))
            else:
                pm, stats = _project_memory_block(code_project)
                if new is not None:
                    new["pm"] = (pm, stats)
            if pm:
                top.append(pm)
        except Exception as e:
            print(f"[ENGINE] project memory: {e}", file=sys.stderr)
    if new is not None:
        _MEM_SNAPSHOTS[skey] = new
    if top:
        top.insert(0, _tr("claude.memory_intro"))
    return "\n\n".join(top), "\n\n".join(tail)


def _engine_memory_tools():
    out = []
    for name in ENGINE_MEMORY_TOOLS:
        if name not in TOOLS:
            continue
        schema = dict(TOOL_PARAMS.get(name) or {"properties": {}})
        schema.setdefault("type", "object")
        schema.setdefault("properties", {})

        def run(args, _n=name):
            import fed_agent as _fa
            args = args if isinstance(args, dict) else {}
            r = (_fa.args_contract_complaint(_n, args, TOOL_PARAMS.get(_n))
                 or TOOLS[_n]["fn"](args))
            return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False, default=str)
        out.append((name, TOOLS[name].get("desc") or name, schema, run))
    return out


def _engine_turn_worker(req, turn_id, put, cancel_ev, said):
    import hoplita_claude_engine as _ce
    put({"event": "turn_start", "turn_id": turn_id, "tools": 0, "engine": "claude_code"})
    if _turn_local_only(req.local_only, req.code_project):
        put({"event": "error", "iterations": 0,
             "error": "this conversation is local-only, and Claude Code sends "
                      "what it is given to Anthropic: it does not answer here."})
        return
    if not _ce.sdk_available():
        put({"event": "error", "iterations": 0,
             "error": "the Claude Code engine is not installed "
                      "(POST /agent/engine/claude/install)."})
        return
    _blocked = set(req.blocked_tools or [])
    _set_turn_session(req.session_uuid or "", req.code_project or "",
                      conv=req.session or "")
    try:
        _top, _tail = _engine_memory(said or "", (req.code_project or "").strip())
        _said = f"{_tail}\n\n{said or ''}" if _tail else (said or "")
        r = _ce.run_turn(_said, put, cancel_ev.is_set,
                         cwd=(req.code_project or "").strip(),
                         session_id=(req.engine_session or "").strip(),
                         door_blocked=lambda d: _is_off(d, _blocked),
                         system_append=_top,
                         model=(req.engine_model or "").strip(),
                         tools=_engine_memory_tools())
    finally:
        _set_turn_session("", "")
    if cancel_ev.is_set():
        put({"event": "cancelled", "iterations": r.get("tools", 0),
             "engine_session": r.get("session_id", "")})
        return
    if r.get("error") and not r.get("reply"):
        st = _ce.status(fresh=True)
        _no_sign_in = not (st.get("signed_in") or st.get("api_key"))
        hint = (" Claude Code is not signed in on this machine (a sign-in to the "
                "Claude desktop app is not Claude Code's)." if _no_sign_in else "")
        put({"event": "error", "iterations": r.get("tools", 0),
             "error": f"Claude Code: {r['error']}{hint}", "sign_in": _no_sign_in,
             "engine_session": r.get("session_id", "")})
        return
    reply = r.get("reply", "")
    if r.get("error"):
        reply += f"\n\n[Claude Code ended with an error: {r['error']}]"
    put({"event": "reply", "reply": reply, "iterations": r.get("tools", 0),
         "engine": "claude_code", "engine_session": r.get("session_id", ""),
         "engine_cost_usd": r.get("cost_usd"), "turn_record": "", "transcript": []})


@app.get("/agent/engine/claude/status")
def engine_claude_status():
    import hoplita_claude_engine as _ce
    return _ce.status(fresh=True)


@app.post("/agent/engine/claude/install")
def engine_claude_install():
    import hoplita_claude_engine as _ce
    return _ce.install()


class ClaudeLoginReq(BaseModel):
    console: bool = False


class ClaudeLoginCodeReq(BaseModel):
    code: str = ""



class ConvReq(BaseModel):
    conv: str = ""
    to: str = ""
    mode: str = "read"
    title: str = ""
    history: List[Dict[str, Any]] = []
    html: str = ""
    canvas: str = ""
    text: str = ""
    handle: str = ""
    id: Any = ""
    accept: bool = True


def _conv_call(fn):
    try:
        return fn()
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}


@app.post("/agent/conv/copy")
def agent_conv_copy(req: ConvReq):
    import fed_conv
    return _conv_call(lambda: fed_conv.send_copy(req.to.strip().lower(), req.title,
                                                 req.history, req.html, req.canvas))


@app.post("/agent/conv/invite")
def agent_conv_invite(req: ConvReq):
    import fed_conv
    conv = req.conv.strip() or uuid.uuid4().hex
    return _conv_call(lambda: fed_conv.invite(conv, req.to.strip().lower(), req.mode,
                                              req.title, req.html, req.canvas, req.history))


@app.post("/agent/conv/state")
def agent_conv_state(req: ConvReq):
    import fed_conv
    return _conv_call(lambda: fed_conv.push_state(req.conv, req.html, req.canvas, req.title,
                                                  req.history))


@app.post("/agent/conv/say")
def agent_conv_say(req: ConvReq):
    import fed_conv
    return _conv_call(lambda: fed_conv.say(req.conv, req.text))


@app.post("/agent/conv/remove")
def agent_conv_remove(req: ConvReq):
    import fed_conv
    return _conv_call(lambda: fed_conv.remove_guest(req.conv, req.handle))


@app.post("/agent/conv/leave")
def agent_conv_leave(req: ConvReq):
    import fed_conv
    return _conv_call(lambda: fed_conv.leave(req.conv))


@app.post("/agent/conv/end")
def agent_conv_end(req: ConvReq):
    import fed_conv
    return _conv_call(lambda: fed_conv.end_hosted(req.conv))


@app.get("/agent/conv/offers")
def agent_conv_offers():
    import fed_conv
    return _conv_call(lambda: {"ok": True, "offers": fed_conv.offers()})


@app.post("/agent/conv/take")
def agent_conv_take(req: ConvReq):
    import fed_conv
    return _conv_call(lambda: fed_conv.take_offer(req.id, req.accept))


@app.get("/agent/conv/hosted")
def agent_conv_hosted(conv: str = ""):
    import fed_conv
    return {"ok": True, **fed_conv.hosted(conv)}



class McpExtReq(BaseModel):
    name: str
    url: str = ""
    code: str = ""
    state: str = ""


@app.get("/agent/mcp_ext")
def agent_mcp_ext_status():
    return {"servers": _ext_mcp_status()}


@app.post("/agent/mcp_ext/sign_in")
def agent_mcp_ext_sign_in(req: McpExtReq):
    import hoplita_mcp_remote as _rm
    rem = _ext_remote.get(req.name)
    if rem is None or rem.state not in ("sign_in", "connected"):
        _reattach_external_mcp(req.name)
        rem = _ext_remote.get(req.name)
    if rem is None:
        return {"ok": False, "error": f"'{req.name}' is not an HTTP server of [MCP_SERVERS]"}
    if rem.state == "connected":
        return {"ok": True, "connected": True, "tools": len(rem.tools or [])}
    if rem.state != "sign_in":
        return {"ok": False, "error": rem.error or rem.state}
    return {"ok": True, "url": rem.sign_in_url, "redirect": _rm.REDIRECT_URI}


@app.post("/agent/mcp_ext/code")
def agent_mcp_ext_code(req: McpExtReq):
    import hoplita_mcp_remote as _rm
    rem = _ext_remote.get(req.name)
    if rem is None or rem.state != "sign_in":
        return {"ok": False, "error": "no sign-in is waiting for this server"}
    got = _rm.code_from_url(req.url) if req.url else (
        (req.code, req.state or None) if req.code else None)
    if not got:
        return {"ok": False, "error": "that address carries no sign-in code"}
    rem.give_code(*got)
    end = time.time() + 45
    while time.time() < end and rem.state not in ("connected", "failed"):
        time.sleep(0.2)
    return {"ok": rem.state == "connected", "state": rem.state,
            "tools": len(rem.tools or []), "error": rem.error}


class McpExtSaveReq(BaseModel):
    name: str
    value: str
    key: str = ""
    client_id: str = ""
    client_secret: str = ""


@app.post("/agent/mcp_ext/save")
def agent_mcp_ext_save(req: McpExtSaveReq):
    import re as _re
    name = (req.name or "").strip().lower()
    value = (req.value or "").strip()
    if not _re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", name):
        return {"ok": False, "error": "a name of letters, digits, - or _, starting with a letter"}
    if value.startswith(("https://", "http://")):
        value = "http:" + value
    if not value.startswith(_EXT_PREFIXES):
        return {"ok": False, "error": "an address (https://…) or stdio:<command>"}
    if req.client_id.strip() and not value.startswith(("http:", "sse:")):
        return {"ok": False, "error": "a client id is for a server at an address (https://…)"}
    changes = [{"section": "MCP_SERVERS", "key": name, "value": value}]
    if req.key.strip():
        changes.append({"section": "MCP_SERVERS", "key": f"{name}_key", "value": req.key.strip()})
    if req.client_id.strip():
        import hoplita_mcp_remote as _rm
        _remote_auth_save(name, json.dumps({
            "client": _rm.fixed_client(req.client_id, req.client_secret),
            "fixed_client": True}))
    out = tool_edit_my_config(changes=changes, by_person=True)
    if out.get("error"):
        return {"ok": False, "error": out["error"]}
    if req.client_id.strip():
        _reattach_external_mcp(name)
    st = _ext_mcp_status().get(name) or {}
    return {"ok": True, "name": name, **st}


@app.post("/agent/mcp_ext/remove")
def agent_mcp_ext_remove(req: McpExtReq):
    name = (req.name or "").strip().lower()
    changes = [{"section": "MCP_SERVERS", "key": name, "delete": True}]
    if CONFIG and CONFIG.has_option("MCP_SERVERS", f"{name}_key"):
        changes.append({"section": "MCP_SERVERS", "key": f"{name}_key", "delete": True})
    out = tool_edit_my_config(changes=changes, by_person=True)
    _remote_auth_save(name, "")
    return {"ok": not out.get("error"), "error": out.get("error", "")}


@app.post("/agent/mcp_ext/sign_out")
def agent_mcp_ext_sign_out(req: McpExtReq):
    try:
        d = json.loads(_remote_auth_load(req.name) or "{}")
    except Exception:
        d = {}
    keep = {"client": d["client"], "fixed_client": True} if d.get("fixed_client") else None
    _remote_auth_save(req.name, json.dumps(keep) if keep else "")
    return {"ok": True, **_reattach_external_mcp(req.name)}


class GoogleReq(BaseModel):
    client_id: str = ""
    client_secret: str = ""
    products: list = []
    url: str = ""
    email: str = ""


@app.get("/agent/google")
def agent_google():
    return {"ok": True, **_google_status()}


@app.post("/agent/google/client")
def agent_google_client(req: GoogleReq):
    if not req.client_id.strip() or not req.client_secret.strip():
        return {"ok": False, "error": "the client ID and its secret, both"}
    _google().set_client(req.client_id, req.client_secret)
    _google_load()
    return {"ok": True, **_google_status()}


@app.post("/agent/google/products")
def agent_google_products(req: GoogleReq):
    import hoplita_google
    want = [p for p in hoplita_google.PRODUCTS if p in [str(x).lower() for x in req.products]]
    out = tool_edit_my_config(changes=[{"section": "GOOGLE", "key": "products",
                                        "value": ", ".join(want)}], by_person=True)
    if out.get("error"):
        return {"ok": False, "error": out["error"]}
    _google_load()
    return {"ok": True, **_google_status()}


@app.post("/agent/google/sign_in")
def agent_google_sign_in(req: GoogleReq):
    import hoplita_mcp_remote as _rm
    prods = _google_products()
    if not prods:
        return {"ok": False, "error": "turn on at least one product first"}
    try:
        return {"ok": True, "url": _google().sign_in_url(prods), "redirect": _rm.REDIRECT_URI}
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}


@app.post("/agent/google/code")
def agent_google_code(req: GoogleReq):
    try:
        email = _google().finish(req.url)
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}
    _google_load()
    return {"ok": True, "email": email, **_google_status()}


@app.post("/agent/google/remove")
def agent_google_remove(req: GoogleReq):
    _google().remove(req.email)
    _google_load()
    return {"ok": True, **_google_status()}


@app.post("/agent/google/default")
def agent_google_default(req: GoogleReq):
    _google().set_default(req.email)
    _google_load()
    return {"ok": True, **_google_status()}


@app.post("/agent/engine/claude/login")
def engine_claude_login(req: ClaudeLoginReq):
    import hoplita_claude_engine as _ce
    return _ce.login_start(console=req.console)


@app.get("/agent/engine/claude/login")
def engine_claude_login_state():
    import hoplita_claude_engine as _ce
    return _ce.login_state()


@app.post("/agent/engine/claude/login/code")
def engine_claude_login_code(req: ClaudeLoginCodeReq):
    import hoplita_claude_engine as _ce
    return _ce.login_code(req.code)


@app.post("/agent/engine/claude/login/cancel")
def engine_claude_login_cancel():
    import hoplita_claude_engine as _ce
    return _ce.login_cancel()



def _ar_wire():
    import hoplita_ar_jobs as _arj
    if _arj._cfg.get("run_turn"):
        return _arj
    import fed_agent

    def _chat_for(alias):
        _b, _k, _m = _orch_model_endpoint(alias or "base", OrchestrationCtx(endpoint={}))
        if not _m:
            raise _arj.ArError("No model configured for the loop.")

        def _chat(msgs, tools, max_tokens=None):
            return _llm_chat_with_tools(msgs, tools, base_url=_b, api_key=_k, model=_m,
                                        max_tokens=max_tokens)
        return _chat

    def _handle():
        try:
            return fed_tools._store().data.get("handle") or ""
        except Exception:
            return ""

    def _keys():
        try:
            return fed_tools._signing_keys(fed_tools._store())
        except Exception:
            return None, None
    def _call(method, path, payload=None):
        return fed_tools.ar_call(method, path, payload)

    def _endpoint_for(name):
        name = (name or "").strip()
        if name.lower() in ("base", "default"):
            b, k, m = _orch_base_endpoint(OrchestrationCtx(endpoint={}))
            return {"base_url": b, "api_key": k, "model": m} if m else None
        pool = {a: m for a, m in _model_pool().items() if not m.get("via")}
        for a, m in pool.items():
            if a.lower() == name.lower():
                return dict(m)
        for m in pool.values():
            if (m.get("model") or "") == name:
                return dict(m)
        return None

    def _chat_with(ep):
        def _chat(msgs, tools, max_tokens=None):
            return _llm_chat_with_tools(msgs, tools, base_url=ep["base_url"],
                                        api_key=ep.get("api_key") or "", model=ep.get("model"),
                                        max_tokens=max_tokens, temperature=0.0)
        return _chat

    _arj.configure(fed_agent.run_agentic_turn, _chat_for, fed_agent._execute_tool,
                   lambda: _turn_tool_policy(), _handle, _keys,
                   call=_call, key_for=fed_tools.ar_sign_pub, endpoint_for=_endpoint_for,
                   chat_with=_chat_with)
    return _arj


def _ar_call(fn):
    import hoplita_ar_jobs as _arj
    try:
        return fn(_ar_wire())
    except (_arj.ArError, _ar_mod.CardError, _ar_mod.StoreError) as e:
        return {"error": str(e)}


@app.get("/ar/cards")
def ar_cards_list():
    return _ar_call(lambda j: {"cards": j.cards(), "me": j._me()})


@app.get("/ar/models")
def ar_models():
    out = []
    try:
        b, _k, m = _orch_base_endpoint(OrchestrationCtx(endpoint={}))
        out.append({"alias": "base", "model": m or ""})
    except Exception:
        out.append({"alias": "base", "model": ""})
    for a, m in _model_pool().items():
        if a and a.lower() != "base":
            out.append({"alias": a, "model": m.get("model") or ""})
    return {"models": out}


@app.get("/ar/children")
def ar_children():
    got = fed_tools.tool_fed_list_children()
    kids = [{"handle": c.get("handle") or "", "online": bool(c.get("online"))}
            for c in (got.get("children") or []) if c.get("handle")]
    if got.get("ok"):
        _MY_CHILDREN["handles"] = {k["handle"].lower() for k in kids}
        _MY_CHILDREN["at"] = time.time()
    return {"children": kids}


@app.get("/ar/card")
def ar_card_get(key: str, last: int = 20):
    return _ar_call(lambda j: j.show(key, last))


class ArPublishReq(BaseModel):
    card: dict


@app.post("/ar/card/publish")
def ar_card_publish(req: ArPublishReq):
    return _ar_call(lambda j: {"key": j.publish(req.card)})


class ArLoopReq(BaseModel):
    key: str
    action: str
    model: str = "base"


@app.post("/ar/loop")
def ar_loop(req: ArLoopReq):
    if req.action == "start":
        return _ar_call(lambda j: j.start(req.key, req.model))
    if req.action == "stop":
        return _ar_call(lambda j: j.stop(req.key))
    return {"error": "action must be 'start' or 'stop'"}


@app.get("/ar/explore")
def ar_explore(q: str = ""):
    return _ar_call(lambda j: {"cards": j.explore(q)})


@app.get("/ar/peek")
def ar_peek(key: str):
    return _ar_call(lambda j: j.peek(key))


class ArPinReq(BaseModel):
    repo: str = ""
    image: str = ""


@app.post("/ar/pin")
def ar_pin(req: ArPinReq):
    return _ar_call(lambda j: j.pin(req.repo, req.image))


class ArKeyReq(BaseModel):
    key: str
    handle: str = ""
    allow: bool = False
    note: str = ""


@app.post("/ar/join")
def ar_join(req: ArKeyReq):
    return _ar_call(lambda j: j.join(req.key))


@app.post("/ar/leave")
def ar_leave(req: ArKeyReq):
    return _ar_call(lambda j: j.leave(req.key))


@app.get("/ar/members")
def ar_members(key: str):
    return _ar_call(lambda j: j.members(key))


@app.post("/ar/decide")
def ar_decide(req: ArKeyReq):
    return _ar_call(lambda j: j.decide(req.key, req.handle, req.allow))


@app.post("/ar/finish")
def ar_finish(req: ArKeyReq):
    return _ar_call(lambda j: j.finish(req.key, req.note))


@app.get("/ar/attempt")
def ar_attempt(key: str, id: int):
    return _ar_call(lambda j: j.attempt(key, id))


class ArDesignReq(BaseModel):
    repo: str
    messages: list
    model: str = "base"
    draft: dict | None = None
    door: str = "mine"


@app.post("/ar/design")
def ar_design(req: ArDesignReq):
    return _ar_call(lambda j: j.design(req.repo, req.messages, req.model or "base",
                                       draft=req.draft, door=req.door or "mine"))


class ArAskReq(BaseModel):
    key: str
    question: str
    history: list = []
    model: str = "base"


@app.post("/ar/ask")
def ar_ask(req: ArAskReq):
    return _ar_call(lambda j: j.ask(req.key, req.question, req.history, req.model or "base"))


class ArJudgeReq(BaseModel):
    criteria: str
    items: list
    model: str = "base"
    context: str = ""


@app.post("/ar/judge")
def ar_judge(req: ArJudgeReq):
    return _ar_call(lambda j: j.judge(req.criteria, req.items, req.model or "base",
                                      context=req.context))


@app.post("/ar/try")
def ar_try(req: ArPublishReq):
    return _ar_call(lambda j: j.try_evaluator(req.card))


@app.post("/ar/export")
def ar_export(req: ArKeyReq):
    return _ar_call(lambda j: j.export(req.key))


@app.post("/ar/sync")
def ar_sync():
    return _ar_call(lambda j: j.sync())


@app.post("/ar/verify")
def ar_verify(req: ArKeyReq):
    def _go(j):
        if j.status(req.key)["state"] == "running":
            return {"error": "the card's loop is running and verifies between its attempts"}
        return {"result": j.verify_once(req.key)}
    return _ar_call(_go)


class AgentToolResultReq(BaseModel):
    turn_id: str
    call_id: str
    result: str

@app.post("/agent/tool_result")
def agent_tool_result(req: AgentToolResultReq):
    with _AGENT_TOOL_WAITS_LOCK:
        waiter = _AGENT_TOOL_WAITS.get((req.turn_id, req.call_id))
    if waiter is None:
        return {"accepted": False,
                "error": f"nobody is waiting ({req.turn_id}, {req.call_id}) — "
                         "turn cancelled or timeout?"}
    try:
        waiter.put_nowait(req.result)
        return {"accepted": True}
    except Exception as e:
        return {"accepted": False, "error": str(e)}



def _conversation_text(history, per_message=500, keep_last=None):
    lines = []
    for m in history or []:
        role = m.get("role")
        if role not in ("user", "assistant"):
            continue
        content = m.get("content", "")
        if isinstance(content, list):
            content = " ".join(p.get("text", "") for p in content
                               if isinstance(p, dict) and p.get("type") == "text")
        if isinstance(content, str) and content.strip():
            lines.append(f"{role}: {content.strip()[:per_message]}")
    return lines[-keep_last:] if keep_last else lines


def _distill_json(system, user, max_tokens=None):
    try:
        r_ = _llm_call_json(user, max_tokens=max_tokens, timeout=90,
                            breaker=False, _who="DISTILL", system=system)
        return r_ if isinstance(r_, dict) else None
    except Exception as e:
        print(f"[DISTILL] {e}")
        return None

def _distill_facts(history):
    lines = _conversation_text(history)
    if not lines:
        return 0
    CHUNK_CHARS = 6000
    chunks, cur, cur_len = [], [], 0
    for line in lines:
        if cur_len + len(line) > CHUNK_CHARS and cur:
            chunks.append("\n".join(cur))
            cur, cur_len = [], 0
        cur.append(line)
        cur_len += len(line) + 1
    if cur:
        chunks.append("\n".join(cur))

    saved = 0
    _live = _live_facts()
    for chunk in chunks:
        system = _tr("prompts.fact_extractor")
        _rel = rank_by_words(chunk[:4000], _live, lambda f: f.get("text", ""), k=40)
        _rel = [h for h in _rel if h.get("score", 0) > 0] or sorted(
            _live, key=lambda f: f.get("ts", ""), reverse=True)[:40]
        known = "\n".join(f"- {f.get('text', '')}" for f in _rel)
        if known:
            system += _tr("prompts.fact_extractor_existing", existing=known[:3000])
        data = _distill_json(system, _tr("prompts.fact_extractor_user", convo=chunk))
        for f in ((data or {}).get("facts") or []):
            text = str(f.get("text", "")).strip()
            if len(text) < 5:
                continue
            try:
                _rep = {}
                if _add_fact(text, f.get("tags") or ["auto_extract"],
                             kind=f.get("kind", "durable"), report=_rep,
                             life=str(f.get("life") or "").strip().lower(),
                             until=f.get("until")) is not None \
                        and _rep.get("action") != "same":
                    saved += 1
            except Exception as e:
                print(f"[DISTILL] fact: {e}")
    return saved


def _distill_lessons(history):
    lines = _conversation_text(history, keep_last=50)
    if not lines:
        return 0
    data = _distill_json(_tr("prompts.tone_lessons"),
                         _tr("rag.conv_label", convo="\n".join(lines)))
    saved = 0
    for l in ((data or {}).get("lessons") or []):
        text = str(l.get("text", "")).strip()
        if len(text) < 5:
            continue
        try:
            _add_lesson_with_consolidation(
                {"text": text, "tags": l.get("tags") or ["tone"],
                 "confidence": float(l.get("confidence", 0.7) or 0.7)}, "tone")
            saved += 1
        except Exception as e:
            print(f"[DISTILL] lesson: {e}")
    return saved


def _ctx_window_now():
    try:
        _eb, _ek, _em = _resolve_endpoint("API")
        return int(agent_context_limit(_eb, _ek or "", _em or "").get("limit", 0) or 0)
    except Exception:
        return 0


def _session_history_fit(history, window_tokens):
    hist = [m for m in (history or []) if isinstance(m, dict)
            and m.get("role") in ("user", "assistant", "tool")]
    starts = [i for i, m in enumerate(hist)
              if m.get("role") == "user" and not m.get("tool_call_id")]
    budget = (window_tokens or 65536) * 3 // 2
    size = lambda h: len(json.dumps(h, ensure_ascii=False, default=str))
    cut = 0
    while hist[cut:] and size(hist[cut:]) > budget:
        nxt = [i for i in starts if i > cut]
        cut = nxt[0] if nxt else len(hist)
    kept = hist[cut:]
    if cut:
        n = sum(1 for i in starts if i < cut)
        kept.insert(0, {"role": "user", "content":
                        f"[{n} earlier turn(s) of this conversation do not fit "
                        f"here and are left out.]"})
    return kept


def _session_run_turn(**kw):
    import fed_agent
    emit = kw.get("on_event")
    box = {}
    history = kw.pop("history", None)
    question = kw.get("user_message")
    if history and kw.get("messages") is None and question is not None:
        past = _session_history_fit(history, _ctx_window_now())
        if past:
            system = kw.pop("system", None)
            kw.pop("user_message", None)
            kw["messages"] = (([{"role": "system", "content": system}] if system else [])
                              + past + [{"role": "user", "content": question}])

    def on_event(ev):
        if ev.get("event") == "tokens":
            if "limit" not in box:
                try:
                    _eb, _ek, _em = _resolve_endpoint("API")
                    box["limit"] = int(agent_context_limit(_eb, _ek or "", _em or "")
                                       .get("limit", 0) or 0)
                    box["model"] = _em or ""
                except Exception:
                    box["limit"], box["model"] = 0, ""
            ev = dict(ev, context_limit=box["limit"], model=ev.get("model") or box["model"])
        return emit(ev)

    if emit is not None:
        kw["on_event"] = on_event
    return fed_agent.run_agentic_turn(**kw)


@app.get("/agent/context_limit")
def agent_context_limit(base_url: str = "", api_key: str = "", model: str = ""):
    if not base_url:
        base_url, api_key, model = _resolve_endpoint("API")
    for name, m in _model_pool().items():
        if model and m.get("model") == model and CONFIG:
            _ms = model_section(CONFIG, name)
            n = CONFIG.getint(_ms, "context_length", fallback=0) if _ms else 0
            if n > 0:
                return {"limit": n, "source": f"[MODEL:{name}] context_length"}
    ck = f"{base_url}|{model}"
    hit = _CTX_LIMIT_CACHE.get(ck)
    if hit and time.time() - hit[1] < CTX_LIMIT_TTL:
        return {"limit": hit[0], "source": "cache"}

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    root = base_url[:-3] if base_url.endswith("/v1") else base_url
    limit, source = 0, "unknown"
    try:
        r = _http().get(root.rstrip("/") + "/props", headers=headers, timeout=5)
        if r.status_code == 200:
            d = r.json()
            limit = int((d.get("default_generation_settings") or {}).get("n_ctx")
                        or d.get("n_ctx") or 0)
            source = "/props"
    except Exception:
        pass
    if limit <= 0:
        _ow = _ollama_window(base_url, api_key, model)
        if _ow > 0:
            return {"limit": _ow, "source": "/api/ps"}
    if limit <= 0:
        try:
            r = _http().get(base_url.rstrip("/") + "/models", headers=headers,
                            timeout=5)
            if r.status_code == 200:
                _j = r.json() or {}
                data = [d for d in (_j.get("data") or _j.get("models") or []) if isinstance(d, dict)]
                _own = next((d for d in data if model and model in (d.get("id"), d.get("name"), d.get("model"))),
                            data[0] if data else {})
                limit = _window_of(_own)
                source = "/models"
        except Exception:
            pass
    if limit <= 0:
        try:
            r = _http().get(root.rstrip("/") + "/info", headers=headers, timeout=5)
            if r.status_code == 200:
                _i = r.json() or {}
                limit = int(_i.get("max_total_tokens") or _i.get("max_input_length") or 0)
                source = "/info"
        except Exception:
            pass
    if limit > 0:
        _CTX_LIMIT_CACHE[ck] = (limit, time.time())
        return {"limit": limit, "source": source}
    if CONFIG:
        n = CONFIG.getint("CHAT", "context_length", fallback=0)
        if n > 0:
            return {"limit": n, "source": "[CHAT] context_length"}
        if CONFIG.has_option("CHAT", "num_ctx"):
            return {"limit": 0, "source": "[CHAT] num_ctx is dead — "
                                          "rename it to context_length"}
    return {"limit": 0, "source": "unknown"}


_CTX_LIMIT_CACHE = {}
CTX_LIMIT_TTL = 60
_LAST_TURN_EP = {}

_WINDOW_KEYS = ("max_model_len", "context_length", "context_window",
                "max_context_length", "n_ctx", "max_seq_len", "max_tokens_context")


def _window_of(entry):
    for src in (entry, entry.get("meta") if isinstance(entry.get("meta"), dict) else {},
                entry.get("top_provider") if isinstance(entry.get("top_provider"), dict) else {}):
        for k in _WINDOW_KEYS:
            try:
                n = int((src or {}).get(k) or 0)
            except (TypeError, ValueError):
                n = 0
            if n >= 1024:
                return n
    return 0


class MemoryDistillReq(BaseModel):
    history: List[Dict[str, Any]] = []
    kinds: List[str] = ["facts", "lessons"]


@app.post("/memory/distill")
def memory_distill(req: MemoryDistillReq):
    out = {"facts": 0, "lessons": 0}
    if "facts" in req.kinds:
        out["facts"] = _distill_facts(req.history)
    if "lessons" in req.kinds:
        out["lessons"] = _distill_lessons(req.history)
    return out


_COMPACT_SLICE_CHARS = 20000


class MemoryCompactReq(BaseModel):
    messages: List[Dict[str, Any]] = []
    keep_recent: int = 6
    summary: str = ""
    endpoint: dict = {}
    conv: List[str] = []
    code_project: str = ""


@app.get("/memory/proposals")
def memory_proposals():
    rows = [r for r in _proposals_rows() if r.get("status") == "pending"]
    rows.sort(key=lambda r: r.get("created", ""), reverse=True)
    return {"proposals": rows, "pending": len(rows)}


class CurateReq(BaseModel):
    limit: int = 0
    kinds: List[str] = []
    recheck_days: int = _CURATE_RECHECK_DAYS


@app.post("/memory/curate")
def memory_curate(req: CurateReq):
    return curate_memory(limit=(req.limit or None) if req.limit >= 0 else -1,
                         kinds=req.kinds or None,
                         recheck_days=req.recheck_days)


@app.get("/memory/review/progress")
def memory_review_progress():
    p = dict(_REVIEW_PROGRESS)
    now = time.time()
    p["elapsed"] = round(now - p.pop("since"), 1) if p["running"] else 0
    p["still"] = round(now - p.pop("moved"), 1) if p["running"] else 0
    return p


@app.post("/memory/review")
def memory_review_now(req: CurateReq):
    return memory_review(facts=(req.limit or None) if req.limit >= 0 else -1)


class TokensAdd(BaseModel):
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0


@app.get("/stats/tokens")
def stats_tokens():
    return tokens_stats()


@app.post("/stats/tokens/reset")
def stats_tokens_reset():
    return tokens_reset()


@app.post("/stats/tokens/add")
def stats_tokens_add(req: TokensAdd):
    _count_tokens(req.model, {"prompt_tokens": req.prompt_tokens,
                              "completion_tokens": req.completion_tokens})
    return {"ok": True}


def _weigh_prompt(msgs):
    blocks = []
    for m in (msgs or []):
        c = m.get("content")
        if not isinstance(c, str) or not c.strip():
            continue
        pieces = (c.split("\n\n---\n\n") if m.get("role") == "user"
                  else [c])
        for piece in pieces:
            if not piece.strip():
                continue
            import fed_agent
            _lines = [l_ for l_ in piece.strip().splitlines() if l_.strip()]
            if _lines and _lines[0].strip().startswith(fed_agent.HARNESS_TAGS) \
                    and len(_lines) > 1:
                _lines = _lines[1:]
            head = (_lines[0] if _lines else "").strip()
            blocks.append({"role": m.get("role", ""), "head": head[:80],
                           "chars": len(piece),
                           "tokens": _estimate_prompt_tokens(
                               [{"role": m.get("role", ""), "content": piece}])})
    _deferred = bool(CONFIG.getboolean("AGENTIC", "defer_tool_schemas",
                                       fallback=True)) if CONFIG else True
    _all = (get_tools() or {}).get("tools") or []
    if _deferred:
        _hot = set(hot_tools()) | {"load_tools"}
        _carried = [t for t in _all
                    if ((t.get("function") or {}).get("name") in _hot)]
        try:
            _shelf = tool_catalogue(hot_tools())
            _shelf = _shelf if isinstance(_shelf, str) else json.dumps(_shelf)
        except Exception:
            _shelf = ""
        if _shelf:
            blocks.append({"role": "system", "head": "🧰 tool catalogue (shelf)",
                           "chars": len(_shelf),
                           "tokens": _estimate_prompt_tokens(
                               [{"role": "system", "content": _shelf}])})
    else:
        _carried, _shelf = _all, ""
    _heavy = []
    for _spec in _carried:
        _f = _spec.get("function") or {}
        try:
            _heavy.append({"name": _f.get("name", "?"),
                           "chars": len(json.dumps(_spec))})
        except Exception:
            pass
    _heavy.sort(key=lambda x: -x["chars"])
    blocks.sort(key=lambda b: -b["chars"])
    _msg_tokens = sum(b["tokens"] for b in blocks)
    _tool_tokens = max(0, _estimate_prompt_tokens([], _carried) - 1)
    return {"total_tokens": _msg_tokens + _tool_tokens,
            "deferred_schemas": _deferred,
            "messages": {"tokens": _msg_tokens,
                         "chars": sum(b["chars"] for b in blocks),
                         "blocks": len(blocks)},
            "tools": {"carried": len(_carried), "of": len(_all),
                      "tokens": _tool_tokens, "heaviest": _heavy[:15]},
            "by_block": blocks}


@app.get("/agent/prompt_budget")
def agent_prompt_budget(text: str = "hola"):
    try:
        msgs, _meta = prepare_turn_messages(
            [{"role": "user", "content": text or "hola"}])
    except Exception as e:
        return {"error": f"could not prepare the turn: {e}"}
    return {"question": text or "hola", **_weigh_prompt(msgs)}


class ContextMapReq(BaseModel):
    messages: List[Dict[str, Any]] = []
    code_project: str = ""


@app.post("/agent/context_map")
def agent_context_map(req: ContextMapReq):
    msgs = list(req.messages or [])
    if not msgs or msgs[-1].get("role") != "user":
        msgs.append({"role": "user", "content": "…"})
    try:
        prepared, _meta = prepare_turn_messages(msgs, code_project=req.code_project)
    except Exception as e:
        return {"error": f"could not prepare the turn: {e}"}
    out = _weigh_prompt(prepared)
    out["history"] = {"messages": len(req.messages or []),
                      "tokens": _estimate_prompt_tokens(req.messages or [])}
    _by_role = {}
    for m in (req.messages or []):
        r = m.get("role", "?")
        _by_role[r] = _by_role.get(r, 0) + _estimate_prompt_tokens([m])
    out["history"]["by_role"] = _by_role
    return out



@app.get("/memory/autolog")
def memory_autolog(limit: int = 20):
    rows = sorted(_autolog_rows(), key=lambda r: r.get("ts", ""), reverse=True)
    return {"entries": rows[:max(1, int(limit))],
            "pending_undo": sum(1 for r in rows if not r.get("undone")),
            "last_run": (_get_sql().meta_get("curate:last")
                         if _get_sql() is not None else "") or ""}


@app.post("/memory/autolog/{entry_id}/undo")
def memory_autolog_undo(entry_id: str):
    return memory_undo(entry_id)


class ProposalDecision(BaseModel):
    accept: bool = False


@app.post("/memory/proposals/{pid}")
def memory_proposal_decide(pid: str, req: ProposalDecision):
    sql = _get_sql()
    if sql is None:
        return {"error": "store unavailable"}
    row = next((r for r in _proposals_rows() if r.get("id") == pid), None)
    if row is None:
        return {"error": "not found"}
    if not req.accept:
        if row.get("action") == "ask":
            row["status"] = "kept"
            row["decided"] = _chat_now_iso()
            sql.upsert("memory_proposals", pid, row)
            with _facts_lock:
                for f in _facts_data:
                    if f.get("id") == row.get("target_id"):
                        f["last_seen"] = datetime.now().isoformat()
                        f["life_v"] = _LIFE_V
                _save_facts_to_disk()
            return {"kept": True}
        row["status"] = "rejected"
        row["decided"] = _chat_now_iso()
        sql.upsert("memory_proposals", pid, row)
        return {"rejected": True}
    fact_ = next((f for f in _facts_data
                  if f.get("id") == row.get("target_id")), None)
    if fact_ is None:
        row["status"] = "gone"
        sql.upsert("memory_proposals", pid, row)
        return {"error": "that fact no longer exists"}
    images = _apply_fact_change(row, fact_)
    row["status"] = "applied"
    row["decided"] = _chat_now_iso()
    sql.upsert("memory_proposals", pid, row)
    return {"applied": True, "action": row["action"], "touched": len(images)}


def _apply_fact_change(row, fact_):
    images = []
    if row["action"] in ("retire", "prune", "fade", "ask"):
        near = _fact_near(fact_["id"])
        b = _archive_fact(fact_["id"], row["action"])
        if b:
            images.append(b)
            if row["action"] == "retire":
                _fact_changed(fact_["id"], b.get("text", ""), "", near=near)
    elif row["action"] == "merge":
        images.append(dict(fact_))
        _update_fact(fact_["id"], text=row["new_text"])
        with _facts_lock:
            _abs = [f for f in _facts_data
                    if f.get("id") in set(row.get("absorbed") or [])]
            _h = next((f for f in _facts_data if f["id"] == fact_["id"]), None)
            if _h is not None and _abs:
                _h["hits"] = max([_h.get("hits", 1)]
                                 + [a.get("hits", 1) for a in _abs])
        for a in list(row.get("absorbed") or []):
            if a != fact_["id"]:
                b = _archive_fact(a, "merged", by=fact_["id"])
                if b:
                    images.append(b)
                    _seen = {i.get("id") for i in images}
                    images += [i for i in _fact_inherit(a, fact_["id"]) if i.get("id") not in _seen]
        _save_facts_to_disk()
    else:
        images.append(dict(fact_))
        _update_fact(fact_["id"], text=row["new_text"])
        _fact_changed(fact_["id"], images[-1].get("text", ""), row["new_text"])
        with _facts_lock:
            _h = next((f for f in _facts_data if f["id"] == fact_["id"]), None)
            if _h is not None:
                _h["kind"] = "durable"
        _save_facts_to_disk()
    return images


def _apply_curator_proposals(pids):
    sql = _get_sql()
    if sql is None or not pids:
        return []
    done = []
    rows = {r.get("id"): r for r in _proposals_rows()}
    for pid in pids:
        row = rows.get(pid)
        if not row or row.get("status") != "pending" or row.get("action") == "ask":
            continue
        fact_ = next((f for f in _facts_data if f.get("id") == row.get("target_id")), None)
        if fact_ is None or not _fact_live(fact_):
            continue
        images = _apply_fact_change(row, fact_)
        row["status"] = "applied"
        row["decided"] = _chat_now_iso()
        row["by"] = "curator"
        sql.upsert("memory_proposals", pid, row)
        entry = _autolog("facts_" + row["action"],
                         {"action": row["action"], "fact": row.get("target_text", "")[:160],
                          "new_text": (row.get("new_text") or "")[:160],
                          "why": (row.get("why") or "")[:200]},
                         {"facts_before": images, "proposal": pid})
        done.append({"proposal": pid, "action": row["action"], "entry": (entry or {}).get("id")})
    return done


_SUMMARY_MARK = "[SUMMARY"


def _summary_head_line(n, since=""):
    return ("%s — %d earlier message(s), compacted%s. The originals are in the "
            "conversation log, verbatim: search them by words (recall) — they "
            "were not copied anywhere else.]"
            % (_SUMMARY_MARK, int(n), (" since " + since) if since else ""))


def _summary_head_parse(head):
    import re as _re
    txt = str(head or "")
    m = _re.search(r"—\s*(\d+)\s+earlier message", txt)
    n = int(m.group(1)) if m else 0
    m2 = _re.search(r"compacted since ([^.\]]+)", txt)
    return ((m2.group(1).strip() if m2 else ""), n)


def _log_first_ts(session_ids):
    try:
        sql = _get_sql()
        if sql is None or not getattr(sql, "fts", False):
            return ""
        for sid in [i for i in (session_ids or []) if i]:
            with sql._lock:
                r = sql._conn.execute(
                    "SELECT min(ts) FROM msgs_fts WHERE session = ? AND ts != ''",
                    (str(sid),)).fetchone()
            if r and r[0]:
                return str(r[0])[:16].replace("T", " ")
    except Exception:
        pass
    return ""


_SPEC_CAPTURE_PROMPT = (
    "You keep the 'spec' of a software project: its settled truths, one short "
    "line each. Below are the current spec and then what the user said in a "
    "part of the conversation that is about to be folded into a summary. List "
    "each thing the user stated or corrected about how this project or its "
    "system works, or how it must behave, that the spec does not already say. "
    "Only facts about the system that the user gave as true: not requests, not "
    "plans, not ideas they were weighing, not opinions about the work, not "
    "what was done. One line each, starting with '- ', in the user's own "
    "terms, at most 12. If there is none, reply exactly NONE.")
_SPEC_CAPTURE_SAID_CHARS = 30000
_SPEC_CAPTURE_LINES = 12


def _spec_from_folded(root, old, ep):
    import fed_agent as _fa
    cat = _project_resolve(root)
    if not cat:
        return []
    said = []
    for m in old or []:
        if m.get("role") != "user":
            continue
        txt = (_fa.user_said(m) or "").strip()
        if txt:
            said.append(txt)
    if not said:
        return []
    text = "\n\n".join(said)[-_SPEC_CAPTURE_SAID_CHARS:]
    _t0 = time.time()
    spec = ((_project_note(cat, "spec") or {}).get("content") or "").strip()
    msgs = [{"role": "system", "content": _SPEC_CAPTURE_PROMPT},
            {"role": "user", "content": "[CURRENT SPEC]\n" + (spec or "(empty)")
             + "\n\n[WHAT THE USER SAID]\n" + text}]
    out = ""
    for _attempt in range(2):
        raw = _llm_chat_with_tools(
            msgs, None, temperature=0.2, timeout=_compact_timeout(),
            base_url=ep.get("base_url"), api_key=ep.get("api_key"),
            model=ep.get("model"))
        m = raw.get("message") or {}
        out = _strip_think(m.get("content", "") or "").strip()
        if out:
            break
        msgs.append({"role": "assistant",
                     "content": m.get("reasoning_content", "") or m.get("reasoning", "") or ""})
        msgs.append({"role": "user", "content": _tr("inject.answer_after_thinking")})
    if not out or out.upper().startswith("NONE"):
        return []
    lines = []
    for ln in out.splitlines():
        ln = ln.strip()
        if ln[:1] in ("-", "*"):
            ln = ln[1:].strip()
            if ln:
                lines.append(ln[:200])
    lines = lines[:_SPEC_CAPTURE_LINES]
    added = []
    for ln in lines:
        r = tool_project_write(root, "spec", ln)
        if isinstance(r, dict) and r.get("ok"):
            added.append(ln)
    if added:
        print(f"[COMPACT] spec of '{cat}': {len(added)} line(s) the user had "
              f"established, in {time.time() - _t0:.1f} s")
    return added


def _summarise_lines(lines, summary="", ep=None):
    ep = ep or {}
    summary = (summary or "").strip()
    _slices, _cur, _size = [], [], 0
    for _ln in lines:
        if _cur and _size + len(_ln) + 2 > _COMPACT_SLICE_CHARS:
            _slices.append(_cur)
            _cur, _size = [], 0
        _cur.append(_ln)
        _size += len(_ln) + 2
    if _cur:
        _slices.append(_cur)
    for _k, _sl in enumerate(_slices):
        _msgs = [{"role": "system", "content": _tr("prompts.compactor")}]
        if summary:
            _msgs.append({"role": "user",
                          "content": "[ALREADY SUMMARISED — carry it forward, do "
                                     "not re-summarise it]:\n" + summary})
        _msgs.append({"role": "user", "content": "\n\n".join(_sl)})
        _part, _why_slice = "", ""
        for _attempt in range(2):
            try:
                raw = _llm_chat_with_tools(
                    _msgs, None, temperature=0.3, timeout=_compact_timeout(),
                    base_url=ep.get("base_url"), api_key=ep.get("api_key"),
                    model=ep.get("model"))
                _m = raw.get("message") or {}
                _part = _strip_think(_m.get("content", "") or "")
                _reason = _m.get("reasoning_content", "") or _m.get("reasoning", "") or ""
                if _part.strip():
                    break
                _why_slice = (f"the model returned only reasoning "
                              f"({len(_reason)} chars), no summary"
                              if _reason else "the model returned an empty summary")
                if _attempt == 0:
                    _msgs.append({"role": "assistant", "content": _reason or ""})
                    _msgs.append({"role": "user",
                                  "content": _tr("inject.answer_after_thinking")})
            except Exception as e:
                _why_slice = str(e)[:160]
                break
        if not _part.strip():
            _fail_why = f"slice {_k + 1}/{len(_slices)}: {_why_slice or 'no summary'}"
            print(f"[COMPACT] summary failed ({_fail_why})")
            return "", _fail_why
        summary = _part
    return summary, ("" if summary.strip() else "nothing to summarise")


@app.post("/memory/compact")
def memory_compact(req: MemoryCompactReq):
    keep = max(1, req.keep_recent)
    hist = req.messages or []
    if len(hist) <= keep + 2:
        return {"compacted": False, "messages": hist, "why": "little to compact"}
    import fed_agent as _fa
    cut = max(1, len(hist) - keep)
    _floor = max(1, len(hist) - keep * 4)
    while cut > _floor and not (hist[cut].get("role") == "user"
                                and _fa.user_said(hist[cut])):
        cut -= 1
    old, recent = hist[:cut], hist[cut:]

    prior, first_ts, n_prior = "", "", 0
    if old and old[0].get("role") == "system" \
            and str(old[0].get("content", "")).lstrip().startswith(_SUMMARY_MARK):
        _h = str(old.pop(0).get("content", ""))
        prior = _h.split("\n", 1)[-1].strip()
        first_ts, n_prior = _summary_head_parse(_h)
        if not old:
            return {"compacted": False, "messages": hist,
                    "why": "only the previous summary left to compact"}

    _lines = [f"[{m.get('role','?')}]: {m.get('content','')}"
              for m in old if isinstance(m.get("content"), str)]
    dump = "\n\n".join(_lines)
    if not dump.strip():
        return {"compacted": False, "messages": hist, "why": "nothing readable"}
    _ids = [i for i in (req.conv or []) if (i or "").strip()]
    if not first_ts:
        first_ts = _log_first_ts(_ids)

    ep = req.endpoint or {}
    summary = (prior or "").strip()
    _fail_why = ""
    if (getattr(req, "summary", "") or "").strip():
        summary = req.summary.strip()
    else:
        summary, _fail_why = _summarise_lines(_lines, summary, ep)
    if not summary.strip():
        return {"compacted": False, "messages": hist,
                "why": _fail_why or "summary failed"}

    n_total = n_prior + len(old)
    head_line = _summary_head_line(n_total, first_ts)
    head = {"role": "system", "content": head_line + "\n" + summary}

    try:
        _sql = _get_sql()
        if _sql is not None and getattr(_sql, "fts", False):
            _sql.log_message(_ids[0] if _ids else "", _sql.ROLE_SUMMARY,
                             head["content"],
                             ts=datetime.now().isoformat())
    except Exception as e:
        print(f"[COMPACT] could not log the summary: {e}")

    _recent_blocks = sorted(
        ({"role": m.get("role", ""),
          "head": str(m.get("content", "")).strip().split("\n", 1)[0][:60],
          "tokens": _estimate_prompt_tokens([m])}
         for m in recent if isinstance(m.get("content"), str)),
        key=lambda b: -b["tokens"])
    _spec_added = []
    if (req.code_project or "").strip():
        try:
            _spec_added = _spec_from_folded(req.code_project.strip(), old, ep)
        except Exception as e:
            print(f"[COMPACT] spec capture failed: {e}", file=sys.stderr)
    return {"compacted": True, "messages": [head] + recent,
            "spec_added": _spec_added,
            "replaced": len(old), "summarised_total": n_total,
            "since": first_ts,
            "tokens_before": _estimate_prompt_tokens(hist),
            "tokens_after": _estimate_prompt_tokens([head] + recent),
            "recent_tokens": _estimate_prompt_tokens(recent),
            "recent_heaviest": _recent_blocks[:3]}


class PlanAckReq(BaseModel):
    ack_id: str
    decision: str = "cancel"
    feedback: str = ""
    goal: str = ""
    subtasks: Optional[List[Dict[str, Any]]] = None
    allow_expand: bool = False


@app.post("/agent/plan_ack")
def agent_plan_ack(req: PlanAckReq):
    with _PLAN_ACKS_LOCK:
        entry = _PLAN_ACKS.get(req.ack_id)
    if entry is None:
        return {"accepted": False,
                "error": f"no plan is waiting on '{req.ack_id}' — "
                         "cancelled, or it timed out"}
    try:
        entry["q"].put_nowait({"decision": req.decision,
                               "feedback": req.feedback,
                               "subtasks": req.subtasks,
                               "goal": req.goal,
                               "allow_expand": req.allow_expand})
        return {"accepted": True}
    except Exception as e:
        return {"accepted": False, "error": str(e)}


class CouncilAckReq(BaseModel):
    ack_id: str
    decision: str = "stop"


@app.post("/agent/council_ack")
def agent_council_ack(req: CouncilAckReq):
    with _COUNCIL_ACKS_LOCK:
        entry = _COUNCIL_ACKS.get(req.ack_id)
    if entry is None:
        return {"accepted": False,
                "error": f"no council is waiting on '{req.ack_id}' — "
                         "it stopped, or it timed out"}
    try:
        entry["q"].put_nowait({"decision": req.decision})
        return {"accepted": True}
    except Exception as e:
        return {"accepted": False, "error": str(e)}


class ChildToolsForReq(BaseModel):
    capabilities: List[str] = []


@app.post("/child/tools_for")
def child_tools_for(req: ChildToolsForReq):
    try:
        return {"tools": sorted(_pack_tool_names(
            {"capabilities": list(req.capabilities or [])}, terminal=True))}
    except Exception as e:
        return {"tools": [], "error": str(e)}


class ChildDesignReq(BaseModel):
    description: str
    name: str = ""


_CHILD_DESIGN_SYSTEM = (
    "You design a LOCAL child of this user: a specialised sub-agent that runs "
    "on their machine, defined by a pack. From the user's description, write "
    "the pack as ONE JSON object with these keys:\n"
    "  name: short, letters/digits/space/._- only, max 48, no '@' (keep the "
    "user's name if they gave one);\n"
    "  avatar: one emoji;\n"
    "  role: the prompt it lives by, in the second person, in the language of "
    "the description: what it is, what it knows, how it works, what it "
    "delivers and what it refuses. Concrete, a few paragraphs, no filler;\n"
    "  capabilities: the fewest of the given capabilities its work needs;\n"
    "  notes_folders: only folders from the given list that its work touches, "
    "judged by the notes each one holds (some titles are shown), "
    "or [] (an empty list means it sees every folder);\n"
    "  projects: only projects from the given list it should take care of, or [];\n"
    "  model: a pool alias from the given list only if the description asks "
    "for one, else \"\".\n"
    "Never invent a folder, project, capability or model that is not listed. "
    "Answer with the JSON object only.")


@app.get("/child/gpu")
def child_gpu():
    import hoplita_child_image
    return hoplita_child_image.gpu_state()


def _folder_lines(folders):
    if not folders:
        return " (none)"
    out = []
    for cat in folders:
        try:
            titles = [str(n.get("title") or "").strip()[:60]
                      for n in (notes_mgr.data.get("categories", {}).get(cat) or [])
                      if not n.get("deleted")]
        except Exception:
            titles = []
        titles = [x for x in titles if x]
        more = f", and {len(titles) - 6} more" if len(titles) > 6 else ""
        out.append(f"\n  - {cat}: " + ("; ".join(titles[:6]) + more if titles else "(empty)"))
    return "".join(out)


@app.post("/child/design")
def child_design(req: ChildDesignReq):
    desc = (req.description or "").strip()
    if not desc:
        return {"error": "Say what the child is for."}
    if req.name.strip() and hoplita_children.find(req.name.strip()) is not None:
        return {"error": f"You already have a child called '{req.name.strip()}'."}

    def _listed(tool, key):
        try:
            r = TOOLS[tool]["fn"]({}) or {}
            return [str(x) for x in (r.get(key) or []) if x]
        except Exception:
            return []
    folders = _listed("list_categories", "categories")
    projects = _listed("list_todo_projects", "projects")
    models = sorted(_model_pool())
    caps = sorted(hoplita_children.CAPABILITY_TOOLS)
    prompt = (f"Description: {desc}\n"
              + (f"Name the user chose: {req.name.strip()}\n" if req.name.strip() else "")
              + f"Capabilities: {', '.join(caps)}\n"
              f"Note folders:{_folder_lines(folders)}\n"
              f"Projects: {', '.join(projects) or '(none)'}\n"
              f"Pool models: {', '.join(models) or '(none)'}")
    _LLM_CALL_FAILS["last_error"] = ""
    pack = _llm_call_json(prompt, system=_CHILD_DESIGN_SYSTEM, timeout=240,
                          breaker=False, _who="CHILD-DESIGN")
    if pack is None:
        _bu, _, _bm = _resolve_endpoint("MEMORY")
        why = _LLM_CALL_FAILS.get("last_error", "") or "the model did not answer"
        return {"error": f"The child was not created: the model that writes its "
                         f"pack ({_bm or 'none set'} at {_bu or 'no server'}) "
                         f"gave nothing to make it from. {why}"}
    def _has_role(p):
        return isinstance(p, dict) and bool(str(p.get("role") or "").strip())

    def _sent(p):
        return (f"an object with the keys {', '.join(map(str, list(p)[:12])) or '(none)'}"
                if isinstance(p, dict) else f"a {type(p).__name__}, not an object")
    if not _has_role(pack):
        first = pack
        pack = _llm_call_json(
            prompt + f"\n\nYour previous answer was {_sent(first)}:\n"
            + json.dumps(first, ensure_ascii=False, default=str)[:1500]
            + "\nThat is not the pack: `role` is missing or empty. Answer again "
              "with ONE JSON object whose keys are exactly name, avatar, role, "
              "capabilities, notes_folders, projects, model.",
            system=_CHILD_DESIGN_SYSTEM, timeout=240, breaker=False,
            _who="CHILD-DESIGN")
        if not _has_role(pack):
            _bu, _, _bm = _resolve_endpoint("MEMORY")
            return {"error": f"The child was not created: the model that writes "
                             f"its pack ({_bm}) answered twice without a role "
                             f"for it. It sent {_sent(pack if pack is not None else first)}."}

    def _keep(v, allowed):
        v = v if isinstance(v, list) else []
        return [x for x in (str(i).strip() for i in v) if x in allowed]
    name = req.name.strip() or str(pack.get("name") or "").strip()
    if not req.name.strip():
        base, n = name, 2
        while name and hoplita_children.find(name) is not None:
            name, n = f"{base[:44]} {n}", n + 1
    model = str(pack.get("model") or "").strip()
    return hoplita_children.tool_child_create({
        "name": name,
        "role": str(pack.get("role")).strip(),
        "avatar": str(pack.get("avatar") or "").strip()[:4],
        "capabilities": _keep(pack.get("capabilities"), caps),
        "notes_folders": _keep(pack.get("notes_folders"), folders),
        "projects": _keep(pack.get("projects"), projects),
        "model": model if model in models else ""})


class AgentStopReq(BaseModel):
    turn_id: str


@app.post("/agent/stop")
def agent_stop(req: AgentStopReq):
    with _AGENT_TURNS_LOCK:
        ev = _AGENT_TURNS.get(req.turn_id)
    if ev is None:
        killed = hoplita_kill.kill(req.turn_id)
        hoplita_kill.release(req.turn_id)
        return {"stopped": any((killed or {}).values()), "killed": killed,
                "error": f"turn '{req.turn_id}' does not exist or already finished"}
    ev.set()
    killed = hoplita_kill.kill(req.turn_id)
    return {"stopped": True, "turn_id": req.turn_id, "killed": killed}



_CRON_SYSTEM = (
    "You are running a scheduled job on this machine, with nobody watching the "
    "screen. Carry out the instruction with your tools and end with what you "
    "did and found, plainly: it is what the job's log keeps. If the instruction "
    "says to stop or disable the job, use disable_current_cron_job.")
_CRON_CHECK_S = 30
_CRON_RUNNING = {}
_CRON_LOCK = threading.Lock()


def _cron_runs_here(job):
    if (job.get("runner") or "") == "mcp":
        return True
    if (job.get("target") or "local") != "local":
        return False
    try:
        import fed_tools as _ft
        return bool(_ft.my_owner())
    except Exception:
        return False


def _cron_endpoint(job):
    import hoplita_llmcfg
    m = (job.get("model") or "").strip()
    if not m:
        return None
    sec = "API" if m == "base" else hoplita_llmcfg.model_section(CONFIG, m)
    if not sec:
        return None
    b, k, mm = hoplita_llmcfg.resolve_endpoint(CONFIG, sec)
    return {"base_url": b, "api_key": k or "", "model": mm}


def _cron_run_here(job):
    import requests as _cron_http
    jid = job["id"]
    turn_id = f"cron-{uuid.uuid4().hex[:10]}"
    with _CRON_LOCK:
        if jid in _CRON_RUNNING:
            return "skipped", "already running"
        _CRON_RUNNING[jid] = turn_id
    instruction = job.get("instruction") or ""
    if instruction.startswith("__ALERT_ON_COMPLETE__\n"):
        instruction = instruction[len("__ALERT_ON_COMPLETE__\n"):]
    system = _CRON_SYSTEM
    brief = ((job.get("context") or {}).get("brief") or "").strip()
    if brief:
        system += "\n\nWhy this job exists (context attached when it was made):\n" + brief
    body = {"message": instruction, "system": system, "turn_id": turn_id,
            "unattended": True, "inject": True, "job_id": jid,
            "session": f"cron:{jid}"}
    ep = _cron_endpoint(job)
    if ep:
        body["endpoint"] = ep
    status, text = "error", "no answer"
    print(f"[CRON] running {job.get('name')!r} here (turn {turn_id})", file=sys.stderr)
    try:
        url = f"http://{_SERVE['host']}:{_SERVE['port']}/agent/turn"
        with _cron_http.post(url, json=body, stream=True, timeout=(10, 3600)) as r:
            for line in r.iter_lines():
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                kind = ev.get("event")
                if kind == "reply":
                    status, text = "ok", str(ev.get("reply") or "")
                elif kind == "cancelled":
                    status, text = "error", "stopped"
                elif kind == "iteration_limit":
                    status, text = "error", str(ev.get("reply") or "iteration limit reached")
                elif kind == "error":
                    status, text = "error", str(ev.get("error") or "error")
    except Exception as e:
        status, text = "error", f"the run did not complete: {e}"
    finally:
        with _CRON_LOCK:
            _CRON_RUNNING.pop(jid, None)
    try:
        cron_mgr.log_execution(jid, status, text or "no result")
    except Exception as e:
        print(f"[CRON] the run of {jid} was not logged: {e}", file=sys.stderr)
    print(f"[CRON] {job.get('name')!r} here: {status}", file=sys.stderr)
    return status, text


def _cron_clock():
    armed = False
    while True:
        try:
            if not armed:
                cron_mgr.arm_startup_jobs(here=True)
                armed = True
            for job in cron_mgr.get_due_jobs(here=True):
                with _CRON_LOCK:
                    busy = job["id"] in _CRON_RUNNING
                if not busy:
                    threading.Thread(target=_cron_run_here, args=(dict(job),), daemon=True,
                                     name=f"cron-{job['id']}").start()
        except Exception as e:
            print(f"[CRON] clock: {e}", file=sys.stderr)
        time.sleep(_CRON_CHECK_S)


def _cron_view(job):
    log = job.get("log") or []
    return {k: job.get(k) for k in ("id", "name", "instruction", "schedule_type",
                                    "interval_minutes", "fixed_datetime", "daily_times",
                                    "weekdays", "enabled", "model", "last_run",
                                    "next_run", "run_count")} | {
        "running": job["id"] in _CRON_RUNNING,
        "last": log[-1] if log else None}


@app.get("/cron/jobs")
def cron_jobs():
    return {"jobs": [_cron_view(j) for j in cron_mgr.get_jobs() if _cron_runs_here(j)]}


@app.get("/cron/log")
def cron_log(job_id: str, last: int = 50):
    if not any(j["id"] == job_id for j in cron_mgr.get_jobs()):
        return {"error": f"no job {job_id}"}
    return {"job_id": job_id, "log": cron_mgr.get_job_log(job_id)[-max(1, last):]}


class CronJobReq(BaseModel):
    job_id: str = ""
    name: Optional[str] = None
    instruction: Optional[str] = None
    schedule_type: Optional[str] = None
    interval_minutes: Optional[int] = None
    fixed_datetime: Optional[str] = None
    daily_times: Optional[List[str]] = None
    weekdays: Optional[List[int]] = None
    model: Optional[str] = None
    enabled: Optional[bool] = None


_CRON_TYPES = ("interval", "daily", "weekly", "fixed", "startup")


@app.post("/cron/add")
def cron_add(req: CronJobReq):
    if not (req.name or "").strip() or not (req.instruction or "").strip():
        return {"error": "a job needs a name and an instruction"}
    if req.schedule_type not in _CRON_TYPES:
        return {"error": f"schedule_type is one of {', '.join(_CRON_TYPES)}"}
    if req.schedule_type == "interval" and not (req.interval_minutes or 0) > 0:
        return {"error": "an interval job needs interval_minutes above 0"}
    if req.schedule_type in ("daily", "weekly") and not req.daily_times:
        return {"error": "a daily or weekly job needs daily_times (HH:MM)"}
    if req.schedule_type == "weekly" and not req.weekdays:
        return {"error": "a weekly job needs weekdays (0 = Monday)"}
    if req.schedule_type == "fixed":
        try:
            at = datetime.strptime((req.fixed_datetime or "").strip(), "%Y-%m-%d %H:%M")
        except ValueError:
            return {"error": "fixed_datetime is YYYY-MM-DD HH:MM"}
        if at <= datetime.now():
            return {"error": f"{req.fixed_datetime} has already passed"}
    job = cron_mgr.add_job(req.name.strip(), req.instruction.strip(), req.schedule_type,
                           interval_minutes=req.interval_minutes or 0,
                           fixed_datetime=req.fixed_datetime or "",
                           daily_times=req.daily_times or [], weekdays=req.weekdays or [],
                           enabled=True if req.enabled is None else bool(req.enabled),
                           model=req.model or "", runner="mcp")
    return {"ok": True, "job": _cron_view(job)}


@app.post("/cron/update")
def cron_update(req: CronJobReq):
    fields = {k: v for k, v in req.model_dump().items()
              if k != "job_id" and v is not None}
    if "schedule_type" in fields and fields["schedule_type"] not in _CRON_TYPES:
        return {"error": f"schedule_type is one of {', '.join(_CRON_TYPES)}"}
    job = cron_mgr.update_job(req.job_id, **fields)
    return {"ok": True, "job": _cron_view(job)} if job else {"error": f"no job {req.job_id}"}


@app.post("/cron/delete")
def cron_delete(req: CronJobReq):
    with _CRON_LOCK:
        tid = _CRON_RUNNING.get(req.job_id)
    if tid:
        agent_stop(AgentStopReq(turn_id=tid))
    cron_mgr.delete_job(req.job_id)
    return {"ok": True}


@app.post("/cron/run")
def cron_run(req: CronJobReq):
    job = next((j for j in cron_mgr.get_jobs() if j["id"] == req.job_id), None)
    if job is None:
        return {"error": f"no job {req.job_id}"}
    with _CRON_LOCK:
        if req.job_id in _CRON_RUNNING:
            return {"error": "it is already running"}
    threading.Thread(target=_cron_run_here, args=(dict(job),), daemon=True).start()
    return {"ok": True, "started": True}


@app.post("/cron/stop")
def cron_stop(req: CronJobReq):
    with _CRON_LOCK:
        tid = _CRON_RUNNING.get(req.job_id)
    if not tid:
        return {"ok": True, "stopped": False, "why": "it is not running"}
    return {"ok": True, **agent_stop(AgentStopReq(turn_id=tid))}



_CRED_SECRETS = ("password", "totp_secret", "secret", "number", "cvv")


def _cred_view(c):
    kind = c.get("kind") or "web"
    out = {"site": c.get("site"), "kind": kind, "url": c.get("url", ""),
           "notes": c.get("notes", ""), "updated_at": c.get("updated_at", ""),
           "has_secret": any((c.get(k) or "").strip() for k in _CRED_SECRETS)}
    if kind in ("web", "mail"):
        out["username"] = c.get("username", "")
    if kind == "mail":
        out["smtp"] = c.get("smtp", "")
    if kind == "web":
        out["has_otp"] = bool((c.get("totp_secret") or "").strip())
    if kind == "card":
        num = (c.get("number") or "").replace(" ", "")
        out["last4"] = num[-4:] if num else ""
        out["expiry"] = c.get("expiry", "")
    return out


@app.get("/cred/list")
def cred_list():
    return {"credentials": [_cred_view(c) for c in cred_mgr.get_all()]}


class CredSetReq(BaseModel):
    site: str
    kind: str = "web"
    username: str = ""
    password: str = ""
    url: str = ""
    smtp: str = ""
    notes: str = ""
    totp_secret: str = ""
    secret: str = ""
    number: str = ""
    expiry: str = ""
    cvv: str = ""
    holder: str = ""


@app.post("/cred/set")
def cred_set(req: CredSetReq):
    site = req.site.strip()
    kind = req.kind if req.kind in CredentialManager.KINDS else ""
    if not site:
        return {"error": "a credential needs its name (site)"}
    if not kind:
        return {"error": f"kind is one of {', '.join(CredentialManager.KINDS)}"}
    old = next((c for c in cred_mgr.get_all() if c["site"].lower() == site.lower()), None)
    v = req.model_dump()
    if old and (old.get("kind") or "web") == kind:
        for k in _CRED_SECRETS:
            if not (v.get(k) or "").strip():
                v[k] = old.get(k, "")
    need = {"web": ("username",), "apikey": ("secret",), "card": ("number",),
            "mail": ("username", "password")}[kind]
    missing = [k for k in need if not (v.get(k) or "").strip()]
    if missing:
        return {"error": f"a '{kind}' credential needs {' and '.join(missing)}"}
    c = cred_mgr.add_credential(site, v["username"].strip(), v["password"], v["url"].strip(),
                                v["notes"].strip(), v["totp_secret"].strip(), kind=kind,
                                secret=v["secret"].strip(), number=v["number"].strip(),
                                expiry=v["expiry"].strip(), cvv=v["cvv"].strip(),
                                holder=v["holder"].strip(),
                                smtp=v["smtp"].strip() if kind == "mail" else "")
    print(f"[CREDS] '{site}' ({kind}) set from outside the window", file=sys.stderr)
    return {"ok": True, "credential": _cred_view(c)}


class CredDelReq(BaseModel):
    site: str


@app.post("/cred/delete")
def cred_delete(req: CredDelReq):
    if not any(c["site"].lower() == req.site.strip().lower() for c in cred_mgr.get_all()):
        return {"error": f"no credential '{req.site}'"}
    cred_mgr.delete_credential(req.site.strip())
    return {"ok": True}



_TIED_MAX_BYTES = 2_800_000
_TIED_NEVER = ("/shutdown", "/tied/", "/vault/")
_SERVE = {"host": "127.0.0.1", "port": 9077}


def _run_tied_request(r, emit, cancel_flag):
    import base64 as _b64
    method = str(r.get("method") or "GET").upper()
    path = "/" + str(r.get("path") or "").lstrip("/")
    if any(path == n or path.startswith(n) for n in _TIED_NEVER):
        emit({"event": "proxy_response", "status": 403, "ctype": "application/json",
              "body_b64": _b64.b64encode(json.dumps(
                  {"error": f"{path} is not asked across machines"}).encode()).decode()})
        return None
    url = f"http://{_SERVE['host']}:{_SERVE['port']}{path}"
    if r.get("query"):
        url += "?" + str(r["query"])
    headers = {"content-type": r["ctype"]} if r.get("ctype") else {}
    body = _b64.b64decode(r.get("body_b64") or "")
    turn = {"id": None}
    done = threading.Event()

    def _watch():
        while not done.is_set():
            if cancel_flag.wait(0.5):
                if turn["id"]:
                    agent_stop(AgentStopReq(turn_id=turn["id"]))
                return
    threading.Thread(target=_watch, daemon=True, name="tied-stop").start()
    try:
        with requests.request(method, url, data=body or None, headers=headers,
                              stream=True, timeout=(10, None)) as resp:
            ctype = resp.headers.get("content-type", "")
            if "ndjson" in ctype:
                last = None
                for line in resp.iter_lines():
                    if cancel_flag.is_set():
                        break
                    if not line:
                        continue
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    if ev.get("event") == "turn_start":
                        turn["id"] = ev.get("turn_id")
                    emit(ev)
                    last = ev
                emit({"event": "proxy_end", "status": resp.status_code})
                return last
            content = resp.content
            if (path == "/call" and resp.status_code == 200
                    and b'"chat_session_save"' in body):
                try:
                    _sess = (json.loads(body).get("arguments") or {}).get("session") or {}
                    emit({"event": "tab_saved", "uuid": _sess.get("uuid") or "",
                          "sync_id": _sess.get("sync_id") or ""})
                except Exception:
                    pass
            emit({"event": "proxy_response", "status": resp.status_code, "ctype": ctype,
                  "body_b64": _b64.b64encode(content).decode()})
            return None
    except Exception as e:
        emit({"event": "proxy_response", "status": 502, "ctype": "application/json",
              "body_b64": _b64.b64encode(json.dumps(
                  {"error": f"this machine's server did not answer: {e}"}).encode()).decode()})
        return None
    finally:
        done.set()


try:
    import fed_session as _fed_session_mod
    _fed_session_mod.TIED_REQUEST = _run_tied_request
except Exception as _e:
    print(f"[TIED] not available: {_e}", file=sys.stderr)



def _lendable_models():
    import hoplita_llmcfg
    out = {}
    if not CONFIG:
        return out
    for sec in CONFIG.sections():
        if not sec.upper().startswith("MODEL:") or not hoplita_llmcfg.lends(CONFIG, sec):
            continue
        alias = sec.split(":", 1)[1]
        try:
            b, k, m = _resolve_endpoint(sec)
        except Exception:
            continue
        if not m:
            continue
        try:
            ctx = int(float(CONFIG.get(sec, "context_length", fallback="0") or 0))
        except Exception:
            ctx = 0
        out[alias] = {"model": m, "base_url": b, "api_key": k,
                      "profile": (CONFIG.get(sec, "profile", fallback="") or "").strip(),
                      "context_length": ctx,
                      "vision": hoplita_llmcfg._declared(CONFIG, sec)}
    return out


def _lend_pool_lines():
    import hoplita_llmcfg
    aliases, via = [], []
    if CONFIG:
        for sec in CONFIG.sections():
            if not sec.upper().startswith("MODEL:"):
                continue
            alias = sec.split(":", 1)[1]
            aliases.append(alias)
            h = hoplita_llmcfg.lent_from(CONFIG, sec)
            if h:
                via.append({"alias": alias, "via": h,
                            "model": (CONFIG.get(sec, "model", fallback="") or "").strip() or alias})
    return {"aliases": aliases, "via": via}


def _config_apply_changes(changes):
    import hoplita_llmcfg
    path = config_path()
    try:
        text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
    except Exception as e:
        return {"error": f"could not read {path}: {e}"}
    for c in changes or []:
        if not isinstance(c, dict):
            return {"error": "each change is an object"}
        sect = str(c.get("section") or "").strip().strip("[]").strip()
        if not sect:
            return {"error": "a change without a section"}
        if c.get("delete_section"):
            text = hoplita_llmcfg.del_section(text, sect)
            continue
        k = str(c.get("key") or "").strip()
        if not k:
            return {"error": f"[{sect}]: a change without a key"}
        if c.get("delete"):
            text = hoplita_llmcfg.del_key(text, sect, k)
        else:
            v = c.get("value")
            text = hoplita_llmcfg.set_value(text, sect, k, "" if v is None else str(v))
    bad = hoplita_llmcfg.ini_problem(text)
    if bad:
        return {"error": f"the change would leave config.ini unreadable ({bad}); "
                         f"nothing was written"}
    with _SELFCFG_LOCK:
        try:
            if os.path.exists(path):
                shutil.copy(path, path + ".bak")
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(text)
            if os.path.exists(path):
                shutil.copymode(path, tmp)
            os.replace(tmp, path)
        except Exception as e:
            return {"error": f"could not write {path}: {e}"}
        reloaded = reload_config_endpoint()
    out = {"ok": True, "path": path}
    if reloaded.get("error"):
        out["warnings"] = [f"the reload failed: {reloaded['error']}"]
    return out


def _lend_timeout():
    try:
        return max(120, CONFIG.getint("CHAT", "timeout", fallback=120) if CONFIG else 120)
    except Exception:
        return 120


def _strip_images_for_lend(messages):
    out = []
    for m in messages or []:
        if not isinstance(m, dict) or not isinstance(m.get("content"), list):
            out.append(m)
            continue
        parts, dropped = [], 0
        for part in m["content"]:
            if isinstance(part, dict) and part.get("type") in ("image_url", "input_image", "image"):
                dropped += 1
                continue
            parts.append(part)
        if dropped:
            parts.append({"type": "text", "text": f"[{dropped} picture(s) not sent: "
                                                  f"this model does not see images]"})
        out.append(dict(m, content=parts))
    return out


def _run_lend_request(req, sender, emit, cancel_flag, local_sink=None):
    import base64 as _b64
    import fed_tools
    import hoplita_llmcfg
    try:
        me = fed_tools._store().data.get("handle", "")
    except Exception:
        me = ""

    def answer(status, body, ctype="application/json"):
        raw = body if isinstance(body, (bytes, str)) else json.dumps(body, ensure_ascii=False)
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
        emit({"event": "proxy_response", "status": int(status), "ctype": ctype,
              "body_b64": _b64.b64encode(raw).decode()})

    def refuse(status, text, code="declined"):
        answer(status, {"error": {"message": text, "code": code}})

    op = str(req.get("op") or "").strip()
    alias = str(req.get("alias") or "").strip()
    level, granted = fed_tools.lend_level(sender)
    if level == "no":
        return refuse(403, f"'{me}' does not lend models to you (permission 'no').")
    models = _lendable_models()

    def card(m):
        return {k: m.get(k) for k in ("model", "profile", "context_length", "vision")}

    if op in ("catalog", "ping"):
        return answer(200, {"models": {a: card(m) for a, m in models.items()},
                            "level": level,
                            "granted": sorted(models) if granted is None else sorted(granted)})
    m = models.get(alias)
    if m is None:
        return refuse(404, f"'{me}' does not lend a model called '{alias}'.", "unknown_model")
    allowed = level == "auto" or granted is None or alias in granted
    if op == "grant":
        if allowed:
            if granted is not None:
                fed_tools.lend_grant(sender, alias)
            return answer(200, {"granted": True, "model": card(m), "level": level})
        ans = fed_tools.ask_lend_approval(
            sender, alias, _tr("lend.approve_msg", peer=sender, alias=alias, model=m["model"]))
        if ans is True:
            if not fed_tools.lend_grant(sender, alias):
                return refuse(500, f"'{me}' could not record the grant.", "failed")
            return answer(200, {"granted": True, "model": card(m), "level": level})
        if ans == "timeout":
            return refuse(504, f"'{me}' did not answer: nobody accepted or refused it. "
                               f"Ask again when they are there.", "no_answer")
        if ans is None:
            return refuse(499, "withdrawn", "withdrawn")
        return refuse(403, f"'{me}' did not grant you '{alias}'.")
    if op != "chat":
        return refuse(400, f"unknown request '{op}'", "bad_request")
    if not allowed:
        return refuse(403, f"'{me}' has not granted you '{alias}': add it first "
                           f"(fed_add_lent_model).", "not_granted")
    try:
        payload = json.loads(_b64.b64decode(req.get("body_b64") or b"").decode("utf-8"))
    except Exception:
        return refuse(400, "the request is not a JSON chat completion", "bad_request")
    if not isinstance(payload, dict) or not isinstance(payload.get("messages"), list):
        return refuse(400, "the request carries no messages", "bad_request")
    payload["model"] = m["model"]
    payload.pop("stream", None)
    payload.pop("stream_options", None)
    if not hoplita_llmcfg.model_sees(CONFIG, m["base_url"], m["model"]):
        payload["messages"] = _strip_images_for_lend(payload["messages"])
    _merge_extra_body(payload, m["base_url"], m["model"])
    headers = {"Content-Type": "application/json"}
    if m.get("api_key"):
        headers["Authorization"] = f"Bearer {m['api_key']}"
    if local_sink is not None and fed_tools.lend_notice_due(sender, alias):
        try:
            local_sink({"event": "model_lent", "peer": sender, "alias": alias,
                        "model": m["model"]})
        except Exception:
            pass
    lid = fed_tools.lend_live_begin(sender, alias)
    t0 = time.time()
    status, text, data = 502, "", None
    try:
        r = _http().post(f"{m['base_url']}/chat/completions", json=payload,
                         headers=headers, timeout=_lend_timeout())
        status, text = r.status_code, r.text or ""
        if status == 200:
            try:
                data = r.json()
            except ValueError:
                data = None
    except Exception as e:
        text = json.dumps({"error": {"message": f"the model on '{me}' did not answer: {e}",
                                     "code": "failed"}})
    finally:
        fed_tools.lend_live_end(lid)
    usage = (data or {}).get("usage") or {} if isinstance(data, dict) else {}
    p_tok = int(usage.get("prompt_tokens") or 0)
    c_tok = int(usage.get("completion_tokens") or 0)
    if isinstance(data, dict):
        _count_tokens(data.get("model") or m["model"], usage, sent=f"{alias} → {sender}")
    fed_tools.lend_usage_add(sender, alias, p_tok, c_tok)
    secs = round(time.time() - t0, 1)
    print(f"[LEND] {sender} used {alias} ({m['model']}): HTTP {status}, "
          f"{p_tok} in / {c_tok} out, {secs}s", file=sys.stderr)
    if local_sink is not None:
        try:
            local_sink({"event": "model_lent_done", "peer": sender, "alias": alias,
                        "status": status, "prompt_tokens": p_tok,
                        "completion_tokens": c_tok, "seconds": secs})
        except Exception:
            pass
    answer(status, text)


def _completion_as_sse(d):
    cid = d.get("id") or "lend"
    model = d.get("model") or ""
    created = d.get("created") or int(time.time())

    def chunk(delta, finish=None, usage=None):
        c = {"id": cid, "object": "chat.completion.chunk", "created": created,
             "model": model,
             "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
        if usage is not None:
            c["usage"] = usage
        return "data: " + json.dumps(c, ensure_ascii=False) + "\n\n"
    choice = (d.get("choices") or [{}])[0] or {}
    msg = choice.get("message") or {}
    yield chunk({"role": msg.get("role") or "assistant", "content": ""})
    if msg.get("content"):
        yield chunk({"content": msg["content"]})
    if msg.get("tool_calls"):
        yield chunk({"tool_calls": [dict(tc, index=i) for i, tc in enumerate(msg["tool_calls"])]})
    yield chunk({}, finish=choice.get("finish_reason") or "stop", usage=d.get("usage"))
    yield "data: [DONE]\n\n"


def _local_fallback_endpoint():
    import hoplita_llmcfg
    b = _resolve_endpoint("API")
    if not hoplita_llmcfg.lend_of_url(b[0]):
        return {"base_url": b[0], "api_key": b[1], "model": b[2]}
    for _n, m in _model_pool().items():
        if not m.get("via"):
            return {"base_url": m["base_url"], "api_key": m["api_key"], "model": m["model"]}
    return {}


def _lend_gate(ep, lock, emit):
    import fed_tools
    import hoplita_llmcfg
    eff = ep if (ep or {}).get("base_url") else {}
    url = eff.get("base_url") or _resolve_endpoint("API")[0]
    lent = hoplita_llmcfg.lend_of_url(url)
    if not lent:
        return ep
    why = "local_only" if lock else ("" if fed_tools.contact_online(lent[0]) else "offline")
    if not why:
        return ep
    fb = _local_fallback_endpoint()
    emit({"event": "model_unavailable", "model": eff.get("model") or lent[1],
          "handle": lent[0], "why": why, "fallback": fb.get("model") or ""})
    print(f"[LEND] {lent[1]} of {lent[0]} cannot serve this turn ({why}): "
          f"{fb.get('model') or 'no local model'} answers", file=sys.stderr)
    return fb


try:
    import fed_session as _fed_session_mod2
    import fed_tools as _fed_tools_mod2
    _fed_session_mod2.LEND_REQUEST = _run_lend_request
    _fed_tools_mod2.LEND_CATALOG = _lendable_models
    _fed_tools_mod2.LEND_POOL = _lend_pool_lines
    _fed_tools_mod2.CONFIG_APPLY = _config_apply_changes
except Exception as _e:
    print(f"[LEND] not available: {_e}", file=sys.stderr)


@app.api_route("/tied/{device}/{path:path}",
               methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def tied_proxy(device: str, path: str, request: Request):
    from fastapi.responses import Response
    try:
        me = fed_tools._store().data.get("handle", "")
    except Exception:
        me = ""
    if not me:
        return Response(json.dumps({"error": "no federated identity here: a tab can only be "
                                             "tied between machines of one identity"}),
                        status_code=409, media_type="application/json")
    return await _proxy_over_federation(me, device, path, request)


_MY_CHILDREN = {"at": 0.0, "handles": set()}


def _is_my_child(handle):
    now = time.time()
    if now - _MY_CHILDREN["at"] > 60 or handle.lower() not in _MY_CHILDREN["handles"]:
        got = fed_tools.tool_fed_list_children()
        if got.get("ok"):
            _MY_CHILDREN["handles"] = {str(c.get("handle") or "").lower()
                                       for c in got.get("children") or []}
            _MY_CHILDREN["at"] = now
    return handle.lower() in _MY_CHILDREN["handles"]


@app.api_route("/child/{handle}/{path:path}", methods=["GET", "POST"])
async def child_proxy(handle: str, path: str, request: Request):
    import fed_session
    from starlette.concurrency import run_in_threadpool
    from fastapi.responses import Response

    def _json(status, msg):
        return Response(json.dumps({"error": msg}, ensure_ascii=False), status_code=status,
                        media_type="application/json")
    if not fed_session._child_may_serve(path):
        return _json(403, f"/{path.lstrip('/')} is not asked of a child: only its research, "
                          f"jobs and credentials are")
    if not await run_in_threadpool(_is_my_child, handle):
        return _json(404, f"'{handle}' is not a child of mine")
    return await _proxy_over_federation(handle, "", path, request, answer_only=True)


async def _proxy_over_federation(target, device, path, request, answer_only=False):
    import base64 as _b64
    import fed_session
    from starlette.concurrency import run_in_threadpool
    from fastapi.responses import Response
    body = await request.body()
    r = {"method": request.method, "path": "/" + path.lstrip("/"),
         "query": request.url.query or "", "ctype": request.headers.get("content-type", ""),
         "body_b64": _b64.b64encode(body).decode()}
    tab = request.headers.get("x-hoplita-tab", "")
    said = r["path"]
    if r["path"] == "/agent/turn":
        try:
            said = _last_user_said(json.loads(body).get("messages") or []) or said
        except Exception:
            pass

    def _json(status, msg):
        return Response(json.dumps({"error": msg}, ensure_ascii=False), status_code=status,
                        media_type="application/json")
    if len(body) > _TIED_MAX_BYTES:
        return _json(413, f"this request is {len(body) // 1_000_000} MB, more than one "
                          f"envelope carries to the tied machine")
    q = _queue.Queue()
    cancel_ev = threading.Event()

    def _run():
        try:
            orig = fed_session.SessionOriginator(
                target, q.put, device=device, tab=tab, extra={"tied_request": r})
            term = orig.start(str(said)[:4000], None, should_stop=cancel_ev.is_set)
        except Exception as e:
            term = {"event": "error", "error": f"the tied machine could not be reached: {e}"}
        q.put({"__end__": term})
    threading.Thread(target=_run, daemon=True, name="tied-proxy").start()

    def _next():
        while True:
            try:
                ev = q.get(timeout=30)
            except _queue.Empty:
                return {"event": "tick"}
            if ev.get("event") in ("session_open", "session_ack", "tab_saved", "queued"):
                continue
            return ev

    first = await run_in_threadpool(_next)
    while first.get("event") == "tick":
        if await request.is_disconnected():
            cancel_ev.set()
            return _json(499, "closed")
        first = await run_in_threadpool(_next)
    if "__end__" in first:
        term = first["__end__"] or {}
        return _json(502, term.get("error") or "the tied machine ended without an answer")
    if first.get("event") == "proxy_response":
        return Response(_b64.b64decode(first.get("body_b64") or ""),
                        status_code=int(first.get("status") or 200),
                        media_type=first.get("ctype") or None)
    if answer_only:
        cancel_ev.set()
        return _json(502, f"'{target}' answered with a turn of its agent, not its research: "
                          f"it runs a HOPLITA that does not serve it; update it")

    def _stream():
        ev = first
        try:
            while True:
                if "__end__" in ev:
                    term = ev["__end__"] or {}
                    if term.get("event") == "error":
                        yield json.dumps(term, ensure_ascii=False) + "\n"
                    return
                if ev.get("event") == "proxy_end":
                    return
                if ev.get("event") == "tick":
                    yield "\n"
                else:
                    yield json.dumps(ev, ensure_ascii=False) + "\n"
                ev = _next()
        finally:
            cancel_ev.set()
    return StreamingResponse(_stream(), media_type="application/x-ndjson")


@app.api_route("/lend/{handle}/{alias}/v1/{path:path}", methods=["GET", "POST"])
async def lend_proxy(handle: str, alias: str, path: str, request: Request):
    import base64 as _b64
    import fed_tools
    from starlette.concurrency import run_in_threadpool
    from fastapi.responses import Response

    def _err(status, msg, code=""):
        return Response(json.dumps({"error": {"message": msg, "code": code}},
                                   ensure_ascii=False),
                        status_code=status, media_type="application/json")

    path = path.strip("/")
    if request.method == "GET" and path == "models":
        st, text = await run_in_threadpool(fed_tools.lend_exchange, handle,
                                           {"op": "ping"}, 40)
        if st != 200:
            return Response(text or "{}", status_code=st, media_type="application/json")
        try:
            names = sorted((json.loads(text).get("models") or {}))
        except Exception:
            names = []
        if alias not in names:
            return _err(404, f"'{handle}' does not lend '{alias}'", "unknown_model")
        return Response(json.dumps({"object": "list",
                                    "data": [{"id": alias, "object": "model",
                                              "owned_by": handle}]}),
                        media_type="application/json")
    if request.method != "POST" or path != "chat/completions":
        return _err(404, f"/{path} is not served for a contact's model: only "
                         f"chat/completions and models", "not_found")
    body = await request.body()
    if len(body) > _TIED_MAX_BYTES:
        return _err(413, f"this request is {len(body) // 1_000_000} MB, more than a "
                         f"contact's model takes ({_TIED_MAX_BYTES // 100_000 / 10} MB)",
                    "too_big")
    try:
        payload = json.loads(body)
    except Exception:
        return _err(400, "not a JSON chat completion", "bad_request")
    if not isinstance(payload, dict):
        return _err(400, "not a JSON chat completion", "bad_request")
    want_stream = bool(payload.pop("stream", False))
    payload.pop("stream_options", None)
    req = {"op": "chat", "alias": alias,
           "body_b64": _b64.b64encode(json.dumps(payload, ensure_ascii=False)
                                      .encode("utf-8")).decode()}
    st, text = await run_in_threadpool(fed_tools.lend_exchange, handle, req,
                                       _lend_timeout() + 30)
    if not want_stream or st != 200:
        return Response(text or "{}", status_code=st, media_type="application/json")
    try:
        d = json.loads(text)
    except Exception:
        return Response(text, status_code=502, media_type="application/json")
    return StreamingResponse(_completion_as_sse(d), media_type="text/event-stream")


class HandsControlReq(BaseModel):
    turn_id: str = ""
    action: str = "status"


@app.post("/agent/hands")
def agent_hands(req: HandsControlReq):
    import hoplita_desktop as hd
    return hd.control(req.turn_id, req.action)


class AgentInjectReq(BaseModel):
    turn_id: str
    message: str
    kind: str = "user"
    withdraw: bool = False


_VAULT_LOCK = threading.Lock()


class VaultChangeRefused(Exception):

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def change_vault_password(current, new):
    current = current or ""
    new = new or ""
    base = hoplita_base()
    if os.path.exists(os.path.join(base, "vault.key")):
        raise VaultChangeRefused(
            "open_vault", "This vault is open: its key is the file vault.key "
            "beside it, and there is no password to change.")
    if not new:
        raise VaultChangeRefused("empty", "The new password is empty.")
    if not _VAULT_LOCK.acquire(blocking=False):
        raise VaultChangeRefused("busy", "A password change is already under way.")
    try:
        sql = _get_sql()
        if sql is None or notes_mgr is None or todo_mgr is None:
            raise VaultChangeRefused("no_store", "The vault is not open.")
        held = todo_mgr._password or ""
        if not held or not hmac.compare_digest(current.encode("utf-8"),
                                               held.encode("utf-8")):
            raise VaultChangeRefused(
                "wrong_current", "That is not the vault's current password.")
        if new == held:
            raise VaultChangeRefused("same", "The new password is the one in use.")
        backup = sql.backup_now("before-rekey")
        stamp = os.path.basename(backup)[len(os.path.basename(sql.db_path)):]
        ident = os.path.join(base, "fed_identity.json.encrypted")
        if os.path.exists(ident):
            shutil.copy2(ident, os.path.join(os.path.dirname(backup),
                                             os.path.basename(ident) + stamp))
        def _drop(path):
            try:
                if path and os.path.exists(path):
                    os.remove(path)
            except OSError:
                pass

        tmp = None
        if fed_store is not None:
            tmp = ident + ".tmp"
            fed_store._password = new
            try:
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(fed_store._encrypt_blob(fed_store.data), fh, indent=2)
                    fh.flush()
                    os.fsync(fh.fileno())
                with open(tmp, "r", encoding="utf-8") as fh:
                    fed_store._decrypt_blob(json.load(fh))
            except Exception as e:
                fed_store._password = held
                _drop(tmp)
                raise RuntimeError(f"the identity file could not be sealed again: {e}") from e
        keep = json.loads(json.dumps(notes_mgr.data))

        def _rekey(password):
            rows = notes_mgr._sql_serialize()
            shadow = notes_mgr._sql_shadow or {}
            new_shadow = {}

            def _rows(cur):
                for store, cur_rows in rows.items():
                    sql.write_rows(cur, store, cur_rows, shadow.get(store, {}))
                    new_shadow[store] = dict(cur_rows)
            import contextlib as _cl
            with (_wb_store_mod.rekeying() if _wb_store_mod else _cl.nullcontext()), \
                    (_ar_mod.rekeying() if _ar_mod else _cl.nullcontext()):
                sql.rekey(password, _rows)
            notes_mgr._sql_shadow = new_shadow

        try:
            resealed, unreadable = notes_mgr.rekey_note_contents(new)
            _rekey(new)
        except Exception:
            notes_mgr.data = keep
            if fed_store is not None:
                fed_store._password = held
            _drop(tmp)
            raise
        if tmp is not None:
            try:
                os.replace(tmp, ident)
            except Exception as e:
                notes_mgr.data = keep
                fed_store._password = held
                _rekey(held)
                _drop(tmp)
                raise RuntimeError(f"the identity file could not take its new seal: {e}") from e
        for m in (todo_mgr, notes_mgr, cred_mgr, cron_mgr):
            if m is not None:
                m._password = new
        print(f"[VAULT] password changed: {resealed} note bodies re-sealed"
              + (f", {unreadable} unreadable left as they were" if unreadable else ""))
        return {"ok": True, "backup": backup, "notes": resealed, "unreadable": unreadable}
    finally:
        _VAULT_LOCK.release()


class VaultPasswordReq(BaseModel):
    current: str = ""
    new: str = ""


@app.post("/vault/password")
def vault_password(req: VaultPasswordReq, request: Request):
    host = (request.client.host if request.client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost"):
        return JSONResponse({"error": "local_only",
                             "message": "the vault's password is changed from this machine only"},
                            status_code=403)
    try:
        return change_vault_password(req.current, req.new)
    except VaultChangeRefused as e:
        return JSONResponse({"error": e.code, "message": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"error": "failed", "message": str(e)}, status_code=500)


@app.post("/shutdown")
def shutdown_mcp(request: Request):
    host = (request.client.host if request.client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost"):
        return JSONResponse({"error": "shutdown is local-only"}, status_code=403)
    print("[MCP] shutdown requested — closing the vault and exiting",
          file=sys.stderr)

    def _bye():
        time.sleep(0.4)
        try:
            _save_tool_uses()
        except Exception:
            pass
        try:
            fed_tools.stop_session_engine()
            fed_tools.stop_sync_engine()
        except Exception:
            pass
        try:
            import hoplita_federation as _fed
            _fed.ws_stop()
        except Exception:
            pass
        try:
            sql = _get_sql()
            if sql is not None and hasattr(sql, "close"):
                sql.close()
        except Exception:
            pass
        os._exit(0)

    threading.Thread(target=_bye, daemon=True, name="mcp-shutdown").start()
    return {"ok": True, "shutting_down": True}


@app.post("/agent/inject")
def agent_inject(req: AgentInjectReq):
    import fed_agent
    if req.withdraw:
        return {"withdrawn": fed_agent.withdraw(req.turn_id, req.message),
                "turn_id": req.turn_id}
    if fed_agent.inject(req.turn_id, req.message, kind=req.kind or "user"):
        return {"injected": True, "turn_id": req.turn_id}
    return {"injected": False,
            "error": f"turn '{req.turn_id}' does not exist or already finished"}


@app.post("/feedback")
def feedback(req: FeedbackReq):
    verdict = {"bad": "fail", "ko": "fail", "down": "fail", "no": "fail",
               "fail": "fail", "partial": "partial",
               "ok": "ok", "good": "ok", "up": "ok", "yes": "ok",
               }.get((req.feedback or "").strip().lower())
    if verdict is None:
        return {"saved": False,
                "error": f"unknown verdict {req.feedback!r}; use ok, partial "
                         f"or fail"}
    result_text = req.result
    if (req.note or "").strip():
        result_text = f"{req.result}\n\nUSER SAID: {req.note.strip()}"
    if verdict == "fail":
        result = save_experience(req.goal, req.steps, f"FAIL: {result_text}",
                                  "fail", req.tags + ["failed"], req.duration_s)
        steps_for_lessons, fb_for_lessons = req.steps, "fail"
    elif verdict == "partial":
        good = [s for i, s in enumerate(req.steps) if i in req.partial_good_steps]
        if not good:
            return {"saved": False}
        result = save_experience(req.goal, good, result_text, "partial",
                                  req.tags, req.duration_s)
        steps_for_lessons, fb_for_lessons = good, "partial"
    else:
        result = save_experience(req.goal, req.steps, result_text, "ok",
                                  req.tags, req.duration_s)
        steps_for_lessons, fb_for_lessons = req.steps, "ok"

    global _LAST_USER_ACTIVITY
    _LAST_USER_ACTIVITY = time.time()

    if result.get("saved") and CONFIG.getboolean("LESSONS", "enabled", fallback=True):
        _ensure_lesson_worker()
        _LESSON_EXTRACTION_QUEUE.put(
            (req.goal, steps_for_lessons, result_text, fb_for_lessons,
             req.tags, result.get("id", "unknown"),
             (req.note or "").strip()))
        result["lessons_extraction"] = f"queued (size={_LESSON_EXTRACTION_QUEUE.qsize()})"
    return result



_REVIEW_BOOT = time.time()
_REVIEW_THREAD = {"t": None}


def _review_cfg(key, fallback):
    if CONFIG is None or not CONFIG.has_option("REVIEW", key):
        return fallback
    try:
        if isinstance(fallback, bool):
            return CONFIG.getboolean("REVIEW", key, fallback=fallback)
        if isinstance(fallback, int):
            return CONFIG.getint("REVIEW", key, fallback=fallback)
    except Exception:
        return fallback
    return CONFIG.get("REVIEW", key, fallback=fallback)


def _review_endpoint(key):
    alias = str(_review_cfg(key, "") or "").strip()
    if alias and alias not in ("base", "default") and alias not in _model_pool():
        print(f"[REVIEW] '{alias}' is not in the pool; {key} uses the base")
        alias = ""
    return _orch_model_endpoint(alias, OrchestrationCtx(endpoint={}))


def _review_chat(key):
    b, k, m = _review_endpoint(key)

    def chat(msgs, tools, max_tokens=None):
        return _llm_chat_with_tools(msgs, tools, base_url=b, api_key=k, model=m,
                                    max_tokens=max_tokens)
    return chat


def _review_json(prompt, system=None):
    import fed_agent
    chat = _review_chat("model")
    msgs = [{"role": "system", "content": (system + "\n\n" if system else "")
             + "Answer with the JSON object the request asks for, and nothing else."},
            {"role": "user", "content": prompt}]
    for _ in range(2):
        raw = chat(msgs, None)
        m_ = (raw or {}).get("message") or {}
        txt = m_.get("content") or ""
        rsn = m_.get("reasoning_content") or m_.get("reasoning") or ""
        for o in fed_agent._json_objects(txt):
            if isinstance(o, dict):
                return o
        if txt.strip() or not rsn.strip():
            return None
        msgs = msgs + [{"role": "assistant", "content": rsn[:6000]},
                       {"role": "user", "content": "That was your reasoning, not an "
                        "answer. Write ONLY the JSON object now."}]
    return None


def _review_rehearse(messages, extra, cancel, max_iterations=None):
    import fed_agent
    import hoplita_review as _hr
    try:
        prepared, _meta = prepare_turn_messages([dict(m) for m in messages])
    except Exception as e:
        return {"error": f"the turn could not be prepared: {e}"}
    if extra:
        prepared = _inject_block(prepared, extra, stable=True)
    deleg, rec = _hr.rehearsal_delegate(
        lambda n, a: fed_agent._execute_tool(n, a), lambda: TOOLS)
    is_blocked, allowed = _turn_tool_policy()
    allowed = {n for n in (allowed if allowed is not None else _allowed_tools())
               if not _hr.unreachable(n)}
    try:
        res = fed_agent.run_agentic_turn(
            messages=prepared, llm_chat=_review_chat("rehearse_model"),
            delegate=deleg, delegate_names=("*",), is_blocked=is_blocked,
            allowed_tools=allowed, qa=False, cancel=cancel,
            max_iterations=max(2, int(_review_cfg("max_iterations", 12)),
                               int(max_iterations or 0)),
            turn_id=f"review-{uuid.uuid4().hex[:8]}")
    except Exception as e:
        return {"error": f"the rehearsal failed: {e}", **rec}
    reply = (res or {}).get("reply") or ""
    err = "" if reply else str((res or {}).get("error") or "no answer")
    return {"reply": reply, "error": err, **rec}


def _review_judge(criteria, context, a, b):
    import fed_agent
    try:
        r = fed_agent.judge_compare(_review_chat("model"), criteria,
                                    [{"case": "1", "input": context,
                                      "standard": a, "candidate": b}], repeat=2)
    except ValueError:
        return None
    return [{"score": r[0]["standard"]},
            {"score": r[0]["candidate"], "why": r[0]["why"]}]


def _review_apply_lesson(text, source):
    _add_lesson_with_consolidation({"text": text, "tags": ["review"],
                                    "confidence": USER_STATED_CONFIDENCE}, source)


def _review_apply_skill(title, content, source):
    r = tool_add_note(_skills_category(), title, content, _system=True)
    if isinstance(r, dict) and r.get("error"):
        raise ValueError(r["error"])


def _review_session(sid):
    r = tool_chat_session_load({"uuid": sid})
    return (r.get("session") or None) if isinstance(r, dict) else None


def _review_wire():
    import hoplita_review as _hr
    _hr.configure(
        sql=_get_sql, session=_review_session, json_call=_review_json,
        rehearse=_review_rehearse, judge=_review_judge,
        skill_titles=_skill_titles,
        language=lambda: {"es": "Spanish", "en": "English"}.get(
            CONFIG.get("APP", "language", fallback="en"), "English"),
        apply_lesson=_review_apply_lesson, apply_skill=_review_apply_skill)
    return _hr


def _queue_detour(res, messages, req):
    try:
        det = (res or {}).get("detour") if isinstance(res, dict) else None
        if not det or not _review_cfg("enabled", True):
            return
        _rq = _review_wire()
        if not det or not _rq.is_detour(det.get("calls"), det.get("sterile")):
            return
        import fed_agent
        msgs = []
        _src = (messages if messages else
                list(req.history or []) + [{"role": "user", "content": req.message or ""}])
        for m in _src[-120:]:
            if not isinstance(m, dict) or m.get("role") not in ("user", "assistant", "tool"):
                continue
            if m.get("role") == "user":
                m = dict(m, content=fed_agent.user_said(m))
            msgs.append(m)
        msgs = msgs[-100:] + list(res.get("transcript") or [])
        if not msgs or msgs[-1].get("role") != "assistant" \
                or (msgs[-1].get("content") or "") != (res.get("reply") or ""):
            msgs.append({"role": "assistant", "content": res.get("reply") or ""})
        sid = _turn_session() or ""
        _ask = next((m.get("content") for m in reversed(msgs)
                     if m.get("role") == "user" and isinstance(m.get("content"), str)
                     and m.get("content").strip()), "")
        title = " ".join(_ask.split())[:90]
        r = _rq.add_detour(msgs, det.get("calls"), det.get("sterile"),
                           title=title, session_uuid=sid)
        print(f"[REVIEW] the long way ({det.get('calls')} calls, "
              f"{det.get('sterile')} with nothing new): "
              + ("queued" if r.get("ok") else r.get("error", "")), file=sys.stderr)
    except Exception as e:
        print(f"[REVIEW] detour: {e}", file=sys.stderr)


def _review_run(item_id=None):
    _rq = _review_wire()
    started = time.time()
    _REVIEWING.on = True
    try:
        it = _rq.run_next(cancel=lambda: _LAST_TURN_LLM > started, item_id=item_id)
        if it is not None:
            print(f"[REVIEW] {it['uuid']} {it.get('state')}: "
                  f"{len(it.get('findings') or [])} finding(s)", file=sys.stderr)
        return it
    except _rq.Yield:
        print("[REVIEW] a turn needs the model: the review goes back to the queue",
              file=sys.stderr)
        return None
    finally:
        _REVIEWING.on = False


def _review_idle_loop():
    while True:
        time.sleep(30)
        try:
            if not _review_cfg("enabled", True):
                continue
            quiet = time.time() - max(_LAST_TURN_LLM, _REVIEW_BOOT)
            if quiet < 60 * max(1, int(_review_cfg("idle_minutes", 10))):
                continue
            _rq = _review_wire()
            if not any(r.get("state") == "queued" for r in _rq.items()):
                continue
            _review_run()
        except Exception as e:
            print(f"[REVIEW] {e}", file=sys.stderr)


def _review_start():
    try:
        if _get_sql() is None:
            return
        _review_wire().recover()
    except Exception as e:
        print(f"[REVIEW] {e}", file=sys.stderr)
        return
    if _REVIEW_THREAD["t"] is None:
        _REVIEW_THREAD["t"] = threading.Thread(target=_review_idle_loop, daemon=True,
                                               name="review")
        _REVIEW_THREAD["t"].start()


class ReviewMarkReq(BaseModel):
    uuid: str
    on: bool = True
    note: str = ""


class ReviewConvReq(BaseModel):
    messages: list
    note: str = ""
    title: str = ""


class ReviewTurnReq(BaseModel):
    messages: list
    note: str = ""
    title: str = ""
    session: str = ""


class ReviewDecideReq(BaseModel):
    item: str
    finding: str
    action: str


class ReviewItemReq(BaseModel):
    item: str = ""


@app.post("/review/mark")
def review_mark(req: ReviewMarkReq):
    s = _review_session(req.uuid)
    if s is None:
        return {"ok": False, "error": f"no saved session {req.uuid!r}"}
    return _review_wire().mark_session(req.uuid, req.on, req.note, s.get("title", ""))


@app.post("/review/conversation")
def review_conversation(req: ReviewConvReq):
    return _review_wire().add_conversation(req.messages, req.note, req.title)


@app.post("/review/turn")
def review_turn(req: ReviewTurnReq):
    return _review_wire().add_turn(req.messages, req.note, req.title, req.session)


@app.get("/review/items")
def review_items():
    out = []
    for r in _review_wire().items():
        r = {k: v for k, v in r.items() if k != "messages"}
        out.append(r)
    return {"items": out}


@app.get("/review/proposals")
def review_proposals():
    return {"proposals": _review_wire().proposals()}


@app.get("/review/status")
def review_status():
    st = _review_wire().status()
    st["enabled"] = bool(_review_cfg("enabled", True))
    st["idle_minutes"] = int(_review_cfg("idle_minutes", 10))
    return st


@app.post("/review/decide")
def review_decide(req: ReviewDecideReq):
    try:
        return _review_wire().decide(req.item, req.finding, req.action)
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.post("/review/remove")
def review_remove(req: ReviewItemReq):
    return _review_wire().remove(req.item)


@app.post("/review/now")
def review_now(req: ReviewItemReq):
    _rq = _review_wire()
    if _rq.status().get("busy"):
        return {"started": False, "error": "a review is already running"}
    if req.item and _rq.get(req.item) is None:
        return {"started": False, "error": f"no review item {req.item!r}"}
    if not req.item and not any(r.get("state") == "queued" for r in _rq.items()):
        return {"started": False, "error": "nothing queued"}
    threading.Thread(target=_review_run, args=(req.item or None,), daemon=True,
                     name="review-now").start()
    return {"started": True}


@app.delete("/experience/{exp_id}")
def experience_delete(exp_id: str):
    global _exp_docs, _exp_meta
    idx = next((i for i, m in enumerate(_exp_meta)
                if str(m.get("id", "")) == str(exp_id)), -1)
    if idx < 0:
        return {"deleted": False, "error": "not found"}
    _exp_docs.pop(idx)
    _exp_meta.pop(idx)
    _save_exp_to_disk()
    return {"deleted": True, "left": len(_exp_docs)}


@app.post("/experience/search")
def exp_search(req: ExpSearchReq):
    return search_experience(req.query, req.n_results)



class LessonsSearchReq(BaseModel):
    query: str
    n_results: int = 3
    min_confidence: float = 0.0


@app.post("/lessons/search")
def lessons_search(req: LessonsSearchReq):
    return search_lessons(req.query, req.n_results, req.min_confidence)


class LessonAddReq(BaseModel):
    text: str
    tags: list = []
    confidence: float = 0.7
    source: str = "conversation"


@app.post("/lessons/add")
def lessons_add(req: LessonAddReq):
    text = (req.text or "").strip()
    if not text:
        return {"added": False, "error": "empty text"}
    lesson = {
        "text": text[:200],
        "tags": [t for t in (req.tags or []) if isinstance(t, str)][:5],
        "confidence": max(0.0, min(1.0, float(req.confidence))),
    }
    source_id = f"{req.source}_{uuid.uuid4().hex[:8]}"
    _add_lesson_with_consolidation(lesson, source_id)
    return {"added": True, "lesson": lesson}



class FactAddReq(BaseModel):
    text: str
    tags: list = []


class FactsSearchReq(BaseModel):
    query: str
    n_results: int = 3
    min_score: float = 0.5


@app.post("/facts/add")
def facts_add(req: FactAddReq):
    f = _add_fact(req.text, req.tags)
    return {"added": f is not None, "fact": f}


@app.post("/facts/search")
def facts_search(req: FactsSearchReq):
    return {"facts": search_facts(req.query, req.n_results, req.min_score)}


class NotesSearchReq(BaseModel):
    query: str
    category: str = None
    n_results: int = 5


@app.post("/notes/search")
def notes_search(req: NotesSearchReq):
    res = tool_search_notes(req.query, req.category).get("results", [])
    out = []
    for r in res[:req.n_results]:
        content = ""
        for n in notes_mgr.get_notes(r.get("category", "")):
            if n.get("id") == r.get("id"):
                content = n.get("content", "")
                break
        out.append({"category": r.get("category"), "title": r.get("title"),
                    "id": r.get("id"), "score": r.get("score", 0.0),
                    "content": content})
    return {"results": out}


@app.post("/facts/inject")
def facts_inject(req: FactsSearchReq):
    facts = select_facts_for_injection(req.query, budget=req.n_results or None)
    return {"facts": facts, "count": len(facts)}


def _fact_looks_generic(text):
    t = (text or "").strip()
    if not t:
        return True
    if any(c.isdigit() for c in t):
        return False
    for w in t.split()[1:]:
        w = w.strip("«»\"'(),.;:")
        if w[:1].isupper() or "/" in w or "." in w[1:]:
            return False
    return True


_MG_VIEW_KEY = "memgraph:view"
_MG_UNDO_KEY = "memgraph:undo"
_MG_ORGANIZE_BATCH = 120


def _mg_meta(key, default):
    try:
        sql = _get_sql()
        raw = sql.meta_get(key) if sql is not None else None
        return json.loads(raw) if raw else default
    except Exception:
        return default


def _mg_meta_set(key, value):
    sql = _get_sql()
    if sql is not None:
        sql.meta_set(key, json.dumps(value, ensure_ascii=False))


def _mg_payload():
    with _facts_lock:
        by_id = {f.get("id"): f for f in _facts_data}
        live = [f for f in _facts_data if _fact_live(f)]
    pasts = {}
    for f in live:
        p_ = _fact_past(f, by_id)
        if p_:
            pasts[f.get("id")] = [{"text": w.get("text", ""), "until": (w.get("until") or "")[:10],
                                   "how": w.get("how", "")} for w in p_]
    with _facts_lock:
        g = _mg.graph(live, pasts)
    g["view"] = _mg_meta(_MG_VIEW_KEY, {})
    g["can_undo"] = bool(_mg_meta(_MG_UNDO_KEY, None))
    return g


class MemGraphView(BaseModel):
    positions: dict = {}
    folded: list = []


class MemGraphOrganize(BaseModel):
    apply: dict = {}


_MG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "memgraph")
_MG_FILES = {"index.html": "text/html", "app.js": "text/javascript",
             "style.css": "text/css"}
_MG_KEYS = ("mg.title", "mg.find", "mg.new_package", "mg.new_name", "mg.undo",
            "mg.organize", "mg.organizing", "mg.proposal_title", "mg.proposal_sum",
            "mg.nothing_to_do", "mg.links", "mg.cancel", "mg.apply", "mg.unlink",
            "mg.link_words", "mg.counts", "mg.hint", "mg.tidy", "mg.loose",
            "mg.before", "mg.how_replaced", "mg.how_edited",
            "mg.fold", "mg.unfold", "mg.fit", "mg.link_pick", "mg.package",
            "mg.none", "mg.no_links", "mg.link_to", "mg.name", "mg.inside",
            "mg.show_all", "mg.unpack", "mg.holds", "mg.empty_pkg", "mg.counts_in")


@app.get("/memory/graph/app")
def memory_graph_app():
    from fastapi.responses import FileResponse
    return FileResponse(os.path.join(_MG_DIR, "index.html"), media_type="text/html",
                        headers={"Cache-Control": "no-store"})


@app.get("/memory/graph/static/{name}")
def memory_graph_static(name: str):
    from fastapi.responses import FileResponse
    if name not in _MG_FILES:
        raise HTTPException(404, "no such file")
    return FileResponse(os.path.join(_MG_DIR, name), media_type=_MG_FILES[name],
                        headers={"Cache-Control": "no-store"})


@app.get("/memory/graph/i18n")
def memory_graph_i18n():
    out = {}
    for k in _MG_KEYS:
        try:
            out[k] = _tr(k, **{a: "{" + a + "}" for a in ("facts", "packages", "links", "n")})
        except Exception:
            out[k] = k
    return out


@app.get("/memory/graph")
def memory_graph():
    return _mg_payload()


@app.post("/memory/graph/op")
async def memory_graph_op(request: Request):
    try:
        op = await request.json()
    except Exception:
        op = None
    if not isinstance(op, dict):
        return {"error": "the body is one op object"}
    return await asyncio.to_thread(_memory_graph_op, op)


def _memory_graph_op(op):
    with _facts_lock:
        _f = next((f for f in _facts_data if f.get("id") == op.get("id")), None) \
            if op.get("op") == "text" else None
        _was = (_f or {}).get("text", "")
        changed, err = _mg.apply_op([f for f in _facts_data if _fact_live(f)], op)
        if changed and _f is not None and _was.strip() and _f.get("text") != _was:
            _f["history"] = (list(_f.get("history") or []) + [{
                "text": _was, "ts": datetime.now().isoformat()}])[-_FACT_PAST_MAX:]
        if changed:
            _save_facts_to_disk()
    if changed and _f is not None:
        _fact_changed(_f["id"], _was, _f.get("text", ""))
    if err:
        return {"error": err, **_mg_payload()}
    return {"ok": True, "changed": changed, **_mg_payload()}


@app.post("/memory/graph/view")
def memory_graph_view(req: MemGraphView):
    _mg_meta_set(_MG_VIEW_KEY, {"positions": req.positions, "folded": req.folded})
    return {"ok": True}


@app.post("/memory/graph/organize")
def memory_graph_organize(req: MemGraphOrganize):
    if req.apply:
        before = _mg_apply(req.apply)
        _mg_meta_set(_MG_UNDO_KEY, before)
        return {"ok": True, "applied": len(before), **_mg_payload()}
    facts = [dict(f) for f in _live_facts()]
    loose = [f for f in facts if not _mg.clean_group(f.get("group", ""))]
    if not loose:
        return {"ok": True, "proposal": {"groups": {}, "links": []},
                "message": "Every fact is already in a package."}
    prop = _mg_propose(loose, facts)
    if prop is None:
        return {"error": "The memory model gave no arrangement it could be "
                         "read from. Nothing was changed."}
    by_id = {f.get("id"): f.get("text", "") for f in facts}
    preview = {}
    for fid, path in prop["groups"].items():
        preview.setdefault(path, []).append(by_id.get(fid, ""))
    return {"ok": True, "proposal": prop, "preview": preview,
            "links_preview": [[by_id.get(a, ""), by_id.get(b, ""), w]
                              for a, b, w in prop["links"]]}


def _mg_propose(loose, facts):
    existing = {g["id"] for g in _mg.graph(facts)["groups"]}
    known = {f.get("id") for f in facts}
    prop = {"groups": {}, "links": []}
    _llm_breaker_rearm()
    for i in range(0, len(loose), _MG_ORGANIZE_BATCH):
        batch = loose[i:i + _MG_ORGANIZE_BATCH]
        msgs = _mg.organize_request(batch, existing | set(prop["groups"].values()))
        r = _llm_call_json(msgs[1]["content"], system=msgs[0]["content"],
                           breaker=False, quiet=True, timeout=600)
        got = _mg.parse_organize(json.dumps(r) if isinstance(r, (dict, list)) else str(r or ""),
                                 known)
        if got is None:
            return None
        prop["groups"].update(got["groups"])
        prop["links"] += [list(x) for x in got["links"]]
    return prop


def _mg_apply(prop, looked_at=None):
    with _facts_lock:
        live = {f.get("id"): f for f in _facts_data if _fact_live(f)}
        before = {}
        for fid, path in (prop.get("groups") or {}).items():
            f = live.get(fid)
            if f is None:
                continue
            before.setdefault(fid, {"group": f.get("group", ""),
                                    "links": list(f.get("links") or [])})
            f["group"] = _mg.clean_group(path)
        for ln in prop.get("links") or []:
            if not isinstance(ln, list) or len(ln) < 2:
                continue
            a, b, w = (list(ln) + [""])[:3]
            f = live.get(a)
            if f is None or b not in live:
                continue
            before.setdefault(a, {"group": f.get("group", ""),
                                  "links": list(f.get("links") or [])})
            _mg.apply_op(list(live.values()), {"op": "link", "from": a, "to": b,
                                               "label": w})
        _now = datetime.now().isoformat()
        for fid in (looked_at or ()):
            if fid in live:
                live[fid]["arranged_at"] = _now
        for fid in set(before) | set(looked_at or ()):
            if fid in live:
                _fact_touch(live[fid])
        _save_facts_to_disk()
    return before


@app.post("/memory/graph/undo")
def memory_graph_undo():
    before = _mg_meta(_MG_UNDO_KEY, None)
    if not before:
        return {"error": "Nothing to undo."}
    with _facts_lock:
        for f in _facts_data:
            b = before.get(f.get("id"))
            if b is not None:
                f["group"] = b.get("group", "")
                f["links"] = b.get("links", [])
        _save_facts_to_disk()
    _mg_meta_set(_MG_UNDO_KEY, None)
    return {"ok": True, **_mg_payload()}


@app.get("/facts/list")
def facts_list():
    try:
        _, _inside, _outside = facts_catalogue()
    except Exception:
        _inside = _outside = None
    _arch = [f for f in _facts_data if not _fact_live(f)]
    _vd, _ad = _life_days()
    _asking = {r.get("target_id") for r in _proposals_rows()
               if r.get("action") == "ask" and r.get("status") == "pending"}

    _left = {}
    _today = datetime.now().date()
    for f in _facts_data:
        if f.get("until") and _fact_live(f) and f.get("id") not in _asking:
            try:
                _left[f.get("id")] = (max(0, (datetime.strptime(f["until"], "%Y-%m-%d").date()
                                              - _today).days + 1), None)
                continue
            except ValueError:
                pass
        d = {"volatile": _vd, "relevant": _ad}.get(f.get("life"))
        if not d or not _fact_live(f) or f.get("id") in _asking:
            continue
        _h = f.get("heard")
        quiet = _fact_silence(f, [_h] if _h else [])
        _left[f.get("id")] = (None if quiet is None else max(0, d - quiet), _h)
    return {"facts": [dict(f, generic=_fact_looks_generic(f.get("text", "")),
                           days_left=_left.get(f.get("id"), (None, None))[0],
                           kept_by=_left.get(f.get("id"), (None, None))[1],
                           asking=f.get("id") in _asking)
                      for f in _facts_data],
            "total": len(_facts_data),
            "live": sum(1 for f in _facts_data if _fact_live(f)),
            "archived": len(_arch),
            "archived_bytes": len(json.dumps(_arch, ensure_ascii=False).encode("utf-8")),
            "injected": _inside, "outside": _outside,
            "generic": sum(1 for f in _facts_data
                           if _fact_looks_generic(f.get("text", "")))}


_PURGE_WORDS = ("BORRAR TODO", "DELETE ALL")


class LogPurgeReq(BaseModel):
    session: Optional[str] = None
    all: bool = False
    confirm: str = ""


@app.get("/log/sessions")
def log_sessions():
    sql = _get_sql()
    if sql is None or not getattr(sql, "fts", False):
        return {"sessions": [], "total": 0}
    return {"sessions": sql.sessions_logged(), "total": sql.messages_count()}


@app.post("/log/purge")
def log_purge(req: LogPurgeReq):
    sql = _get_sql()
    if sql is None or not getattr(sql, "fts", False):
        return {"error": "log unavailable"}
    if req.all:
        if (req.confirm or "").strip().upper() not in _PURGE_WORDS:
            return {"error": f"confirm must be exactly one of {_PURGE_WORDS}",
                    "would_delete": sql.messages_count()}
        n = sql.forget_messages()
    elif req.session is not None:
        n = sql.forget_messages(session=req.session)
    else:
        return {"error": "give a session, or all=true"}
    return {"deleted": n, "left": sql.messages_count()}


class FactsPurgeReq(BaseModel):
    ids: list = []
    all: bool = False
    archived: bool = False
    confirm: str = ""


def _autolog_forget_facts(ids):
    sql = _get_sql()
    ids = set(ids or [])
    if sql is None or not ids:
        return 0
    n = 0
    for r in _autolog_rows():
        u = r.get("undo") or {}
        if any(isinstance(i, dict) and i.get("id") in ids
               for i in (u.get("facts_before") or [])):
            r["undo"] = {}
            r["undo_gone"] = "purged"
            sql.upsert(_AUTOLOG_STORE, r["id"], r)
            n += 1
    return n


@app.post("/facts/purge")
def facts_purge(req: FactsPurgeReq):
    if req.all:
        if (req.confirm or "").strip().upper() not in _PURGE_WORDS:
            return {"error": f"confirm must be exactly one of {_PURGE_WORDS}",
                    "would_delete": len(_facts_data)}
        ids = [f.get("id") for f in list(_facts_data)]
    elif req.archived:
        ids = [f.get("id") for f in list(_facts_data) if not _fact_live(f)]
    else:
        ids = [i for i in (req.ids or []) if i]
    gone = [i for i in ids if _remove_fact(i)]
    _autolog_forget_facts(gone)
    return {"deleted": len(gone), "left": len(_facts_data),
            "archived_left": sum(1 for f in _facts_data if not _fact_live(f))}


@app.delete("/facts/{fact_id}")
def facts_delete(fact_id: str):
    ok = _remove_fact_told(fact_id)
    if ok:
        _autolog_forget_facts([fact_id])
    return {"deleted": ok}


class FactUpdateReq(BaseModel):
    text: str = None
    tags: list = None
    hits: int = None


@app.patch("/facts/{fact_id}")
def facts_update(fact_id: str, req: FactUpdateReq):
    fact = _update_fact_told(fact_id, text=req.text, tags=req.tags, hits=req.hits)
    if fact is None:
        return {"updated": False, "error": "fact no encontrado"}
    return {"updated": True, "fact": fact}


@app.get("/lessons/list")
def lessons_list():
    return {
        "total": len(_lessons_data),
        "active": sum(1 for l in _lessons_data if not l.get("stale")),
        "lessons": _lessons_data,
    }


@app.delete("/lessons/{lesson_id}")
def lessons_delete(lesson_id: str):
    global _lessons_data
    with _lessons_lock:
        before = len(_lessons_data)
        _lessons_data = [l for l in _lessons_data if l.get("id") != lesson_id]
        if len(_lessons_data) == before:
            return {"deleted": False, "reason": "not_found"}
        _save_lessons_to_disk()
    return {"deleted": True, "remaining": len(_lessons_data)}



def _scrub_startup_env(name):
    system = platform.system()
    if system not in ("Linux", "Darwin"):
        return
    try:
        import ctypes
        libc = ctypes.CDLL(None)
        if system == "Darwin":
            get_env = libc._NSGetEnviron
            get_env.restype = ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            env = get_env().contents
        else:
            env = ctypes.POINTER(ctypes.c_void_p).in_dll(libc, "environ")
        key = (name + "=").encode()
        i = 0
        while env[i]:
            entry = ctypes.string_at(env[i])
            if entry.startswith(key):
                ctypes.memset(env[i] + len(key), 0, len(entry) - len(key))
            i += 1
    except Exception as e:
        print(f"[VAULT] could not scrub the start-up environment: {e}", file=sys.stderr)


def _gave_up(why):
    try:
        from hoplita_paths import hoplita_base
        with open(os.path.join(hoplita_base(), "hoplita-mcp.gaveup"), "w", encoding="utf-8") as f:
            json.dump({"at": time.time(), "why": why}, f)
    except Exception:
        pass
    if os.environ.get("HOPLITA_GUI_PROMPT") == "1":
        try:
            from PyQt6.QtWidgets import QApplication, QMessageBox
            QApplication.instance() or QApplication(sys.argv)
            QMessageBox.critical(None, "HOPLITA MCP", why)
        except Exception:
            pass
    sys.exit(1)


def _get_vault_password(note=""):
    from hoplita_i18n import t as _t
    env_pwd = os.environ.get("HOPLITA_VAULT_PASSWORD")
    if env_pwd:
        _scrub_startup_env("HOPLITA_VAULT_PASSWORD")
    os.environ.pop("HOPLITA_VAULT_PASSWORD", None)
    if env_pwd:
        print("🔐 " + _t("mcp.password_from_env"))
        return env_pwd
    kp = os.path.join(hoplita_base(), "vault.key")
    if (os.environ.get("HOPLITA_VAULT") == "open" or os.path.exists(kp)
            or (os.environ.get("HOPLITA_SPAWN_TOKEN")
                and not os.path.exists(os.path.join(hoplita_base(), "hoplita.db")))):
        if not os.path.exists(kp):
            import secrets as _secrets
            fd = os.open(kp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(_secrets.token_urlsafe(32))
        print("🔓 " + _t("mcp.vault_open", path=kp))
        with open(kp, encoding="utf-8") as fh:
            return fh.read().strip()
    force_gui = os.environ.get("HOPLITA_GUI_PROMPT") == "1"
    _new = not os.path.exists(os.path.join(hoplita_base(), "hoplita.db"))
    _joins = _new and os.path.exists(os.path.join(hoplita_base(), "fed_identity.json.encrypted"))
    if not force_gui and sys.stdin and sys.stdin.isatty():
        if not _new:
            return getpass.getpass("🔐 " + _t("mcp.vault_prompt_known") + " ")
        if _joins:
            print(_t("mcp.vault_join"))
            return getpass.getpass("🔐 " + _t("mcp.vault_join_prompt") + " ")
        while True:
            print("⚠ " + _t("mcp.vault_new_head"))
            print(_t("mcp.vault_new"))
            p1 = getpass.getpass("🔐 " + _t("mcp.vault_new_prompt") + " ")
            if p1 and p1 == getpass.getpass("🔐 " + _t("mcp.vault_again") + " "):
                return p1
            print(_t("mcp.vault_mismatch"))
    print("🔐 " + _t("mcp.vault_qt_dialog"), file=sys.stderr)
    try:
        from PyQt6.QtWidgets import QApplication, QInputDialog, QLineEdit
        app = QApplication.instance() or QApplication(sys.argv)
        app.setStyleSheet(
            "QInputDialog, QDialog { background:#0f172a; }"
            "QLabel { color:#e2e8f0; font-size:13px; }"
            "QLineEdit { background:#1e293b; color:#e2e8f0; border:1px solid "
            "#334155; border-radius:6px; padding:6px 10px; }"
            "QPushButton { background:#3b82f6; color:white; border:none; "
            "border-radius:6px; padding:6px 16px; font-weight:bold; }"
            "QPushButton:hover { background:#2563eb; }")
        from PyQt6.QtCore import Qt as _Qt, QTimer as _QT
        dlg = QInputDialog()
        dlg.setWindowTitle("HOPLITA MCP")
        dlg.setTextEchoMode(QLineEdit.EchoMode.Password)
        dlg.setWindowFlag(_Qt.WindowType.WindowStaysOnTopHint, True)

        def _front():
            dlg.raise_()
            dlg.activateWindow()
            if sys.platform == "darwin":
                import mac_dialogs
                mac_dialogs.activate_app()
        _QT.singleShot(0, _front)
        _keep = _QT(dlg)
        _keep.timeout.connect(lambda: dlg.isActiveWindow() or _front())
        _keep.start(1500)
        _QT.singleShot(15000, _keep.stop)

        def _dispose():
            _keep.stop()
            dlg.close()
            dlg.deleteLater()
            for _ in range(6):
                app.processEvents()
                app.sendPostedEvents()
                time.sleep(0.05)
            if sys.platform == "darwin":
                import mac_dialogs
                mac_dialogs.retire_app()

        def _ask(label):
            dlg.setTextValue("")
            dlg.setLabelText(label)
            from PyQt6.QtWidgets import QLabel as _QL
            for _lb in dlg.findChildren(_QL):
                _lb.setWordWrap(True)
            dlg.setFixedWidth(460)
            ok_pressed = dlg.exec() == 1
            if not ok_pressed:
                print("❌ " + _t("mcp.vault_cancelled"), file=sys.stderr)
                _gave_up(_t("mcp.vault_cancelled_gui"))
            return dlg.textValue()

        if not _new:
            _r = _ask((note + "\n\n" if note else "") + "🔐 " + _t("mcp.vault_prompt_known"))
            _dispose()
            return _r
        if _joins:
            import html as _html_mod
            dlg.setWindowTitle(_t("mcp.vault_join_title"))
            _r = _ask('<p style="color:#93c5fd;font-weight:bold;font-size:15px;">'
                        + _html_mod.escape(_t("mcp.vault_join_head")) + "</p><p>"
                        + _html_mod.escape(_t("mcp.vault_join")) + "</p>"
                        + ('<p style="color:#f87171;">' + _html_mod.escape(note) + "</p>" if note else "")
                        + "<p>🔐 " + _html_mod.escape(_t("mcp.vault_join_prompt")) + "</p>")
            _dispose()
            return _r
        import html as _html_mod
        dlg.setWindowTitle(_t("mcp.vault_new_title"))
        _warn = ('<p style="color:#fbbf24;font-weight:bold;font-size:15px;">'
                 + _html_mod.escape(_t("mcp.vault_new_head")) + "</p><p>"
                 + _html_mod.escape(_t("mcp.vault_new")) + "</p>")
        _note = note
        while True:
            p1 = _ask(_warn + ('<p style="color:#f87171;">' + _html_mod.escape(_note) + "</p>" if _note else "")
                      + "<p>🔐 " + _html_mod.escape(_t("mcp.vault_new_prompt")) + "</p>")
            if p1 and p1 == _ask(_warn + "<p>🔐 " + _html_mod.escape(_t("mcp.vault_again")) + "</p>"):
                _dispose()
                return p1
            _note = _t("mcp.vault_mismatch")
    except ImportError:
        print("❌ " + _t("mcp.vault_no_qt"), file=sys.stderr)
        print("   " + _t("mcp.vault_no_qt_hint1"), file=sys.stderr)
        print("   " + _t("mcp.vault_no_qt_hint2"),
              file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"❌ Error opening Qt dialog: {e}", file=sys.stderr)
        print("   As a workaround, set the HOPLITA_VAULT_PASSWORD env var.",
              file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    import argparse, uvicorn
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=9077)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--playwright-install", action="store_true",
                        help="Install the Playwright Chromium browser and exit "
                             "(used by the Inno installer after deployment).")
    args = parser.parse_args()

    if args.playwright_install:
        try:
            import subprocess as _sp
            print("Installing Chromium browser for browser-use...")
            _sp.run([sys.executable, "-m", "playwright", "install", "chromium"], check=False)
            print("Browser installed (or already present).")
        except Exception as _e:
            print(f"Could not install the browser: {_e}")
        sys.exit(0)

    def _t0(key, **kw):
        try:
            from hoplita_i18n import t as _tt
            return _tt(key, **kw)
        except Exception:
            return key
    try:
        from hoplita_i18n import load_language as _load_lang
        _load_lang(load_config().get("APP", "language", fallback="en"))
    except Exception as _le:
        print(f"[MCP] i18n: {_le}")
    from hoplita_i18n import t as _t

    log_path = os.environ.get("HOPLITA_LOGFILE")
    if sys.stdout is None or sys.stderr is None:
        if not log_path:
            log_path = os.path.join(hoplita_base(), "hoplita-mcp.log")
        class _Null:
            def write(self, *a): pass
            def flush(self): pass
            def isatty(self): return False
            def fileno(self): raise OSError("no fileno")
            @property
            def encoding(self): return "utf-8"
        if sys.stdout is None: sys.stdout = _Null()
        if sys.stderr is None: sys.stderr = _Null()
    if log_path:
        try:
            log_file = open(log_path, "a", encoding="utf-8", buffering=1)
            log_file.write(f"\n\n=== HOPLITA MCP start {datetime.now().isoformat()} ===\n")

            class _Tee:
                def __init__(self, *streams): self.streams = streams
                def write(self, data):
                    for s in self.streams:
                        try: s.write(data)
                        except Exception: pass
                def flush(self):
                    for s in self.streams:
                        try: s.flush()
                        except Exception: pass
                def isatty(self):
                    for s in self.streams:
                        try:
                            if hasattr(s, "isatty"):
                                return s.isatty()
                        except Exception: pass
                    return False
                def fileno(self):
                    for s in self.streams:
                        try:
                            if hasattr(s, "fileno"):
                                return s.fileno()
                        except Exception: pass
                    raise OSError("no fileno")
                @property
                def encoding(self):
                    for s in self.streams:
                        enc = getattr(s, "encoding", None)
                        if enc: return enc
                    return "utf-8"

            sys.stdout = _Tee(sys.stdout, log_file)
            sys.stderr = _Tee(sys.stderr, log_file)
            print("[MCP] " + _t0("mcp.log_dual", path=log_path))
        except Exception as e:
            print("[MCP] ⚠ " + _t0("mcp.log_fail", path=log_path, err=e))

    import hoplita_version as _ver
    _lab = _ver.label()
    _C, _R = "\033[38;5;39m", "\033[0m"
    _w = 39
    print("\n╔" + "═" * _w + "╗")
    print("║" + "HOPLITA MCP".center(_w) + "║")
    print("║" + (" " * ((_w - len(_lab)) // 2)) + _C + _lab + _R
          + (" " * (_w - len(_lab) - (_w - len(_lab)) // 2)) + "║")
    print("╚" + "═" * _w + "╝\n")
    import socket as _socket

    def _free(port):
        sk = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
        sk.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
        try:
            sk.bind((args.host, port))
            return True
        except OSError:
            return False
        finally:
            sk.close()
    _mark = _child_mark()
    if _mark is not None and not _free(args.port):
        _new = next((p for p in range(args.port + 1, args.port + 200) if _free(p)), None)
        if _new:
            print(f"[MCP] port {args.port} is taken: this child serves on {_new}")
            args.port = _new
            _child_mark(port=_new)
    test_sock = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
    test_sock.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
    try:
        test_sock.bind((args.host, args.port))
        test_sock.close()
    except OSError as e:
        print("\n❌ " + _t("mcp.port_busy", port=args.port, host=args.host,
                            err=e))
        print("   " + _t("mcp.port_busy_hint"))
        if platform.system() == "Windows":
            print(f"     PowerShell: Get-NetTCPConnection -LocalPort {args.port} | "
                  f"ForEach-Object {{ Stop-Process -Id $_.OwningProcess -Force }}")
            print(f"     CMD:        for /f \"tokens=5\" %a in "
                  f"('netstat -ano ^| findstr :{args.port}') do taskkill /F /PID %a")
        else:
            print(f"     Linux/Mac:  fuser -k {args.port}/tcp")
        sys.exit(1)

    from hoplita_paths import hoplita_base as _hb
    os.makedirs(_hb(), exist_ok=True)
    try:
        os.remove(os.path.join(_hb(), "hoplita-mcp.gaveup"))
    except OSError:
        pass
    _load_spawn_file()
    password = _get_vault_password()
    _boot = {"t": time.time(), "steps": []}

    def _boot_mark(label):
        now = time.time()
        _boot["steps"].append((label, now - _boot["t"]))
        _boot["t"] = now

    try:
        _attempt = 0
        while True:
            try:
                if not password:
                    raise VaultPasswordError("empty")
                init_managers(password)
                break
            except VaultPasswordError:
                _attempt += 1
                if _attempt >= 3:
                    print(_t("mcp.wrong_password_final"))
                    _gave_up(_t("mcp.wrong_password_final_gui"))
                print(_t("mcp.wrong_password"))
                password = _get_vault_password(
                    note=_t("mcp.wrong_password_try", n=_attempt + 1, of=3))
                _boot["t"] = time.time()
        _boot_mark("vault+data")
        register_tools()
        register_tool_params()
        register_hands_tools()
        _load_firewall()
        _ensure_venv_in_path()
        _boot_mark("tools")
        _load_external_mcps()
        _boot_mark("external MCPs")
        _google_load()
        _boot_mark("Google")
        _review_start()
        register_manager_map()
        import fed_agent as _fa_bg
        hoplita_background.configure(
            _hb(), run_fn=_background_run_tool,
            deliver_fn=_background_deliver, max_fn=_background_ceiling,
            window_fn=_window_call,
            fence_fn=lambda conv, tab: _TAB_FENCE.get(tab or "") or _TAB_FENCE.get(conv or ""))
        _fa_bg.configure_background(_BackgroundAdapter)
        hoplita_background.start()
        _enroll_from_env()
        import hoplita_fence
        sys.addaudithook(hoplita_fence.guard(_turn_fence, own=[_hb()]))
        cron_mgr.runs_here = _cron_runs_here
        threading.Thread(target=_cron_clock, daemon=True, name="cron-clock").start()

        def _old_child_keys():
            import fed_tools as _ft
            for _ in range(6):
                try:
                    if _ft.forget_old_child_keys_once() is not None or \
                            _ft._store().data.get(_ft._OLD_CHILD_KEYS_DONE):
                        return
                except Exception as _e:
                    print(f"[FED] old keys not checked: {_e}", file=sys.stderr)
                time.sleep(20)
        threading.Thread(target=_old_child_keys, daemon=True).start()
        def _ar_resume():
            try:
                _ar_wire().resume_all()
            except Exception as _e:
                print(f"[AR] loops not resumed: {_e}", file=sys.stderr)
        threading.Thread(target=_ar_resume, daemon=True).start()
        threading.Thread(target=backfill_message_log, daemon=True).start()

        try:
            import fed_tools
            fed_tools.start_sync_engine()
            print("[MCP] ✓ Shared-folder sync engine active")
        except Exception as _e:
            print("[MCP] ⚠ " + _t0("mcp.sync_engine_fail", err=_e))

        if CONFIG and CONFIG.getboolean("MCP", "sync_on_boot", fallback=False):
            def _boot_pull():
                try:
                    import fed_tools as _ft
                    r = _ft.tool_fed_sync_pull() or {}
                    if r.get("skipped"):
                        print("[MCP] – " + _t0("mcp.boot_sync_skipped",
                                               why=r["skipped"]))
                    elif r.get("error"):
                        print("[MCP] ⚠ " + _t0("mcp.boot_sync_fail",
                                               err=r["error"]), file=sys.stderr)
                    elif r.get("version") is None:
                        print("[MCP] – " + _t0("mcp.boot_sync_empty"))
                    else:
                        print("[MCP] ✓ " + _t0("mcp.boot_sync_ok",
                                               n=r.get("merged", 0),
                                               v=r["version"]))
                except Exception as _e:
                    print("[MCP] ⚠ " + _t0("mcp.boot_sync_fail", err=_e),
                          file=sys.stderr)
            threading.Thread(target=_boot_pull, daemon=True,
                             name="fed_boot_pull").start()
        try:
            import fed_agent
            fed_agent.set_result_cap(CONFIG.getint(
                "AGENTIC", "tool_result_max_chars", fallback=8000))
            fed_agent.configure(
                llm_chat=_llm_chat_with_tools,
                get_tools=_allowed_tools,
                get_tool_params=lambda: TOOL_PARAMS,
                max_iter=CONFIG.getint("CHAT", "agentic_max_iterations", fallback=8),
                translate=_t,
                get_max_tokens=_llm_max_tokens,
                qa_budget_chars=CONFIG.getint("CHAT", "qa_budget_chars",
                                              fallback=40000))

            def _side_chat(m, tl, max_tokens=None):
                _b, _k, _mo = _resolve_endpoint("MEMORY")
                return _llm_chat_with_tools(m, tl, base_url=_b, api_key=_k,
                                            model=_mo, max_tokens=max_tokens)
            _side_chat.label = _background_model_name
            fed_agent.configure_side_chat(_side_chat)
            fed_agent.configure_consent(_fed_consent)
            fed_agent.configure_args_rewrite(_sub_remap_args)
            if CONFIG.getboolean("AGENTIC", "defer_tool_schemas", fallback=True):
                _load_tool_uses()
                fed_agent.configure_deferred(hot=hot_tools,
                                             catalogue=tool_catalogue,
                                             on_tool_used=_tool_used)
                print(f"[MCP] ✓ schemas on demand "
                      f"(hot: {len(hot_tools())}, "
                      f"shelf: {len(tool_catalogue(hot_tools()))})")
            print("[MCP] ✓ MCP agentic loop configured")
        except Exception as _e:
            print(f"[MCP] ⚠ MCP agentic loop failed to configure: {_e}")
        try:
            import fed_agent
            fed_agent.set_metacog(
                enabled=CONFIG.getboolean("CHAT", "metacog", fallback=True),
                stall_seconds=CONFIG.getint("CHAT", "metacog_stall_seconds",
                                            fallback=120),
                stall_tools=CONFIG.getint("CHAT", "metacog_stall_tools",
                                          fallback=4),
                heavy_cut=CONFIG.getint("CHAT", "heavy_sterile_cut",
                                        fallback=3))
        except Exception as _e:
            print(f"[MCP] ⚠ metacog knobs not applied (loop still up): {_e}",
                  file=sys.stderr)
        try:
            import fed_session, fed_agent, fed_tools
            fed_session.configure(
                store_getter=lambda: fed_store,
                run_turn=_session_run_turn,
                execute_local_tool=lambda name, args: (
                    json.dumps(TOOLS[name]["fn"](args), ensure_ascii=False)
                    if name in TOOLS else json.dumps({"error": f"tool '{name}' does not exist"})),
                session_system_getter=_build_session_system,
                session_tools_getter=_session_tools,
                orchestration_ctx=lambda **kw: _orchestration_ctx(
                    OrchestrationCtx(remote=True, **kw)))
            fed_session.set_mirror_sink(
                lambda ev: fed_tools._push_inbound_session_event(
                    fed_store.data.get("handle", ""), ev))
            import fed_conv
            fed_conv.configure(lambda peer, ev: fed_tools._push_inbound_session_event(peer, ev))
            fed_tools.start_session_engine()
            print("[MCP] ✓ Federated sessions active (ask remote agent)")
        except Exception as _e:
            print(f"[MCP] ⚠ Federated sessions failed to start: {_e}")
    except Exception as e:
        import traceback as _tb
        print(f"❌ MCP startup failed: {e}")
        _tb.print_exc()
        try:
            _crash = os.path.join(hoplita_base(), "hoplita-mcp.log")
            with open(_crash, "a", encoding="utf-8") as _lf:
                _lf.write(f"\n=== STARTUP CRASH {datetime.now().isoformat()} ===\n")
                _tb.print_exc(file=_lf)
            print(f"   (traceback saved to {_crash})")
        except Exception:
            pass
        sys.exit(1)
    _boot_mark("the rest")
    print("[BOOT] " + " · ".join(f"{k} {v:.1f}s" for k, v in _boot["steps"])
          + f" · serving after {sum(v for _, v in _boot['steps']):.1f}s")
    print(f"\n  ✓ {len(TOOLS)} tools\n  ✓ http://{args.host}:{args.port}\n")
    print(f"[HOPLITA MCP] {_ver.long_label()} starting on "
          f"{args.host}:{args.port}")
    _SERVE["host"] = "127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host
    _SERVE["port"] = args.port
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
