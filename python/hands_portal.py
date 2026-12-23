import json
import os
import sys
import tempfile
import threading
import time

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib

BUS = "org.freedesktop.portal.Desktop"
PATH = "/org/freedesktop/portal/desktop"
RD = "org.freedesktop.portal.RemoteDesktop"
SC = "org.freedesktop.portal.ScreenCast"
BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}


def V(sig, v):
    return GLib.Variant(sig, v)


class Portal:
    def __init__(self):
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.me = self.bus.get_unique_name().lstrip(":").replace(".", "_")
        self.session = None
        self.streams = []
        self.sinks = {}
        self.last = {}
        self.pipe = None
        self.n = 0
        self.why = ""
        self.token = ""
        self.pressed = []

    def _ask(self, iface, method, sig, args, options, timeout=600):
        self.n += 1
        tok = f"hoplita{self.n}"
        options = dict(options, handle_token=V("s", tok))
        path = f"/org/freedesktop/portal/desktop/request/{self.me}/{tok}"
        got, done = {}, threading.Event()

        def _resp(_c, _s, _p, _i, _sig, params):
            got["code"], got["res"] = params.unpack()
            done.set()
        sub = self.bus.signal_subscribe(BUS, "org.freedesktop.portal.Request", "Response",
                                        path, None, Gio.DBusSignalFlags.NONE, _resp)
        try:
            self.bus.call_sync(BUS, PATH, iface, method,
                               V(sig, tuple(args) + (options,)), None,
                               Gio.DBusCallFlags.NONE, 30000, None)
            if not done.wait(timeout):
                raise RuntimeError("nobody answered the system's permission dialog")
        finally:
            self.bus.signal_unsubscribe(sub)
        if got["code"] != 0:
            raise PermissionError("the permission was refused in the system's dialog")
        return got["res"]

    def start(self, token=""):
        if self.session:
            return
        r = self._ask(RD, "CreateSession", "(a{sv})", (), {"session_handle_token": V("s", "hoplita")})
        s = r["session_handle"]
        opt = {"types": V("u", 3), "persist_mode": V("u", 2)}
        if token:
            opt["restore_token"] = V("s", token)
        self._ask(RD, "SelectDevices", "(oa{sv})", (s,), opt)
        self._ask(SC, "SelectSources", "(oa{sv})", (s,),
                  {"types": V("u", 1), "multiple": V("b", True), "cursor_mode": V("u", 1)})
        r = self._ask(RD, "Start", "(osa{sv})", (s, ""), {})
        if not int(r.get("devices", 0)) & 2:
            raise PermissionError("the pointer was not among what was allowed")
        self.token = r.get("restore_token", "") or ""
        self.streams = [{"node": n, "x": (p.get("position") or (0, 0))[0], "y": (p.get("position") or (0, 0))[1],
                         "w": (p.get("size") or (0, 0))[0], "h": (p.get("size") or (0, 0))[1]}
                        for n, p in r.get("streams", [])]
        if not self.streams:
            raise PermissionError("no screen was among what was allowed")
        self.session = s
        self._open_streams()

    def _open_streams(self):
        from gi.repository import Gst
        Gst.init(None)
        res, fds = self.bus.call_with_unix_fd_list_sync(
            BUS, PATH, SC, "OpenPipeWireRemote", V("(oa{sv})", (self.session, {})), None,
            Gio.DBusCallFlags.NONE, 10000, None, None)
        fd = fds.get(res.unpack()[0])
        self.pipes = []
        for st in self.streams:
            pipe = Gst.parse_launch(
                f"pipewiresrc fd={os.dup(fd)} path={st['node']} always-copy=true ! videoconvert ! "
                "video/x-raw,format=RGB ! appsink name=s max-buffers=1 drop=true sync=false emit-signals=true")
            sink = pipe.get_by_name("s")
            sink.connect("new-sample", self._sample, st["node"])
            pipe.set_state(Gst.State.PLAYING)
            self.pipes.append(pipe)

    def _sample(self, sink, node):
        from gi.repository import Gst
        smp = sink.emit("pull-sample")
        c = smp.get_caps().get_structure(0)
        w, h = c.get_value("width"), c.get_value("height")
        buf = smp.get_buffer()
        ok, m = buf.map(Gst.MapFlags.READ)
        if ok:
            self.last[node] = (w, h, bytes(m.data), time.time())
            buf.unmap(m)
        return Gst.FlowReturn.OK

    def frame(self, path, wait=3.0):
        end = time.time() + wait
        while len(self.last) < len(self.streams):
            if time.time() > end:
                raise RuntimeError("the screen sent no picture")
            time.sleep(0.02)
        parts = []
        for st in self.streams:
            w, h, data, at = self.last[st["node"]]
            p = f"{path}.{st['node']}"
            with open(p, "wb") as f:
                f.write(data)
            parts.append({"path": p, "w": w, "h": h, "stride": len(data) // h, "x": st["x"], "y": st["y"],
                          "lw": st["w"] or w, "lh": st["h"] or h, "at": at})
        return parts

    def _n(self, method, sig, *args):
        self.bus.call_sync(BUS, PATH, RD, method, V("(oa{sv}" + sig + ")", (self.session, {}) + args),
                           None, Gio.DBusCallFlags.NONE, 5000, None)

    def move(self, x, y):
        for st in self.streams:
            if st["x"] <= x < st["x"] + (st["w"] or 1 << 30) and st["y"] <= y < st["y"] + (st["h"] or 1 << 30):
                break
        else:
            st = self.streams[0]
        self._n("NotifyPointerMotionAbsolute", "udd", st["node"], float(x - st["x"]), float(y - st["y"]))

    def button(self, b, down):
        self._n("NotifyPointerButton", "iu", BUTTONS.get(b, BUTTONS["left"]), 1 if down else 0)

    def click(self, x, y, b="left", times=1, hold=0.0):
        self.move(x, y)
        time.sleep(0.06)
        for i in range(max(1, times)):
            self.button(b, True)
            time.sleep(max(0.05, hold))
            self.button(b, False)
            time.sleep(0.06)

    def drag(self, x, y, x2, y2, b="left"):
        self.move(x, y)
        time.sleep(0.08)
        self.button(b, True)
        for i in range(1, 21):
            self.move(x + (x2 - x) * i / 20, y + (y2 - y) * i / 20)
            time.sleep(0.015)
        time.sleep(0.08)
        self.button(b, False)

    def scroll(self, x, y, dy, dx=0):
        if x is not None:
            self.move(x, y)
            time.sleep(0.05)
        for axis, n in ((0, dy), (1, dx)):
            for _ in range(abs(int(n))):
                self._n("NotifyPointerAxisDiscrete", "ui", axis, 1 if n > 0 else -1)
                time.sleep(0.03)

    def sym(self, s, down):
        self._n("NotifyKeyboardKeysym", "iu", int(s), 1 if down else 0)

    def keys(self, mods, main, hold=0.0):
        for s in mods:
            self.sym(s, True)
        for s in main:
            self.sym(s, True)
            time.sleep(max(0.03, hold))
            self.sym(s, False)
        for s in reversed(mods):
            self.sym(s, False)

    def text(self, t):
        for ch in t:
            if ch == "\n":
                s = 0xff0d
            elif ch == "\t":
                s = 0xff09
            else:
                o = ord(ch)
                s = o if o < 0x100 else 0x01000000 + o
            self.sym(s, True)
            self.sym(s, False)
            time.sleep(0.008)


KWIN_JS = """
var want = %s, back = %s, out = [];
var ws = workspace.windowList ? workspace.windowList() : workspace.clientList();
if (back) for (var j = 0; workspace.desktops && j < workspace.desktops.length; j++)
  if (String(workspace.desktops[j].id) === back) workspace.currentDesktop = workspace.desktops[j];
for (var i = 0; i < ws.length; i++) {
  var w = ws[i];
  if (!w.normalWindow && !w.dialog) continue;
  var id = String(w.internalId);
  if (want && id === want) {
    if (w.minimized) w.minimized = false;
    if (!back && !w.onAllDesktops && w.desktops && w.desktops.length) workspace.currentDesktop = w.desktops[0];
    if (workspace.activeWindow !== undefined) workspace.activeWindow = w; else workspace.activeClient = w;
  }
  var g = w.frameGeometry, c = w.clientGeometry || g, d = [];
  for (var k = 0; w.desktops && k < w.desktops.length; k++) d.push(w.desktops[k].name);
  out.push({id: id, title: String(w.caption), app: String(w.resourceClass), pid: w.pid,
            minimized: w.minimized, active: w.active, desktop: w.onAllDesktops ? "" : d.join(", "),
            here: w.onAllDesktops || !w.desktops || w.desktops.indexOf(workspace.currentDesktop) >= 0,
            order: w.stackingOrder,
            frame: [g.x, g.y, g.width, g.height], inside: [c.x, c.y, c.width, c.height]});
}
callDBus("%s", "/hands", "net.hoplita.Hands", "Windows", JSON.stringify({windows: out,
  desk: workspace.currentDesktop && workspace.currentDesktop.id ? String(workspace.currentDesktop.id) : "", screen: [workspace.virtualScreenGeometry.x, workspace.virtualScreenGeometry.y,
  workspace.virtualScreenGeometry.width, workspace.virtualScreenGeometry.height]}));
"""
_XML = ("<node><interface name='net.hoplita.Hands'><method name='Windows'>"
        "<arg type='s' direction='in'/></method></interface></node>")


class WindowManager:

    def __init__(self, bus):
        self.bus = bus
        self.got = None
        self.ev = threading.Event()
        info = Gio.DBusNodeInfo.new_for_xml(_XML).interfaces[0]
        bus.register_object("/hands", info, self._call, None, None)

    def _call(self, _c, _s, _p, _i, _m, params, inv):
        self.got = params.unpack()[0]
        inv.return_value(None)
        self.ev.set()

    def run(self, want="", back=""):
        self.ev.clear()
        with tempfile.NamedTemporaryFile("w", suffix=".js", prefix="hands-", delete=False) as f:
            f.write(KWIN_JS % (json.dumps(want), json.dumps(back), self.bus.get_unique_name()))
        name = f"hoplita-hands-{os.getpid()}-{time.time_ns()}"

        def K(path, iface, method, args=None):
            return self.bus.call_sync("org.kde.KWin", path, iface, method, args, None,
                                      Gio.DBusCallFlags.NONE, 5000, None)
        try:
            n = K("/Scripting", "org.kde.kwin.Scripting", "loadScript", V("(ss)", (f.name, name))).unpack()[0]
            K(f"/Scripting/Script{n}", "org.kde.kwin.Script", "run")
            if not self.ev.wait(4):
                raise RuntimeError("the window manager did not answer")
            return json.loads(self.got)
        finally:
            try:
                K("/Scripting", "org.kde.kwin.Scripting", "unloadScript", V("(s)", (name,)))
            except GLib.Error:
                pass
            os.unlink(f.name)


def main():
    loop = GLib.MainLoop()
    threading.Thread(target=loop.run, daemon=True).start()
    p = Portal()
    wm = [None]
    starting = {}

    def start(token):
        try:
            p.start(token)
            starting["state"] = "ready"
        except Exception as e:
            starting["state"] = "failed"
            starting["why"] = str(e)

    def do(q):
        op = q["op"]
        if op == "start":
            if starting.get("state") in (None, "failed"):
                starting.update(state="asking", why="")
                threading.Thread(target=start, args=(q.get("token", ""),), daemon=True).start()
            end = time.time() + float(q.get("wait", 30))
            while starting["state"] == "asking" and time.time() < end:
                time.sleep(0.05)
            return {"state": starting["state"], "why": starting.get("why", ""), "token": p.token,
                    "streams": p.streams}
        if op == "windows":
            wm[0] = wm[0] or WindowManager(p.bus)
            return wm[0].run()
        if op == "activate":
            wm[0] = wm[0] or WindowManager(p.bus)
            return wm[0].run(q["id"], q.get("back", ""))
        if not p.session:
            raise RuntimeError("not started")
        if op == "frame":
            return {"parts": p.frame(q["path"])}
        if op == "frames":
            out, t0 = [], time.time()
            for i in range(int(q["n"])):
                due = t0 + i * float(q["every"])
                time.sleep(max(0, due - time.time()))
                out.append({"t": round(time.time() - t0, 3), "parts": p.frame(os.path.join(q["dir"], f"{i:03d}"))})
            return {"frames": out}
        if op == "move":
            p.move(q["x"], q["y"])
        elif op == "click":
            p.click(q["x"], q["y"], q.get("button", "left"), int(q.get("times", 1)), float(q.get("hold", 0)))
        elif op == "drag":
            p.drag(q["x"], q["y"], q["x2"], q["y2"], q.get("button", "left"))
        elif op == "scroll":
            p.scroll(q.get("x"), q.get("y"), q.get("dy", 0), q.get("dx", 0))
        elif op == "key":
            p.keys(q["mods"], q["main"], float(q.get("hold", 0)))
        elif op == "text":
            p.text(q["text"])
        else:
            raise ValueError("unknown op " + op)
        return {}

    for line in sys.stdin:
        try:
            q = json.loads(line)
            a = dict(do(q), ok=True)
        except Exception as e:
            a = {"ok": False, "error": str(e)}
        sys.stdout.write(json.dumps(a) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
