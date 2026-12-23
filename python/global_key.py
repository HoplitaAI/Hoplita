import sys

from PyQt6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, QTimer, pyqtSlot

_MAC_CODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12,
    "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
    "9": 25, "7": 26, "8": 28, "0": 29, "o": 31, "u": 32, "i": 34, "p": 35, "l": 37, "j": 38, "k": 40,
    "n": 45, "m": 46, "space": 49, "return": 36, "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96,
    "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111}
_MAC_MODS = {"cmd": 0x100, "shift": 0x200, "alt": 0x800, "ctrl": 0x1000}
_ALIAS = {"option": "alt", "opt": "alt", "control": "ctrl", "command": "cmd", "super": "cmd",
          "meta": "cmd", "win": "cmd", "enter": "return"}
_SIGNS = {"ctrl": "⌃", "alt": "⌥", "shift": "⇧", "cmd": "⌘"}


def parse(text):
    parts = [_ALIAS.get(p, p) for p in (x.strip().lower() for x in str(text or "").split("+")) if p]
    mods = tuple(m for m in ("ctrl", "alt", "shift", "cmd") if m in parts)
    keys = [p for p in parts if p not in _MAC_MODS]
    if len(keys) != 1 or keys[0] not in _MAC_CODES or not set(mods) - {"shift"}:
        return None
    return mods, keys[0]


def words(text):
    got = parse(text)
    if not got:
        return ""
    mods, key = got
    key = key.upper() if len(key) < 3 else key.capitalize()
    if sys.platform == "darwin":
        return "".join(_SIGNS[m] for m in mods) + key
    return "+".join([{"cmd": "Meta"}.get(m, m.capitalize()) for m in mods] + [key])


class MacKey:

    _handler = None
    _made = {}

    def __init__(self, pressed):
        self.pressed = pressed
        self._ref = None
        self._id = len(MacKey._made) + 1
        MacKey._made[self._id] = self

    def register(self, text):
        self.release()
        got = parse(text)
        if not got:
            return "not a key"
        import ctypes as C
        lib = C.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")

        class _Id(C.Structure):
            _fields_ = [("signature", C.c_uint32), ("id", C.c_uint32)]

        class _Type(C.Structure):
            _fields_ = [("cls", C.c_uint32), ("kind", C.c_uint32)]
        lib.GetApplicationEventTarget.restype = C.c_void_p
        target = lib.GetApplicationEventTarget()
        if MacKey._handler is None:
            kind = C.CFUNCTYPE(C.c_int32, C.c_void_p, C.c_void_p, C.c_void_p)

            def which(_next, event, _data):
                got = _Id()
                lib.GetEventParameter.argtypes = [C.c_void_p, C.c_uint32, C.c_uint32, C.c_void_p, C.c_ulong,
                                                  C.c_void_p, C.c_void_p]
                lib.GetEventParameter(event, int.from_bytes(b"----", "big"), int.from_bytes(b"hkid", "big"), None,
                                      C.sizeof(got), None, C.byref(got))
                return MacKey._fire(got.id)
            call = kind(which)
            lib.InstallEventHandler.argtypes = [C.c_void_p, kind, C.c_uint32, C.c_void_p, C.c_void_p, C.c_void_p]
            err = lib.InstallEventHandler(target, call, 1,
                                          C.byref(_Type(int.from_bytes(b"keyb", "big"), 5)), None, None)
            if err:
                return f"error {err}"
            MacKey._handler = call
        lib.RegisterEventHotKey.argtypes = [C.c_uint32, C.c_uint32, _Id, C.c_void_p, C.c_uint32, C.c_void_p]
        ref = C.c_void_p()
        mods = sum(_MAC_MODS[m] for m in got[0])
        err = lib.RegisterEventHotKey(_MAC_CODES[got[1]], mods, _Id(int.from_bytes(b"HOPL", "big"), self._id),
                                      target, 0, C.byref(ref))
        if err:
            return f"error {err}"
        self._ref = (lib, ref)
        return ""

    @staticmethod
    def _fire(which):
        key = MacKey._made.get(which)
        if key is not None:
            QTimer.singleShot(0, key.pressed)
        return 0

    def release(self):
        if self._ref:
            lib, ref = self._ref
            lib.UnregisterEventHotKey.argtypes = [type(ref)]
            lib.UnregisterEventHotKey(ref)
            self._ref = None


class WinKey(QAbstractNativeEventFilter):

    HOTKEY, ONCE = 0x0312, 0x4000
    MODS = {"alt": 1, "ctrl": 2, "shift": 4, "cmd": 8}
    _next = 1

    def __init__(self, pressed):
        super().__init__()
        self.pressed, self._on = pressed, False
        self._id, WinKey._next = WinKey._next, WinKey._next + 1

    @staticmethod
    def code(key):
        if key[0] == "f" and key[1:].isdigit():
            return 0x6F + int(key[1:])
        return {"space": 0x20, "return": 0x0D}.get(key) or ord(key.upper())

    def register(self, text):
        self.release()
        got = parse(text)
        if not got:
            return "not a key"
        import ctypes
        user = ctypes.WinDLL("user32", use_last_error=True)
        if not user.RegisterHotKey(None, self._id, self.ONCE | sum(self.MODS[m] for m in got[0]), self.code(got[1])):
            return f"error {ctypes.get_last_error()}"
        self._on = True
        QCoreApplication.instance().installNativeEventFilter(self)
        return ""

    def nativeEventFilter(self, _kind, message):
        from ctypes import wintypes
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == self.HOTKEY and msg.wParam == self._id:
            QTimer.singleShot(0, self.pressed)
            return True, 0
        return False, 0

    def release(self):
        if self._on:
            import ctypes
            self._on = False
            ctypes.windll.user32.UnregisterHotKey(None, self._id)
            QCoreApplication.instance().removeNativeEventFilter(self)


class PlasmaKey(QObject):

    SERVICE, ROOT = "org.kde.kglobalaccel", "/kglobalaccel"
    PRESENT, OURS = 2, 4

    def __init__(self, pressed, name, title):
        super().__init__()
        self.pressed, self.real = pressed, ""
        self.ident = ["hoplita", name, "HOPLITA", title]
        self._heard = False

    @classmethod
    def here(cls):
        try:
            from PyQt6.QtDBus import QDBusConnection
            from PyQt6.QtGui import QGuiApplication
            if not QGuiApplication.platformName().lower().startswith(("wayland", "xcb")):
                return False
            there = QDBusConnection.sessionBus().interface()
            return there is not None and bool(there.isServiceRegistered(cls.SERVICE).value())
        except Exception:
            return False

    def _call(self, method, *args, path="", face="org.kde.KGlobalAccel"):
        from PyQt6.QtDBus import QDBusConnection, QDBusMessage
        m = QDBusMessage.createMethodCall(self.SERVICE, path or self.ROOT, face, method)
        m.setArguments(list(args))
        got = QDBusConnection.sessionBus().call(m, timeout=3000)
        if got.type() == QDBusMessage.MessageType.ErrorMessage:
            raise RuntimeError(got.errorMessage())
        return got.arguments()

    @staticmethod
    def _typed(value, kind):
        from PyQt6.QtCore import QMetaType
        from PyQt6.QtDBus import QDBusArgument
        out = QDBusArgument()
        if kind == "ints":
            out.beginArray(QMetaType(QMetaType.Type.Int.value))
            for v in value:
                out.add(v, QMetaType.Type.Int.value)
            out.endArray()
        else:
            out.add(value, {"words": QMetaType.Type.QStringList, "uint": QMetaType.Type.UInt}[kind].value)
        return out

    def register(self, text):
        if not parse(text):
            return "not a key"
        from PyQt6.QtCore import QSettings
        from PyQt6.QtDBus import QDBusConnection
        from PyQt6.QtGui import QKeySequence
        words_ = "+".join({"cmd": "Meta"}.get(p, p) for p in (*parse(text)[0], parse(text)[1]))
        code = QKeySequence(words_)[0].toCombined()
        kept, spot = QSettings("hoplita", "hoplita"), f"key/{self.ident[1]}"
        flags = self.PRESENT | (0 if kept.value(spot) == text else self.OURS)
        try:
            who = self._typed(self.ident, "words")
            self._call("doRegister", who)
            got = self._call("setShortcut", who, self._typed([code], "ints"), self._typed(flags, "uint"))
            real = [k for k in (got[0] if got else []) or [] if k]
            if not real:
                return "another program has it, or it was cleared in the system's settings"
            path = self._call("getComponent", self.ident[0])[0]
            path = path.path() if hasattr(path, "path") else str(path)
            if not self._heard:
                self._heard = QDBusConnection.sessionBus().connect(
                    self.SERVICE, path, "org.kde.kglobalaccel.Component", "globalShortcutPressed", self._on)
        except Exception as e:
            return str(e)
        kept.setValue(spot, text)
        self.real = QKeySequence(int(real[0])).toString()
        return "" if self._heard else "its presses cannot be heard"

    @pyqtSlot(str, str, "qlonglong")
    def _on(self, _component, action, _at):
        if action == self.ident[1]:
            QTimer.singleShot(0, self.pressed)

    def release(self):
        if self.real:
            self.real = ""
            try:
                self._call("setInactive", self._typed(self.ident, "words"))
            except Exception as e:
                print(f"[KEY] {e}", file=sys.stderr)


def take(key, text, name):
    if key is None:
        return
    key.release()
    if text and text.lower() != "off":
        why = key.register(text)
        if why:
            print(f"[KEY] {name} = {text} could not be taken: {why}", file=sys.stderr)


def make(pressed, name, title):
    if sys.platform == "darwin":
        return MacKey(pressed)
    if sys.platform == "win32":
        return WinKey(pressed)
    return PlasmaKey(pressed, name, title) if sys.platform.startswith("linux") and PlasmaKey.here() else None
