import os
import sys
import tempfile

TITLE = "HOPLITA"

_JS = """
var pid = %d, title = "%s";
function pin(w) { if (w && w.pid === pid && String(w.caption) === title && !w.onAllDesktops) w.onAllDesktops = true; }
function meet(w) {
  if (!w || w.pid !== pid) return;
  pin(w);
  if (w.captionChanged) w.captionChanged.connect(function () { pin(w); });
}
var ws = workspace.windowList ? workspace.windowList() : workspace.clientList();
for (var i = 0; i < ws.length; i++) meet(ws[i]);
(workspace.windowAdded || workspace.clientAdded).connect(meet);
"""
_told = {"done": False}


def _kwin(path, face, method, *args):
    from PyQt6.QtDBus import QDBusConnection, QDBusMessage
    m = QDBusMessage.createMethodCall("org.kde.KWin", path, face, method)
    m.setArguments(list(args))
    got = QDBusConnection.sessionBus().call(m, timeout=3000)
    if got.type() == QDBusMessage.MessageType.ErrorMessage:
        raise RuntimeError(got.errorMessage())
    return got.arguments()


def _tell_kwin():
    from PyQt6.QtDBus import QDBusConnection
    from PyQt6.QtWidgets import QApplication
    bus = QDBusConnection.sessionBus().interface()
    if bus is None or not bus.isServiceRegistered("org.kde.KWin").value():
        return
    name = f"hoplita-signs-{os.getpid()}"
    fd, path = tempfile.mkstemp(suffix=".js", prefix="hoplita-signs-")
    with os.fdopen(fd, "w") as f:
        f.write(_JS % (os.getpid(), TITLE))
    n = _kwin("/Scripting", "org.kde.kwin.Scripting", "loadScript", path, name)[0]
    _kwin(f"/Scripting/Script{n}", "org.kde.kwin.Script", "run")

    def gone():
        try:
            _kwin("/Scripting", "org.kde.kwin.Scripting", "unloadScript", name)
        except Exception:
            pass
        try:
            os.unlink(path)
        except OSError:
            pass
    QApplication.instance().aboutToQuit.connect(gone)


def keep(widget):
    try:
        if sys.platform == "darwin":
            import mac_dialogs
            mac_dialogs.on_every_space(widget)
            return
        from PyQt6.QtGui import QGuiApplication
        if _told["done"] or not QGuiApplication.platformName().lower().startswith(("wayland", "xcb")):
            return
        _told["done"] = True
        _tell_kwin()
    except Exception as e:
        print(f"[WINDOW] kept on one desktop only: {e}", file=sys.stderr)
