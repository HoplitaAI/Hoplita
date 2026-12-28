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
           "~/go", "~/.m2", "~/.gradle", "~/Library/Caches")

SEATBELT = "/usr/bin/sandbox-exec"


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
    if sys.platform == "darwin":
        if os.access(SEATBELT, os.X_OK):
            return {"ok": True, "net": True, "abi": 0, "why": ""}
        return {"ok": False, "net": False, "abi": 0,
                "why": f"this Mac has no {SEATBELT}"}
    return {"ok": False, "net": False, "abi": 0,
            "why": "commands are fenced on Linux and macOS; not on this system yet"}


def write_paths(fence, tmp=None):
    import tempfile
    out = []
    own = [os.path.expanduser(str(p or "").strip()) for p in (fence or {}).get("write") or []]
    gits = [g for g in (git_dir_outside(p) for p in own if p and os.path.isdir(p)) if g] if os.name == "posix" else []
    for p in own + gits + list(_ALWAYS) + [tmp or tempfile.gettempdir()]:
        p = os.path.abspath(os.path.expanduser(str(p or "").strip()))
        if p and os.path.exists(p) and p not in out:
            out.append(p)
    return out


def with_project(fence, project):
    if not fence:
        return None
    fence = dict(fence, write=list(fence.get("write") or []))
    project = (project or "").strip()
    if project and os.path.isdir(project) and project not in fence["write"]:
        fence["write"].append(project)
    return fence


def with_folders(fence, folders):
    more = [p for p in folders or () if fence and p not in fence["write"]]
    return dict(fence, write=[*fence["write"], *more]) if more else fence


def git_dir_outside(folder):
    d = os.path.realpath(folder)
    while True:
        dot = os.path.join(d, ".git")
        if os.path.lexists(dot):
            break
        up = os.path.dirname(d)
        if up == d:
            return ""
        d = up
    try:
        if os.path.islink(dot):
            return ""
        if os.path.isdir(dot):
            git = dot
        else:
            with open(dot, encoding="utf-8") as fh:
                line = fh.readline().strip()
            if not line.startswith("gitdir:"):
                return ""
            own = os.path.realpath(os.path.join(d, line[7:].strip()))
            if os.path.basename(os.path.dirname(own)) == "worktrees":
                with open(os.path.join(own, "gitdir"), encoding="utf-8") as fh:
                    back = os.path.join(own, fh.readline().strip())
                if os.path.realpath(back) != dot:
                    return ""
                git = os.path.dirname(os.path.dirname(own))
            else:
                with open(os.path.join(own, "config"), encoding="utf-8") as fh:
                    back = [ln.split("=", 1)[1].strip() for ln in fh
                            if ln.split("=", 1)[0].strip() == "worktree" and "=" in ln]
                if not back or os.path.realpath(os.path.join(own, back[-1])) != d:
                    return ""
                git = own
        if not (os.path.isfile(os.path.join(git, "HEAD")) and os.path.isdir(os.path.join(git, "objects"))
                and os.path.isdir(os.path.join(git, "refs")) and os.stat(git).st_uid == os.geteuid()):
            return ""
    except (OSError, UnicodeDecodeError, AttributeError):
        return ""
    return "" if git.startswith(os.path.realpath(folder).rstrip("/") + "/") else git


def _sb(path):
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def seatbelt_profile(fence):
    paths = [os.path.realpath(p) for p in write_paths(fence)]
    out = []
    for p in paths:
        if p.startswith("/private/var/folders/") and os.path.basename(p) == "T":
            paths.append(os.path.join(os.path.dirname(p), "C"))
    for p in paths:
        rule = f"({'literal' if p.startswith('/dev/') else 'subpath'} {_sb(p)})"
        if rule not in out:
            out.append(rule)
    lines = ["(version 1)", "(allow default)", "(deny file-write*)",
             "(allow file-write* " + " ".join(out) + ")",
             '(allow file-write* (regex #"^/dev/(ttys[0-9]+|ptmx|fd/[0-9]+|dtracehelper)$"))',
             '(allow process-exec* (with no-sandbox) (literal "/bin/ps") (literal "/usr/bin/top"))',
             "(deny appleevent-send)", "(deny lsopen)", "(deny job-creation)"]
    if not (fence or {}).get("net", True):
        lines += ["(deny network-outbound (remote ip))",
                  "(deny network-bind (local ip))",
                  "(deny network-inbound (local ip))",
                  '(deny network-outbound (literal "/private/var/run/mDNSResponder"))']
    return "\n".join(lines)


def sealed_argv(fence, argv):
    return [SEATBELT, "-p", seatbelt_profile(fence)] + list(argv)


def shell_start(fence, command):
    if not fence:
        return command, dict({"shell": True},
                             **({"start_new_session": True} if os.name == "posix" else {}))
    if sys.platform == "darwin":
        return (sealed_argv(fence, ["/bin/sh", "-c", command]),
                {"start_new_session": True})
    return command, {"shell": True, "preexec_fn": preexec(fence)}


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
    own += [g for g in map(git_dir_outside, own) if g and g not in own]
    st = state()
    net = "network allowed" if fence.get("net", True) else (
        "no network" if st.get("net") else "network allowed (this kernel cannot close it)")
    return ("fenced: writes only in " + "".join(f"{p}, " for p in own)
            + "temp folders and caches; " + net)



_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_EVENTS_ONE = {"os.remove": 0, "os.rmdir": 0, "os.mkdir": 0, "shutil.rmtree": 0,
               "os.truncate": 0, "os.chmod": 0, "os.chown": 0, "os.utime": 0,
               "shutil.chown": 0}
_EVENTS_TWO = {"os.rename": (0, 1), "shutil.copyfile": (1,), "shutil.copytree": (1,),
               "shutil.move": (0, 1), "os.symlink": (1,), "os.link": (1,)}
_PATHS_CACHE = {}


class FenceRefused(PermissionError):
    pass


def _inside(path, allowed):
    if isinstance(path, int) or path is None:
        return True
    try:
        p = os.path.realpath(os.fsdecode(path))
    except Exception:
        return True
    return any(p == a or p.startswith(a.rstrip("/") + "/") for a in allowed)


def guard(fence_of, own=()):
    import tempfile
    import threading
    busy = threading.local()
    tmp = tempfile.gettempdir()

    def hook(event, args):
        if event == "open":
            mode = args[1] if len(args) > 1 else None
            flags = args[2] if len(args) > 2 else 0
            if not ((mode and any(c in str(mode) for c in "wax+"))
                    or (isinstance(flags, int) and flags & _WRITE_FLAGS)):
                return
            idx = (0,)
        elif event in _EVENTS_ONE:
            idx = (_EVENTS_ONE[event],)
        elif event in _EVENTS_TWO:
            idx = _EVENTS_TWO[event]
        else:
            return
        if getattr(busy, "on", False):
            return
        busy.on = True
        try:
            try:
                fence = fence_of()
            except Exception:
                fence = None
            if not fence:
                return
            key = (tuple(fence.get("write") or ()), tuple(own))
            allowed = _PATHS_CACHE.get(key)
            if allowed is None:
                allowed = [os.path.realpath(p) for p in write_paths(fence, tmp) + [
                    os.path.abspath(os.path.expanduser(o)) for o in own if o]]
                _PATHS_CACHE[key] = allowed
            for i in idx:
                if i < len(args) and not _inside(args[i], allowed):
                    raise FenceRefused(
                        f"{os.fsdecode(args[i])} is outside this tab's fence: its commands and "
                        f"tools write only in " + "".join(f"{p}, " for p in fence.get("write") or [])
                        + "the open project, temp folders and caches")
        finally:
            busy.on = False
    return hook
