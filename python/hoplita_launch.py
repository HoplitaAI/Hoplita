#!/usr/bin/env python3
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))

LOG = os.path.join(HERE, "mcp.log" if sys.platform.startswith("linux")
                   else "hoplita-mcp.log")

_interp = sys.executable
_venv = os.path.join(HERE, "venv")
_own_py = os.path.join(_venv, *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))
if sys.platform != "darwin" and os.path.exists(_own_py) and os.path.realpath(sys.prefix) != os.path.realpath(_venv):
    _interp = _own_py
if os.name == "nt":
    _pyw = os.path.join(os.path.dirname(_interp), "pythonw.exe")
    if os.path.exists(_pyw):
        _interp = _pyw
_server_interp = _interp
if sys.platform == "darwin" and ".app/Contents/MacOS/" in sys.executable:
    _own = os.path.join(HERE, "venv", "bin", "HOPLITA")
    if os.path.exists(_own):
        _server_interp = _own


MCP_WAIT = 600


def mcp_url():
    import configparser
    sys.path.insert(0, HERE)
    try:
        import hoplita_paths
        cfg = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
        cfg.read(hoplita_paths.config_path(), encoding="utf-8-sig")
        return cfg.get("MCP", "url", fallback="http://127.0.0.1:9077").rstrip("/")
    except Exception:
        return "http://127.0.0.1:9077"


def mcp_answers(url=None):
    import urllib.request
    try:
        with urllib.request.urlopen((url or mcp_url()) + "/health", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def _spawn(script, *args, interp=None):
    env = {k: v for k, v in os.environ.items() if k != "__CFBundleIdentifier"}
    return subprocess.Popen([interp or _interp, os.path.join(HERE, script), *args], cwd=HERE, env=env)


def mcp_args(url):
    from urllib.parse import urlparse
    u = urlparse(url)
    if u.hostname in ("127.0.0.1", "localhost") and u.port:
        return ["--port", str(u.port)]
    return []


def main():
    asked = [a for a in sys.argv[1:] if a in ("--ask", "--board")]
    url = mcp_url()
    if not mcp_answers(url):
        os.environ.setdefault("HOPLITA_GUI_PROMPT", "1")
        os.environ.setdefault("HOPLITA_LOGFILE", LOG)
        mcp = _spawn("hoplita-mcp.py", *mcp_args(url), interp=_server_interp)
        deadline = time.time() + MCP_WAIT
        while mcp.poll() is None and time.time() < deadline and not mcp_answers(url):
            time.sleep(0.5)
    if sys.platform == "darwin":
        import runpy
        os.chdir(HERE)
        gui = os.path.join(HERE, "hoplita-gui.py")
        sys.argv[:] = [gui, *asked]
        runpy.run_path(gui, run_name="__main__")
        return
    _spawn("hoplita-gui.py", *asked)


if __name__ == "__main__":
    main()
