import asyncio
import glob
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time

import hoplita_fence

SDK_PACKAGE = "claude-agent-sdk"

TOOL_DOORS = {
    "Bash": "run_command", "BashOutput": "run_command", "KillShell": "run_command",
    "KillBash": "run_command",
    "Edit": "code_apply_patch", "MultiEdit": "code_apply_patch",
    "Write": "code_write_file", "NotebookEdit": "code_write_file",
    "Read": "read_file", "Glob": "list_dir", "Grep": "code_search", "LS": "list_dir",
    "WebFetch": "scrape_url", "WebSearch": "search_web",
}

MCP_SERVER = "hoplita"
MCP_PREFIX = f"mcp__{MCP_SERVER}__"

_STATUS = {"pending": "pending", "in_progress": "doing", "completed": "done"}

MODEL_ALIASES = ("opus", "sonnet", "haiku")
TARGET = "claude"


def plan_target(target):
    t = str(target or "").strip()
    if t == TARGET:
        return True, ""
    if t.startswith(TARGET + ":"):
        return True, t.split(":", 1)[1].strip()
    return False, ""


def ready():
    st = status()
    return bool(st["sdk"] and (st["signed_in"] or st["signed_in"] is None or st["api_key"]))


def sdk_available():
    return importlib.util.find_spec("claude_agent_sdk") is not None


def cli_path():
    p = shutil.which("claude")
    if p and os.path.splitext(p)[1].lower() in (".cmd", ".bat"):
        return None
    return p


def _no_console():
    try:
        import hoplita_paths
        return hoplita_paths.no_console()
    except Exception:
        return {}


def runnable_cli():
    p = cli_path()
    if p:
        return p
    spec = importlib.util.find_spec("claude_agent_sdk")
    if spec is None or not spec.origin:
        return ""
    b = os.path.join(os.path.dirname(spec.origin), "_bundled",
                     "claude.exe" if sys.platform == "win32" else "claude")
    return b if os.path.isfile(b) else ""


_AUTH_CACHE = {"t": 0.0, "v": None}
AUTH_CACHE_S = 30


def auth_status(timeout=20, fresh=False):
    if not fresh and time.time() - _AUTH_CACHE["t"] < AUTH_CACHE_S:
        return _AUTH_CACHE["v"]
    v = _auth_status_now(timeout)
    _AUTH_CACHE.update(t=time.time(), v=v)
    return v


def _auth_status_now(timeout):
    cli = runnable_cli()
    if not cli:
        return None
    try:
        r = subprocess.run([cli, "auth", "status", "--json"], capture_output=True,
                           text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           **_no_console())
        d = json.loads(r.stdout or "{}")
    except Exception:
        return None
    if not isinstance(d, dict) or "loggedIn" not in d:
        return None
    return {"logged_in": bool(d.get("loggedIn")), "method": str(d.get("authMethod") or ""),
            "email": str(d.get("email") or "")}


def status(fresh=False):
    out = {"sdk": sdk_available(), "cli": cli_path() or "",
           "api_key": bool(os.environ.get("ANTHROPIC_API_KEY")),
           "signed_in": False, "sdk_version": "", "account": ""}
    a = auth_status(fresh=fresh) if out["sdk"] or out["cli"] else None
    if a is not None:
        out["signed_in"] = a["logged_in"]
        out["account"] = a["email"]
    else:
        home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
        out["signed_in"] = (None if sys.platform == "darwin"
                            else os.path.isfile(os.path.join(home, ".credentials.json")))
    if out["sdk"]:
        try:
            import claude_agent_sdk as _s
            out["sdk_version"] = getattr(_s, "__version__", "")
        except Exception:
            out["sdk"] = False
    return out


def install(timeout=900):
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", SDK_PACKAGE],
                           capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, **_no_console())
    except Exception as e:
        return {"ok": False, "output": str(e)}
    importlib.invalidate_caches()
    return {"ok": r.returncode == 0 and sdk_available(),
            "output": ((r.stdout or "") + (r.stderr or ""))[-1500:]}



_LOGIN = {"proc": None, "out": "", "url": ""}


def _comes_back_here(url):
    from urllib.parse import parse_qs, urlparse, unquote
    redir = unquote((parse_qs(urlparse(url).query).get("redirect_uri") or [""])[0])
    host = urlparse(redir).hostname or ""
    return host in ("localhost", "127.0.0.1", "::1")


def _login_reader(proc):
    import re
    url_re = re.compile(r"https://\S+")
    for line in iter(proc.stdout.readline, ""):
        _LOGIN["out"] = (_LOGIN["out"] + line)[-4000:]
        m = url_re.search(line)
        if m and not _LOGIN["url"] and not _comes_back_here(m.group(0)):
            _LOGIN["url"] = m.group(0)


def _no_browser():
    if os.name != "nt":
        return shutil.which("true") or "/bin/true"
    import tempfile
    path = os.path.join(tempfile.gettempdir(), "hoplita_no_browser.cmd")
    if not os.path.isfile(path):
        with open(path, "w", encoding="ascii") as f:
            f.write("@exit /b 0\r\n")
    return path


def login_start(console=False, wait=20):
    import threading
    cli = runnable_cli()
    if not cli:
        return {"ok": False, "error": "no Claude Code to sign in: the SDK is not installed"}
    login_cancel()
    env = dict(os.environ)
    env["BROWSER"] = _no_browser()
    try:
        proc = subprocess.Popen([cli, "auth", "login", "--console" if console else "--claudeai"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, bufsize=1,
                                env=env, **_no_console())
    except Exception as e:
        return {"ok": False, "error": str(e)}
    _LOGIN.update(proc=proc, out="", url="")
    threading.Thread(target=_login_reader, args=(proc,), daemon=True).start()
    t0 = time.time()
    while time.time() - t0 < wait and not _LOGIN["url"] and proc.poll() is None:
        time.sleep(0.1)
    if not _LOGIN["url"]:
        out = _LOGIN["out"].strip()
        login_cancel()
        return {"ok": False, "error": out[-600:] or "claude auth login printed no address"}
    return {"ok": True, "url": _LOGIN["url"]}


def login_code(code):
    proc = _LOGIN["proc"]
    code = str(code or "").strip()
    if proc is None or proc.poll() is not None:
        return {"ok": False, "error": "no sign-in is waiting for a code"}
    if not code or any(c.isspace() for c in code):
        return {"ok": False, "error": "that is not a sign-in code"}
    try:
        proc.stdin.write(code + "\n")
        proc.stdin.flush()
    except Exception as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True}


def login_state():
    proc = _LOGIN["proc"]
    waiting = proc is not None and proc.poll() is None
    out = {"waiting": waiting, "done": proc is not None and not waiting,
           "output": _LOGIN["out"][-600:], "signed_in": False, "account": ""}
    if not waiting:
        a = auth_status(fresh=True)
        if a is not None:
            out["signed_in"] = a["logged_in"]
            out["account"] = a["email"]
    return out


def login_cancel():
    proc = _LOGIN["proc"]
    if proc is not None and proc.poll() is None:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass
    _LOGIN.update(proc=None)
    return {"ok": True}


def _windowless_spawn():
    flags = _no_console().get("creationflags")
    if not flags:
        return
    try:
        from claude_agent_sdk._internal.transport import subprocess_cli as sc
    except Exception:
        return
    if getattr(sc, "_hoplita_windowless", False):
        return
    real = sc.anyio

    class _Anyio:
        def __getattr__(self, name):
            return getattr(real, name)

        async def open_process(self, *a, **k):
            k["creationflags"] = k.get("creationflags", 0) | flags
            return await real.open_process(*a, **k)

    sc.anyio = _Anyio()
    sc._hoplita_windowless = True

def has_session(sid):
    if not re.fullmatch(r"[\w-]{8,}", str(sid or "")):
        return False
    root = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return bool(glob.glob(os.path.join(glob.escape(root), "projects", "*", f"{sid}.jsonl")))


def _preview(v, n=300):
    if isinstance(v, str):
        s = v
    else:
        try:
            s = json.dumps(v, ensure_ascii=False)
        except Exception:
            s = str(v)
    return s if len(s) <= n else s[:n] + "…"


def _result_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(c.get("text", "")) if isinstance(c, dict) else str(c)
                         for c in content)
    return "" if content is None else str(content)


def _mcp_server(S, tools):
    def wrap(name, desc, schema, run):
        @S.tool(name, desc, schema)
        async def _call(args):
            try:
                text = run(args or {})
            except Exception as e:
                return {"content": [{"type": "text", "text": f"{name} failed: {e}"}],
                        "is_error": True}
            return {"content": [{"type": "text", "text": str(text)}]}
        return _call
    return S.create_sdk_mcp_server(MCP_SERVER, tools=[wrap(*t) for t in tools])


def _fenced(fence, name, args, cwd):
    if name.startswith("mcp__"):
        return "", None
    if args.get("isolation") == "worktree" or name == "EnterWorktree":
        return "This tab is fenced: a worktree made here would be outside its folders. Work in the project's folder.", None
    if isinstance(args.get("command"), str):
        shell = shutil.which("bash") or "/bin/sh"
        return "", dict(args, command=shlex.join(hoplita_fence.run_argv(fence, args["command"], shell)))
    if name in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        path = os.path.join(cwd or os.path.expanduser("~"), os.path.expanduser(
            str(args.get("file_path") or args.get("notebook_path") or "")))
        if hoplita_fence.writes_outside(fence, path):
            return f"{path} is outside this tab's fence. {hoplita_fence.describe(fence)}", None
    if name in ("Read", "NotebookRead", "Grep", "Glob", "LS"):
        top = cwd or os.path.expanduser("~")
        path = os.path.join(top, os.path.expanduser(str(
            args.get("file_path") or args.get("notebook_path") or args.get("path") or "")))
        asked = [path] + ([os.path.join(path, p.split("*", 1)[0])] if (p := str(args.get("pattern") or ""))
                          and name == "Glob" else [])
        for p in asked:
            if hoplita_fence.hidden(fence, p, inside=name not in ("Read", "NotebookRead", "LS")):
                return hoplita_fence.refused_read(fence, p), None
    return "", None


def run_turn(prompt, emit, should_stop, cwd="", session_id="", door_blocked=None,
             system_append="", model="", tools=None, after_tool=None, fence_of=None, keep=True):
    if not sdk_available():
        return {"error": "the Claude Code SDK is not installed"}
    fence_of = fence_of or (lambda: None)
    if hoplita_fence.refusal(fence_of()):
        return {"error": hoplita_fence.refusal(fence_of())}
    import claude_agent_sdk as S
    _windowless_spawn()

    state = {"reply": "", "session_id": session_id or "", "cost": None,
             "tools": {}, "t0": {}, "n_tools": 0, "error": ""}

    def _shut(name):
        door = TOOL_DOORS.get(name) or (name[len(MCP_PREFIX):]
                                        if name.startswith(MCP_PREFIX) else None)
        if door and door_blocked is not None and door_blocked(door):
            return f"HOPLITA's firewall has {door} shut, which {name} opens."
        return ""

    async def pre_tool(inp, _tool_use_id, _ctx):
        why = _shut((inp or {}).get("tool_name", ""))
        if why:
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny",
                                           "permissionDecisionReason": why}}
        fence, args = fence_of(), (inp or {}).get("tool_input") or {}
        if fence:
            why, new = _fenced(fence, (inp or {}).get("tool_name", ""), args, (inp or {}).get("cwd") or cwd)
            if why:
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                               "permissionDecision": "deny",
                                               "permissionDecisionReason": why}}
            if new:
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                               "permissionDecision": "allow", "updatedInput": new}}
        return {}

    async def post_tool(inp, _tool_use_id, _ctx):
        inp = inp or {}
        try:
            more = after_tool(inp.get("tool_name", ""), inp.get("tool_input") or {})
        except Exception as e:
            print(f"[CLAUDE] after_tool: {e}", file=sys.stderr)
            more = ""
        if not more:
            return {}
        return {"hookSpecificOutput": {"hookEventName": inp.get("hook_event_name") or "PostToolUse",
                                       "additionalContext": more.strip()}}

    async def can_use(name, args, _ctx):
        why = _shut(name)
        if why:
            return S.PermissionResultDeny(message=why)
        return S.PermissionResultAllow()

    opts = dict(cwd=(cwd or os.path.expanduser("~")), can_use_tool=can_use,
                hooks={"PreToolUse": [S.HookMatcher(matcher=None, hooks=[pre_tool])]},
                permission_mode="default", client_app="hoplita")
    if fence_of():
        opts["setting_sources"] = ["user"]
        opts["env"] = {"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": os.devnull,
                       "GIT_CONFIG_KEY_1": "core.fsmonitor", "GIT_CONFIG_VALUE_1": "false"}
        try:
            with open(os.path.join(cwd or "", "CLAUDE.md"), encoding="utf-8", errors="replace") as fh:
                system_append = "\n\n".join(x for x in ("[CLAUDE.md of this project]\n" + fh.read(), system_append) if x)
        except OSError:
            pass
    if after_tool is not None:
        for _ev in ("PostToolUse", "PostToolUseFailure"):
            opts["hooks"][_ev] = [S.HookMatcher(matcher=None, hooks=[post_tool])]
    if session_id:
        opts["resume"] = session_id
    if not keep:
        opts["extra_args"] = {"no-session-persistence": None}
    if cli_path():
        opts["cli_path"] = cli_path()
    opts["system_prompt"] = {"type": "preset", "preset": "claude_code"}
    if system_append:
        opts["system_prompt"]["append"] = system_append
    if tools:
        opts["mcp_servers"] = {MCP_SERVER: _mcp_server(S, tools)}
    if model:
        opts["model"] = model

    def on_message(m):
        if isinstance(m, S.SystemMessage):
            if m.subtype == "compact_boundary":
                meta = (m.data or {}).get("compact_metadata") or {}
                emit({"event": "engine_compacted", "trigger": meta.get("trigger", ""),
                      "pre_tokens": meta.get("pre_tokens") or 0})
                return
            if m.subtype == "init":
                d = m.data or {}
                state["session_id"] = d.get("session_id") or state["session_id"]
                emit({"event": "llm_call", "model": d.get("model") or "Claude Code",
                      "n_messages": 0, "n_tools": len(d.get("tools") or []),
                      "payload_kb": 0, "engine": "claude_code"})
            return
        if isinstance(m, S.AssistantMessage):
            sub = bool(m.parent_tool_use_id)
            if getattr(m, "error", None) and not sub:
                state["error"] = " ".join(b.text for b in (m.content or [])
                                          if isinstance(b, S.TextBlock)).strip() \
                    or str(m.error)
                return
            for b in m.content or []:
                if isinstance(b, S.ThinkingBlock) and (b.thinking or "").strip():
                    emit({"event": "thought", "text": b.thinking})
                elif isinstance(b, S.TextBlock) and not sub:
                    state["reply"] = b.text
                elif isinstance(b, S.ToolUseBlock):
                    state["tools"][b.id] = b.name
                    state["t0"][b.id] = time.time()
                    state["n_tools"] += 1
                    if b.name == "TodoWrite" and not sub:
                        items = [{"id": i + 1, "goal": str(t.get("content", "")),
                                  "status": _STATUS.get(t.get("status"), "pending")}
                                 for i, t in enumerate((b.input or {}).get("todos") or [])]
                        emit({"event": "intent", "items": items})
                    emit({"event": "tool_call", "tool": b.name,
                          "args_preview": _preview(b.input, 240),
                          "args_whole": _preview(b.input, 20000),
                          "_args": b.input, "_call": b.id,
                          "subagent": m.parent_tool_use_id or ""})
            return
        if isinstance(m, S.UserMessage):
            for b in (m.content if isinstance(m.content, list) else []):
                if isinstance(b, S.ToolResultBlock):
                    name = state["tools"].get(b.tool_use_id, "?")
                    dur = time.time() - state["t0"].get(b.tool_use_id, time.time())
                    text = _result_text(b.content)
                    emit({"event": "tool_result", "tool": name, "delegated": False,
                          "duration_s": round(dur, 2), "_back": text, "_call": b.tool_use_id,
                          "result_preview": (json.dumps({"error": text[:300]}, ensure_ascii=False)
                                             if b.is_error else _preview(text, 300))})
            return
        if isinstance(m, S.ResultMessage):
            state["session_id"] = m.session_id or state["session_id"]
            state["cost"] = m.total_cost_usd
            if m.is_error:
                state["error"] = state["error"] or "; ".join(str(e) for e in (m.errors or [])) \
                    or (m.result or "").strip() or (m.subtype or "error")
                if not state["n_tools"] and not state["reply"]:
                    state["session_id"] = session_id or ""
            elif m.result and not state["reply"]:
                state["reply"] = m.result
            u = m.usage or {}
            last = (u.get("iterations") or [u])[-1] or {}
            pt = int(last.get("input_tokens") or 0) + int(last.get("cache_read_input_tokens") or 0) \
                + int(last.get("cache_creation_input_tokens") or 0)
            win = max([int((v or {}).get("contextWindow") or 0)
                       for v in (m.model_usage or {}).values()] or [0])
            if pt:
                emit({"event": "tokens", "prompt_tokens": pt, "iteration": m.num_turns,
                      "estimated": False, "context_limit": win})

    async def go():
        async with S.ClaudeSDKClient(options=S.ClaudeAgentOptions(**opts)) as client:
            await client.query(prompt)
            stopper = asyncio.create_task(_watch_stop(client))
            try:
                async for m in client.receive_response():
                    on_message(m)
            finally:
                stopper.cancel()

    async def _watch_stop(client):
        while True:
            await asyncio.sleep(0.5)
            if should_stop():
                try:
                    await client.interrupt()
                except Exception:
                    pass
                return

    try:
        asyncio.run(go())
    except Exception as e:
        state["error"] = state["error"] or f"{type(e).__name__}: {e}"
    out = {"reply": state["reply"], "session_id": state["session_id"],
           "cost_usd": state["cost"], "tools": state["n_tools"]}
    if state["error"]:
        out["error"] = state["error"]
    return out
