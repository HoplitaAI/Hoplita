import ctypes
import os
import sys

_SYS_CREATE_RULESET, _SYS_ADD_RULE, _SYS_RESTRICT_SELF = 444, 445, 446
_CREATE_RULESET_VERSION = 1
_RULE_PATH_BENEATH, _RULE_NET_PORT = 1, 2
_PR_SET_NO_NEW_PRIVS = 38

_FS_WRITE_FILE = 1 << 1
_FS_REMOVE_DIR = 1 << 4
_FS_REMOVE_FILE = 1 << 5
_FS_MAKE_CHAR = 1 << 6
_FS_MAKE_DIR = 1 << 7
_FS_MAKE_REG = 1 << 8
_FS_MAKE_SOCK = 1 << 9
_FS_MAKE_FIFO = 1 << 10
_FS_MAKE_BLOCK = 1 << 11
_FS_MAKE_SYM = 1 << 12
_FS_REFER = 1 << 13
_FS_TRUNCATE = 1 << 14
_NET_BIND_TCP = 1 << 0
_NET_CONNECT_TCP = 1 << 1

_ALWAYS = ("/tmp", "/var/tmp", "/dev/null", "/dev/zero", "/dev/full", "/dev/tty",
           "/dev/pts", "/dev/shm", "~/.cache", "~/.local", "~/.npm", "~/.cargo",
           "~/go", "~/.m2", "~/.gradle")


class _RulesetAttr(ctypes.Structure):
    _fields_ = [("handled_access_fs", ctypes.c_uint64),
                ("handled_access_net", ctypes.c_uint64)]


class _PathBeneath(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


_libc = None


def _syscall():
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(None, use_errno=True)
    return _libc.syscall


def abi():
    if not sys.platform.startswith("linux"):
        return 0
    try:
        sc = _syscall()
        sc.restype = ctypes.c_long
        v = sc(ctypes.c_long(_SYS_CREATE_RULESET), None, ctypes.c_size_t(0),
               ctypes.c_uint32(_CREATE_RULESET_VERSION))
        return int(v) if v > 0 else 0
    except Exception:
        return 0


def state():
    v = abi()
    if v:
        return {"ok": True, "net": v >= 4, "abi": v,
                "why": "" if v >= 4 else
                "this kernel's Landlock cannot close the network (kernel 6.7+ can)"}
    if sys.platform.startswith("linux"):
        return {"ok": False, "net": False, "abi": 0,
                "why": "this kernel has no Landlock enabled"}
    return {"ok": False, "net": False, "abi": 0,
            "why": "commands are fenced on Linux only; not on this system yet"}


def write_paths(fence):
    import tempfile
    out = []
    for p in list((fence or {}).get("write") or []) + list(_ALWAYS) + [tempfile.gettempdir()]:
        p = os.path.abspath(os.path.expanduser(str(p or "").strip()))
        if p and os.path.exists(p) and p not in out:
            out.append(p)
    return out


def seal(fence):
    v = abi()
    if not v:
        raise OSError(state()["why"])
    sc = _syscall()
    sc.restype = ctypes.c_long
    fs = (_FS_WRITE_FILE | _FS_REMOVE_DIR | _FS_REMOVE_FILE | _FS_MAKE_CHAR
          | _FS_MAKE_DIR | _FS_MAKE_REG | _FS_MAKE_SOCK | _FS_MAKE_FIFO
          | _FS_MAKE_BLOCK | _FS_MAKE_SYM)
    if v >= 2:
        fs |= _FS_REFER
    if v >= 3:
        fs |= _FS_TRUNCATE
    close_net = v >= 4 and not (fence or {}).get("net", True)
    attr = _RulesetAttr(fs, (_NET_BIND_TCP | _NET_CONNECT_TCP) if close_net else 0)
    size = ctypes.sizeof(_RulesetAttr) if v >= 4 else 8
    rfd = sc(ctypes.c_long(_SYS_CREATE_RULESET), ctypes.byref(attr), ctypes.c_size_t(size),
             ctypes.c_uint32(0))
    if rfd < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset failed")
    try:
        for p in write_paths(fence):
            fd = os.open(p, os.O_PATH | os.O_CLOEXEC)
            try:
                allowed = fs if os.path.isdir(p) else (fs & (_FS_WRITE_FILE | _FS_TRUNCATE))
                rule = _PathBeneath(allowed, fd)
                if sc(ctypes.c_long(_SYS_ADD_RULE), ctypes.c_int(rfd),
                      ctypes.c_int(_RULE_PATH_BENEATH), ctypes.byref(rule),
                      ctypes.c_uint32(0)) < 0:
                    raise OSError(ctypes.get_errno(), f"landlock_add_rule failed for {p}")
            finally:
                os.close(fd)
        if _syscall_prctl(_PR_SET_NO_NEW_PRIVS, 1) != 0:
            raise OSError(ctypes.get_errno(), "prctl(NO_NEW_PRIVS) failed")
        if sc(ctypes.c_long(_SYS_RESTRICT_SELF), ctypes.c_int(rfd), ctypes.c_uint32(0)) < 0:
            raise OSError(ctypes.get_errno(), "landlock_restrict_self failed")
    finally:
        os.close(rfd)


def _syscall_prctl(option, arg):
    libc = ctypes.CDLL(None, use_errno=True)
    return libc.prctl(ctypes.c_int(option), ctypes.c_ulong(arg), ctypes.c_ulong(0),
                      ctypes.c_ulong(0), ctypes.c_ulong(0))


def preexec(fence):
    def _fn():
        os.setsid()
        try:
            seal(fence)
        except Exception as e:
            os.write(2, f"HOPLITA fence: the command was not run: {e}\n".encode())
            os._exit(126)
    return _fn


def refusal(fence):
    if not fence:
        return ""
    st = state()
    if not st["ok"]:
        return ("This tab fences its commands and " + st["why"]
                + ": nothing was run. Lift the tab's fence to run commands unfenced.")
    return ""


def describe(fence):
    if not fence:
        return ""
    own = [os.path.abspath(os.path.expanduser(p)) for p in (fence.get("write") or [])]
    st = state()
    net = "network allowed" if fence.get("net", True) else (
        "no network" if st.get("net") else "network allowed (this kernel cannot close it)")
    return ("fenced: writes only in " + (", ".join(own) if own else "no folder of its own")
            + " plus temp folders and caches; " + net)
