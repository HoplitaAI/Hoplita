import contextlib
import ctypes
import os
import re as _re
import sys
import threading
from urllib.parse import unquote as _unquote

_SYS_CREATE_RULESET, _SYS_ADD_RULE, _SYS_RESTRICT_SELF = 444, 445, 446
_CREATE_RULESET_VERSION = 1
_RULE_PATH_BENEATH, _RULE_NET_PORT = 1, 2
_PR_SET_NO_NEW_PRIVS = 38

_FS_WRITE_FILE = 1 << 1
_FS_READ_FILE = 1 << 2
_FS_READ_DIR = 1 << 3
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

_NEEDED = ("~/.gitconfig", "~/.config/git", "~/.profile", "~/.bashrc", "~/.bash_profile", "~/.bash_logout",
           "~/.bash_aliases", "~/.inputrc", "~/.zshrc", "~/.zshenv", "~/.zprofile", "~/.zlogin",
           "~/.local/bin", "~/.local/lib", "~/.local/share/uv", "~/.local/share/pnpm", "~/.local/share/pipx",
           "~/.local/share/mise", "~/.npm", "~/.nvm", "~/.volta", "~/.bun", "~/.deno", "~/.cargo", "~/.rustup",
           "~/go", "~/.m2", "~/.gradle", "~/.sdkman", "~/.pyenv", "~/.rbenv", "~/.asdf", "~/miniconda3",
           "~/anaconda3", "~/Library/Python", "~/Library/pnpm")
_NEEDED_CACHES = ("go-build", "golangci-lint", "pip", "uv", "npm", "node", "node-gyp", "yarn", "pnpm", "ccache",
                  "sccache", "pre-commit", "mypy", "ruff", "typescript", "ms-playwright", "huggingface", "Homebrew")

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
        return {"ok": True, "net": v >= 4, "hide": True, "abi": v,
                "why": "" if v >= 4 else
                "this kernel's Landlock cannot close the network (kernel 6.7+ can)"}
    if sys.platform.startswith("linux"):
        return {"ok": False, "net": False, "abi": 0,
                "why": "this kernel has no Landlock enabled"}
    if sys.platform == "darwin":
        if os.access(SEATBELT, os.X_OK):
            return {"ok": True, "net": True, "hide": True, "abi": 0, "why": ""}
        return {"ok": False, "net": False, "abi": 0,
                "why": f"this Mac has no {SEATBELT}"}
    return {"ok": False, "net": False, "abi": 0,
            "why": "commands are fenced on Linux and macOS; not on this system yet"}


def hides(fence):
    own = [str(p or "").strip() for p in (fence or {}).get("hide") or []]
    own = [os.path.realpath(os.path.expanduser(p)) for p in own if p]
    if own:
        try:
            import server_key
            own.append(os.path.realpath(server_key.path()))
        except ImportError:
            pass
    return list(dict.fromkeys(own))


def _opens(fence):
    out = [p for p in (fence or {}).get("write") or [] if p]
    out += [g for g in map(git_dir_outside, map(os.path.expanduser, out)) if g] if os.name == "posix" else []
    out += _NEEDED
    out += [f"{base}/{c}" for base in ("~/.cache", "~/Library/Caches") for c in _NEEDED_CACHES]
    out += [sys.prefix, sys.base_prefix, os.path.dirname(os.path.abspath(__file__))]
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if os.path.isabs(d):
            up = os.path.dirname(d.rstrip("/"))
            out += [d, os.path.join(up, "lib"), os.path.join(up, "libexec")]
    home = os.path.realpath(os.path.expanduser("~"))
    shut = {*hides(fence), home, "/"}
    out = [os.path.realpath(os.path.expanduser(p)) for p in out]
    return list(dict.fromkeys(p for p in out if p not in shut and os.path.exists(p)))


def _rules(fence):
    hid = hides(fence)
    if not hid:
        return []
    return sorted([(p, True) for p in hid] + [(p, False) for p in _opens(fence) if p not in hid],
                  key=lambda r: len(r[0]))


def _under(path, top):
    return path == top or path.startswith(top.rstrip("/") + "/")


def _is_hidden(path, rules):
    got = False
    for p, hid in rules:
        if _under(path, p):
            got = hid
    return got


def hidden(fence, path, inside=False):
    rules = _rules(fence)
    if not rules or isinstance(path, int) or path is None:
        return False
    try:
        p = os.path.realpath(os.path.expanduser(os.fsdecode(path)))
    except (TypeError, ValueError, OSError):
        return False
    return _is_hidden(p, rules) or (inside and any(h and _under(q, p) for q, h in rules))


def named_hidden(fence, args, cwd=""):
    rules = _rules(fence)
    if not rules:
        return ""
    todo = [args]
    while todo:
        v = todo.pop()
        if isinstance(v, dict):
            todo += [x for k, x in v.items() if k != "command"]
        elif isinstance(v, (list, tuple)):
            todo += list(v)
        elif isinstance(v, str) and v:
            names = [_unquote(n) for n in _re.findall(r"file://(/[^\s\"'<>)]+)", v)]
            if len(v) < 4096 and "\n" not in v:
                if v.startswith(("/", "~")):
                    names.append(v)
                elif cwd and ("/" in v or v.startswith(".")) and os.path.exists(os.path.join(cwd, v)):
                    names.append(os.path.join(cwd, v))
            for n in names:
                if _is_hidden(os.path.realpath(os.path.expanduser(n)), rules):
                    return n
    return ""


def refused_read(fence, path):
    return (f"{path} is in a folder this tab's fence hides ({', '.join(fence.get('hide') or [])}): neither its "
            f"commands nor its tools read there. The person chose it; they change it in the tab's menu.")


def _read_roots(fence):
    rules, out = _rules(fence), []

    def walk(d):
        below = [(p, h) for p, h in rules if p != d and _under(p, d)]
        if _is_hidden(d, rules):
            tops = [p for p, h in below if not h]
            for p in tops:
                if not any(q != p and _under(p, q) for q in tops):
                    walk(p)
        elif not any(h for _p, h in below):
            out.append(d)
        else:
            try:
                kids = [e.path for e in os.scandir(d) if not e.is_symlink()]
            except OSError:
                return
            for k in kids:
                walk(k)
    walk("/")
    return out


def write_paths(fence, tmp=None):
    import tempfile
    out, rules = [], _rules(fence)
    own = [os.path.expanduser(str(p or "").strip()) for p in (fence or {}).get("write") or []]
    gits = [g for g in (git_dir_outside(p) for p in own if p and os.path.isdir(p)) if g] if os.name == "posix" else []
    always = list(_ALWAYS)
    if rules:
        always += [f"{base}/{c}" for base in ("~/.cache", "~/Library/Caches") for c in _NEEDED_CACHES]
    for p in own + gits + always + [tmp or tempfile.gettempdir()]:
        p = os.path.abspath(os.path.expanduser(str(p or "").strip()))
        if p and os.path.exists(p) and p not in out and not _is_hidden(os.path.realpath(p), rules):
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
    for p, hid in _rules(fence):
        lines.append(f"({'deny' if hid else 'allow'} file-read-data file-read-xattr (subpath {_sb(p)}))")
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
    read = (_FS_READ_FILE | _FS_READ_DIR) if hides(fence) else 0
    close_net = v >= 4 and not (fence or {}).get("net", True)
    attr = _RulesetAttr(fs | read, (_NET_BIND_TCP | _NET_CONNECT_TCP) if close_net else 0)
    size = ctypes.sizeof(_RulesetAttr) if v >= 4 else 8
    rfd = sc(ctypes.c_long(_SYS_CREATE_RULESET), ctypes.byref(attr), ctypes.c_size_t(size),
             ctypes.c_uint32(0))
    if rfd < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset failed")
    try:
        for p, may in [(p, fs) for p in write_paths(fence)] + [(p, read) for p in (_read_roots(fence) if read else ())]:
            try:
                fd = os.open(p, os.O_PATH | os.O_CLOEXEC)
            except OSError:
                if may == read:
                    continue
                raise
            try:
                allowed = may if os.path.isdir(p) else (may & (_FS_WRITE_FILE | _FS_TRUNCATE | _FS_READ_FILE))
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
    _fn.fenced = True
    return _fn



def _touches(fence, argv, cwd):
    rules = _rules(fence)
    own = [os.path.realpath(os.path.expanduser(p)) for p in fence.get("write") or []]
    for a in [cwd] + (list(argv) if isinstance(argv, (list, tuple)) else []):
        try:
            a = os.fsdecode(a) if a else ""
        except TypeError:
            continue
        if os.path.isabs(a) and _inside(a, own):
            return True
        for n in _re.findall(r"(?:^|[=:,\s'\"])(/[^\s'\",:]*)", a) if rules else ():
            p = os.path.realpath(n)
            if _is_hidden(p, rules) or any(h and _under(q, p) for q, h in rules if p != "/"):
                return True
    return False


def seal_children(fence_of):
    import subprocess
    start = subprocess.Popen.__init__

    def init(self, args, *a, **k):
        fence = None if getattr(_LIFTED, "on", False) else fence_of()
        if fence and not getattr(k.get("preexec_fn"), "fenced", False) and not (
                isinstance(args, (list, tuple)) and args and args[0] == SEATBELT) \
                and _touches(fence, args, k.get("cwd")):
            why = refusal(fence)
            if why:
                raise OSError(why)
            if sys.platform == "darwin":
                if k.pop("shell", False):
                    args = ["/bin/sh", "-c", args]
                args = sealed_argv(fence, [args] if isinstance(args, str) else args)
            else:
                k.pop("start_new_session", None)
                k["preexec_fn"] = preexec(fence)
        start(self, args, *a, **k)

    subprocess.Popen.__init__ = init


def run_argv(fence, command, shell="/bin/bash"):
    import json
    if fence.get("hide"):
        fence = dict(fence, hide=hides(fence))
    return [sys.executable, "-I", os.path.abspath(__file__), json.dumps(fence), shell, command]



def _marked(pid):
    with open(f"/proc/{pid}/status", encoding="ascii", errors="replace") as fh:
        return any(ln.startswith("NoNewPrivs:") and ln.split()[1] == "1" for ln in fh)


def _socket_of(peer_port, port):
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(name, encoding="ascii") as fh:
                next(fh)
                for ln in fh:
                    p = ln.split()
                    if int(p[1].rsplit(":", 1)[1], 16) == peer_port and int(p[2].rsplit(":", 1)[1], 16) == port:
                        return p[9]
        except (OSError, StopIteration, ValueError, IndexError):
            continue
    return ""


_ASKED = {}


def asked_from_inside(peer_port, port):
    try:
        if not sys.platform.startswith("linux") or _marked("self"):
            return False
        inode = _socket_of(peer_port, port)
        if not inode or inode == "0":
            return False
        if inode in _ASKED:
            return _ASKED[inode]
        link, got = f"socket:[{inode}]", False
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                if any(os.readlink(f"/proc/{pid}/fd/{fd}") == link for fd in os.listdir(f"/proc/{pid}/fd")) \
                        and _marked(pid):
                    got = True
                    break
            except OSError:
                continue
        if len(_ASKED) > 500:
            _ASKED.clear()
        _ASKED[inode] = got
        return got
    except OSError:
        return False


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
            + "temp folders and caches; "
            + (f"cannot read {', '.join(fence['hide'])}; " if fence.get("hide") else "") + net)



_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_EVENTS_ONE = {"os.remove": 0, "os.rmdir": 0, "os.mkdir": 0, "shutil.rmtree": 0,
               "os.truncate": 0, "os.chmod": 0, "os.chown": 0, "os.utime": 0,
               "shutil.chown": 0}
_EVENTS_TWO = {"os.rename": (0, 1), "shutil.copyfile": (1,), "shutil.copytree": (1,),
               "shutil.move": (0, 1), "os.symlink": (1,), "os.link": (1,)}
_EVENTS_READ = {"os.listdir": 0, "os.scandir": 0, "shutil.copyfile": 0, "shutil.copytree": 0, "shutil.move": 0,
                "os.link": 0}
_PATHS_CACHE = {}


class FenceRefused(PermissionError):
    pass


_LIFTED = threading.local()


@contextlib.contextmanager
def lifted():
    was, _LIFTED.on = getattr(_LIFTED, "on", False), True
    try:
        yield
    finally:
        _LIFTED.on = was


def writes_outside(fence, path):
    return bool(fence) and not _inside(path, [os.path.realpath(p) for p in write_paths(fence)])


def _inside(path, allowed):
    if isinstance(path, int) or path is None:
        return True
    try:
        p = os.path.realpath(os.fsdecode(path))
    except Exception:
        return True
    return any(p == a or p.startswith(a.rstrip("/") + "/") for a in allowed)


_PROGRAM = (".py", ".pth", ".so", ".sh", ".cmd", ".bat", ".ps1", ".ini")


def _state_of_ours(path, own):
    try:
        p = os.path.realpath(os.fsdecode(path))
    except Exception:
        return False
    return any(p.startswith(o.rstrip("/") + "/") and not p.lower().endswith(_PROGRAM)
               and p[len(o.rstrip("/")) + 1:].split("/")[0] not in ("venv", "lang", "python") for o in own)


def guard(fence_of, own=()):
    import tempfile
    busy = threading.local()
    own = [os.path.realpath(os.path.expanduser(o)) for o in own if o]
    tmp = tempfile.gettempdir()

    def reads(path):
        if getattr(busy, "on", False) or getattr(_LIFTED, "on", False):
            return
        busy.on = True
        try:
            try:
                fence = fence_of()
            except Exception:
                fence = None
            if not (fence and fence.get("hide")) or path is None or isinstance(path, int):
                return
            key = ("hide", *fence["hide"], "", *(fence.get("write") or ()))
            rules = _PATHS_CACHE.get(key)
            if rules is None:
                rules = _PATHS_CACHE[key] = _rules(fence)
            p = os.path.realpath(os.fsdecode(path))
            if _is_hidden(p, rules) and not any(_under(p, o) for o in own):
                raise FenceRefused(refused_read(fence, p))
        finally:
            busy.on = False

    def hook(event, args):
        if event in _EVENTS_READ:
            reads(args[_EVENTS_READ[event]] if args else None)
        if event == "open":
            mode = args[1] if len(args) > 1 else None
            flags = args[2] if len(args) > 2 else 0
            if not ((mode and any(c in str(mode) for c in "wax+"))
                    or (isinstance(flags, int) and flags & _WRITE_FLAGS)):
                return reads(args[0] if args else None)
            idx = (0,)
        elif event in _EVENTS_ONE:
            idx = (_EVENTS_ONE[event],)
        elif event in _EVENTS_TWO:
            idx = _EVENTS_TWO[event]
        else:
            return
        if getattr(busy, "on", False) or getattr(_LIFTED, "on", False):
            return
        busy.on = True
        try:
            try:
                fence = fence_of()
            except Exception:
                fence = None
            if not fence:
                return
            key = (*(fence.get("write") or ()), "", *(fence.get("hide") or ()))
            allowed = _PATHS_CACHE.get(key)
            if allowed is None:
                allowed = [os.path.realpath(p) for p in write_paths(fence, tmp)]
                _PATHS_CACHE[key] = allowed
            for i in idx:
                if i < len(args) and not _inside(args[i], allowed) and not _state_of_ours(args[i], own):
                    raise FenceRefused(
                        f"{os.fsdecode(args[i])} is outside this tab's fence: its commands and "
                        f"tools write only in " + "".join(f"{p}, " for p in fence.get("write") or [])
                        + "the open project, temp folders and caches")
        finally:
            busy.on = False
    return hook


if __name__ == "__main__":
    import json
    _fence, _shell, _command = json.loads(sys.argv[1]), sys.argv[2], sys.argv[3]
    for _k in [k for k in os.environ if k.startswith("GIT_CONFIG_")]:
        del os.environ[_k]
    _argv = [_shell, "-c", _command]
    if refusal(_fence):
        sys.exit(refusal(_fence))
    if sys.platform == "darwin":
        _argv = sealed_argv(_fence, _argv)
    else:
        try:
            seal(_fence)
        except Exception as _e:
            sys.exit(f"HOPLITA fence: the command was not run: {_e}")
    os.execv(_argv[0], _argv)
