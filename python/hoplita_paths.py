
import os
import platform
import subprocess

IS_WINDOWS = platform.system() == "Windows"


def _module_dir():
    return os.path.dirname(os.path.abspath(__file__))


def _default_base():
    if IS_WINDOWS:
        appdata = os.getenv("APPDATA", "")
        if appdata:
            return os.path.join(appdata, "hoplita")
        return os.path.join(os.path.expanduser("~"), "hoplita")
    home = os.path.join(os.path.expanduser("~"), "hoplita")
    if not os.path.isdir(os.path.join(home, "lang")) and \
            os.path.isdir(os.path.join("/opt/hoplita", "lang")):
        return "/opt/hoplita"
    return home


def hoplita_base():
    env_home = os.getenv("HOPLITA_HOME")
    if env_home:
        return os.path.abspath(os.path.expanduser(env_home))

    here = _module_dir()
    if os.path.isdir(os.path.join(here, "lang")):
        return here
    parent = os.path.abspath(os.path.join(here, ".."))
    if os.path.isdir(os.path.join(parent, "lang")):
        return parent

    return _default_base()


def config_path():
    return os.path.join(hoplita_base(), "config.ini")


def lang_dir():
    return os.path.join(hoplita_base(), "lang")


def icon_path():
    return os.path.join(hoplita_base(), "hoplita.png")


def no_console():
    if platform.system() != "Windows":
        return {}
    flag = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return {"creationflags": flag} if flag else {}


def keep_running_on_errors(log="hoplita-gui.log", cap=1_000_000):
    import sys
    import threading
    import time
    import traceback
    path, last = os.path.join(hoplita_base(), log), {}

    def write(kind, value, tb):
        if issubclass(kind, KeyboardInterrupt):
            return sys.__excepthook__(kind, value, tb)
        text = "".join(traceback.format_exception(kind, value, tb))
        end = traceback.extract_tb(tb)[-1:]
        where = (kind.__name__, end[0].filename, end[0].lineno) if end else (kind.__name__,)
        now = time.time()
        if now - last.get(where, 0) < 60:
            return
        last[where] = now
        try:
            sys.stderr.write(text)
        except Exception:
            pass
        try:
            old = os.path.exists(path) and os.path.getsize(path) > cap
            with open(path, "w" if old else "a", encoding="utf-8") as f:
                f.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n{text}")
        except OSError:
            pass

    sys.excepthook = write
    threading.excepthook = lambda a: a.exc_type is not SystemExit and write(
        a.exc_type, a.exc_value, a.exc_traceback)


def take_the_shells_path():
    import sys
    if sys.platform != "darwin":
        return
    have = [d for d in os.environ.get("PATH", "").split(":") if d]
    if set(have) - {"/usr/bin", "/bin", "/usr/sbin", "/sbin", "/usr/local/bin"}:
        return
    mark = "__HOPLITA_PATH__"
    for flags, wait in (("-lic", 5), ("-lc", 3)):
        try:
            out = subprocess.run([os.environ.get("SHELL") or "/bin/zsh", flags, f"printf '{mark}%s{mark}' \"$PATH\""],
                                 stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                                 timeout=wait, start_new_session=True).stdout
        except Exception:
            continue
        got = out.split(mark)
        if len(got) >= 3 and "/" in got[1]:
            theirs = [d for d in got[1].split(":") if d.startswith("/")]
            os.environ["PATH"] = ":".join(dict.fromkeys(theirs + have))
            return


def command_text(data, cut=False):
    data = data or b""
    if cut:
        n = 0
        while n < 3 and n < len(data) and 0x80 <= data[n] < 0xC0:
            n += 1
        data = data[n:]
    if os.name != "nt":
        return data.decode("utf-8", "replace")
    out = []
    for line in data.replace(b"\r\n", b"\n").split(b"\n"):
        try:
            out.append(line.decode("utf-8"))
        except UnicodeDecodeError:
            out.append(line.decode("oem", "replace"))
    return "\n".join(out)
