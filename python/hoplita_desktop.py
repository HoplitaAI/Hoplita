import base64
import collections
import difflib
import glob
import io
import json
import os
import re
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import hands_view

_SYSTEM = platform.system()
IS_LINUX = _SYSTEM == "Linux"
IS_WINDOWS = _SYSTEM == "Windows"
IS_MAC = _SYSTEM == "Darwin"

OWN_MARKERS = ("hoplita-gui", "hoplita-mcp", "hoplita_launch", "hoplita_hud")
_EXTRA_OWN_PIDS = set()

_KEYSYMS = {
    "return": 0xff0d, "enter": 0xff0d, "tab": 0xff09, "escape": 0xff1b,
    "esc": 0xff1b, "backspace": 0xff08, "delete": 0xffff, "del": 0xffff,
    "insert": 0xff63, "home": 0xff50, "end": 0xff57, "pageup": 0xff55,
    "pagedown": 0xff56, "up": 0xff52, "down": 0xff54, "left": 0xff51,
    "right": 0xff53, "space": 0x0020,
    "ctrl": 0xffe3, "control": 0xffe3, "shift": 0xffe1, "alt": 0xffe9,
    "super": 0xffeb, "meta": 0xffeb, "win": 0xffeb, "cmd": 0xffeb,
}
for _i in range(1, 13):
    _KEYSYMS[f"f{_i}"] = 0xffbe + _i - 1
_MODIFIERS = ("ctrl", "control", "shift", "alt", "super", "meta", "win", "cmd")



_FOUND = {}


def _answers(sock):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1)
            s.connect(sock)
        return True
    except OSError:
        return False


def _screen_socket(name, value, rt):
    if name == "WAYLAND_DISPLAY":
        return os.path.join(rt, value)
    m = re.match(r":(\d+)", value)
    return f"/tmp/.X11-unix/X{m.group(1)}" if m else ""


_SAID = {"at": 0.0, "env": {}}


def _session_says():
    if time.time() - _SAID["at"] > 2:
        try:
            out = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True,
                                 timeout=5).stdout
        except Exception:
            out = ""
        _SAID.update(at=time.time(), env=dict(ln.split("=", 1) for ln in out.splitlines() if "=" in ln))
    return _SAID["env"]


def discover_session():
    if not IS_LINUX:
        return
    try:
        uid = os.getuid()
    except Exception:
        return
    rt = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    for k in ("WAYLAND_DISPLAY", "DISPLAY"):
        if k in _FOUND and os.environ.get(k) == _FOUND[k] and not _answers(_screen_socket(k, _FOUND[k], rt)):
            for gone in [k] + (["XAUTHORITY"] if "XAUTHORITY" in _FOUND else []):
                os.environ.pop(gone, None)
                _FOUND.pop(gone, None)
    was = {k: os.environ.get(k) for k in ("WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY")}
    try:
        _discover(rt)
    finally:
        _FOUND.update({k: os.environ[k] for k, v in was.items() if not v and os.environ.get(k)})


def _discover(rt):
    if os.path.isdir(rt):
        os.environ.setdefault("XDG_RUNTIME_DIR", rt)
        if not os.environ.get("DBUS_SESSION_BUS_ADDRESS") \
                and os.path.exists(os.path.join(rt, "bus")):
            os.environ["DBUS_SESSION_BUS_ADDRESS"] = \
                "unix:path=" + os.path.join(rt, "bus")
        if not os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY"):
            says = _session_says()
            for k in ("WAYLAND_DISPLAY", "DISPLAY"):
                if says.get(k) and _answers(_screen_socket(k, says[k], rt)):
                    os.environ[k] = says[k]
                    if says.get("XAUTHORITY") and not os.environ.get("XAUTHORITY"):
                        os.environ["XAUTHORITY"] = says["XAUTHORITY"]
        if not os.environ.get("WAYLAND_DISPLAY"):
            for cand in sorted(os.listdir(rt)):
                if cand.startswith("wayland-") and not cand.endswith(".lock") and _answers(os.path.join(rt, cand)):
                    os.environ["WAYLAND_DISPLAY"] = cand
                    break
        if not os.environ.get("XAUTHORITY"):
            xa = sorted(glob.glob(os.path.join(rt, "xauth_*")))
            if xa:
                os.environ["XAUTHORITY"] = xa[0]
    if not os.environ.get("DISPLAY"):
        for sock in sorted(glob.glob("/tmp/.X11-unix/X*")):
            if _owned_by_me(sock) and _answers(sock):
                os.environ["DISPLAY"] = ":" + sock.rsplit("X", 1)[1]
                break


def _owned_by_me(path):
    try:
        return os.stat(path).st_uid == os.getuid()
    except Exception:
        return False


def session_type():
    if IS_WINDOWS:
        return "windows"
    if IS_MAC:
        return "macos"
    discover_session()
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "none"



def register_own_pid(pid):
    try:
        _EXTRA_OWN_PIDS.add(int(pid))
    except Exception:
        pass


def _cmdline_is_own(cmdline):
    low = (cmdline or "").lower()
    return any(m in low for m in OWN_MARKERS)


def own_pids():
    pids = {os.getpid()} | set(_EXTRA_OWN_PIDS)
    try:
        pids.add(os.getppid())
    except Exception:
        pass
    if IS_LINUX:
        for p in glob.glob("/proc/[0-9]*/cmdline"):
            try:
                with open(p, "rb") as f:
                    cl = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
                if _cmdline_is_own(cl):
                    pids.add(int(p.split("/")[2]))
            except Exception:
                continue
    else:
        try:
            import psutil
            for pr in psutil.process_iter(["pid", "cmdline"]):
                try:
                    if _cmdline_is_own(" ".join(pr.info.get("cmdline") or [])):
                        pids.add(pr.info["pid"])
                except Exception:
                    continue
        except Exception:
            pass
    return pids



class Session:

    def __init__(self, turn_id, label=""):
        self.turn_id = turn_id
        self.label = label
        self.started = time.time()
        self.actions = 0
        self.paused = threading.Event()
        self.stopped = False
        self.consented = False
        self.announced = False
        self.home = None
        self.taken = None
        self.stays = False
        self.elements = {}
        self.windows = {}
        self._seq = 0
        self.last_capture = None
        self.view = None
        self.tile = None
        self._ids = {}
        self.awake = set()
        self.wm_ids = {}
        self.open = {}
        self.shown = {}
        self.told_picture = False
        self.read_last = None
        self.frames = []
        self.frame_at = (0, 0)
        self.hud = None
        self.huds = collections.deque(maxlen=6)
        self.hud_was = None
        self.aside = None
        self.sees = True
        self.act_lock = threading.Lock()
        self.brisk = False
        self.read_at = 0
        self.go_on = None
        self.tell = None

    def id_of(self, prefix, key, obj=None):
        k = (prefix, key)
        if k not in self._ids:
            self._seq += 1
            self._ids[k] = f"{prefix}{self._seq}"
        i = self._ids[k]
        if obj is not None:
            self.elements[i] = obj
            if prefix == "w":
                self.windows[i] = obj
        return i

    def summary(self):
        return {"turn_id": self.turn_id, "label": self.label,
                "since": self.started, "actions": self.actions,
                "paused": self.paused.is_set(), "stopped": self.stopped}


_STATE = {"session": None}
_STATE_LOCK = threading.Lock()


def current():
    return _STATE["session"]


def acquire(turn_id, label=""):
    turn_id = (turn_id or "").strip() or "call"
    with _STATE_LOCK:
        s = _STATE["session"]
        if s is not None and s.turn_id != turn_id:
            return None, {
                "error": "the desktop hands are held by another conversation",
                "held_by_turn": s.turn_id, "held_since": s.started,
                "actions_so_far": s.actions,
                "hint": "one turn drives the desktop at a time on this "
                        "machine; wait for it to finish, or do this without "
                        "the desktop"}
        if s is None:
            s = Session(turn_id, label)
            _STATE["session"] = s
        return s, None


def release(turn_id):
    turn_id = (turn_id or "").strip() or "call"
    with _STATE_LOCK:
        s = _STATE["session"]
        if s is not None and s.turn_id == turn_id:
            _STATE["session"] = None
            return s
    return None


def control(turn_id, action, rect=None):
    with _STATE_LOCK:
        s = _STATE["session"]
    if s is None:
        return {"ok": False, "error": "no hands session"}
    if turn_id and s.turn_id != turn_id:
        return {"ok": False, "error": "that turn does not hold the hands",
                "held_by_turn": s.turn_id}
    if action == "pause":
        s.paused.set()
    elif action == "resume":
        s.paused.clear()
    elif action == "stop":
        s.stopped = True
        s.paused.clear()
    elif action == "hud":
        s.hud = [int(v) for v in rect] if rect and len(rect) == 4 else None
        if s.hud:
            s.huds.append(s.hud)
    elif action != "status":
        return {"ok": False, "error": f"unknown action '{action}'"}
    return {"ok": True, **s.summary()}


def wait_if_paused(session, cancel=None, poll=0.2):
    while True:
        if session.stopped:
            return {"error": "the desktop hands were stopped by the user",
                    "hint": "do not retry desktop actions this turn; report "
                            "what was done and what was not"}
        if callable(cancel) and cancel():
            return {"error": "the turn was cancelled"}
        if not session.paused.is_set():
            return None
        time.sleep(poll)



def _import_pyatspi():
    try:
        import pyatspi
        return pyatspi, ""
    except Exception as first:
        v = f"python{sys.version_info.major}.{sys.version_info.minor}"
        added = False
        for base in (f"/usr/lib64/{v}/site-packages", f"/usr/lib/{v}/site-packages",
                     f"/usr/lib/{v}/dist-packages",
                     f"/usr/lib/python3/dist-packages"):
            if os.path.isdir(base) and base not in sys.path:
                sys.path.append(base)
                added = True
        if added:
            try:
                import pyatspi
                return pyatspi, ""
            except Exception as second:
                return None, f"{second}"
        return None, f"{first}"


_WINDOW_ROLES = ("frame", "window", "dialog", "file chooser", "alert",
                 "color chooser", "font chooser", "filler")
_SKIP_ROLES = ("filler", "panel", "section", "viewport", "scroll pane",
               "separator", "unknown", "layered pane", "split pane")
_PRESS_NAMES = ("press", "click", "activate", "toggle", "jump", "open",
                "select", "expand or contract", "do default")


class AtspiBackend:

    name = "at-spi"

    def __init__(self):
        discover_session()
        self.mod, self.why = _import_pyatspi()
        self.desktop = None
        if self.mod:
            try:
                self.desktop = self.mod.Registry.getDesktop(0)
            except Exception as e:
                self.why = f"accessibility bus unreachable: {e}"
                self.mod = None

    @property
    def available(self):
        return self.mod is not None and self.desktop is not None

    def _states(self, obj):
        out = []
        try:
            st = obj.getState()
            for name in ("FOCUSED", "PRESSED", "CHECKED", "SELECTED",
                         "EXPANDED", "ACTIVE", "SENSITIVE", "SHOWING",
                         "VISIBLE", "EDITABLE", "FOCUSABLE", "ICONIFIED"):
                const = getattr(self.mod, "STATE_" + name, None)
                if const is not None and st.contains(const):
                    out.append(name.lower())
        except Exception:
            pass
        return out

    def _extents(self, obj):
        try:
            e = obj.queryComponent().getExtents(self.mod.DESKTOP_COORDS)
            return [int(e.x), int(e.y), int(e.width), int(e.height)]
        except Exception:
            return None

    def _text(self, obj, cap=200):
        try:
            t = obj.queryText()
            s = t.getText(0, -1) or ""
            return s[:cap]
        except Exception:
            return ""

    def _actions(self, obj):
        try:
            a = obj.queryAction()
            return [a.getName(i) for i in range(a.nActions)]
        except Exception:
            return []

    def windows(self, session, exclude):
        out = []
        for app in self._apps():
            try:
                pid = int(app.get_process_id())
            except Exception:
                pid = -1
            if pid in exclude:
                continue
            try:
                app_name = app.name or ""
                children = list(app)
            except Exception:
                continue
            for w in children:
                try:
                    role = w.getRoleName()
                except Exception:
                    continue
                if role not in _WINDOW_ROLES:
                    continue
                title = ""
                try:
                    title = w.name or ""
                except Exception:
                    pass
                states = self._states(w)
                wid = session.id_of("w", self.key_of(w), w)
                out.append({"id": wid, "app": app_name, "pid": pid,
                            "title": title, "role": role,
                            "active": "active" in states,
                            "minimized": "iconified" in states,
                            "extents": self._extents(w)})
        return out

    def _apps(self):
        for left in (2, 1, 0):
            try:
                return [a for a in self.desktop if a is not None]
            except Exception:
                if not left:
                    raise
                time.sleep(0.2)

    def kids(self, o):
        try:
            return [c for c in o if c is not None]
        except Exception:
            return []

    def role(self, o):
        try:
            return o.getRoleName()
        except Exception:
            return "unknown"

    def name_of(self, o, role=""):
        try:
            return o.name or ""
        except Exception:
            return ""

    def showing(self, o, window):
        try:
            return o.getState().contains(self.mod.STATE_SHOWING)
        except Exception:
            return False

    @staticmethod
    def key_of(o):
        return hash(o)

    def front(self, o):
        return False

    def label(self, obj):
        try:
            role = obj.getRoleName()
        except Exception:
            role = ""
        try:
            name = (obj.name or "").strip()
        except Exception:
            name = ""
        if not name:
            name = (self._text(obj, cap=40) or "").strip()
        if role and name:
            return f'{role} «{name}»'
        return name or role or "element"

    def read(self, obj):
        t = self._text(obj, cap=4000)
        if t:
            return t
        try:
            n = obj.name or ""
            d = obj.description or ""
            return (n + ((" — " + d) if d else "")).strip()
        except Exception:
            return ""

    def subtree_text(self, root, cap=6000):
        parts = []

        def walk(o, d):
            if d > 12 or sum(len(p) for p in parts) > cap:
                return
            try:
                kids = list(o)
            except Exception:
                return
            for c in kids:
                try:
                    n = c.name or ""
                except Exception:
                    n = ""
                t = self._text(c)
                for s in (n, t):
                    if s and s not in parts:
                        parts.append(s)
                walk(c, d + 1)

        walk(root, 0)
        return "\n".join(parts)

    def top_window(self, obj):
        cur = obj
        for _ in range(40):
            try:
                role = cur.getRoleName()
                parent = cur.parent
            except Exception:
                break
            if role in _WINDOW_ROLES and parent is not None:
                try:
                    if parent.getRoleName() == "application":
                        return cur
                except Exception:
                    return cur
            if parent is None:
                break
            cur = parent
        return obj

    def all_text(self, exclude, cap=20000):
        parts = []
        for app in self._apps():
            try:
                if int(app.get_process_id()) in exclude:
                    continue
                parts.append(self.subtree_text(app, cap=cap))
            except Exception:
                continue
            if sum(len(x) for x in parts) > cap:
                break
        return "\n".join(parts)

    def press(self, obj):
        acts = self._actions(obj)
        if not acts:
            raise RuntimeError("the element offers no accessible action")
        idx = 0
        for i, a in enumerate(acts):
            if a.lower() in _PRESS_NAMES:
                idx = i
                break
        obj.queryAction().doAction(idx)
        return acts[idx]

    def focus(self, obj):
        try:
            return bool(obj.queryComponent().grabFocus())
        except Exception:
            return False

    def set_text(self, obj, text):
        et = obj.queryEditableText()
        et.setTextContents(text)
        return True

    def key(self, combo):
        keys = [k.strip().lower() for k in combo.replace(" ", "").split("+") if k.strip()]
        if not keys:
            raise ValueError("empty key combination")
        syms = []
        for k in keys:
            if k in _KEYSYMS:
                syms.append(_KEYSYMS[k])
            elif len(k) == 1 and 0x20 <= ord(k) < 0x7f:
                syms.append(ord(k))
            else:
                raise ValueError(f"unknown key '{k}'")
        R = self.mod.Registry
        mods = [s for k, s in zip(keys, syms) if k in _MODIFIERS]
        main = [s for k, s in zip(keys, syms) if k not in _MODIFIERS]
        for s in mods:
            R.generateKeyboardEvent(s, None, self.mod.KEY_PRESS)
        for s in main:
            R.generateKeyboardEvent(s, None, self.mod.KEY_PRESSRELEASE)
        for s in reversed(mods):
            R.generateKeyboardEvent(s, None, self.mod.KEY_RELEASE)
        return True

    def click_xy(self, x, y, button="left", double=False):
        b = {"left": "b1", "middle": "b2", "right": "b3"}.get(button, "b1")
        self.mod.Registry.generateMouseEvent(int(x), int(y), b + ("d" if double else "c"))
        return True


_UIA_ROLES = {
    "button": "button", "splitbutton": "button", "edit": "text", "text": "label",
    "checkbox": "check box", "radiobutton": "radio button", "menuitem": "menu item",
    "menu": "menu", "menubar": "menu bar", "combobox": "combo box",
    "listitem": "list item", "list": "list", "tabitem": "page tab",
    "tab": "page tab list", "window": "frame", "pane": "panel", "group": "panel",
    "document": "document text", "hyperlink": "link", "image": "image",
    "toolbar": "tool bar", "statusbar": "status bar", "treeitem": "tree item",
    "tree": "tree", "titlebar": "title bar", "scrollbar": "scroll bar",
    "slider": "slider", "spinner": "spin button", "progressbar": "progress bar",
    "table": "table", "dataitem": "table cell", "header": "header",
    "headeritem": "header item", "tooltip": "tool tip", "separator": "separator",
    "appbar": "tool bar", "calendar": "calendar", "custom": "unknown",
}


class UiaBackend:

    name = "uia"

    def __init__(self):
        self.desktop = None
        self.available = False
        try:
            from pywinauto import Desktop
            self.desktop = Desktop(backend="uia")
            self.available = True
            self.why = ""
        except Exception as e:
            self.why = (f"UI Automation binding unavailable: {e}; install it into "
                        f"the venv (pip install pywinauto) or run install.py --desktop")

    def _ctype(self, w):
        try:
            return (w.element_info.control_type or "").lower()
        except Exception:
            return ""

    def _role(self, w):
        ct = self._ctype(w)
        return _UIA_ROLES.get(ct, ct or "unknown")

    def _name(self, w):
        try:
            n = w.window_text() or ""
        except Exception:
            n = ""
        if not n:
            try:
                n = w.element_info.name or ""
            except Exception:
                n = ""
        return n

    def _pid(self, w):
        try:
            return int(w.process_id())
        except Exception:
            return -1

    def _states(self, w):
        out = []
        for probe, name in (("is_enabled", "sensitive"), ("is_visible", "visible"),
                            ("has_keyboard_focus", "focused"), ("is_active", "active"),
                            ("is_minimized", "iconified"), ("is_selected", "selected")):
            try:
                if getattr(w, probe)():
                    out.append(name)
            except Exception:
                pass
        if "visible" in out:
            out.append("showing")
        try:
            if w.get_toggle_state() == 1:
                out.append("checked")
        except Exception:
            pass
        if self._ctype(w) in ("edit", "document"):
            out.append("editable")
        try:
            if w.element_info.element.CurrentIsKeyboardFocusable:
                out.append("focusable")
        except Exception:
            if self._ctype(w) in ("button", "edit", "checkbox", "radiobutton",
                                  "combobox", "listitem", "tabitem", "menuitem",
                                  "hyperlink", "document"):
                out.append("focusable")
        return out

    def _extents(self, w):
        try:
            r = w.rectangle()
            return [int(r.left), int(r.top), int(r.width()), int(r.height())]
        except Exception:
            return None

    def _text(self, w, cap=200):
        try:
            v = w.get_value()
            if v:
                return str(v)[:cap]
        except Exception:
            pass
        if self._ctype(w) in ("edit", "document", "text"):
            try:
                t = " ".join(str(x) for x in (w.texts() or []) if x).strip()
                if t:
                    return t[:cap]
            except Exception:
                pass
        return ""

    def _actions(self, w):
        acts = []
        for attr, label in (("iface_invoke", "Invoke"), ("iface_toggle", "Toggle"),
                            ("iface_selection_item", "Select"),
                            ("iface_expand_collapse", "Expand"), ("iface_value", "SetValue")):
            try:
                getattr(w, attr)
                acts.append(label)
            except Exception:
                pass
        return acts

    def windows(self, session, exclude):
        out = []
        tops = list(self.desktop.windows())
        for w in tops:
            pid = self._pid(w)
            if pid in exclude:
                continue
            states = self._states(w)
            wid = session.id_of("w", self.key_of(w), w)
            out.append({"id": wid, "app": self._process_name(pid), "pid": pid,
                        "title": self._name(w), "role": self._role(w),
                        "active": "active" in states,
                        "minimized": "iconified" in states,
                        "extents": self._extents(w)})
        return out

    def _process_name(self, pid):
        try:
            import psutil
            return psutil.Process(pid).name()
        except Exception:
            return ""

    def kids(self, o):
        try:
            return list(o.children())
        except Exception:
            return []

    def role(self, o):
        return self._role(o)

    def name_of(self, o, role=""):
        return self._name(o)

    def showing(self, o, window):
        try:
            return bool(o.is_visible())
        except Exception:
            return False

    @staticmethod
    def key_of(o):
        try:
            return tuple(o.element_info.runtime_id)
        except Exception:
            return id(o)

    def front(self, w):
        try:
            if w.is_minimized():
                w.restore()
            w.set_focus()
            return True
        except Exception:
            return False

    def label(self, w):
        role = self._role(w)
        name = (self._name(w) or "").strip() or (self._text(w, cap=40) or "").strip()
        if role and name:
            return f'{role} «{name}»'
        return name or role or "element"

    def read(self, w):
        t = self._text(w, cap=4000)
        return t if t else self._name(w)

    def subtree_text(self, root, cap=6000):
        parts = []

        def walk(o, d):
            if d > 12 or sum(len(p) for p in parts) > cap:
                return
            try:
                kids = list(o.children())
            except Exception:
                return
            for c in kids:
                for x in (self._name(c), self._text(c)):
                    if x and x not in parts:
                        parts.append(x)
                walk(c, d + 1)

        n = self._name(root)
        if n:
            parts.append(n)
        walk(root, 0)
        return "\n".join(parts)

    def all_text(self, exclude, cap=20000):
        parts = []
        tops = list(self.desktop.windows())
        for w in tops:
            if self._pid(w) in exclude:
                continue
            parts.append(self.subtree_text(w, cap=cap))
            if sum(len(x) for x in parts) > cap:
                break
        return "\n".join(parts)

    def top_window(self, w):
        try:
            return w.top_level_parent()
        except Exception:
            return w

    def press(self, w):
        acts = self._actions(w)
        if "Invoke" in acts:
            w.invoke()
            return "Invoke"
        if "Toggle" in acts:
            w.toggle()
            return "Toggle"
        if "Select" in acts:
            w.select()
            return "Select"
        if "Expand" in acts:
            w.expand()
            return "Expand"
        raise RuntimeError("the element offers no automation pattern to press; "
                           "click its coordinates")

    def focus(self, w):
        try:
            w.set_focus()
            return True
        except Exception:
            return False

    def set_text(self, w, text):
        try:
            w.set_edit_text(text)
        except Exception:
            w.iface_value.SetValue(text)
        return True


class MissingElementBackend:

    def __init__(self, name, why):
        self.name = name
        self.why = why
        self.available = False



_AX_ROLES = {
    "AXApplication": "application", "AXWindow": "frame", "AXSheet": "dialog",
    "AXDrawer": "panel", "AXGroup": "panel", "AXScrollArea": "scroll pane",
    "AXSplitGroup": "split pane", "AXSplitter": "separator",
    "AXLayoutArea": "filler", "AXLayoutItem": "filler", "AXUnknown": "unknown",
    "AXButton": "button", "AXPopUpButton": "combo box", "AXMenuButton": "button",
    "AXComboBox": "combo box", "AXCheckBox": "check box",
    "AXRadioButton": "radio button", "AXRadioGroup": "panel",
    "AXDisclosureTriangle": "toggle button", "AXTextField": "text",
    "AXTextArea": "document text", "AXStaticText": "label", "AXHeading": "heading",
    "AXLink": "link", "AXImage": "image", "AXMenuBar": "menu bar",
    "AXMenuBarItem": "menu item", "AXMenu": "menu", "AXMenuItem": "menu item",
    "AXList": "list", "AXOutline": "tree", "AXTable": "table", "AXRow": "table row",
    "AXColumn": "column", "AXCell": "table cell", "AXTabGroup": "page tab list",
    "AXToolbar": "tool bar", "AXSlider": "slider", "AXIncrementor": "spin button",
    "AXProgressIndicator": "progress bar", "AXScrollBar": "scroll bar",
    "AXValueIndicator": "slider", "AXWebArea": "document web",
    "AXBrowser": "panel", "AXBusyIndicator": "progress bar",
    "AXRelevanceIndicator": "progress bar", "AXColorWell": "color chooser",
    "AXDateField": "text", "AXTimeField": "text", "AXHelpTag": "tool tip",
    "AXMatte": "filler", "AXRuler": "ruler", "AXRulerMarker": "ruler",
    "AXGrid": "table", "AXLevelIndicator": "progress bar", "AXHandle": "separator",
    "AXPopover": "dialog", "AXDockItem": "button", "AXSystemWide": "unknown",
}
_AX_SUBROLES = {
    "AXDialog": "dialog", "AXSystemDialog": "dialog", "AXFloatingWindow": "frame",
    "AXStandardWindow": "frame", "AXTabButton": "page tab", "AXSwitch": "toggle button",
    "AXToggle": "toggle button", "AXSecureTextField": "password text",
    "AXSearchField": "text", "AXOutlineRow": "tree item", "AXTableRow": "table row",
    "AXCloseButton": "button", "AXMinimizeButton": "button", "AXZoomButton": "button",
    "AXFullScreenButton": "button", "AXToolbarButton": "button",
    "AXSortButton": "button", "AXTimeline": "slider", "AXRatingIndicator": "slider",
    "AXContentList": "list", "AXDescriptionList": "list",
    "AXDefinitionList": "list", "AXApplicationDockItem": "button",
}
_AX_WINDOW_ROLES = ("AXWindow", "AXSheet", "AXDrawer", "AXPopover")
_AX_SUBROLE_NAMES = {"AXCloseButton": "close", "AXMinimizeButton": "minimize",
                     "AXZoomButton": "zoom", "AXFullScreenButton": "full screen"}
_AX_NOISE_ROLES = ("AXRulerMarker",)
_AX_TEXT_ROLES = ("text", "password text", "document text", "label", "heading",
                  "combo box", "link", "document web")
_AX_LABELLED_BY_CHILDREN = ("button", "check box", "radio button", "link",
                            "menu item", "page tab", "list item", "table cell",
                            "table row", "tree item", "toggle button")
_AX_ACTION_NAMES = {
    "AXPress": "press", "AXConfirm": "confirm", "AXCancel": "cancel",
    "AXShowMenu": "show menu", "AXPick": "pick", "AXRaise": "raise",
    "AXIncrement": "increment", "AXDecrement": "decrement",
    "AXShowAlternateUI": "show alternate ui", "AXShowDefaultUI": "show default ui",
    "AXScrollToVisible": "scroll to visible",
}


def _ax_role(role, subrole=""):
    if subrole and subrole in _AX_SUBROLES:
        return _AX_SUBROLES[subrole]
    if role in _AX_ROLES:
        return _AX_ROLES[role]
    r = role[2:] if role.startswith("AX") else role
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", r).lower().strip()
    return words or "unknown"


def _ax_name(role, title="", description="", value=None, placeholder="",
             child_labels=(), subrole=""):
    for cand in (title, description):
        if isinstance(cand, str) and cand.strip():
            return cand.strip()
    if subrole in _AX_SUBROLE_NAMES:
        return _AX_SUBROLE_NAMES[subrole]
    if role in ("label", "heading", "link", "menu item", "page tab") \
            and isinstance(value, str) and value.strip():
        return value.strip()[:200]
    if isinstance(placeholder, str) and placeholder.strip():
        return placeholder.strip()
    if role in _AX_LABELLED_BY_CHILDREN:
        labels = [c.strip() for c in child_labels if isinstance(c, str) and c.strip()]
        if labels:
            return " ".join(labels)[:120]
    return ""


class MacAxBackend:

    name = "ax"
    _ENC_UTF8 = 0x08000100

    def __init__(self):
        import ctypes
        self.why = ""
        self._ax = self._cf = self._cg = None
        self._strs = {}
        self._scale = None
        self._apps = {}
        if not IS_MAC:
            self.why = "not macOS"
            return
        try:
            ax = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            cf = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            cg = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        except Exception as e:
            self.why = f"frameworks not loadable: {e}"
            return
        P, L, B, I = ctypes.c_void_p, ctypes.c_long, ctypes.c_bool, ctypes.c_int
        ax.AXIsProcessTrusted.restype = B
        ax.AXUIElementCreateApplication.restype = P
        ax.AXUIElementCreateApplication.argtypes = [I]
        ax.AXUIElementCopyAttributeValue.restype = I
        ax.AXUIElementCopyAttributeValue.argtypes = [P, P, ctypes.POINTER(P)]
        ax.AXUIElementCopyActionNames.restype = I
        ax.AXUIElementCopyActionNames.argtypes = [P, ctypes.POINTER(P)]
        ax.AXUIElementPerformAction.restype = I
        ax.AXUIElementPerformAction.argtypes = [P, P]
        ax.AXUIElementSetAttributeValue.restype = I
        ax.AXUIElementSetAttributeValue.argtypes = [P, P, P]
        ax.AXUIElementIsAttributeSettable.restype = I
        ax.AXUIElementIsAttributeSettable.argtypes = [P, P, ctypes.POINTER(B)]
        ax.AXUIElementGetPid.restype = I
        ax.AXUIElementGetPid.argtypes = [P, ctypes.POINTER(I)]
        ax.AXUIElementSetMessagingTimeout.restype = I
        ax.AXUIElementSetMessagingTimeout.argtypes = [P, ctypes.c_float]
        ax.AXValueGetValue.restype = B
        ax.AXValueGetValue.argtypes = [P, I, P]
        ax.AXValueGetTypeID.restype = ctypes.c_ulong
        ax.AXUIElementGetTypeID.restype = ctypes.c_ulong
        cf.CFStringCreateWithCString.restype = P
        cf.CFStringCreateWithCString.argtypes = [P, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFStringGetCString.restype = B
        cf.CFStringGetCString.argtypes = [P, ctypes.c_char_p, L, ctypes.c_uint32]
        cf.CFStringGetLength.restype = L
        cf.CFStringGetLength.argtypes = [P]
        cf.CFGetTypeID.restype = ctypes.c_ulong
        cf.CFGetTypeID.argtypes = [P]
        for fn in ("CFStringGetTypeID", "CFArrayGetTypeID", "CFBooleanGetTypeID",
                   "CFNumberGetTypeID"):
            getattr(cf, fn).restype = ctypes.c_ulong
        cf.CFArrayGetCount.restype = L
        cf.CFArrayGetCount.argtypes = [P]
        cf.CFArrayGetValueAtIndex.restype = P
        cf.CFArrayGetValueAtIndex.argtypes = [P, L]
        cf.CFBooleanGetValue.restype = B
        cf.CFBooleanGetValue.argtypes = [P]
        cf.CFNumberGetValue.restype = B
        cf.CFNumberGetValue.argtypes = [P, I, P]
        cf.CFRetain.restype = P
        cf.CFRetain.argtypes = [P]
        cf.CFRelease.argtypes = [P]
        cf.CFDictionaryGetValue.restype = P
        cf.CFDictionaryGetValue.argtypes = [P, P]
        cg.CGWindowListCopyWindowInfo.restype = P
        cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cg.CGMainDisplayID.restype = ctypes.c_uint32
        cg.CGDisplayPixelsWide.restype = ctypes.c_size_t
        cg.CGDisplayPixelsWide.argtypes = [ctypes.c_uint32]

        class _Pt(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        class _Sz(ctypes.Structure):
            _fields_ = [("w", ctypes.c_double), ("h", ctypes.c_double)]

        class _Rect(ctypes.Structure):
            _fields_ = [("origin", _Pt), ("size", _Sz)]
        cg.CGDisplayBounds.restype = _Rect
        cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
        self._ax, self._cf, self._cg = ax, cf, cg
        self._Pt, self._Sz = _Pt, _Sz
        self._tid = {"str": cf.CFStringGetTypeID(), "arr": cf.CFArrayGetTypeID(),
                     "bool": cf.CFBooleanGetTypeID(), "num": cf.CFNumberGetTypeID(),
                     "axv": ax.AXValueGetTypeID(), "el": ax.AXUIElementGetTypeID()}
        self._true = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue").value
        self._awake = {}
        self._false = ctypes.c_void_p.in_dll(cf, "kCFBooleanFalse").value
        cf.CFHash.restype = ctypes.c_ulong
        cf.CFHash.argtypes = [P]
        if not ax.AXIsProcessTrusted():
            self.why = "accessibility not granted to this process; " + mac_permissions_note()

    @property
    def available(self):
        return self._ax is not None and not self.why

    def _s(self, name):
        v = self._strs.get(name)
        if v is None:
            v = self._cf.CFStringCreateWithCString(None, name.encode("utf-8"), self._ENC_UTF8)
            self._strs[name] = v
        return v

    def _str(self, ref):
        import ctypes
        n = self._cf.CFStringGetLength(ref)
        buf = ctypes.create_string_buffer(int(n) * 4 + 1)
        if self._cf.CFStringGetCString(ref, buf, len(buf), self._ENC_UTF8):
            return buf.value.decode("utf-8", "replace")
        return ""

    def _decode(self, ref, keep_elements=True):
        import ctypes
        if not ref:
            return None
        cf, ax = self._cf, self._ax
        tid = cf.CFGetTypeID(ref)
        if tid == self._tid["str"]:
            out = self._str(ref); cf.CFRelease(ref); return out
        if tid == self._tid["bool"]:
            out = bool(cf.CFBooleanGetValue(ref)); cf.CFRelease(ref); return out
        if tid == self._tid["num"]:
            d = ctypes.c_double(0)
            ok = cf.CFNumberGetValue(ref, 13, ctypes.byref(d))
            cf.CFRelease(ref)
            if not ok:
                return None
            return int(d.value) if d.value == int(d.value) else d.value
        if tid == self._tid["axv"]:
            pt, sz = self._Pt(), self._Sz()
            if ax.AXValueGetValue(ref, 1, ctypes.byref(pt)):
                cf.CFRelease(ref); return ("point", pt.x, pt.y)
            if ax.AXValueGetValue(ref, 2, ctypes.byref(sz)):
                cf.CFRelease(ref); return ("size", sz.w, sz.h)
            cf.CFRelease(ref); return None
        if tid == self._tid["arr"]:
            out = []
            for i in range(int(cf.CFArrayGetCount(ref))):
                item = cf.CFArrayGetValueAtIndex(ref, i)
                if not item:
                    continue
                itid = cf.CFGetTypeID(item)
                if itid == self._tid["el"]:
                    out.append(cf.CFRetain(item) if keep_elements else item)
                elif itid == self._tid["str"]:
                    out.append(self._str(item))
            cf.CFRelease(ref)
            return out
        if tid == self._tid["el"]:
            return ref
        cf.CFRelease(ref)
        return None

    def _attr(self, el, name):
        import ctypes
        out = ctypes.c_void_p()
        if self._ax.AXUIElementCopyAttributeValue(el, self._s(name), ctypes.byref(out)) != 0:
            return None
        return self._decode(out.value)

    def _text_attr(self, el, name, cap=None):
        v = self._attr(el, name)
        if isinstance(v, str):
            return v[:cap] if cap else v
        return ""

    def _actions_raw(self, el):
        import ctypes
        out = ctypes.c_void_p()
        if self._ax.AXUIElementCopyActionNames(el, ctypes.byref(out)) != 0:
            return []
        v = self._decode(out.value)
        return [a for a in (v or []) if isinstance(a, str)]

    def _pid(self, el):
        import ctypes
        pid = ctypes.c_int(0)
        return int(pid.value) if self._ax.AXUIElementGetPid(el, ctypes.byref(pid)) == 0 else -1

    def _app(self, pid):
        app = self._apps.get(pid)
        if app is None:
            app = self._ax.AXUIElementCreateApplication(int(pid))
            if app:
                self._ax.AXUIElementSetMessagingTimeout(app, 1.5)
                self._apps[pid] = app
        return app

    def _scale_factor(self):
        if self._scale is None:
            try:
                d = self._cg.CGMainDisplayID()
                pts = float(self._cg.CGDisplayBounds(d).size.w)
                px = float(self._cg.CGDisplayPixelsWide(d))
                self._scale = (px / pts) if pts else 1.0
            except Exception:
                self._scale = 1.0
        return self._scale or 1.0

    def _all_pids(self, exclude):
        here = self._onscreen_pids(exclude)
        return here + self._onscreen_pids(set(exclude) | {p for p, _n in here}, anywhere=True)

    def _onscreen_pids(self, exclude, anywhere=False):
        cf, cg = self._cf, self._cg
        seen, out = set(), []
        arr = cg.CGWindowListCopyWindowInfo(16 if anywhere else 1 | 16, 0)
        if not arr:
            return out
        try:
            import ctypes
            for i in range(int(cf.CFArrayGetCount(arr))):
                d = cf.CFArrayGetValueAtIndex(arr, i)
                layer = cf.CFDictionaryGetValue(d, self._s("kCGWindowLayer"))
                lv = ctypes.c_double(0)
                if layer and cf.CFNumberGetValue(layer, 13, ctypes.byref(lv)) and int(lv.value) != 0:
                    continue
                pv = cf.CFDictionaryGetValue(d, self._s("kCGWindowOwnerPID"))
                pid = ctypes.c_double(0)
                if not pv or not cf.CFNumberGetValue(pv, 13, ctypes.byref(pid)):
                    continue
                pid = int(pid.value)
                if pid in seen or pid in exclude:
                    continue
                seen.add(pid)
                nm = cf.CFDictionaryGetValue(d, self._s("kCGWindowOwnerName"))
                out.append((pid, self._str(nm) if nm else ""))
        finally:
            cf.CFRelease(arr)
        return out

    def _role(self, el):
        return _ax_role(self._text_attr(el, "AXRole"), self._text_attr(el, "AXSubrole"))

    def _children(self, el):
        v = self._attr(el, "AXChildren")
        return [c for c in (v or []) if isinstance(c, int)]

    def _name(self, el, role, kids=None):
        child_labels = ()
        if role in _AX_LABELLED_BY_CHILDREN:
            kids = self._children(el) if kids is None else kids
            child_labels = tuple(self._text_attr(c, "AXValue", 80) for c in kids[:6]
                                 if self._text_attr(c, "AXRole") == "AXStaticText")
        return _ax_name(role, self._text_attr(el, "AXTitle"),
                        self._text_attr(el, "AXDescription"),
                        self._attr(el, "AXValue"),
                        self._text_attr(el, "AXPlaceholderValue"), child_labels,
                        self._text_attr(el, "AXSubrole"))

    def _states(self, el, role=""):
        out = []
        if self._attr(el, "AXEnabled") is False:
            out.append("disabled")
        for attr, state in (("AXFocused", "focused"), ("AXSelected", "selected"),
                            ("AXExpanded", "expanded"), ("AXMinimized", "iconified"),
                            ("AXMain", "active")):
            if self._attr(el, attr) is True:
                out.append(state)
        if role in ("check box", "radio button", "toggle button"):
            v = self._attr(el, "AXValue")
            if v in (1, True):
                out.append("checked")
        if role in ("text", "password text", "document text", "combo box"):
            out.append("editable")
        return out

    def _actions(self, el):
        out = []
        for a in self._actions_raw(el):
            if a in _AX_ACTION_NAMES:
                out.append(_AX_ACTION_NAMES[a])
            elif a.startswith("AX"):
                out.append(a[2:].lower())
            else:
                first = a.split("\n", 1)[0]
                first = first.split(":", 1)[1].strip() if first.lower().startswith("name:") else first
                if first and first != "(null)":
                    out.append(first.lower()[:40])
        return out

    def _extents(self, el):
        p, s = self._attr(el, "AXPosition"), self._attr(el, "AXSize")
        if not (isinstance(p, tuple) and isinstance(s, tuple)):
            return None
        k = self._scale_factor()
        return [int(round(p[1] * k)), int(round(p[2] * k)),
                int(round(s[1] * k)), int(round(s[2] * k))]

    def _text(self, el, role=None, cap=200):
        role = role or self._role(el)
        if role not in _AX_TEXT_ROLES:
            return ""
        return self._text_attr(el, "AXValue", cap)

    def windows(self, session, exclude):
        out = []
        for pid, app_name in self._all_pids(exclude):
            app = self._app(pid)
            if not app:
                continue
            title_app = self._text_attr(app, "AXTitle") or app_name
            in_front = bool(self._attr(app, "AXFrontmost"))
            here = [w for w in self._attr(app, "AXWindows") or [] if isinstance(w, int)]
            main = self._attr(app, "AXMainWindow")
            keys = {self.key_of(w) for w in here}
            away = [main] if isinstance(main, int) and self.key_of(main) not in keys else []
            for w in here + away:
                role = self._role(w)
                states = self._states(w)
                wid = session.id_of("w", self.key_of(w), w)
                out.append({"id": wid, "app": title_app, "pid": pid,
                            "title": self._text_attr(w, "AXTitle"), "role": role,
                            "active": in_front and "active" in states,
                            "minimized": "iconified" in states, "away": w in away,
                            "extents": self._extents(w)})
        return out

    def kids(self, o):
        return self._children(o)

    def role(self, o):
        raw = self._text_attr(o, "AXRole")
        return "scroll bar" if raw in _AX_NOISE_ROLES else _ax_role(raw, self._text_attr(o, "AXSubrole"))

    def name_of(self, o, role=""):
        return self._name(o, role)

    def showing(self, o, window):
        e, w = self._extents(o), self._extents(window)
        if not e or not w or e[2] < 1 or e[3] < 1:
            return not e
        return e[0] < w[0] + w[2] and e[1] < w[1] + w[3] and e[0] + e[2] > w[0] and e[1] + e[3] > w[1]

    def key_of(self, o):
        return self._cf.CFHash(o)

    def wake(self, pid):
        if pid not in self._awake:
            app = self._app(pid)
            off = bool(app) and self._attr(app, "AXEnhancedUserInterface") is False
            if app:
                for a in ("AXManualAccessibility", "AXEnhancedUserInterface"):
                    self._ax.AXUIElementSetAttributeValue(app, self._s(a), self._true)
            self._awake[pid] = time.time() if off else 0
        return self._awake[pid]

    def rest(self):
        for pid, at in self._awake.items():
            if at and self._app(pid):
                self._ax.AXUIElementSetAttributeValue(self._app(pid), self._s("AXEnhancedUserInterface"), self._false)
        self._awake.clear()

    def front(self, w):
        self._ax.AXUIElementSetAttributeValue(w, self._s("AXMinimized"), self._false)
        self._ax.AXUIElementPerformAction(w, self._s("AXRaise"))
        app = self._app(self._pid(w))
        return bool(app) and self._ax.AXUIElementSetAttributeValue(app, self._s("AXFrontmost"), self._true) == 0

    def label(self, el):
        role = self._role(el)
        name = self._name(el, role) or (self._text(el, role, cap=40) or "").strip()
        if role and name:
            return f'{role} «{name}»'
        return name or role or "element"

    def read(self, el):
        role = self._role(el)
        t = self._text_attr(el, "AXValue", 4000) if role in _AX_TEXT_ROLES else ""
        if t:
            return t
        n, d = self._text_attr(el, "AXTitle"), self._text_attr(el, "AXDescription")
        return (n + ((" — " + d) if d else "")).strip()

    def subtree_text(self, root, cap=6000):
        parts, total = [], [0]

        def walk(el, d):
            if d > 12 or total[0] > cap:
                return
            for c in self._children(el):
                for s in (self._text_attr(c, "AXTitle"), self._text_attr(c, "AXValue", 500),
                          self._text_attr(c, "AXDescription")):
                    if s and s not in parts:
                        parts.append(s)
                        total[0] += len(s)
                walk(c, d + 1)

        walk(root, 0)
        return "\n".join(parts)

    def top_window(self, el):
        cur = el
        for _ in range(40):
            if self._text_attr(cur, "AXRole") in _AX_WINDOW_ROLES:
                return cur
            parent = self._attr(cur, "AXParent")
            if not isinstance(parent, int):
                break
            cur = parent
        return el

    def all_text(self, exclude, cap=20000):
        parts = []
        for pid, _name in self._onscreen_pids(exclude):
            app = self._app(pid)
            if app:
                parts.append(self.subtree_text(app, cap=cap))
            if sum(len(x) for x in parts) > cap:
                break
        return "\n".join(parts)

    def press(self, el):
        acts = self._actions_raw(el)
        if not acts:
            raise RuntimeError("the element offers no accessible action")
        chosen = next((a for a in ("AXPress", "AXConfirm", "AXPick", "AXOpen", "AXRaise")
                       if a in acts), acts[0])
        err = self._ax.AXUIElementPerformAction(el, self._s(chosen))
        if err != 0:
            raise RuntimeError(f"{chosen} refused by the application (AXError {err})")
        return _AX_ACTION_NAMES.get(chosen, chosen)

    def focus(self, el):
        return self._ax.AXUIElementSetAttributeValue(el, self._s("AXFocused"), self._true) == 0

    def set_text(self, el, text):
        import ctypes
        ok = ctypes.c_bool(False)
        self._ax.AXUIElementIsAttributeSettable(el, self._s("AXValue"), ctypes.byref(ok))
        if not ok.value:
            raise RuntimeError("the element's value is not settable through accessibility")
        v = self._cf.CFStringCreateWithCString(None, str(text).encode("utf-8"), self._ENC_UTF8)
        try:
            err = self._ax.AXUIElementSetAttributeValue(el, self._s("AXValue"), v)
        finally:
            self._cf.CFRelease(v)
        if err != 0:
            raise RuntimeError(f"setting the value was refused (AXError {err})")
        return True


def _nobody_there():
    import getpass
    return (f"nobody is logged in to this machine's screen as {getpass.getuser()}, the user this HOPLITA runs as: "
            "there is no desktop to use until they are")


def _element_backend():
    mac_ask_permissions()
    if IS_LINUX:
        if session_type() == "none":
            return MissingElementBackend("at-spi", _nobody_there())
        return AtspiBackend()
    if IS_WINDOWS:
        return UiaBackend()
    if IS_MAC:
        return MacAxBackend()
    return MissingElementBackend("none", "no element layer on this platform")


_MAC_ASKED = False


def mac_ask_permissions():
    global _MAC_ASKED
    if not IS_MAC or _MAC_ASKED:
        return []
    if os.environ.get("HOPLITA_HANDS_QUIET"):
        return []
    _MAC_ASKED = True
    import ctypes
    asked = []
    try:
        appsvc = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        appsvc.AXIsProcessTrusted.restype = ctypes.c_bool
        if not appsvc.AXIsProcessTrusted():
            cf = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            key = ctypes.c_void_p.in_dll(appsvc, "kAXTrustedCheckOptionPrompt")
            true = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")
            cf.CFDictionaryCreate.restype = ctypes.c_void_p
            cf.CFDictionaryCreate.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
                                              ctypes.POINTER(ctypes.c_void_p), ctypes.c_long,
                                              ctypes.c_void_p, ctypes.c_void_p]
            keys = (ctypes.c_void_p * 1)(key.value)
            vals = (ctypes.c_void_p * 1)(true.value)
            opts = cf.CFDictionaryCreate(None, keys, vals, 1, None, None)
            appsvc.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
            appsvc.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
            appsvc.AXIsProcessTrustedWithOptions(opts)
            asked.append("accessibility")
    except Exception as e:
        print(f"[HANDS] could not ask for accessibility: {e}", file=sys.stderr)
    try:
        cg = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        if not cg.CGPreflightScreenCaptureAccess():
            import subprocess
            subprocess.run(
                [sys.executable, "-c",
                 "import ctypes; cg = ctypes.cdll.LoadLibrary('/System/Library/"
                 "Frameworks/CoreGraphics.framework/CoreGraphics'); "
                 "cg.CGRequestScreenCaptureAccess()"],
                timeout=30, capture_output=True)
            asked.append("screen recording")
    except Exception as e:
        print(f"[HANDS] could not ask for screen recording: {e}", file=sys.stderr)
    return asked


def mac_permissions_note():
    if not IS_MAC:
        return ""
    import ctypes
    notes = []
    try:
        appsvc = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        appsvc.AXIsProcessTrusted.restype = ctypes.c_bool
        trusted = bool(appsvc.AXIsProcessTrusted())
        notes.append("accessibility permission: " + ("granted" if trusted else
                     "NOT granted to the app that launched this server — "
                     "System Settings → Privacy & Security → Accessibility, "
                     "turn that app on (HOPLITA when started from HOPLITA.app; "
                     "Terminal when started from a terminal), then quit HOPLITA "
                     "and open it again: macOS applies this one at the next start"))
    except Exception as e:
        notes.append(f"accessibility permission: unknown ({e})")
    try:
        cg = ctypes.cdll.LoadLibrary(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        ok = bool(cg.CGPreflightScreenCaptureAccess())
        notes.append("screen recording permission: " + ("granted" if ok else
                     "NOT granted to the app that launched this server — "
                     "System Settings → Privacy & Security → Screen Recording; "
                     "if it is not in the list, add it with + (the install's "
                     "venv/bin/HOPLITA when started from HOPLITA.app; "
                     "Applications → Utilities → Terminal when started from a "
                     "terminal) and turn it on: the next capture has it"))
    except Exception as e:
        notes.append(f"screen recording permission: unknown ({e})")
    return "; ".join(notes)



class PixelBackend:

    name = "none"
    capture_why = "no capture on this session"
    input_why = "no raw input on this session"
    note = ""

    def can_capture(self):
        return not self.capture_why

    def can_input(self):
        return not self.input_why

    def capture(self):
        raise RuntimeError(self.capture_why)

    def size(self):
        return None

    def move(self, x, y):
        raise RuntimeError(self.input_why)

    def click(self, x, y, button="left", double=False):
        raise RuntimeError(self.input_why)

    def type_text(self, text):
        raise RuntimeError(self.input_why)

    def key(self, combo):
        raise RuntimeError(self.input_why)

    def drag(self, x, y, x2, y2, button="left"):
        raise RuntimeError("dragging is not available with this input helper")

    def scroll(self, x, y, dy, dx=0):
        raise RuntimeError("scrolling is not available with this input helper")

    def on_screen(self, rect):
        return list(rect)

    def series(self, n, every):
        out, t0 = [], time.time()
        for i in range(n):
            time.sleep(max(0, t0 + i * every - time.time()))
            t = time.time() - t0
            out.append((round(t, 3), self.capture()))
        return out


class PyautoguiBackend(PixelBackend):

    name = "pyautogui+mss"

    def __init__(self):
        self.pg = None
        self.mss = None
        try:
            import pyautogui
            pyautogui.FAILSAFE = True
            pyautogui.PAUSE = 0.05
            self.pg = pyautogui
            self.input_why = ""
        except Exception as e:
            self.input_why = f"raw input unavailable: {e}"
        try:
            import mss
            self.mss = mss
            self.capture_why = ""
        except Exception as e:
            self.capture_why = f"capture unavailable: {e}"

    def size(self):
        try:
            s = self.pg.size()
            return [int(s.width), int(s.height)]
        except Exception:
            return None

    def capture(self):
        from PIL import Image
        with (self.mss.MSS() if hasattr(self.mss, "MSS") else self.mss.mss()) as s:
            im = s.grab(s.monitors[0])
            img = Image.frombytes("RGB", im.size, im.rgb)
        self._learn_scale(img.size[0])
        return img

    _scale = None

    def _learn_scale(self, captured_width):
        sz = self.size()
        if sz and sz[0] and captured_width:
            self._scale = captured_width / float(sz[0])

    def _pt(self, v):
        if self._scale is None:
            try:
                self.capture()
            except Exception:
                self._scale = 1.0
        return int(round(float(v) / (self._scale or 1.0)))

    def move(self, x, y):
        self.pg.moveTo(self._pt(x), self._pt(y))
        return True

    def click(self, x, y, button="left", double=False, hold=0):
        x, y = self._pt(x), self._pt(y)
        if hold:
            self.pg.moveTo(x, y)
            self.pg.mouseDown(button=button)
            time.sleep(float(hold))
            self.pg.mouseUp(button=button)
        elif double:
            self.pg.doubleClick(x, y, button=button)
        else:
            self.pg.click(x, y, button=button)
        return True

    def type_text(self, text):
        self.pg.write(text, interval=0.02)
        return True

    def key(self, combo, hold=0):
        keys = [k.strip().lower() for k in combo.split("+") if k.strip()]
        if hold:
            for k in keys:
                self.pg.keyDown(k)
            time.sleep(float(hold))
            for k in reversed(keys):
                self.pg.keyUp(k)
        else:
            self.pg.hotkey(*keys)
        return True

    def drag(self, x, y, x2, y2, button="left"):
        self.pg.moveTo(self._pt(x), self._pt(y))
        self.pg.dragTo(self._pt(x2), self._pt(y2), duration=0.4, button=button)
        return True

    def scroll(self, x, y, dy, dx=0):
        if x is not None:
            self.move(x, y)
        unit = 120 if IS_WINDOWS else 1
        if dy:
            self.pg.scroll(-int(dy) * unit)
        if dx:
            self.pg.hscroll(int(dx) * unit)
        return True


def _sign(v):
    return (v > 0) - (v < 0)


_MAC_KEYS = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8,
    "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
    "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "equal": 24,
    "9": 25, "7": 26, "-": 27, "minus": 27, "8": 28, "0": 29, "]": 30, "o": 31,
    "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40,
    ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50,
    "return": 36, "enter": 36, "tab": 48, "space": 49, " ": 49,
    "backspace": 51, "delete": 117, "del": 117, "escape": 53, "esc": 53,
    "left": 123, "right": 124, "down": 125, "up": 126,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98,
    "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
}
_MAC_FLAGS = {"cmd": 1 << 20, "command": 1 << 20, "meta": 1 << 20, "super": 1 << 20,
              "win": 1 << 20, "shift": 1 << 17, "ctrl": 1 << 18, "control": 1 << 18,
              "alt": 1 << 19, "option": 1 << 19, "opt": 1 << 19}


class MacBackend(PyautoguiBackend):

    name = "coregraphics+mss"

    def __init__(self):
        PixelBackend.__init__(self)
        self.pg = None
        self.mss = None
        self.capture_why = ""
        self.input_why = ""
        try:
            import mss
            self.mss = mss
        except Exception as e:
            self.capture_why = f"capture unavailable: {e}"
        try:
            import ctypes
            cg = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")

            class _P(ctypes.Structure):
                _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

            class _R(ctypes.Structure):
                _fields_ = [("origin", _P), ("size", _P)]
            cg.CGEventCreateMouseEvent.restype = ctypes.c_void_p
            cg.CGEventCreateMouseEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint32, _P, ctypes.c_uint32]
            cg.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
            cg.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
            cg.CGEventKeyboardSetUnicodeString.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p]
            cg.CGEventSetFlags.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
            cg.CGEventSetIntegerValueField.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int64]
            cg.CGEventPost.argtypes = [ctypes.c_uint32, ctypes.c_void_p]
            cg.CGMainDisplayID.restype = ctypes.c_uint32
            cg.CGDisplayBounds.restype = _R
            cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
            cf = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
            cf.CFRelease.argtypes = [ctypes.c_void_p]
            self._cg, self._cf, self._P = cg, cf, _P
        except Exception as e:
            self.input_why = f"raw input unavailable: {e}"

    def size(self):
        try:
            b = self._cg.CGDisplayBounds(self._cg.CGMainDisplayID())
            return [int(b.size.x), int(b.size.y)]
        except Exception:
            return None

    def _post(self, ev):
        if ev:
            self._cg.CGEventPost(0, ev)
            self._cf.CFRelease(ev)
        time.sleep(0.02)

    def _mouse(self, kind, x, y, button=0, clicks=1):
        ev = self._cg.CGEventCreateMouseEvent(None, kind, self._P(float(x), float(y)), button)
        if ev and clicks > 1:
            self._cg.CGEventSetIntegerValueField(ev, 1, clicks)
        self._post(ev)

    def on_screen(self, rect):
        self._pt(0)
        return [int(v * (self._scale or 1.0)) for v in rect]

    def move(self, x, y):
        self._mouse(5, self._pt(x), self._pt(y))
        return True

    def _window_owner_at(self, x, y):
        import ctypes
        cg, cf = self._cg, self._cf
        cg.CGWindowListCopyWindowInfo.restype = ctypes.c_void_p
        cg.CGWindowListCopyWindowInfo.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
        cf.CFArrayGetCount.restype = ctypes.c_long
        cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]

        class _R(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double),
                        ("w", ctypes.c_double), ("h", ctypes.c_double)]
        cg.CGRectMakeWithDictionaryRepresentation.restype = ctypes.c_bool
        cg.CGRectMakeWithDictionaryRepresentation.argtypes = [ctypes.c_void_p, ctypes.POINTER(_R)]

        def key(name):
            return cf.CFStringCreateWithCString(None, name, 0x08000100)

        def number(d, k):
            v = cf.CFDictionaryGetValue(d, k)
            n = ctypes.c_int64(0)
            if v:
                cf.CFNumberGetValue(v, 4, ctypes.byref(n))
            return n.value
        k_pid, k_layer, k_bounds = key(b"kCGWindowOwnerPID"), key(b"kCGWindowLayer"), key(b"kCGWindowBounds")
        arr = cg.CGWindowListCopyWindowInfo(1 | 16, 0)
        try:
            for i in range(cf.CFArrayGetCount(arr) if arr else 0):
                d = cf.CFArrayGetValueAtIndex(arr, i)
                if number(d, k_layer) != 0:
                    continue
                r = _R()
                b = cf.CFDictionaryGetValue(d, k_bounds)
                if b and cg.CGRectMakeWithDictionaryRepresentation(b, ctypes.byref(r)) \
                        and r.x <= x < r.x + r.w and r.y <= y < r.y + r.h:
                    return number(d, k_pid) or None
        finally:
            for o in (arr, k_pid, k_layer, k_bounds):
                if o:
                    cf.CFRelease(o)
        return None

    def _activate_at(self, x, y):
        try:
            pid = self._window_owner_at(x, y)
            if not pid or pid in own_pids():
                return
            if self._ax_frontmost(pid):
                time.sleep(0.15)
                return
            import ctypes
            import ctypes.util
            objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
            ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
            objc.objc_getClass.restype = ctypes.c_void_p
            objc.sel_registerName.restype = ctypes.c_void_p
            by_pid = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.c_int)(("objc_msgSend", objc))
            activate = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p,
                                        ctypes.c_ulong)(("objc_msgSend", objc))
            app = by_pid(objc.objc_getClass(b"NSRunningApplication"),
                         objc.sel_registerName(b"runningApplicationWithProcessIdentifier:"), int(pid))
            if app and not activate(app, objc.sel_registerName(b"activateWithOptions:"), 2):
                print(f"[HANDS] macOS did not make pid {pid} active", file=sys.stderr)
            time.sleep(0.15)
        except Exception as e:
            print(f"[HANDS] could not activate the app under the pointer: {e}", file=sys.stderr)

    def _ax_frontmost(self, pid):
        try:
            import ctypes
            ax = ctypes.cdll.LoadLibrary(
                "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
            cf = self._cf
            ax.AXUIElementCreateApplication.restype = ctypes.c_void_p
            ax.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
            ax.AXUIElementSetAttributeValue.restype = ctypes.c_int32
            ax.AXUIElementSetAttributeValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
            cf.CFStringCreateWithCString.restype = ctypes.c_void_p
            cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
            true = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")
            el = ax.AXUIElementCreateApplication(int(pid))
            attr = cf.CFStringCreateWithCString(None, b"AXFrontmost", 0x08000100)
            try:
                err = ax.AXUIElementSetAttributeValue(el, attr, true)
            finally:
                for o in (el, attr):
                    if o:
                        cf.CFRelease(o)
            if err:
                print(f"[HANDS] Accessibility did not bring pid {pid} to the front (error {err})",
                      file=sys.stderr)
            return err == 0
        except Exception as e:
            print(f"[HANDS] Accessibility could not bring pid {pid} to the front: {e}", file=sys.stderr)
            return False

    def click(self, x, y, button="left", double=False, hold=0):
        x, y = self._pt(x), self._pt(y)
        down, up, btn = {"right": (3, 4, 1), "middle": (25, 26, 2)}.get(button, (1, 2, 0))
        self._activate_at(x, y)
        self._mouse(5, x, y)
        time.sleep(0.05)
        for n in ((1, 2) if double else (1,)):
            self._mouse(down, x, y, btn, n)
            if hold:
                time.sleep(float(hold))
            self._mouse(up, x, y, btn, n)
        return True

    def type_text(self, text):
        for ch in str(text):
            for down in (True, False):
                ev = self._cg.CGEventCreateKeyboardEvent(None, 0, down)
                self._cg.CGEventKeyboardSetUnicodeString(ev, 1, ch)
                self._cg.CGEventSetFlags(ev, 0)
                self._post(ev)
        return True

    _LAYOUT_PROBE = r"""
import ctypes, json
carbon = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Carbon.framework/Carbon")
cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
carbon.TISCopyCurrentKeyboardLayoutInputSource.restype = ctypes.c_void_p
carbon.TISGetInputSourceProperty.restype = ctypes.c_void_p
carbon.TISGetInputSourceProperty.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
carbon.LMGetKbdType.restype = ctypes.c_uint8
carbon.UCKeyTranslate.restype = ctypes.c_int32
carbon.UCKeyTranslate.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32,
    ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_ulong,
    ctypes.POINTER(ctypes.c_ulong), ctypes.c_void_p]
cf.CFDataGetBytePtr.restype = ctypes.c_void_p
cf.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
src = carbon.TISCopyCurrentKeyboardLayoutInputSource()
data = carbon.TISGetInputSourceProperty(src, ctypes.c_void_p.in_dll(carbon, "kTISPropertyUnicodeKeyLayoutData"))
layout = cf.CFDataGetBytePtr(data) if data else None
out = {}
if layout:
    kbd, buf = carbon.LMGetKbdType(), (ctypes.c_uint16 * 4)()
    for code in range(0, 64):
        dead, n = ctypes.c_uint32(0), ctypes.c_ulong(0)
        if carbon.UCKeyTranslate(layout, code, 3, 0, kbd, 1, ctypes.byref(dead), 4,
                                 ctypes.byref(n), buf) == 0 and n.value == 1:
            ch = chr(buf[0]).lower()
            if "a" <= ch <= "z" and ch not in out:
                out[ch] = code
print(json.dumps(out))
"""
    _layout_cache = (0.0, {})

    def _layout_letters(self):
        at, letters = MacBackend._layout_cache
        if time.time() - at < 10:
            return letters
        letters = {}
        try:
            r = subprocess.run([sys.executable, "-c", self._LAYOUT_PROBE],
                               capture_output=True, text=True, timeout=10)
            got = json.loads(r.stdout or "{}") if r.returncode == 0 else {}
            letters = {k: int(v) for k, v in got.items()
                       if len(k) == 1 and "a" <= k <= "z" and 0 <= int(v) < 64}
            if r.returncode != 0:
                print(f"[HANDS] keyboard layout unreadable, US key positions used: "
                      f"{(r.stderr or '').strip()[-200:]}", file=sys.stderr)
        except Exception as e:
            print(f"[HANDS] keyboard layout unreadable, US key positions used: {e}", file=sys.stderr)
        MacBackend._layout_cache = (time.time(), letters)
        return letters

    def drag(self, x, y, x2, y2, button="left"):
        x, y, x2, y2 = (self._pt(v) for v in (x, y, x2, y2))
        self._activate_at(x, y)
        self._mouse(5, x, y)
        self._mouse(1, x, y)
        for i in range(1, 21):
            self._mouse(6, x + (x2 - x) * i / 20, y + (y2 - y) * i / 20)
        time.sleep(0.05)
        self._mouse(2, x2, y2)
        return True

    def scroll(self, x, y, dy, dx=0):
        import ctypes
        if x is not None:
            self.move(x, y)
        make = self._cg.CGEventCreateScrollWheelEvent2
        make.restype = ctypes.c_void_p
        make.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32,
                         ctypes.c_int32]
        for _ in range(max(abs(int(dy)), abs(int(dx)))):
            self._post(make(None, 1, 2, -3 * _sign(dy), -3 * _sign(dx), 0))
        return True

    def key(self, combo, hold=0):
        keys = [k.strip().lower() for k in combo.split("+") if k.strip()]
        flags = 0
        main = []
        letters = self._layout_letters() if any(len(k) == 1 and "a" <= k <= "z" for k in keys) else {}
        for k in keys:
            if k in _MAC_FLAGS:
                flags |= _MAC_FLAGS[k]
            elif k in letters:
                main.append(letters[k])
            elif k in _MAC_KEYS:
                main.append(_MAC_KEYS[k])
            else:
                raise ValueError(f"unknown key '{k}'")
        for code in main or []:
            for down in (True, False):
                ev = self._cg.CGEventCreateKeyboardEvent(None, code, down)
                self._cg.CGEventSetFlags(ev, flags)
                self._post(ev)
                if down and hold:
                    time.sleep(float(hold))
        return True


_EVCODES = {
    "esc": 1, "escape": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8,
    "8": 9, "9": 10, "0": 11, "-": 12, "minus": 12, "=": 13, "equal": 13,
    "backspace": 14, "tab": 15, "q": 16, "w": 17, "e": 18, "r": 19, "t": 20,
    "y": 21, "u": 22, "i": 23, "o": 24, "p": 25, "[": 26, "]": 27, "return": 28,
    "enter": 28, "ctrl": 29, "control": 29, "a": 30, "s": 31, "d": 32, "f": 33,
    "g": 34, "h": 35, "j": 36, "k": 37, "l": 38, ";": 39, "'": 40, "`": 41,
    "shift": 42, "\\": 43, "z": 44, "x": 45, "c": 46, "v": 47, "b": 48, "n": 49,
    "m": 50, ",": 51, ".": 52, "/": 53, "alt": 56, "space": 57, " ": 57,
    "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64, "f7": 65, "f8": 66,
    "f9": 67, "f10": 68, "f11": 87, "f12": 88, "home": 102, "up": 103,
    "pageup": 104, "left": 105, "right": 106, "end": 107, "down": 108,
    "pagedown": 109, "insert": 110, "delete": 111, "del": 111,
    "super": 125, "meta": 125, "win": 125, "cmd": 125,
}


def ydotool_key_args(combo):
    keys = [k.strip().lower() for k in combo.split("+") if k.strip()]
    if not keys:
        raise ValueError("empty key combination")
    codes = []
    for k in keys:
        if k not in _EVCODES:
            raise ValueError(f"unknown key '{k}' for the input helper")
        codes.append((k, _EVCODES[k]))
    mods = [c for k, c in codes if k in _MODIFIERS]
    main = [c for k, c in codes if k not in _MODIFIERS]
    seq = [f"{c}:1" for c in mods]
    for c in main:
        seq += [f"{c}:1", f"{c}:0"]
    seq += [f"{c}:0" for c in reversed(mods)]
    return seq


def ydotool_socket():
    cands = [os.environ.get("YDOTOOL_SOCKET", "")]
    rt = os.environ.get("XDG_RUNTIME_DIR", "")
    if rt:
        cands.append(os.path.join(rt, ".ydotool_socket"))
    cands.append("/tmp/.ydotool_socket")
    for c in cands:
        if c and os.path.exists(c):
            return c
    return ""


class WaylandBackend(PixelBackend):

    name = "wayland"

    def __init__(self):
        discover_session()
        self.shooter = None
        for cand in ("spectacle", "grim", "gnome-screenshot"):
            if shutil.which(cand):
                self.shooter = cand
                break
        self.capture_why = "" if self.shooter else \
            "no screenshot tool found on this Wayland session"
        self.typer = shutil.which("ydotool")
        self.socket = ydotool_socket() if self.typer else ""
        if not self.typer:
            self.input_why = ("raw input is not available on this Wayland "
                              "session: no input-injection helper is installed; "
                              "the element layer (accessible actions and text) "
                              "still works")
        elif not self.socket:
            self.input_why = ("raw input is not available: the input helper is "
                              "installed but its daemon is not running (no "
                              "socket); the element layer still works")
        else:
            self.input_why = ""

    def capture(self):
        from PIL import Image
        fd, path = tempfile.mkstemp(suffix=".png", prefix="hands-")
        os.close(fd)
        try:
            if self.shooter == "spectacle":
                cmd = ["spectacle", "-b", "-n", "-o", path]
            elif self.shooter == "grim":
                cmd = ["grim", path]
            else:
                cmd = ["gnome-screenshot", "-f", path]
            env = dict(os.environ)
            env.pop("QT_QPA_PLATFORM", None)
            env.pop("QT_QPA_PLATFORMTHEME", None)
            res = subprocess.run(cmd, capture_output=True, timeout=20, env=env)
            if res.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) < 100:
                err = (res.stderr or b"").decode("utf-8", "replace").strip()[-300:]
                raise RuntimeError(f"{self.shooter} produced no capture"
                                   + (f": {err}" if err else ""))
            with Image.open(path) as im:
                return im.convert("RGB")
        finally:
            try:
                os.unlink(path)
            except Exception:
                pass

    def size(self):
        return None

    def _run(self, *args):
        env = dict(os.environ)
        if self.socket:
            env["YDOTOOL_SOCKET"] = self.socket
        subprocess.run([self.typer, *args], check=True, capture_output=True,
                       timeout=20, env=env)
        return True

    def move(self, x, y):
        return self._run("mousemove", "--absolute", "-x", str(int(x)), "-y", str(int(y)))

    def click(self, x, y, button="left", double=False):
        self.move(x, y)
        code = {"left": "0xC0", "right": "0xC1", "middle": "0xC2"}.get(button, "0xC0")
        self._run("click", code)
        if double:
            self._run("click", code)
        return True

    def type_text(self, text):
        return self._run("type", "--", text)

    def key(self, combo):
        return self._run("key", *ydotool_key_args(combo))


_VIEW_CHARS = 9000
_SHEET_WIDTH = 1600


TOKEN = {"store": None}


def _pixel_backend(force=""):
    st = session_type()
    if not force and st == "macos":
        return MacBackend()
    if force == "x11" or (not force and st in ("x11", "windows", "macos")):
        b = PyautoguiBackend()
        if st == "wayland":
            b.note = ("forced X path on a Wayland session: input reaches the "
                      "desktop only if the compositor forwards X input (it "
                      "may ask for permission once); check `verified` on the "
                      "first action")
            b.capture_why = ("the X bridge on a Wayland session captures a black "
                             "screen; the compositor's screenshot tool is used instead")
        return b
    if force in ("wayland", "portal") or (not force and st == "wayland"):
        b = WaylandBackend()
        if force == "wayland":
            return b
        import hands_linux
        h = hands_linux.Helper()
        if not h.why:
            return hands_linux.PortalPixels(h, b, TOKEN["store"])
        if not b.can_input():
            b.input_why = h.why + "; " + b.input_why
        return b
    return PixelBackend()



def _downscale(im, max_width):
    if max_width and im.width > max_width:
        h = max(1, int(im.height * max_width / im.width))
        im = im.resize((max_width, h))
    return im


def image_b64(im, max_width=1280):
    im = _downscale(im, max_width)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii"), im.size


def changed_pct(before, after):
    from PIL import ImageChops
    a = _downscale(before, 320).convert("L")
    b = _downscale(after, 320).convert("L")
    if a.size != b.size:
        b = b.resize(a.size)
    diff = ImageChops.difference(a, b).point(lambda v: 255 if v > 24 else 0)
    hist = diff.histogram()
    changed = hist[255] if len(hist) > 255 else 0
    total = a.width * a.height or 1
    return round(100.0 * changed / total, 2)


_FINE_MIN_PIXELS = 200


def changed_pixels(before, after):
    from PIL import ImageChops
    a, b = before.convert("L"), after.convert("L")
    if a.size != b.size:
        b = b.resize(a.size)
    hist = ImageChops.difference(a, b).point(lambda v: 255 if v > 24 else 0).histogram()
    return hist[255] if len(hist) > 255 else 0


def screen_changed(before, after, pct):
    if pct > 0.05:
        return True, None
    n = changed_pixels(before, after)
    return n >= _FINE_MIN_PIXELS, n



TABS_IN_FRONT, TABS_ELSEWHERE, TABS_IN_ALL = 40, 12, 80


class Hands:

    def __init__(self, config=None):
        self.cfg = config
        self._elements = None
        self._pixels = None
        self._no_wm = self._told = False
        self._session = None

    def _get(self, key, default):
        try:
            if self.cfg is not None and self.cfg.has_option("HANDS", key):
                return self.cfg.get("HANDS", key)
        except Exception:
            pass
        return default

    def _bool(self, key, default):
        v = str(self._get(key, default)).strip().lower()
        return v in ("1", "true", "yes", "on")

    def _float(self, key, default):
        try:
            return float(self._get(key, default))
        except Exception:
            return float(default)

    def _int(self, key, default):
        try:
            return int(self._get(key, default))
        except Exception:
            return int(default)

    def _same_session(self):
        if not IS_LINUX:
            return
        kind = session_type()
        now = (kind, os.environ.get({"wayland": "WAYLAND_DISPLAY", "x11": "DISPLAY"}.get(kind, "")))
        was, self._session = self._session, now
        if was is not None and now != was:
            self.reset_backends()

    @property
    def elements(self):
        self._same_session()
        if self._elements is None:
            self._elements = _element_backend()
        return self._elements

    @property
    def pixels(self):
        self._same_session()
        if self._pixels is None:
            self._pixels = _pixel_backend(str(self._get("pixel_backend", "auto")).strip().lower()
                                          .replace("auto", ""))
            if self._pixels.note and session_type() == "wayland":
                shooter = WaylandBackend()
                if shooter.can_capture():
                    px = self._pixels
                    px.capture = shooter.capture
                    px.size = shooter.size
                    px.capture_why = ""
        return self._pixels

    def reset_backends(self):
        self._no_wm = False
        self._elements = None
        self._pixels = None

    def status(self):
        el, px = self.elements, self.pixels
        s = current()
        out = {
            "platform": _SYSTEM,
            "session": session_type(),
            "elements": {"backend": el.name, "available": bool(el.available),
                         **({"why": el.why} if not el.available else {})},
            "pixels": {"backend": px.name,
                       "capture": px.can_capture(),
                       "input": px.can_input(),
                       **({"capture_why": px.capture_why} if not px.can_capture() else {}),
                       **({"input_why": px.input_why} if not px.can_input() else {}),
                       **({"note": px.note} if px.note else {})},
            "screen": px.size() if px.can_capture() else None,
            "reads_pictures": hands_view.reader()[0] or {"no": hands_view.reader()[1]},
            "verify_after_actions": self._bool("verify", "true"),
            "own_pids": sorted(own_pids()),
            "held": s.summary() if s else None,
        }
        if IS_MAC:
            out["permissions"] = mac_permissions_note()
        out["how_to_work"] = (
            "hands_windows finds the window (and its tabs) on any desktop; hands_show brings it to the front; "
            "hands_tree reads it. Every action answers with what is on the screen afterwards: go on from there, do "
            "not ask again. A window that does not describe itself (a game, a video) is read off its picture. "
            "Steps whose outcome you can foresee (a form, a run of shortcuts) go together in hands_steps, far faster. "
            "hands_watch looks at something that moves. A password, a code sent to the person or a captcha is "
            "theirs: hands_wheel. The two eyes in a corner of the screen are the user's control: never click them.")
        return out

    def _snap(self):
        try:
            if self.pixels.can_capture():
                return self.pixels.capture()
        except Exception:
            return None
        return None

    def _refresh(self, session):
        el, own = self.elements, own_pids()
        acc = el.windows(session, own) if el.available else []
        wm = self._window_manager()
        got, free = {}, list(acc)
        told = {a["id"]: session.windows[a["id"]] for a in acc}
        named = {a["title"] for a in acc}
        for w in sorted(wm, key=lambda w: w["title"] not in named):
            if w["pid"] in own:
                continue
            same = [a for a in free if a["pid"] == w["pid"]] or [a for a in free if a["title"] and a["title"] == w["title"]]
            hit = max(same, key=lambda a: difflib.SequenceMatcher(None, a["title"], w["title"]).ratio(), default=None)
            if hit is not None:
                free.remove(hit)
            wid = session.wm_ids.setdefault(w["id"], hit["id"] if hit else session.id_of("w", "wm:" + w["id"]))
            if hit:
                session.windows[wid] = session.elements[wid] = told[hit["id"]]
            rect = self.pixels.on_screen(w["inside"])
            got[wid] = {"id": wid, "app": (hit or {}).get("app") or w["app"], "title": w["title"], "pid": w["pid"],
                        "active": w["active"], "minimized": w["minimized"], "desktop": w["desktop"],
                        "here": w["here"] and not w["minimized"], "rect": rect, "wm": w["id"], "order": w["order"],
                        "acc": session.windows.get(wid)}
        for a in free:
            if wm and not a["title"]:
                continue
            ext = a["extents"]
            rect = ext if ext and (ext[0] or ext[1] or session_type() != "wayland") else None
            got[a["id"]] = {"id": a["id"], "app": a["app"], "title": a["title"], "pid": a["pid"], "active": a["active"],
                            "minimized": a["minimized"], "desktop": "",
                            "here": not a["minimized"] and not a.get("away"), "rect": rect,
                            "wm": "", "order": 0, "acc": session.windows.get(a["id"])}
        session.open = got
        return got

    def _window_manager(self):
        h = getattr(self.pixels, "h", None)
        if h is None or self._no_wm:
            return []
        try:
            a = h.ask("windows")
        except Exception:
            self._no_wm = True
            return []
        self.pixels.desk = a["screen"]
        self._at = a.get("desk", "")
        return a["windows"]

    @staticmethod
    def _front(wins):
        for w in wins.values():
            if w["active"]:
                return w["id"]
        here = [w for w in wins.values() if w["here"]]
        return max(here, key=lambda w: w["order"])["id"] if here else next(iter(wins), None)

    def windows(self, session, find=""):
        if not self.elements.available and not self._window_manager():
            return {"error": f"element layer unavailable ({self.elements.name}): {self.elements.why}",
                    "hint": "hands_screenshot still works if capture does; act by coordinates"}
        if IS_LINUX and not self._told:
            import hands_linux
            self._told = True
            hands_linux.make_readable()
        out = []
        wins = self._refresh(session)
        front = self._front(wins)
        wins = sorted(wins.values(), key=lambda w: (w["id"] != front, not w["here"], -w["order"]))
        wanted = [" ".join(x.lower().split()) for x in str(find or "").split(",") if x.strip()]
        listed = 0
        if hasattr(self.elements, "wake"):
            for w in wins:
                self.elements.wake(w["pid"])
        for w in wins:
            d = {"id": w["id"], "app": w["app"], "title": w["title"], "active": w["active"]}
            if w["minimized"]:
                d["minimized"] = True
            if w["desktop"]:
                d["desktop"] = w["desktop"]
            if not w["here"] and not w["minimized"]:
                d["on_screen"] = False
            if w["id"] == front:
                d["in_front"] = True
            tabs = self._tabs(w["acc"]) if w["acc"] is not None else []
            if wanted:
                hits = [n for n in tabs if any(x in n.lower() for x in wanted)]
                if not hits and not any(x in f"{w['title']} {w['app']}".lower() for x in wanted):
                    continue
                if len(tabs) > 1:
                    d["tabs"], d["tabs_open"] = hits, len(tabs)
            elif len(tabs) > 1:
                d["tabs"] = self._some_tabs(tabs, TABS_IN_FRONT if w["id"] == front
                                            else min(TABS_ELSEWHERE, max(0, TABS_IN_ALL - listed)))
                listed += len(d["tabs"])
                if len(d["tabs"]) < len(tabs):
                    d["tabs_open"] = len(tabs)
                    d["tabs_not_listed"] = len(tabs) - len(d["tabs"])
            out.append(d)
        res = {"windows": out, "count": len(out),
               "note": "windows of every virtual desktop, minimized ones included, the one in front first; tabs in "
                       "their order, * the one in use: what goes with it is usually beside it. hands_show(window, "
                       "tab=) brings one to the front, wherever it is; hands_tree(window) reads it without moving "
                       "anything."}
        if any(d.get("tabs_not_listed") for d in out):
            res["more"] = ("some windows have more tabs than are listed: hands_windows(find='word, word') looks in "
                           "all of them at once. Never open tabs one by one to see what they are.")
        if wanted and not out:
            res["note"] = (f"no window or tab is called like that. Try fewer or other words (a tab is called what "
                           f"its page is titled), or hands_windows() for the whole list.")
        return res

    @staticmethod
    def _some_tabs(tabs, n):
        if len(tabs) <= n:
            return tabs
        at = next((i for i, x in enumerate(tabs) if x.startswith("* ")), 0)
        lo = max(0, min(at - n // 2, len(tabs) - n))
        return tabs[lo:lo + n]

    def _tabs(self, root):
        el, out, n = self.elements, [], [0]

        def walk(o, d):
            for c in el.kids(o):
                n[0] += 1
                if n[0] > 4000:
                    return
                role = el.role(c)
                if role == "page tab":
                    out.append((("* " if "selected" in el._states(c) else "") + (el.name_of(c, role) or "?"))[:80])
                elif d < 10 and not role.startswith("document"):
                    walk(c, d + 1)
        try:
            walk(root, 0)
        except Exception:
            return []
        return out

    def _win(self, session, wid):
        if wid in session.open or wid in self._refresh(session):
            return session.open[wid]
        raise KeyError(f"unknown window id '{wid}' — ids come from hands_windows of THIS turn")

    def _obj(self, session, eid):
        o = session.elements.get(eid)
        if o is None:
            raise KeyError(f"unknown element id '{eid}' — ids come from "
                           f"hands_windows / hands_tree of THIS turn")
        return o

    def _element_lines(self, session, w, page=False, limit=None):
        el = self.elements
        session.beyond = False
        if w["acc"] is None:
            return [], True
        if hasattr(el, "wake") and w["pid"] not in session.awake:
            session.awake.add(w["pid"])
            told, n = el.wake(w["pid"]), None
            while told and time.time() - told < 3:
                now = len(self._element_lines(session, w)[0])
                if n is not None and now > n:
                    break
                n = now if n is None else n
                time.sleep(0.4)
        seen, docs = [0], [0, 0]
        session.beyond = False
        t0 = time.time()

        def walk(o, d, inside):
            for c in el.kids(o):
                seen[0] += 1
                if seen[0] > (20000 if page else 6000) or time.time() - t0 > (limit or (15 if page else 8)):
                    session.beyond = True
                    return
                if not (page and inside) and not el.showing(c, w["acc"]):
                    session.beyond = session.beyond or inside
                    continue
                role = el.role(c)
                if role in ("title bar", "scroll bar"):
                    continue
                doc = role.startswith("document") and role != "document text"
                docs[0] += doc
                name = el.name_of(c, role)
                act = role in hands_view.ACTS
                says = role in hands_view.SAYS
                text = el._text(c, cap=300) if says or act else ""
                if name or text or act:
                    st = el._states(c) if act else []
                    can = act and ("editable" in st or bool(el._actions(c)))
                    marks = [m for m in ("focused", "checked", "selected", "expanded") if m in st]
                    if can and ("disabled" in st or ("sensitive" not in st and el.name != "ax")):
                        marks.append("disabled")
                    if says or act or role.startswith("document"):
                        docs[1] += inside or doc
                        yield {"obj": c, "role": role, "name": name, "text": text, "act": can, "marks": marks,
                               "inside": inside or doc, "depth": d}
                yield from walk(c, d + 1, inside or doc)

        lines, inside = hands_view.element_lines(walk(w["acc"], 1, False), lambda o: session.id_of("e", el.key_of(o), o))
        return lines, (inside < 4 if docs[0] else len(lines) < 5)

    def _capture(self):
        im = self.pixels.capture()
        desk = getattr(self.pixels, "desk", None)
        if desk and not getattr(self.pixels, "ready", True):
            self.pixels.origin, self.pixels.scale = (desk[0], desk[1]), im.width / max(1, desk[2])
        return im

    def _crop(self, im, rect):
        if not rect:
            return im, 0, 0
        x, y, w, h = rect
        x0, y0, x1, y1 = max(0, x), max(0, y), min(im.width, x + w), min(im.height, y + h)
        if x1 - x0 < 8 or y1 - y0 < 8:
            return im, 0, 0
        return im.crop((x0, y0, x1, y1)), x0, y0

    def _without_pill(self, session, im, ox=0, oy=0, before=()):
        rects = [r for r in (session.hud, session.hud_was, *before) if r]
        if not rects:
            return im
        im = im.copy()
        for r in rects:
            x, y, w, h = self.pixels.on_screen(r)
            im.paste((30, 34, 40), (int(x - ox) - 3, int(y - oy) - 3, int(x - ox + w) + 3, int(y - oy + h) + 3))
        return im

    def _picture(self, session, im, ox, oy, max_width=None, read=True):
        top = int(max_width or self._int("screenshot_max_width", "1280"))
        big = im
        if im.width < top * 0.6:
            k = min(3, top / im.width)
            big = im.resize((int(im.width * k), int(im.height * k)), 1)
        out = {}
        if session.sees:
            b64, size = image_b64(big, top)
            out = {"screenshot_b64": b64, "screenshot_mime": "image/png", "size": list(size)}
        else:
            size = _downscale(big, top).size
        self.set_view(session, ox, oy, size, im.size)
        if read:
            try:
                clean = self._without_pill(session, im, ox, oy)
                spots = hands_view.read_picture(clean, ox, oy, session.read_last)
                session.read_last = (clean, spots, (ox, oy))
                session.read_at = session.actions
            except Exception as e:
                if not session.sees:
                    out["no_text"] = str(e)
                return out, []
            kx, ky = im.width / size[0], im.height / size[1]
            lines = hands_view.spot_lines(
                spots, lambda s: session.id_of("t", ("spot", s.text, round(s.x / 16), round(s.y / 16)), s),
                lambda x, y: ((x - ox) / kx, (y - oy) / ky))
            return out, lines
        return out, []

    def look(self, session, wid=None, query="", whole=True, picture=False, max_width=None, page=False, from_line=1):
        w = self._win(session, wid) if wid else None
        lines, bare = self._element_lines(session, w, page=page) if w else ([], True)
        beyond = w is not None and session.beyond
        if not query:
            lines = self._fewer_tabs(lines)
        out = {"window": wid, "title": w["title"]} if w else {}
        read_by = "elements"
        if (bare or picture) and self.pixels.can_capture():
            if w and not w["here"]:
                self.front(session, wid)
                w = self._win(session, wid)
            im = hands_view.steady(self._capture) if getattr(self.pixels, "ready", True) else self._capture()
            session.last_capture = im
            pic, spots = self._picture(session, *self._crop(im, w and w["rect"]), max_width=max_width, read=bare)
            out.update(pic)
            if bare:
                read_by = "picture"
                lines += spots
                if spots and not session.told_picture:
                    session.told_picture = True
                    out["note"] = ("this window does not describe itself: what follows was read off its picture, each "
                                   "text with an id that can be pressed and its (x,y) in that picture")
                elif not spots and not session.sees:
                    out["note"] = ("this window does not describe itself and nothing could be read off its picture"
                                   + (": " + pic["no_text"] if pic.get("no_text") else ""))
        out.pop("no_text", None)
        before = session.shown.get(wid)
        if not page:
            session.shown[wid] = lines
        if beyond and page:
            out["page_goes_on"] = "there was more than could be read in time: narrow with query"
        elif beyond and whole:
            rest, note = self._out_of_view(session, w, lines)
            if rest:
                lines = lines + ["── further on in the page, out of view (no need to scroll to read it) ──"] + rest
            elif note:
                out["page_goes_on"] = note
        elif beyond:
            out["page_goes_on"] = "the page has more, out of view: hands_tree(window, whole_page=true)"
        if query:
            lines = self._around(lines, query.lower())
        elif not whole:
            diff = hands_view.changes(before, lines)
            if diff is not None:
                same = len(lines) - sum(1 for d in diff if d[0] == "+")
                out["changed"] = "\n".join(diff) or "nothing"
                out["the_rest"] = f"{same} lines as you read them before"
                return out
        first = max(1, int(from_line or 1))
        text = "\n".join(lines[first - 1:])
        cap = _VIEW_CHARS
        if len(text) > cap:
            cut = text.rfind("\n", 0, cap)
            if cut < 1:
                cut = cap
            text = text[:cut] + (f"\n… {text.count(chr(10), cut)} more lines: "
                                 f"from_line={first + text.count(chr(10), 0, cut) + 1} goes on, query narrows")
        out["read_by"] = read_by
        out["shows"] = text
        return out

    @staticmethod
    def _fewer_tabs(lines, near=4):
        tabs = [i for i, ln in enumerate(lines) if re.match(r"e\d+ page tab ", ln)]
        if len(tabs) <= 2 * near + 4:
            return list(lines)
        at = next((k for k, i in enumerate(tabs) if "selected" in lines[i].rsplit('"', 1)[-1]), 0)
        keep = set(tabs[max(0, at - near):at + near + 1])
        gone = [i for i in tabs if i not in keep]
        note = f"({len(gone)} more tabs in this window: hands_windows(find=) looks in them)"
        out = [ln for i, ln in enumerate(lines) if i not in set(gone)]
        out.insert(out.index(lines[max(keep)]) + 1, note)
        return out

    def _out_of_view(self, session, w, lines):
        rest = self._fewer_tabs(self._element_lines(session, w, page=True, limit=2)[0])
        whole = not session.beyond
        for ln in lines:
            if ln in rest:
                rest.remove(ln)
        if not rest:
            return [], ""
        if whole and sum(len(x) + 1 for x in lines + rest) < _VIEW_CHARS - 100:
            return rest, ""
        heads = [ln.split('"', 1)[1].rsplit('"', 1)[0][:60] for ln in rest if ln.startswith("heading ")]
        said = f"NOT READ YET, out of view in this page: {len(rest)} more lines"
        if heads:
            said += ", under " + ", ".join(f"«{h}»" for h in heads[:15]) + (" and others" if len(heads) > 15 else "")
        return [], said + ". hands_tree(window, whole_page=true) reads them with no scrolling, query= looks in them"

    @staticmethod
    def _around(lines, q, near=3):
        keep = set()
        for i, ln in enumerate(lines):
            if q in ln.lower():
                keep.update(range(max(0, i - near), min(len(lines), i + near + 1)) if ln.startswith('"') else (i,))
        out, last = [], None
        for i in sorted(keep):
            if last is not None and i > last + 1 and (lines[i].startswith('"') or lines[last].startswith('"')):
                out.append("…")
            out.append(lines[i])
            last = i
        return out

    def tree(self, session, window, query="", whole_page=False, from_line=1):
        if not self.elements.available and not self.pixels.can_capture():
            return {"error": f"element layer unavailable ({self.elements.name}): {self.elements.why}"}
        self._refresh(session)
        return self.look(session, window, query=query or "", page=bool(whole_page or query), from_line=from_line)

    @staticmethod
    def set_view(session, ox, oy, shown_size, captured_size):
        session.tile = None
        try:
            sw, sh = shown_size
            cw, ch = captured_size
            session.view = (int(ox), int(oy), cw / max(1, sw), ch / max(1, sh))
        except Exception:
            session.view = None

    @staticmethod
    def to_screen(session, x, y):
        x, y = float(x), float(y)
        v = getattr(session, "view", None)
        if not v:
            return int(round(x)), int(round(y))
        ox, oy, sx, sy = v
        if session.tile:
            w, h = session.tile
            x, y = (x - 6) % (w + 6), y % (h + 24) - 24
        return int(round(ox + x * sx)), int(round(oy + y * sy))

    def front(self, session, wid):
        w = self._win(session, wid)
        if session.home is None:
            session.home = (getattr(self, "_at", ""), self._person_at(session.open))
        session.taken = wid
        if w["wm"]:
            self.pixels.h.ask("activate", id=w["wm"])
        elif w["acc"] is None or not self.elements.front(w["acc"]):
            raise RuntimeError("this desktop does not let a program bring that window to the front")
        time.sleep(0.35)
        w = self._refresh(session).get(wid) or w
        owner, r = getattr(self.pixels, "_window_owner_at", None), w["rect"]
        if owner and r and not w["wm"]:
            k = getattr(self.pixels, "_scale", None) or 1.0
            on_top = owner((r[0] + r[2] / 2) / k, (r[1] + r[3] / 2) / k)
            if on_top and on_top != w["pid"]:
                raise RuntimeError("the system did not bring that window to the front: another one stays over it")

    @staticmethod
    def _person_at(wins):
        for w in wins.values():
            if w["active"]:
                return w["id"]
        here = [w for w in wins.values() if w["wm"] and w["here"]]
        return max(here, key=lambda w: w["order"])["id"] if here else ""

    def go_home(self, session):
        if session.home is None or session.stays or session.stopped:
            return False
        desk, wid = session.home
        wins = self._refresh(session)
        now = next((w for w in wins.values() if w["active"]), None)
        there, home = wins.get(session.taken), wins.get(wid)
        if now is not None and there is not None and now["pid"] != there["pid"]:
            return False
        if (now is not None and now["id"] == wid) or (home is None and not desk):
            return False
        if desk:
            self.pixels.h.ask("activate", id=home["wm"] if home and not home["minimized"] else "", back=desk)
        elif home["acc"] is None or not self.elements.front(home["acc"]):
            return False
        return True

    def show(self, session, window, tab="", stay=False):
        session.stays = session.stays or bool(stay)
        self._refresh(session)
        w = self._win(session, window)
        self.front(session, window)
        if tab and w["acc"] is not None:
            el, want, best = self.elements, " ".join(tab.lower().split()), None

            def walk(o, d):
                nonlocal best
                for c in el.kids(o):
                    role = el.role(c)
                    if role == "page tab":
                        n = " ".join((el.name_of(c, role) or "").lower().split())
                        s = 1.0 if want == n else 0.9 if want in n or (n and n in want) else \
                            difflib.SequenceMatcher(None, want, n).ratio()
                        if best is None or s > best[0]:
                            best = (s, c, n)
                    elif d < 10 and not role.startswith("document"):
                        walk(c, d + 1)
            walk(w["acc"], 0)
            if best is None or best[0] < 0.5:
                there = self.windows(session, find=tab)["windows"]
                res = {"error": f"no tab like '{tab}' in that window"}
                if there:
                    res["found_in"] = there
                else:
                    res["tabs"] = self._some_tabs(self._tabs(w["acc"]), TABS_IN_FRONT)
                return res
            el.press(best[1])
            self._settle(session, window)
            t0 = time.time()
            while time.time() - t0 < 3 and self._element_lines(session, self._win(session, window))[1]:
                time.sleep(0.3)
            self._refresh(session)
        session.actions += 1
        return dict({"ok": True}, **self.look(session, window))

    def _settle(self, session, wid, before=None, limit=5.0):
        t0, last = time.time(), None
        while True:
            w = self._win(session, wid) if wid else None
            now, bare = self._element_lines(session, w) if w else ([], True)
            if bare:
                time.sleep(0.25)
                return
            moved = before is None or now != before
            if now == last and (moved or time.time() - t0 > (0.4 if session.brisk else 1.8)):
                return
            if time.time() - t0 > limit:
                return
            last = now
            time.sleep(0.25)

    def _cheap_snap(self):
        if not self._bool("verify", "true") or not getattr(self.pixels, "ready", True):
            return None
        try:
            return self.pixels.capture() if self.pixels.can_capture() else None
        except Exception:
            return None

    def _acted(self, session, wid, facts, before, snap, wins_before):
        session.actions += 1
        time.sleep(self._float("action_delay", "0.4") / 2)
        wins = self._refresh(session)
        now = self._front(wins)
        fresh = [i for i in wins if i not in wins_before]
        if wid not in wins or (now in fresh) or (now != wid and wins_before.get(now, {}).get("active") is False):
            wid = now or wid
            before = None
        if wid:
            self._settle(session, wid, before)
        if not self._bool("verify", "true"):
            return dict({"ok": True, "verified": None, "evidence": facts}, **self.look(session, wid, whole=False))
        old = session.shown.get(wid) if before is not None else None
        if session.brisk and wid:
            lines, bare = self._element_lines(session, wins[wid]) if wid in wins else ([], True)
            if not bare:
                session.shown[wid] = lines
            elif before is not None:
                old = None
            out = {}
        else:
            out = self.look(session, wid, whole=False)
        after = session.last_capture if out.get("read_by") == "picture" else self._cheap_snap()
        if snap is not None and after is not None:
            r = wins[wid]["rect"] if wid in wins and before is not None else None
            a, b = (self._crop(self._without_pill(session, im, before=session.huds), r)[0] for im in (snap, after))
            pct = changed_pct(a, b)
            facts["pixels_changed_pct"] = pct
            changed, fine = screen_changed(a, b, pct)
            facts["screen_changed"] = changed
            session.last_capture = after
        if before is None:
            facts["another_window"] = True
        elif old is not None:
            still = out.get("read_by") == "picture" and facts.get("screen_changed") is False
            a, b = ([hands_view._ID.sub("", x) for x in lines if not (still and x.startswith("t"))]
                    for lines in (old, session.shown[wid]))
            facts["window_text_changed"] = a != b
        proof = [facts[k] for k in ("text_readback_matches", "state_changed", "window_text_changed", "focused",
                                    "screen_changed", "another_window") if isinstance(facts.get(k), bool)]
        return dict({"ok": True, "verified": any(proof) if proof else None, "evidence": facts}, **out)

    def _window_of(self, session, obj=None):
        wins = session.open or self._refresh(session)
        if obj is not None and not isinstance(obj, hands_view.Spot):
            el = self.elements
            k = el.key_of(el.top_window(obj))
            for w in wins.values():
                if w["acc"] is not None and el.key_of(w["acc"]) == k:
                    return w["id"]
        return self._front(wins)

    def _still_there(self, session, spot):
        if not session.read_last:
            return
        im, spots, (ox, oy) = session.read_last
        x, y = spot.centre
        if not (ox <= x < ox + im.size[0] and oy <= y < oy + im.size[1]):
            return
        if any(s is spot or hands_view.same_place(s, spot) for s in spots):
            return
        for r in (session.hud, session.hud_was):
            if r:
                hx, hy, hw, hh = self.pixels.on_screen(r)
                if hx - 3 <= x <= hx + hw + 3 and hy - 3 <= y <= hy + hh + 3:
                    return
        raise RuntimeError(f'"{spot.text}" is not there any more: the screen shows something else in its place. '
                           "Use an id from the last answer, or hands_show to see it again")

    def _where(self, session, obj):
        if isinstance(obj, hands_view.Spot):
            self._still_there(session, obj)
            return obj.centre
        ext = self.elements._extents(obj)
        if not ext or ext[2] < 1:
            raise RuntimeError("the element has no place on the screen")
        x, y = ext[0] + ext[2] // 2, ext[1] + ext[3] // 2
        if session_type() == "wayland":
            w = session.open.get(self._window_of(session, obj))
            if not w or not w["rect"]:
                raise RuntimeError("where its window is cannot be known on this desktop")
            k = getattr(self.pixels, "scale", 1.0)
            x, y = w["rect"][0] + int(x * k), w["rect"][1] + int(y * k)
        return x, y

    def _begin(self, session, obj=None, pointer=False):
        wins = dict(session.open or self._refresh(session))
        wid = self._window_of(session, obj)
        if pointer and wid and not session.open[wid]["here"]:
            self.front(session, wid)
        session.hud_was = session.hud
        before = session.shown.get(wid)
        if before is None and wid:
            before, _b = self._element_lines(session, self._win(session, wid))
            session.shown[wid] = before
        return wid, before, self._cheap_snap(), wins

    def click(self, session, element=None, x=None, y=None, button="left", double=False, hold=0):
        facts = {}
        if element:
            obj = self._obj(session, element)
            plain = button == "left" and not double and not hold and not isinstance(obj, hands_view.Spot)
            start = self._begin(session, obj, pointer=not plain)
            why = ""
            if plain:
                try:
                    st = sorted(self.elements._states(obj))
                    facts.update(action=self.elements.press(obj), element=element, via="element")
                    time.sleep(self._float("action_delay", "0.4") / 2)
                    facts["state_changed"] = sorted(self.elements._states(obj)) != st
                except Exception as e:
                    why = str(e)
            if not plain or why:
                if not self.pixels.can_input():
                    return {"error": f"could not press '{element}': {why or self.pixels.input_why}",
                            "hint": "try another element (a parent or the child), hands_key for a shortcut, or "
                                    "coordinates when raw input is available"}
                try:
                    px, py = self._where(session, obj)
                    if why:
                        self.front(session, start[0])
                    self._press_at(session, px, py, button, double, hold)
                except Exception as e:
                    return {"error": f"could not press '{element}': {why + '; ' if why else ''}{e}",
                            "hint": "look again before pressing" if isinstance(obj, hands_view.Spot)
                                    else "press it by coordinates, read in a capture"}
                facts.update(via="pointer", at=[px, py], element=element)
        elif x is not None and y is not None:
            seen = [int(round(float(x))), int(round(float(y)))]
            px, py = self.to_screen(session, x, y)
            if not self.pixels.can_input() and not (self.elements.available and hasattr(self.elements, "click_xy")
                                                    and session_type() != "wayland"):
                return {"error": f"no raw input on this session: {self.pixels.input_why}",
                        "hint": "use element ids from hands_tree instead"}
            start = self._begin(session, pointer=True)
            if self.pixels.can_input():
                self._press_at(session, px, py, button, double, hold)
                facts["via"] = "pointer"
            else:
                self.elements.click_xy(px, py, button=button, double=double)
                facts["via"] = "accessibility registry"
            facts.update(at=[px, py], at_in_image=seen)
        else:
            return {"error": "hands_click needs `element` or both `x` and `y`"}
        return self._acted(session, start[0], facts, *start[1:])

    def _clear(self, session, *points):
        for x, y in points:
            if not session.hud or x is None:
                continue
            hx, hy, hw, hh = self.pixels.on_screen(session.hud)
            if not (hx - 4 <= x <= hx + hw + 4 and hy - 4 <= y <= hy + hh + 4) or not session.aside:
                continue
            was, k = session.hud, hw / max(1, session.hud[2])
            session.aside(session.hud[0] + (x - hx) / k, session.hud[1] + (y - hy) / k)
            end = time.time() + 1.5
            while session.hud == was and time.time() < end:
                time.sleep(0.03)
            time.sleep(0.1)

    def _press_at(self, session, x, y, button, double, hold):
        self._clear(session, (x, y))
        self.pixels.click(x, y, button=button, double=double, **({"hold": float(hold)} if hold else {}))

    def drag(self, session, element=None, x=None, y=None, to_element=None, to_x=None, to_y=None):
        if not self.pixels.can_input():
            return {"error": f"no raw input on this session: {self.pixels.input_why}"}
        a = self._where(session, self._obj(session, element)) if element else None
        b = self._where(session, self._obj(session, to_element)) if to_element else None
        if a is None and x is not None and y is not None:
            a = self.to_screen(session, x, y)
        if b is None and to_x is not None and to_y is not None:
            b = self.to_screen(session, to_x, to_y)
        if a is None or b is None:
            return {"error": "hands_drag needs where from (element, or x and y) and where to (to_element, or to_x and to_y)"}
        start = self._begin(session, pointer=True)
        self._clear(session, a, b)
        self.pixels.drag(a[0], a[1], b[0], b[1])
        return self._acted(session, start[0], {"via": "pointer", "from": list(a), "to": list(b)}, *start[1:])

    def scroll(self, session, direction="down", amount=5, element=None, x=None, y=None):
        if not self.pixels.can_input():
            return {"error": f"no raw input on this session: {self.pixels.input_why}",
                    "hint": "hands_key('PageDown') when the keyboard can be used"}
        start = self._begin(session, self._obj(session, element) if element else None, pointer=True)
        if element:
            at = self._where(session, self._obj(session, element))
        elif x is not None and y is not None:
            at = self.to_screen(session, x, y)
        else:
            w = session.open.get(start[0])
            r = w["rect"] if w and w["rect"] else None
            at = (r[0] + r[2] // 2, r[1] + r[3] // 2) if r else (None, None)
        n = max(1, int(amount or 5))
        dx, dy = {"down": (0, n), "up": (0, -n), "right": (n, 0), "left": (-n, 0)}[direction]
        self._clear(session, at)
        self.pixels.scroll(at[0], at[1], dy, dx)
        return self._acted(session, start[0], {"via": "pointer", "scrolled": f"{direction} {n}"}, *start[1:])

    def type_text(self, session, text, element=None, enter=False):
        facts = {"chars": len(text or "")}
        el = self.elements
        obj = self._obj(session, element) if element else None
        start = self._begin(session, obj, pointer=isinstance(obj, hands_view.Spot) or obj is None)
        done = False
        if obj is not None and not isinstance(obj, hands_view.Spot):
            try:
                el.set_text(obj, text)
                back = el.read(obj)
                facts.update(via="element", text_readback=back[:200], text_readback_matches=(back == text))
                done = back == text or not self.pixels.can_input()
            except Exception as e:
                if not self.pixels.can_input():
                    return {"error": f"could not set text on '{element}': {e}",
                            "hint": "the element is not editable through its accessible interface and there is no raw "
                                    "input on this session"}
        if not done:
            if not self.pixels.can_input():
                return {"error": f"no raw input on this session: {self.pixels.input_why}",
                        "hint": "pass `element` (an editable one from hands_tree)"}
            if obj is not None:
                if isinstance(obj, hands_view.Spot) or not el.focus(obj):
                    self._press_at(session, *self._where(session, obj), "left", False, 0)
                time.sleep(0.1)
                self.pixels.key(("cmd" if IS_MAC else "ctrl") + "+a")
            self.pixels.type_text(text)
            facts["via"] = "keyboard"
            if obj is not None and not isinstance(obj, hands_view.Spot):
                time.sleep(0.15)
                back = el.read(obj)
                facts.update(text_readback=back[:200], text_readback_matches=(back == text))
        if enter:
            if obj is not None and facts.get("via") == "element":
                el.focus(obj)
            sent = self._send_key(session, "Return", facts)
            if sent:
                return sent
        return self._acted(session, start[0], facts, *start[1:])

    def _send_key(self, session, keys, facts, times=1, hold=0):
        px, why = self.pixels, ""
        if px.can_input():
            try:
                for _ in range(max(1, int(times or 1))):
                    px.key(keys, **({"hold": float(hold)} if hold else {}))
                facts.setdefault("via", "keyboard")
                return None
            except Exception as e:
                why = str(e)
        elif self.elements.available and hasattr(self.elements, "key"):
            try:
                for _ in range(max(1, int(times or 1))):
                    self.elements.key(keys)
                facts.setdefault("via", "accessibility registry")
                return None
            except Exception as e:
                why = str(e)
        return {"error": f"could not send '{keys}': {why or px.input_why}",
                "hint": "keys is ONE string joined with '+', e.g. cmd+space or Return; prefer an element action "
                        "(hands_click on the menu item or button) when it exists"}

    def key(self, session, keys, times=1, hold=0):
        facts = {"keys": keys}
        start = self._begin(session, pointer=True)
        bad = self._send_key(session, keys, facts, times, hold)
        return bad or self._acted(session, start[0], facts, *start[1:])

    def _named(self, session, name, wait=0):
        name = str(name or "").strip()
        if name in session.elements:
            wid = self._front(session.open)
            if isinstance(session.elements[name], hands_view.Spot) and wid and session.actions > session.read_at:
                self.look(session, wid)
            return name
        want, end = " ".join(name.lower().split()), time.time() + wait
        while True:
            wid = self._front(self._refresh(session))
            lines = []
            if wid:
                lines, bare = self._element_lines(session, session.open[wid])
                if bare:
                    self.look(session, wid)
                lines = session.shown[wid] if bare else lines
                session.shown.setdefault(wid, lines)
            hits = []
            for ln in lines:
                m = re.match(r'([et]\d+) [^"]*"(.*?)"(?: = .*)?(?: \[([^\]]*)\])?(?: \(\d+, ?\d+\))?$', ln)
                if m and "disabled" not in (m.group(3) or ""):
                    hits.append((m.group(1), " ".join(m.group(2).lower().split()), ln))
            same = [h for h in hits if h[1] == want] or [h for h in hits if want in h[1]]
            if len(same) == 1:
                return same[0][0]
            if same:
                raise KeyError(f"{len(same)} things here are called '{name}': say which by its id — "
                               + "; ".join(h[2][:80] for h in same[:6]))
            if time.time() >= end or (session.go_on and session.go_on()):
                raise KeyError(f"nothing called '{name}' in the window in front")
            time.sleep(0.3)

    def _one_step(self, session, st):
        keys = [k for k in ("click", "type", "key", "drag", "wait_for") if st.get(k) not in (None, "")]
        if len(keys) != 1:
            raise KeyError("each step is ONE of click, type, key, drag, wait_for")
        what, v = keys[0], st[keys[0]]
        name = str(st.get("into") or "") if what == "type" else str(v)
        say = f"{len(str(v))} chars" if what == "type" and not name else name[:60]
        tool = "hands_verify" if what == "wait_for" else "hands_" + what
        if session.tell:
            session.tell(tool, say, None)
        if what == "wait_for":
            want, end = " ".join(str(v).lower().split()), time.time() + 10
            while True:
                wid = self._front(self._refresh(session))
                self._settle(session, wid)
                seen = self.look(session, wid).get("shows", "") if wid else ""
                if want in " ".join(seen.lower().split()):
                    return tool, say, {"ok": True, "verified": True}
                if time.time() >= end or (session.go_on and session.go_on()):
                    return tool, say, {"error": f"'{v}' did not appear"}
                time.sleep(0.3)
        if what == "key":
            return tool, say, self.key(session, str(v), st.get("times", 1))
        if what == "type":
            return tool, say, self.type_text(session, str(v), element=self._named(session, name, 5) if name else None,
                                             enter=bool(st.get("enter")))
        if what == "drag":
            return tool, say, self.drag(session, x=v[0], y=v[1], to_x=v[2], to_y=v[3])
        kw = {"button": st.get("button") or "left", "double": bool(st.get("double"))}
        if isinstance(v, (list, tuple)):
            return tool, say, self.click(session, x=v[0], y=v[1], **kw)
        return tool, say, self.click(session, element=self._named(session, v, 5), **kw)

    def steps(self, session, steps, limit=16):
        if not isinstance(steps, list) or not steps or not all(isinstance(s, dict) for s in steps):
            return {"error": "steps is a list of objects, each ONE of click, type, key, drag, wait_for"}
        if len(steps) > limit:
            return {"error": f"at most {limit} steps at a time: {len(steps)} were given"}
        first = self._front(self._refresh(session))
        began = session.shown.get(first)
        view, tile = session.view, session.tile
        did, why, moved, n = [], "", False, 0
        try:
            for n, st in enumerate(steps, 1):
                stop = session.go_on() if session.go_on else None
                if stop:
                    why = stop.get("error", "stopped")
                    break
                if moved and not (st.get("wait_for") or isinstance(st.get("click"), str) or st.get("into")):
                    why = f"another window came up in front, and step {n} does not name what it is for"
                    break
                session.brisk = n < len(steps)
                session.view, session.tile = view, tile
                tool = say = ""
                try:
                    tool, say, r = self._one_step(session, st)
                except KeyError as e:
                    r = {"error": str(e.args[0] if e.args else e)}
                except Exception as e:
                    r = {"error": str(e)}
                ev = r.get("evidence") or {}
                ok = not r.get("error")
                if session.tell:
                    session.tell(tool, say, dict(r, ok=ok))
                line = {"step": n, "ok": ok, "verified": r.get("verified")}
                if ev.get("text_readback_matches") is False:
                    line["field_has"] = ev.get("text_readback", "")
                did.append(line)
                if not ok:
                    why = r["error"]
                elif "field_has" in line:
                    why = "the field does not hold what was written"
                elif r.get("verified") is False and tool in ("hands_click", "hands_drag"):
                    why = "nothing came of it"
                if why:
                    break
                moved = bool(ev.get("another_window"))
        finally:
            session.brisk = False
        now = self._front(self._refresh(session))
        if now == first and began is not None:
            session.shown[now] = began
        elif now != first:
            session.shown.pop(now, None)
        out = {"ok": not why, "steps_done": n - 1 if why else n, "steps_asked": len(steps)}
        if why:
            out.update(stopped_at=n, why=why)
        out["verified"] = None if why else all(d["verified"] is not False for d in did)
        out["each"] = did
        return dict(out, **self.look(session, now, whole=False)) if now else out

    def screenshot(self, session, window=None, region=None, max_width=None, shot=None):
        px = self.pixels
        if shot:
            if not 1 <= int(shot) <= len(session.frames):
                return {"error": f"there is no capture {shot}: hands_watch kept {len(session.frames)}"}
            im, (ox, oy) = session.frames[int(shot) - 1][1], session.frame_at
        else:
            if not px.can_capture():
                return {"error": f"no capture on this session: {px.capture_why}",
                        "hint": "hands_tree still reads windows through the "
                                "element layer" if self.elements.available else ""}
            if window:
                self._refresh(session)
                if not self._win(session, window)["here"]:
                    self.front(session, window)
            im, ox, oy = self._capture(), 0, 0
        session.actions += 1
        if region and len(region) == 4:
            x0, y0 = self.to_screen(session, region[0], region[1])
            x1, y1 = self.to_screen(session, float(region[0]) + float(region[2]), float(region[1]) + float(region[3]))
            bx, by = ox, oy
            im, ox, oy = self._crop(im, [x0 - bx, y0 - by, max(1, x1 - x0), max(1, y1 - y0)])
            ox, oy = ox + bx, oy + by
        elif window and not shot:
            im, ox, oy = self._crop(im, self._win(session, window)["rect"])
        if not shot:
            session.last_capture = im
        out, lines = self._picture(session, im, ox, oy, max_width=max_width)
        out["screen"] = list(im.size)
        if ox or oy or region:
            out["cropped_to"] = [ox, oy, im.width, im.height]
        if lines:
            out["text_in_it"] = "\n".join(lines)[:_VIEW_CHARS]
        if shot:
            out["shot"], out["second"] = int(shot), session.frames[int(shot) - 1][0]
        return out

    def watch(self, session, seconds=6, shots=9, window=None, region=None, press=None, keys=""):
        px = self.pixels
        if not px.can_capture():
            return {"error": f"no capture on this session: {px.capture_why}"}
        if not session.sees:
            return {"error": "this turn's model cannot look at pictures, and what happens over time is only in them",
                    "hint": "run this turn on a model with vision, or set one to describe pictures ([CHAT] vision_model)"}
        shots = max(2, min(25, int(shots or 9)))
        every = max(0.05, float(seconds or 6) / (shots - 1))
        self._refresh(session)
        rect = None
        if window:
            if not self._win(session, window)["here"]:
                self.front(session, window)
            rect = self._win(session, window)["rect"]
        if region and len(region) == 4:
            x0, y0 = self.to_screen(session, region[0], region[1])
            x1, y1 = self.to_screen(session, float(region[0]) + float(region[2]), float(region[1]) + float(region[3]))
            rect = [x0, y0, x1 - x0, y1 - y0]
        if hasattr(px, "ensure"):
            px.ensure()
        if press:
            obj = self._obj(session, press)
            if isinstance(obj, hands_view.Spot):
                self._press_at(session, *obj.centre, "left", False, 0)
            else:
                self.elements.press(obj)
        elif keys:
            bad = self._send_key(session, keys, {})
            if bad:
                return bad
        session.actions += 1
        got = [(t, self._crop(im, rect)) for t, im in px.series(shots, every)]
        session.frames = [(t, im) for t, (im, _x, _y) in got]
        session.frame_at = got[0][1][1:]
        if not region:
            box = hands_view.moving([im for _t, im in session.frames])
            if box:
                session.frames = [(t, im.crop(box)) for t, im in session.frames]
                session.frame_at = (session.frame_at[0] + box[0], session.frame_at[1] + box[1])
        big, tile = hands_view.sheet(session.frames, _SHEET_WIDTH)
        w0, h0 = session.frames[0][1].size
        move = [hands_view.moved(a[1], b[1]) for a, b in zip(session.frames, session.frames[1:])]
        b64, size = image_b64(big, big.width)
        session.view = (*session.frame_at, w0 / tile[0], h0 / tile[1])
        session.tile = tile
        mid = sorted(move)[len(move) // 2] if move else 0
        cuts = [i + 2 for i, m in enumerate(move) if m > 25 and m > 3 * max(mid, 1)]
        return {"screenshot_b64": b64, "screenshot_mime": "image/png", "size": list(size),
                "shots": len(session.frames), "every_s": round(every, 3), "each_is": [w0, h0],
                "changed_from_one_to_the_next_pct": move,
                **({"sudden_jump_at": cuts} if cuts else {}),
                **({"note": "nothing moved: it may not be playing"} if move and max(move) < 0.3 else {}),
                "closer": "hands_screenshot(shot=N) opens one whole; its region= then reads in that picture. "
                          "hands_watch again with fewer seconds and a region slows a moment down."}

    def verify(self, session, expect_text="", element=None, window=None, with_screenshot=True, wait=0):
        out, el = {}, self.elements
        end = time.time() + min(float(wait or 0), max(0, self._int("op_timeout", "45") - 10))
        if expect_text:
            want = " ".join(expect_text.lower().split())
            while True:
                if element:
                    o = self._obj(session, element)
                    hay, where = (o.text if isinstance(o, hands_view.Spot) else el.read(o)), "element"
                elif window:
                    self._refresh(session)
                    v = self.look(session, window)
                    hay, where = v.get("shows", ""), "window"
                else:
                    hay, where = el.all_text(own_pids(), cap=20000) if el.available else "", "all windows"
                    if want not in " ".join(hay.lower().split()) and self.pixels.can_capture():
                        try:
                            hay += "\n" + "\n".join(s.text for s in hands_view.read_picture(self._capture()))
                        except Exception:
                            pass
                found = want in " ".join((hay or "").lower().split())
                if found or time.time() >= end:
                    break
                time.sleep(0.7)
            out.update(text_found=found, searched_in=where)
            if not found and where != "all windows":
                out["read"] = (hay or "")[:600]
        changed = None
        if session.last_capture is not None and not expect_text:
            after = self._snap()
            if after is not None and after.size == session.last_capture.size:
                pct = changed_pct(session.last_capture, after)
                out["pixels_changed_pct_since_last"] = pct
                changed, _fine = screen_changed(session.last_capture, after, pct)
                session.last_capture = after
        out["verified"] = out.get("text_found", changed)
        session.actions += 1
        if with_screenshot and session.sees and self.pixels.can_capture():
            try:
                im = self._capture()
                pic, _l = self._picture(session, im, 0, 0, read=False)
                out.update(pic)
            except Exception as e:
                out["screenshot"] = f"capture failed: {e}"
        return out



_LOCAL_SUFFIXES = (".localhost", ".local", ".lan", ".home", ".home.arpa",
                   ".internal", ".intranet", ".ts.net")
_SHARED_CGNAT = None


def _host_of(base_url):
    from urllib.parse import urlparse
    u = (base_url or "").strip()
    if not u:
        return ""
    if "://" not in u:
        u = "http://" + u
    return (urlparse(u).hostname or "").strip().lower().strip("[]")


def endpoint_is_local(base_url, extra_hosts=()):
    import ipaddress
    global _SHARED_CGNAT
    if _SHARED_CGNAT is None:
        _SHARED_CGNAT = ipaddress.ip_network("100.64.0.0/10")
    host = _host_of(base_url)
    if not host:
        return True
    for entry in (extra_hosts or ()):
        e = str(entry).strip().lower()
        if not e:
            continue
        if e == host:
            return True
        try:
            net = ipaddress.ip_network(e, strict=False)
            ip = ipaddress.ip_address(host)
            if ip in net:
                return True
        except ValueError:
            pass
    if host == "localhost" or any(host.endswith(suf) for suf in _LOCAL_SUFFIXES):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return (ip.is_loopback or ip.is_private or ip.is_link_local
                or ip in _SHARED_CGNAT)
    except ValueError:
        pass
    return "." not in host
