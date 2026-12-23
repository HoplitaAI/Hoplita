import json
import os
import shutil
import subprocess
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))


_PROBE = """
import gi
gi.require_version('Gst', '1.0')
from gi.repository import Gst, Gio, GLib
Gst.init(None)
print(bool(Gst.ElementFactory.find('pipewiresrc')))
try:
    v = Gio.bus_get_sync(Gio.BusType.SESSION, None).call_sync(
        'org.freedesktop.portal.Desktop', '/org/freedesktop/portal/desktop', 'org.freedesktop.DBus.Properties', 'Get',
        GLib.Variant('(ss)', ('org.freedesktop.portal.RemoteDesktop', 'AvailableDeviceTypes')), None, 0, 8000, None)
    print(v.unpack()[0] & 3 == 3)
except GLib.Error:
    print(False)
"""


class Helper:

    def __init__(self):
        self.p = None
        self.runs = 0
        self.lock = threading.Lock()
        self.why = self._missing()

    @staticmethod
    def _python():
        for c in ("/usr/bin/python3", "/usr/local/bin/python3"):
            if os.path.exists(c):
                return c
        return shutil.which("python3")

    def _missing(self):
        py = self._python()
        if not py:
            return "no system python"
        try:
            r = subprocess.run([py, "-c", _PROBE], capture_output=True, text=True, timeout=20)
        except Exception as e:
            return str(e)
        got = r.stdout.split()
        if got == ["True", "True"]:
            return ""
        if got[:1] == ["True"]:
            return ("this desktop does not offer programs the pointer, the keyboard and the screen (its portal has "
                    "no RemoteDesktop)")
        return ("the distribution's packages for screen and input access are missing "
                "(python3-gobject and gstreamer's pipewire plugin)")

    def ask(self, op, **k):
        if self.why:
            raise RuntimeError(self.why)
        limit = 20 + float(k.get("wait") or 0) + float(k.get("hold") or 0) * max(1, int(k.get("times") or 1)) \
            + float(k.get("n") or 0) * float(k.get("every") or 0) + len(k.get("text") or "") * 0.05
        with self.lock:
            if self.p is None or self.p.poll() is not None:
                import hoplita_kill
                env = dict(os.environ)
                env.pop("PYTHONPATH", None)
                env.pop("PYTHONHOME", None)
                with hoplita_kill.enter(""):
                    self.p = subprocess.Popen([self._python(), os.path.join(HERE, "hands_portal.py")], env=env,
                                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                              stderr=subprocess.DEVNULL, text=True)
                self.runs += 1
            p = self.p
            late = threading.Timer(limit, p.kill)
            late.daemon = True
            late.start()
            try:
                p.stdin.write(json.dumps(dict(k, op=op)) + "\n")
                p.stdin.flush()
                line = p.stdout.readline()
            except (OSError, ValueError):
                line = ""
            finally:
                late.cancel()
            if not line:
                p.kill()
                if self.p is p:
                    self.p = None
                raise RuntimeError("the desktop helper stopped")
        a = json.loads(line)
        if not a.pop("ok"):
            raise RuntimeError(a["error"])
        return a

    def close(self):
        p, self.p = self.p, None
        if p is not None:
            p.kill()


class Asking(RuntimeError):
    pass


class PortalPixels:

    name = "portal"
    capture_why = input_why = note = ""

    def __init__(self, helper, shooter, token=None):
        self.h = helper
        self.shooter = shooter
        self.token = token or (lambda v=None: "")
        self._ready_in = 0
        self.origin, self.scale = (0, 0), 1.0

    @property
    def ready(self):
        return bool(self._ready_in) and self.h.p is not None and self.h.runs == self._ready_in

    def can_input(self):
        return True

    def can_capture(self):
        return self.ready or bool(self.token()) or self.shooter.can_capture()

    def size(self):
        return None

    def ensure(self, wait=35):
        if self.ready:
            return
        a = self.h.ask("start", token=self.token() or "", wait=wait)
        if a["state"] == "asking":
            raise Asking("the system is asking the person for permission to use the pointer, the keyboard and the "
                         "screen, in a dialog of its own; it asks only this once. Try again when they have answered.")
        if a["state"] != "ready":
            raise RuntimeError(a["why"] or "the desktop did not give access")
        self._ready_in = self.h.runs
        if a["token"]:
            self.token(a["token"])

    def _compose(self, parts):
        from PIL import Image
        ims = []
        for p in parts:
            with open(p["path"], "rb") as f:
                ims.append(Image.frombuffer("RGB", (p["w"], p["h"]), f.read(), "raw", "RGB", p["stride"], 1))
            os.unlink(p["path"])
        self.origin = (min(p["x"] for p in parts), min(p["y"] for p in parts))
        self.scale = max(p["w"] / max(1, p["lw"]) for p in parts)
        if len(ims) == 1:
            return ims[0].copy()
        s, (x0, y0) = self.scale, self.origin
        W = max(p["x"] + p["lw"] for p in parts) - x0
        H = max(p["y"] + p["lh"] for p in parts) - y0
        out = Image.new("RGB", (int(W * s), int(H * s)))
        for p, im in zip(parts, ims):
            out.paste(im.resize((int(p["lw"] * s), int(p["lh"] * s))), (int((p["x"] - x0) * s), int((p["y"] - y0) * s)))
        return out

    def capture(self):
        if not self.ready:
            if not self.token():
                return self.shooter.capture()
            self.ensure()
        with tempfile.TemporaryDirectory(prefix="hands-") as d:
            return self._compose(self.h.ask("frame", path=os.path.join(d, "f"))["parts"])

    def series(self, n, every):
        self.ensure()
        with tempfile.TemporaryDirectory(prefix="hands-") as d:
            return [(f["t"], self._compose(f["parts"])) for f in self.h.ask("frames", n=n, every=every, dir=d)["frames"]]

    def _p(self, x, y):
        return x / self.scale + self.origin[0], y / self.scale + self.origin[1]

    def on_screen(self, rect):
        x, y, w, h = rect
        s = self.scale
        return [int((x - self.origin[0]) * s), int((y - self.origin[1]) * s), int(w * s), int(h * s)]

    def move(self, x, y):
        self.ensure()
        x, y = self._p(x, y)
        self.h.ask("move", x=x, y=y)
        return True

    def click(self, x, y, button="left", double=False, hold=0):
        self.ensure()
        x, y = self._p(x, y)
        self.h.ask("click", x=x, y=y, button=button, times=2 if double else 1, hold=hold)
        return True

    def drag(self, x, y, x2, y2, button="left"):
        self.ensure()
        (x, y), (x2, y2) = self._p(x, y), self._p(x2, y2)
        self.h.ask("drag", x=x, y=y, x2=x2, y2=y2, button=button)
        return True

    def scroll(self, x, y, dy, dx=0):
        self.ensure()
        if x is not None:
            x, y = self._p(x, y)
        self.h.ask("scroll", x=x, y=y, dy=dy, dx=dx)
        return True

    def type_text(self, text):
        self.ensure()
        self.h.ask("text", text=text)
        return True

    def key(self, combo, hold=0):
        from hoplita_desktop import _KEYSYMS, _MODIFIERS
        mods, main = [], []
        for k in [k.strip() for k in combo.split("+") if k.strip()] or ["+"]:
            low = k.lower()
            if low in _KEYSYMS:
                s = _KEYSYMS[low]
            elif len(k) == 1:
                s = ord(low) if ord(low) < 0x100 else 0x01000000 + ord(low)
            else:
                raise ValueError(f"unknown key '{k}'")
            (mods if low in _MODIFIERS else main).append(s)
        self.ensure()
        self.h.ask("key", mods=mods if main else [], main=main or mods, hold=hold)
        return True


def make_readable():
    try:
        from gi.repository import Gio, GLib
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties", "Set",
                      GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", True))),
                      None, Gio.DBusCallFlags.NONE, 2000, None)
        return True
    except Exception:
        return False
