import sys

from PyQt6.QtWidgets import QMessageBox

TITLE = "hoplita_title"
_installed = False


def install(force=False):
    global _installed
    if _installed or not (force or sys.platform == "darwin"):
        return False
    _installed = True
    _set_title = QMessageBox.setWindowTitle

    def set_window_title(self, title):
        self.setProperty(TITLE, title)
        _set_title(self, title)

    QMessageBox.setWindowTitle = set_window_title
    return True


def deactivate_app():
    try:
        import ctypes
        import ctypes.util
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.sel_registerName.restype = ctypes.c_void_p
        send = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(
            ("objc_msgSend", objc))
        app = send(objc.objc_getClass(b"NSApplication"),
                   objc.sel_registerName(b"sharedApplication"))
        send(app, objc.sel_registerName(b"deactivate"))
    except Exception as e:
        print(f"[MAC] could not stop being the active app: {e}", file=sys.stderr)


def activate_app():
    try:
        import ctypes
        import ctypes.util
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.sel_registerName.restype = ctypes.c_void_p
        send = objc.objc_msgSend
        send.restype = ctypes.c_void_p
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        app = send(objc.objc_getClass(b"NSApplication"),
                   objc.sel_registerName(b"sharedApplication"))
        send.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool]
        send(app, objc.sel_registerName(b"activateIgnoringOtherApps:"), True)
    except Exception as e:
        print(f"[MAC] could not become the active app: {e}", file=sys.stderr)


def _objc():
    import ctypes
    import ctypes.util
    objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AppKit.framework/AppKit")
    objc.objc_getClass.restype = objc.sel_registerName.restype = ctypes.c_void_p

    def send(to, name, *args, types=(), gives=ctypes.c_void_p):
        fn = ctypes.CFUNCTYPE(gives, ctypes.c_void_p, ctypes.c_void_p, *types)(("objc_msgSend", objc))
        return fn(to, objc.sel_registerName(name.encode()), *args)
    return objc, send


def front_app():
    try:
        import ctypes
        objc, send = _objc()
        app = send(send(objc.objc_getClass(b"NSWorkspace"), "sharedWorkspace"), "frontmostApplication")
        name = send(app, "localizedName") if app else None
        text = send(name, "UTF8String", gives=ctypes.c_char_p) if name else None
        return (text or b"").decode("utf-8", "replace")
    except Exception as e:
        print(f"[MAC] the program in front: {e}", file=sys.stderr)
        return ""


def panel_in_front(widget, take_keys=True):
    try:
        import ctypes
        _lib, send = _objc()
        win = send(int(widget.winId()), "window")
        mask = send(win, "styleMask", gives=ctypes.c_ulong)
        send(win, "setStyleMask:", mask | (1 << 7), types=(ctypes.c_ulong,), gives=None)
        send(win, "orderFrontRegardless", gives=None)
        if take_keys:
            send(win, "makeFirstResponder:", int(widget.winId()), types=(ctypes.c_void_p,), gives=ctypes.c_bool)
            send(win, "makeKeyWindow", gives=None)
    except Exception as e:
        print(f"[MAC] the panel could not be made non-activating: {e}", file=sys.stderr)


def on_every_space(widget):
    import ctypes
    from PyQt6.QtCore import QEventLoop, Qt, QTimer
    from PyQt6.QtWidgets import QApplication
    lib, send = _objc()
    win = send(int(widget.winId()), "window")

    def where(spaces):
        send(win, "setCollectionBehavior:", spaces, types=(ctypes.c_ulong,), gives=None)
    everywhere, here = 1 | (1 << 4) | (1 << 8), (1 << 1) | (1 << 8)
    if not win:
        return
    where(everywhere)
    app = send(lib.objc_getClass(b"NSApplication"), "sharedApplication")
    ours = QApplication.activeWindow()
    if widget.isVisible() or (ours is not None and not ours.windowFlags() & Qt.WindowType.WindowStaysOnTopHint) \
            or send(app, "activationPolicy", gives=ctypes.c_long) != 0:
        return

    def icon(policy):
        send(app, "setActivationPolicy:", policy, types=(ctypes.c_long,), gives=ctypes.c_bool)
    icon(1)
    turn = QEventLoop()
    QTimer.singleShot(80, turn.quit)
    turn.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def there(tries=10, settled=False):
        seen = send(win, "isOnActiveSpace", gives=ctypes.c_bool)
        if not widget.isVisible() or not tries or (seen and settled):
            icon(0)
            return
        if seen:
            where(everywhere)
        else:
            send(win, "orderOut:", None, types=(ctypes.c_void_p,), gives=None)
            where(here)
            send(win, "orderFrontRegardless", gives=None)
        QTimer.singleShot(200, lambda: there(tries - 1, seen))
    QTimer.singleShot(200, there)


def has_keys(widget):
    try:
        import ctypes
        _lib, send = _objc()
        return bool(send(send(int(widget.winId()), "window"), "isKeyWindow", gives=ctypes.c_bool))
    except Exception:
        return True
