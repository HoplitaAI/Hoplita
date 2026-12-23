import sys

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
        from PyQt6.QtCore import QTimer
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


def take(key, text, name):
    if key is None:
        return
    key.release()
    if text and text.lower() != "off":
        why = key.register(text)
        if why:
            print(f"[KEY] {name} = {text} could not be taken: {why}", file=sys.stderr)


def make(pressed):
    return MacKey(pressed) if sys.platform == "darwin" else None
