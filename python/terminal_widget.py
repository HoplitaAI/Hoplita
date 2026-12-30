
import base64
import os
import re
import sys
import time
import uuid
import threading
import shutil
import urllib.request
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot, QUrl, QThread, QCoreApplication
from PyQt6.QtWebChannel import QWebChannel

try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    from PyQt6.QtWebEngineCore import QWebEnginePage
    QWEBENGINE_AVAILABLE = True
    _QWEBENGINE_ERROR = None
except Exception as _e:
    QWebEngineView = None
    QWebEnginePage = None
    QWEBENGINE_AVAILABLE = False
    _QWEBENGINE_ERROR = f"{type(_e).__name__}: {_e}"

IS_WINDOWS = sys.platform == "win32"
IS_LINUX_OR_MAC = sys.platform.startswith("linux") or sys.platform == "darwin"

ANSI_RE = re.compile(r'\x1B(?:\[[0-?]*[ -/]*[@-~]|[ -/]*[0-~])')
OSC_RE = re.compile(r'\x1B\][^\x07\x1B]*(?:\x07|\x1B\\)')
CURSOR_FWD_RE = re.compile(r'\x1B\[(\d*)C')



def _default_shell():
    override = os.environ.get("HOPLITA_SHELL")
    if override:
        return override
    if IS_WINDOWS:
        for c in ("cmd.exe", "pwsh.exe", "powershell.exe"):
            if shutil.which(c):
                return c
        return "cmd.exe"
    for c in ("/bin/bash", "/usr/bin/bash", "/bin/sh"):
        if os.path.exists(c):
            return c
    return os.environ.get("SHELL", "/bin/sh")


def _shell_args(shell_path):
    override = os.environ.get("HOPLITA_SHELL_ARGS")
    if override is not None:
        return override.split()
    base = os.path.basename(shell_path).lower()
    if "bash" in base:
        return ["--norc", "-i"]
    if "zsh" in base:
        return ["-f", "-i"]
    if base in ("cmd.exe", "cmd"):
        return ["/k", "chcp 65001 >nul"]
    if "pwsh" in base or "powershell" in base:
        return ["-NoLogo", "-NoProfile", "-NoExit", "-Command",
                "[Console]::InputEncoding=[Console]::OutputEncoding="
                "[Text.Encoding]::UTF8"]
    return ["-i"] if "sh" in base else []


def _shell_kind(shell_path):
    base = os.path.basename(shell_path).lower()
    if base in ("cmd.exe", "cmd"):
        return "cmd"
    if base in ("powershell.exe", "powershell", "pwsh.exe", "pwsh"):
        return "powershell"
    return "posix"



class PTYBackend:

    def __init__(self, shell_cmd, cols=100, rows=30, fence=None, cwd="", history=True):
        self.shell_cmd = shell_cmd
        self.history = history
        self.fence = fence or None
        self.cwd = cwd
        self.cols = cols
        self.rows = rows
        self.alive = False
        self._impl = None

    def where(self):
        try:
            return os.readlink(f"/proc/{self._impl[2]}/cwd")
        except (OSError, TypeError, IndexError):
            return ""

    def start(self, on_output):
        if self.fence:
            import hoplita_fence
            why = hoplita_fence.refusal(self.fence)
            if why:
                raise RuntimeError(why)
        if IS_LINUX_OR_MAC:
            self._start_unix(on_output)
        else:
            self._start_windows(on_output)
        self.alive = True

    def _start_unix(self, on_output):
        import pty
        import select as _select
        if isinstance(self.shell_cmd, list):
            shell = self.shell_cmd
        else:
            shell = [self.shell_cmd] + _shell_args(self.shell_cmd)
        try:
            pid, fd = pty.fork()
        except Exception as e:
            raise RuntimeError(f"pty.fork() failed: {e}")
        if pid == 0:
            if self.cwd:
                try:
                    os.chdir(self.cwd)
                except OSError:
                    pass
            env = os.environ.copy()
            env["TERM"] = "xterm-256color"
            env["COLORTERM"] = "truecolor"
            if not self.history:
                env["HISTFILE"] = ""
            if not env.get("LANG"):
                env["LANG"] = "en_US.UTF-8"
                if env.get("LC_CTYPE") in ("C.UTF-8", "C.utf8", "UTF-8"):
                    del env["LC_CTYPE"]
            env["PS1"] = ("%n@%m:%~%# " if os.path.basename(shell[0]) == "zsh"
                          else r"\u@\h:\w\$ ")
            env["BASH_SILENCE_DEPRECATION_WARNING"] = "1"
            for k in list(env.keys()):
                if k.startswith("HOPLITA_VAULT_PASSWORD"):
                    del env[k]
            if self.fence:
                try:
                    import hoplita_fence
                    if sys.platform == "darwin":
                        shell = hoplita_fence.sealed_argv(self.fence, shell)
                    else:
                        hoplita_fence.seal(self.fence)
                    os.write(1, ("HOPLITA: this terminal is fenced, "
                                 + hoplita_fence.describe(self.fence).removeprefix("fenced: ")
                                 + "\r\n").encode())
                except Exception as e:
                    os.write(1, f"HOPLITA: the fence could not be put on this terminal "
                                f"({e}); it does not start unfenced.\r\n".encode())
                    time.sleep(30)
                    os._exit(126)
            try:
                os.execvpe(shell[0], shell, env)
            except Exception:
                os._exit(127)
        self._impl = ("unix", fd, pid)
        self._set_size_unix(fd, self.cols, self.rows)

        def loop():
            time.sleep(0.3)
            try:
                wpid, status = os.waitpid(pid, os.WNOHANG)
                if wpid != 0:
                    code = os.WEXITSTATUS(status) if os.WIFEXITED(status) else -1
                    print(f"[PTY] ❌ Shell died on startup. "
                          f"pid={pid}, exit_code={code} "
                          f"(127 = exec failed; check that {shell[0]} exists)",
                          file=sys.stderr)
                    self.alive = False
                    return
            except ChildProcessError:
                pass
            while self.alive:
                try:
                    ready, _, _ = _select.select([fd], [], [], 0.1)
                    if not ready:
                        continue
                    data = os.read(fd, 8192)
                    if not data:
                        break
                except OSError:
                    break
                try:
                    on_output(data)
                except Exception as e:
                    print(f"[TERMINAL] on_output: {e}", file=sys.stderr)
            self.alive = False
        threading.Thread(target=loop, daemon=True, name="pty_read_unix").start()

    def _set_size_unix(self, fd, cols, rows):
        import fcntl, struct, termios
        try:
            winsize = struct.pack("HHHH", rows, cols, 0, 0)
            fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)
        except Exception:
            pass

    def _start_windows(self, on_output):
        try:
            import winpty
        except ImportError:
            raise RuntimeError(
                "The embedded terminal on Windows requires pywinpty.\n"
                "Install: pip install pywinpty\n"
                "Uses ConPTY (Win10+), supports real TUIs.")
        if isinstance(self.shell_cmd, list):
            argv = self.shell_cmd
        else:
            argv = [self.shell_cmd] + _shell_args(self.shell_cmd)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("HOPLITA_VAULT_PASSWORD")}
        try:
            proc = winpty.PtyProcess.spawn(argv, dimensions=(self.rows, self.cols),
                                           env=env)
        except Exception as e:
            raise RuntimeError(f"pywinpty could not launch '{argv[0]}': {e}")
        self._impl = ("windows", proc)
        self.alive = True

        def loop():
            while self.alive:
                try:
                    data = proc.read(4096)
                except EOFError:
                    break
                except Exception as e:
                    try:
                        on_output(f"\r\n[terminal: reading the console failed: "
                                  f"{type(e).__name__}: {e}]\r\n".encode())
                    except Exception:
                        pass
                    print(f"[TERMINAL] read: {type(e).__name__}: {e}", file=sys.stderr)
                    break
                if not data:
                    continue
                if isinstance(data, str):
                    data = data.encode("utf-8", errors="replace")
                try:
                    on_output(data)
                except Exception as e:
                    print(f"[TERMINAL] on_output: {e}", file=sys.stderr)
            self.alive = False
        threading.Thread(target=loop, daemon=True, name="pty_read_win").start()

    def write(self, data):
        if not self.alive or self._impl is None:
            return
        if isinstance(data, str):
            data = data.encode("utf-8", errors="replace")
        try:
            if self._impl[0] == "unix":
                os.write(self._impl[1], data)
            else:
                self._impl[1].write(data.decode("utf-8", errors="replace"))
        except Exception:
            pass

    def resize(self, cols, rows):
        self.cols, self.rows = cols, rows
        if self._impl is None:
            return
        try:
            if self._impl[0] == "unix":
                self._set_size_unix(self._impl[1], cols, rows)
            else:
                self._impl[1].setwinsize(rows, cols)
        except Exception:
            pass

    def kill(self):
        self.alive = False
        if self._impl is None:
            return
        try:
            if self._impl[0] == "unix":
                os.close(self._impl[1])
            else:
                self._impl[1].terminate(force=True)
        except Exception:
            pass



XTERM_VERSION = "5.3.0"
XTERM_FIT_VERSION = "0.10.0"
XTERM_WEBLINKS_VERSION = "0.11.0"

XTERM_ASSETS = {
    "xterm.css": f"https://cdn.jsdelivr.net/npm/xterm@{XTERM_VERSION}/css/xterm.min.css",
    "xterm.js": f"https://cdn.jsdelivr.net/npm/xterm@{XTERM_VERSION}/lib/xterm.min.js",
    "xterm-addon-fit.js": f"https://cdn.jsdelivr.net/npm/@xterm/addon-fit@{XTERM_FIT_VERSION}/lib/addon-fit.min.js",
    "xterm-addon-web-links.js": f"https://cdn.jsdelivr.net/npm/@xterm/addon-web-links@{XTERM_WEBLINKS_VERSION}/lib/addon-web-links.min.js",
}


def _cache_dir():
    if IS_WINDOWS:
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local")))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache")))
    cache = base / "hoplita" / "xterm"
    cache.mkdir(parents=True, exist_ok=True)
    return cache


def _ensure_assets():
    cache = _cache_dir()
    qwc = cache / "qwebchannel.js"
    if not qwc.exists() or qwc.stat().st_size == 0:
        from PyQt6.QtCore import QFile, QIODevice
        f = QFile(":/qtwebchannel/qwebchannel.js")
        if f.open(QIODevice.OpenModeFlag.ReadOnly):
            qwc.write_bytes(bytes(f.readAll()))
            f.close()
        else:
            raise RuntimeError(
                "qwebchannel.js not in Qt resources. Is PyQt6-WebEngine missing?")
    missing = [(fn, url, cache / fn) for fn, url in XTERM_ASSETS.items()
               if not (cache / fn).exists() or (cache / fn).stat().st_size == 0]
    if missing:
        print(f"[TERMINAL] Downloading xterm.js assets to {cache} "
              f"(first run)...", file=sys.stderr)
        for fname, url, target in missing:
            try:
                urllib.request.urlretrieve(url, target)
                print(f"[TERMINAL]   ✓ {fname} ({target.stat().st_size} bytes)",
                      file=sys.stderr)
            except Exception as e:
                raise RuntimeError(
                    f"Could not download {fname} from {url}: {e}\n"
                    f"Without internet, download manually to {cache} and restart.")
    return cache



TERMINAL_HTML = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8">
<link rel="stylesheet" href="xterm.css">
<style>
  html, body {
    margin:0; padding:0; height:100%; width:100%;
    background:#0b1214; overflow:hidden;
    font-family:Menlo,Consolas,"DejaVu Sans Mono",monospace;
    color: #d4d4d4;
  }
  #terminal { height:100vh; width:100vw; }
  .xterm { padding:6px; box-sizing:border-box; height:100%; }
  .xterm-viewport::-webkit-scrollbar { width:10px; }
  .xterm-viewport::-webkit-scrollbar-track { background:#0b1214; }
  .xterm-viewport::-webkit-scrollbar-thumb { background:#1d2f36; border-radius:4px; }
  .xterm-viewport::-webkit-scrollbar-thumb:hover { background:#2a4049; }
</style>
</head><body>
<div id="terminal"></div>
<script src="qwebchannel.js"></script>
<script src="xterm.js"></script>
<script src="xterm-addon-fit.js"></script>
<script src="xterm-addon-web-links.js"></script>
<script>
try {
  const term = new Terminal({
    cols: 100, rows: 30,
    cursorBlink: true, cursorStyle: 'block',
    fontFamily: 'Menlo,Consolas,"DejaVu Sans Mono",monospace',
    fontSize: 13, lineHeight: 1.1, scrollback: 5000,
    allowProposedApi: true, windowsMode: false,
    theme: {
      background:'#0b1214', foreground:'#e9efee',
      cursor:'#eecb88', cursorAccent:'#0b1214',
      selectionBackground:'#2a4049', selectionForeground:'#ffffff',
      black:'#000000', red:'#cd3131', green:'#0dbc79', yellow:'#e5e510',
      blue:'#2472c8', magenta:'#bc3fbc', cyan:'#11a8cd', white:'#e5e5e5',
      brightBlack:'#666666', brightRed:'#f14c4c',
      brightGreen:'#23d18b', brightYellow:'#f5f543',
      brightBlue:'#3b8eea', brightMagenta:'#d670d6',
      brightCyan:'#29b8db', brightWhite:'#ffffff'
    }
  });
  const fitAddon = new FitAddon.FitAddon();
  term.loadAddon(fitAddon);
  term.loadAddon(new WebLinksAddon.WebLinksAddon());
  term.open(document.getElementById('terminal'));
  window.hoplitaScreen = function() {
    const b = term.buffer.active, out = [];
    for (let i = 0; i < term.rows; i++) {
      const ln = b.getLine(b.baseY + i);
      out.push(ln ? ln.translateToString(true) : "");
    }
    return out.join("\n");
  };
  let drawn = 0;
  window.hoplitaDrawn = function() { return String(drawn); };
  window.hoplitaAlt = function() {
    return term.buffer.active.type === 'alternate' ? 'alt' : '';
  };
  window.hoplitaBuffer = function(n) {
    const b = term.buffer.active, out = [];
    for (let i = Math.max(0, b.length - n); i < b.length; i++) {
      const ln = b.getLine(i);
      if (!ln) continue;
      const s = ln.translateToString(true);
      if (ln.isWrapped && out.length) out[out.length - 1] += s; else out.push(s);
    }
    return out.join("\n");
  };
  window.hoplitaSize = function() { return term.cols + "x" + term.rows; };
  function realFit() {
    const d = fitAddon.proposeDimensions();
    if (!d || d.cols < 20 || d.rows < 4) return false;
    fitAddon.fit();
    return true;
  }
  try { realFit(); } catch(e) {}
  setTimeout(function() { try { realFit(); } catch(e) {} }, 500);

  new QWebChannel(qt.webChannelTransport, function(channel) {
    const bridge = channel.objects.bridge;
    if (!bridge) return;
    bridge.output.connect(function(data) {
      try { term.write(data, function() { drawn++; }); } catch(e) { drawn++; console.warn("term.write: " + e); }
    });
    term.onData(function(data) { bridge.input(data); });
    function reportSize() {
      try { realFit(); } catch(e) {}
      try { bridge.resize(term.cols, term.rows); } catch(e) {}
    }
    reportSize();
    new ResizeObserver(reportSize).observe(document.getElementById('terminal'));
    window.addEventListener('resize', reportSize);
    bridge.ready();
    term.focus();
  });
} catch(e) {
  console.error("Terminal init failed: " + e + " stack=" + (e.stack || 'no-stack'));
  document.body.innerHTML = '<div style="color:#cd3131;padding:20px;font-family:monospace;">' +
    '<h3>⚠ Terminal init failed</h3><pre>' + e + '</pre></div>';
}
</script>
</body></html>
"""



class TerminalBridge(QObject):
    output = pyqtSignal(str)

    def __init__(self, pty, parent=None):
        super().__init__(parent)
        self.pty = pty
        self._js_ready = False
        self.sent = 0
        self._buffer = []
        self._buffer_lock = threading.Lock()

    @pyqtSlot(str)
    def input(self, data):
        self.pty.write(data)

    @pyqtSlot(int, int)
    def resize(self, cols, rows):
        if cols > 0 and rows > 0:
            self.pty.resize(cols, rows)

    @pyqtSlot()
    def ready(self):
        with self._buffer_lock:
            self._js_ready = True
            for chunk in self._buffer:
                self.sent += 1
                self.output.emit(chunk)
            self._buffer.clear()

    def push_output(self, data):
        text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
        with self._buffer_lock:
            if self._js_ready:
                self.sent += 1
                self.output.emit(text)
            else:
                self._buffer.append(text)



def _win_foreground(shell_pid):
    if not shell_pid:
        return "?"
    try:
        import ctypes
        from ctypes import wintypes

        class PE(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t),
                        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]
        k32 = ctypes.windll.kernel32
        snap = k32.CreateToolhelp32Snapshot(0x2, 0)
        if snap in (0, -1, ctypes.c_void_p(-1).value):
            return "?"
        kids = []
        try:
            e = PE()
            e.dwSize = ctypes.sizeof(PE)
            ok = k32.Process32FirstW(snap, ctypes.byref(e))
            while ok:
                if e.th32ParentProcessID == shell_pid:
                    name = e.szExeFile.lower()
                    if name not in ("conhost.exe", "openconsole.exe"):
                        kids.append((e.th32ProcessID, name))
                ok = k32.Process32NextW(snap, ctypes.byref(e))
        finally:
            k32.CloseHandle(snap)
        if not kids:
            return ""
        name = kids[-1][1]
        return name[:-4] if name.endswith(".exe") else name
    except Exception:
        return "?"


KEY_AFTER_TEXT_S = 0.3
OUT_KEEP_CHARS = 400_000
ECHO_NEAR = 6

KEYS = {
    "enter": "\r", "tab": "\t", "esc": "\x1b", "escape": "\x1b",
    "backspace": "\x7f", "space": " ",
    "up": "\x1b[A", "down": "\x1b[B", "right": "\x1b[C", "left": "\x1b[D",
    "home": "\x1b[H", "end": "\x1b[F", "pageup": "\x1b[5~", "pagedown": "\x1b[6~",
    "delete": "\x1b[3~",
}


def key_bytes(name):
    raw = str(name if name is not None else "")
    if len(raw) == 1 and raw.isprintable():
        return raw
    k = raw.strip().lower().replace("+", "-").replace("_", "-")
    if k in KEYS:
        return KEYS[k]
    if k.startswith(("ctrl-", "c-")):
        ch = k.split("-", 1)[1]
        if len(ch) == 1 and "a" <= ch <= "z":
            return chr(ord(ch) - 96)
        if ch in ("[", "\\", "]"):
            return chr({"[": 27, "\\": 28, "]": 29}[ch])
    return None


_OTHER_MARK_RE = re.compile(r"__HOPLITA_(?:BEG|END)_[0-9a-f]{8}__")


class TerminalWidget(QWebEngineView if QWEBENGINE_AVAILABLE else object):

    _screen_req = pyqtSignal(object)

    def __init__(self, parent=None, shell=None, fence=None, cwd="", history=True):
        if not QWEBENGINE_AVAILABLE:
            raise RuntimeError(
                f"PyQt6-WebEngine could not be imported.\n\n"
                f"Actual error: {_QWEBENGINE_ERROR}\n\n"
                f"Common causes:\n"
                f"  1. Mismatch between PyQt6 and PyQt6-WebEngine. "
                f"Verify that ALL versions match:\n"
                f"     pip list | grep -i pyqt6\n"
                f"     (They must all share the same major.minor version, e.g. 6.10.x)\n"
                f"  2. If there is a mismatch, align them with:\n"
                f"     pip install --upgrade --force-reinstall PyQt6 PyQt6-WebEngine\n"
                f"  3. PyQt6-WebEngine not installed in this venv:\n"
                f"     pip install PyQt6-WebEngine")
        super().__init__(parent)

        class DebugPage(QWebEnginePage):
            def javaScriptConsoleMessage(self, level, message, line, source):
                try:
                    if hasattr(level, "name"):
                        lvl = level.name.replace("MessageLevel", "").upper()
                    else:
                        lvl = str(level)
                    if lvl in ("INFO", "LOG"):
                        return
                    src = (source or "").split("/")[-1] or "?"
                    print(f"[TERMINAL JS {lvl}] {src}:{line}  {message}",
                          file=sys.stderr)
                except Exception:
                    pass
        self.setPage(DebugPage(self))

        try:
            from PyQt6.QtWebEngineCore import QWebEngineProfile
            profile = self.page().profile()
            profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoCache)
            profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies)
        except Exception as _e:
            print(f"[TERMINAL] Could not disable cache: {_e}", file=sys.stderr)

        self.shell_cmd = shell or _default_shell()
        self.shell_kind = _shell_kind(self.shell_cmd)
        self.pty = PTYBackend(self.shell_cmd, cols=100, rows=30, fence=fence, cwd=cwd, history=history)
        self.bridge = TerminalBridge(self.pty)

        self._captures = []
        self._capture_lock = threading.Lock()

        self._out = {"log": "", "base": 0, "seq": 0, "at": time.time(),
                     "mark": 0, "typed": ""}
        self._out_cond = threading.Condition()

        def on_output(data):
            text = data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data
            with self._capture_lock:
                for cap in self._captures:
                    cap["buffer"] += text
            self.bridge.push_output(data)
            with self._out_cond:
                o = self._out
                o["log"] += text
                over = len(o["log"]) - OUT_KEEP_CHARS
                if over > 0:
                    o["log"] = o["log"][over:]
                    o["base"] += over
                o["seq"] += 1
                o["at"] = time.time()
                self._out_cond.notify_all()

        try:
            self.pty.start(on_output)
        except RuntimeError as e:
            self._show_error(str(e))
            return

        self._screen_req.connect(self._screen_on_gui)

        self.channel = QWebChannel()
        self.channel.registerObject("bridge", self.bridge)
        self.page().setWebChannel(self.channel)

        try:
            cache_dir = _ensure_assets()
            html_path = cache_dir / "terminal.html"
            html_path.write_text(TERMINAL_HTML, encoding="utf-8")
            self.load(QUrl.fromLocalFile(str(html_path)))
            self._keep_drawing()
        except RuntimeError as e:
            print(f"[TERMINAL] ❌ _ensure_assets failed: {e}", file=sys.stderr)
            self._show_error(str(e))

    def hideEvent(self, ev):
        super().hideEvent(ev)
        self._keep_drawing()

    def _keep_drawing(self):
        try:
            self.page().setVisible(True)
        except RuntimeError:
            pass

    def _show_error(self, msg):
        esc = msg.replace("<", "&lt;").replace(">", "&gt;")
        self.setHtml(f"""<html><body style="background:#1e1e1e;color:#cd3131;
            font-family:monospace;padding:20px;font-size:14px;">
            <h3>⚠ Terminal unavailable</h3>
            <pre style="color:#d4d4d4;white-space:pre-wrap;">{esc}</pre>
            </body></html>""")

    @staticmethod
    def _as_one_line(command):
        if "\n" not in command.strip():
            return "eval '" + command.replace("'", "'\\''") + "'"
        blob = base64.b64encode(command.encode()).decode()
        return f'eval "$(printf %s {blob} | base64 -d)"'

    TTY_LINE_BYTES = 900

    def _wait_to_type(self, line, deadline):
        impl = getattr(self.pty, "_impl", None)
        if len(line.encode()) < self.TTY_LINE_BYTES or not impl or impl[0] != "unix":
            return
        import termios
        resting = None
        while time.time() < deadline and self.pty.alive:
            try:
                if not termios.tcgetattr(impl[1])[3] & termios.ICANON:
                    return
            except (OSError, termios.error):
                return
            if self.foreground() != "":
                resting = None
            elif resting is None:
                resting = time.time()
            elif time.time() - resting > 1:
                return
            time.sleep(0.05)

    def execute_for_llm(self, command, timeout=60):
        if not self.pty.alive:
            return {"exit_code": -1, "output": "Terminal closed"}
        if not command or not command.strip():
            return {"exit_code": -1, "output": "Empty command"}

        marker = f"__HOPLITA_END_{uuid.uuid4().hex[:8]}__"
        start = f"__HOPLITA_BEG_{uuid.uuid4().hex[:8]}__"

        if self.shell_kind in ("powershell", "cmd"):
            return self._execute_windows(command, start, marker, timeout)
        cap = {"buffer": ""}
        with self._capture_lock:
            self._captures.append(cap)
        sent = self._as_one_line(command)
        line = (f"printf '%s\\n' '{start}'; {sent}; "
                f"printf '%s_%s_%s\\n' '{marker}' \"$?\" '{marker}'\n")
        deadline = time.time() + timeout
        self._wait_to_type(line, deadline)
        self.mark_typed()
        self.pty.write(line)

        marker_pat = re.compile(rf"{re.escape(marker)}_(-?\d+)_{re.escape(marker)}")
        exit_code = -1
        while time.time() < deadline:
            time.sleep(0.1)
            alive = self.pty.alive
            with self._capture_lock:
                buf = cap["buffer"]
            m = marker_pat.search(buf)
            if m:
                exit_code = int(m.group(1))
                break
            if not alive:
                break

        with self._capture_lock:
            buf = cap["buffer"]
            self._captures = [c for c in self._captures if c is not cap]

        clean = ANSI_RE.sub('', OSC_RE.sub('', buf))
        raw = clean.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        try:
            i = len(raw) - 1 - raw[::-1].index(start)
        except ValueError:
            i = -1
        lines = raw[i + 1:]
        out = []
        for ln in lines:
            m = marker_pat.search(ln)
            if m:
                if m.start():
                    out.append(ln[:m.start()])
                break
            if marker in ln or _OTHER_MARK_RE.search(ln):
                continue
            out.append(ln)
        clean = "\n".join(out).strip()
        if len(clean) > 5000:
            clean = clean[:5000] + "\n...[truncated to 5000 chars]"
        out = {"exit_code": exit_code, "output": clean}
        if self.pty.fence:
            import hoplita_fence
            out["fence"] = hoplita_fence.describe(self.pty.fence)
        return out

    def foreground(self):
        impl = getattr(self.pty, "_impl", None)
        if impl and impl[0] == "windows":
            return _win_foreground(getattr(impl[1], "pid", 0))
        if not impl or impl[0] != "unix":
            return "?"
        _, fd, pid = impl
        try:
            pg = os.tcgetpgrp(fd)
        except OSError:
            return "?"
        if pg == pid:
            return ""
        try:
            with open(f"/proc/{pg}/comm", encoding="utf-8") as f:
                return f.read().strip() or "?"
        except OSError:
            pass
        try:
            import subprocess
            out = subprocess.run(["ps", "-o", "comm=", "-p", str(pg)],
                                 capture_output=True, text=True, timeout=3).stdout
            return os.path.basename(out.strip()) or "?"
        except Exception:
            return "?"

    def at_prompt(self):
        if self.foreground() != "":
            return False
        impl = getattr(self.pty, "_impl", None)
        cmd = self.shell_cmd[0] if isinstance(self.shell_cmd, list) else self.shell_cmd
        if not impl or impl[0] != "unix" or os.path.basename(cmd) not in ("bash", "zsh", "fish"):
            return True
        import termios
        try:
            return not termios.tcgetattr(impl[1])[3] & termios.ICANON
        except (OSError, termios.error):
            return True

    def _screen_on_gui(self, box):
        def done(v):
            box["text"] = v if isinstance(v, str) else ""
            box["ev"].set()
        try:
            self.page().runJavaScript(box.get("js") or
                                      "window.hoplitaScreen ? window.hoplitaScreen() : ''", done)
        except Exception:
            box["ev"].set()

    SCROLLBACK = 5000

    def read_buffer(self, lines=3000, timeout=5.0):
        return self.read_screen(timeout, js=f"window.hoplitaBuffer ? "
                                            f"window.hoplitaBuffer({int(lines)}) : ''")

    def read_screen(self, timeout=5.0, js=None):
        box = {"ev": threading.Event(), "text": "", "js": js}
        app = QCoreApplication.instance()
        if app is not None and QThread.currentThread() is app.thread():
            self._screen_on_gui(box)
            end = time.time() + timeout
            while not box["ev"].is_set() and time.time() < end:
                app.processEvents()
                time.sleep(0.01)
        else:
            self._screen_req.emit(box)
            box["ev"].wait(timeout)
        return box["text"].rstrip("\n ").rstrip()

    def mark_typed(self, text=""):
        with self._out_cond:
            o = self._out
            o["mark"] = o["base"] + len(o["log"])
            o["typed"] = str(text or "")

    def output_state(self):
        with self._out_cond:
            return self._out["seq"], self._out["at"]

    def wait_output(self, seq, timeout):
        with self._out_cond:
            return self._out_cond.wait_for(lambda: self._out["seq"] != seq,
                                           max(0.0, timeout))

    def output_offset(self):
        with self._out_cond:
            return self._out["base"] + len(self._out["log"])

    def _clean_from(self, offset):
        with self._out_cond:
            o = self._out
            raw = o["log"][max(0, offset - o["base"]):]
        raw = ANSI_RE.sub('', OSC_RE.sub('', raw))
        return re.sub(r'[\x00-\x1f\x7f]', ' ', raw)

    def typed_mark(self):
        with self._out_cond:
            return self._out["mark"]

    def has_printed_after(self, offset, text):
        with self._out_cond:
            o = self._out
            raw = o["log"][max(0, offset - o["base"]):]
            typed = o["typed"] if o["mark"] >= offset else ""
        raw = CURSOR_FWD_RE.sub(lambda m: " " * min(200, int(m.group(1) or 1)), raw)
        return self._answered(ANSI_RE.sub('', OSC_RE.sub('', raw)), typed, text)

    def spoke_after(self, offset):
        return bool(self._clean_from(offset).strip())

    def spoke_since_typed(self):
        with self._out_cond:
            mark, typed = self._out["mark"], self._out["typed"]
        rest = self._clean_from(mark)
        for ln in typed.split("\n"):
            want = "".join(ln.split())
            if want:
                rest = re.sub(r"\s*".join(re.escape(c) for c in want), " ", rest)
        rest = "".join(rest.split())
        return bool(rest) and not "".join(typed.split()).startswith(rest)

    def has_printed(self, text):
        with self._out_cond:
            o = self._out
            raw = o["log"][max(0, o["mark"] - o["base"]):]
            typed = "" if o["mark"] < o["base"] else o["typed"]
        raw = CURSOR_FWD_RE.sub(lambda m: " " * min(200, int(m.group(1) or 1)), raw)
        return self._answered(ANSI_RE.sub('', OSC_RE.sub('', raw)), typed, text)

    def screen_shows(self, text):
        with self._out_cond:
            typed = self._out["typed"]
        shown = self.read_screen()
        if self._answered(shown, typed, text):
            return True
        squeeze = lambda v: re.sub(r"\s+", "", v or "")
        t2 = squeeze(text)
        return bool(t2) and t2 != text and self._answered(squeeze(shown), squeeze(typed), t2)

    @staticmethod
    def _answered(shown, typed, text):
        def near(s, i, j):
            return ("".join(s[max(0, i - 200):i].split())[-ECHO_NEAR:],
                    "".join(s[j:j + 200].split())[:ECHO_NEAR])
        mine, alone, k = [], 0, typed.find(text) if text else -1
        while k >= 0:
            pre, post = near(typed, k, k + len(text))
            if pre or post:
                mine.append((pre, post))
            else:
                alone += 1
            k = typed.find(text, k + len(text))
        k = shown.find(text) if text else -1
        while k >= 0:
            pre, post = near(shown, k, k + len(text))
            if any((p and pre.endswith(p)) or (q and post.startswith(q)) for p, q in mine):
                pass
            elif alone:
                alone -= 1
            else:
                return True
            k = shown.find(text, k + len(text))
        return False

    def drawn(self):
        sent = self.bridge.sent
        got = self.read_screen(js="window.hoplitaDrawn ? window.hoplitaDrawn() : 'none'")
        return got == "none" or (got.isdigit() and int(got) >= sent)

    def alt_screen(self):
        return self.read_screen(js="window.hoplitaAlt ? window.hoplitaAlt() : ''") == "alt"

    def type_text(self, text="", keys=(), enter=False):
        pressed = [(str(k), key_bytes(k)) for k in keys or ()]
        unknown = [k for k, b in pressed if b is None]
        if unknown:
            return unknown
        self.mark_typed(text)
        if text:
            self.pty.write(text)
            if keys or enter:
                time.sleep(KEY_AFTER_TEXT_S)
        for _, b in pressed:
            self.pty.write(b)
        if enter:
            self.pty.write("\r")
        return []

    def _execute_windows(self, command, start, marker, timeout):
        tmp = None
        multi = "\n" in command.strip()
        if self.shell_kind == "powershell":
            if multi:
                blob = base64.b64encode(command.encode("utf-8")).decode()
                command = ("iex ([Text.Encoding]::UTF8.GetString("
                           f"[Convert]::FromBase64String('{blob}')))")
            self.pty.write(f'Write-Host "{start}"; $global:LASTEXITCODE=0; {command}; '
                           f'$__hok=$?; $__hc=if($LASTEXITCODE){{$LASTEXITCODE}}'
                           f'elseif(-not $__hok){{1}}else{{0}}; '
                           f'Write-Host "{marker}_$($__hc)_{marker}"\r')
        else:
            if multi:
                import tempfile
                fd, tmp = tempfile.mkstemp(prefix="hoplita_", suffix=".cmd")
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write("@echo off\r\n" + command.replace("\r\n", "\n")
                            .replace("\n", "\r\n") + "\r\n")
                command = f'call "{tmp}"'
            self.pty.write(f"echo {start}& {command}& "
                           f"call echo {marker}_%^errorlevel%_{marker}\r")
        marker_pat = re.compile(rf"^{re.escape(marker)}_(-?\d+)_{re.escape(marker)}$")
        deadline = time.time() + timeout
        lines, end, exit_code = [], None, -1
        while time.time() < deadline:
            time.sleep(0.25)
            lines = self.read_buffer(4000).split("\n")
            end = next((i for i in range(len(lines) - 1, -1, -1)
                        if marker_pat.match(lines[i].strip())), None)
            if end is not None:
                exit_code = int(marker_pat.match(lines[end].strip()).group(1))
                break
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        stop = end if end is not None else len(lines)
        try:
            i = max(n for n in range(stop) if lines[n].strip() == start)
        except ValueError:
            i = -1
        out = [ln for ln in lines[i + 1:stop] if marker not in ln and start not in ln
               and not _OTHER_MARK_RE.search(ln)]
        clean = "\n".join(out).strip()
        if len(clean) > 5000:
            clean = clean[:5000] + "\n...[truncated to 5000 chars]"
        return {"exit_code": exit_code, "output": clean}

    def shutdown(self):
        if self.pty:
            self.pty.kill()


if __name__ == "__main__":
    from PyQt6.QtWidgets import QApplication, QMainWindow
    app = QApplication(sys.argv)
    win = QMainWindow()
    win.setWindowTitle("TerminalWidget v2 self-test")
    win.resize(900, 600)
    term = TerminalWidget()
    win.setCentralWidget(term)
    win.show()
    print(f"Shell: {term.shell_cmd} (kind: {term.shell_kind})")
    sys.exit(app.exec())
