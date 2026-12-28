# How it is built

For whoever wants to look inside, or to build on it. The HTTP API has a page
of its own: [API.md](API.md).

## The pieces

```
┌──────────────────┐     ┌──────────────┐
│  hoplita-gui.py  │     │ cli/main.go  │
│   (GUI, PyQt6)   │     │   (Go CLI)   │
└────────┬─────────┘     └──────┬───────┘
         │       HTTP REST      │
         └──────────┬───────────┘
                    │
          ┌─────────▼────────┐        ┌──────────────────┐
          │  hoplita-mcp.py  │───────►│  External MCPs   │
          │    (FastAPI)     │ stdio  │ (any MCP server) │
          │    port 9077     │ / SSE  └──────────────────┘
          └─────────┬────────┘
                    │
      ┌─────────────┼─────────────┐
      │             │             │
  ┌───▼────┐   ┌────▼────┐   ┌────▼───┐
  │ Word   │   │ Vault   │   │ CRON   │
  │ search │   │SQLCipher│   │ jobs   │
  └────────┘   └─────────┘   └────────┘
```

Every LLM client speaks **OpenAI-compatible** (`/v1/chat/completions`). There is no embedding server: memory and documents are searched by words. It works the same against OpenAI, Ollama (`http://localhost:11434/v1`), llama-swap, vLLM, LM Studio, etc.

## Files

The source tree. `install.py` copies the contents of `python/` flat into the install folder, next to `lang/`, `icons/` and `cli/`.

| Path | What it is |
|------|------------|
| `python/hoplita-mcp.py` | The MCP server (FastAPI): tools, the agentic loop, vault, RAG, CRON, firewall, external-MCP router, REST API |
| `python/hoplita-gui.py` | The desktop GUI (PyQt6): chat tabs, notes, TODO, CRON, memory, credentials, firewall, canvas, code view |
| `python/fed_agent.py` | The agentic loop that runs inside the MCP. The GUI and the CLI only draw what it streams |
| `python/seat_lanes.py` | Several models of one conversation at work at once: a turn for each model a message names, beside the tab's own; what waits for whom, and Stop for one or all |
| `python/hoplita_council.py` | The COUNCIL: several models deliberating by turns on one matter — answer → examine on two criteria → reformulate → vote — and its table, where the person talks with the seats and they answer in turn. Driven by the MCP; the clients draw it and answer its gate |
| `python/hoplita_orchestrator.py` | Multi-agent orchestrator (planner → parallel sub-agents → synthesis), with per-sub-task model assignment. Driven by the MCP; the clients draw the plan and answer its approval |
| `python/hoplita_llmcfg.py` | The one rule for which model runs what (base, roles, vision, `extra_body`) and the INI reader/writer |
| `python/hoplita_prompts.py` | Every text the program sends to a model, in one file |
| `python/hoplita_desktop.py`, `python/hands_hud.py` | Desktop hands and their on-screen HUD |
| `python/ask_bar.py`, `python/global_key.py` | The bar to ask from any program, and the key that opens it |
| `python/wb_*.py`, `python/wb_canvas/`, `python/wb_instructions/` | The whiteboard: store, tools, background drawing, sync and its web page |
| `python/hoplita_federation.py`, `python/fed_*.py`, `python/hoplita_crypto.py` | Federation: identity, end-to-end encryption, sync, shared sessions |
| `python/hoplita_storage.py` | The single SQLCipher database |
| `python/hoplita_launch.py` | One-click launcher (MCP, then GUI) that the HOPLITA shortcut runs on Linux, macOS and Windows |
| `python/hoplita_claude_engine.py` | Claude Code tabs and Claude Code sub-tasks: the user's own Claude Code through Anthropic's Agent SDK, with HOPLITA's firewall deciding its tools |
| `python/hoplita_i18n.py` | i18n module for Python |
| `python/hoplita_paths.py` | Where HOPLITA lives (`HOPLITA_HOME`, or the folder that has `lang/`) |
| `cli/main.go` | Go CLI: interactive and one-shot. It does not reason — the loop is the MCP's |
| `cli/turn.go` | Consumes the MCP's `/agent/turn` stream (the same one the GUI consumes) |
| `cli/memory.go` | Asks the MCP to distill memory and compact context (`/memory/*`) |
| `cli/plan_ack.go` | The CLI side of an orchestration: shows the plan and approves it |
| `cli/oneshot.go` | One-shot mode (`--json`, `--quiet`, `--verify`, piped stdin) |
| `cli/i18n.go` | i18n module for Go (reads the same `lang/*.json`) |
| `cli/compile.sh` | Builds the CLI for Linux and Windows into `cli/dist/` |
| `lang/en.json`, `lang/es.json` | English and Spanish interface texts (same key list) |
| `install.py` | Cross-platform installer, updater and uninstaller (Linux/macOS/Windows) |
| `install.sh`, `install.ps1` | One-line installers (Linux/macOS, Windows): fetch the source and, when needed, a standalone Python, then run `install.py` |
| `requirements.txt` | Core Python dependencies |
| `requirements-browser.txt` | Web browsing stack (Playwright, browser-use, crawl4ai) |
| `requirements-desktop.txt` | Desktop hands' pixel layer (pyautogui, mss; pywinauto on Windows) |
| `config.ini.example` | Annotated example config; `install.py` copies it to `config.ini` when there is none |
| `docs/` | The guide: `GUIDE.md` is its index; what only looks things up is in `CONFIG.md` (every key), `TOOLS.md` (every tool) and `API.md` |

## Logging

Every action tool the GUI executes is stored as a note in the `cmd_log` category
(`[APP] log_tools_to_notes`, default `true`):
- Tool, arguments (first 500 chars), duration, result (first 2,000 chars)
- Queryable with `search_notes(category="cmd_log")`; the folder keeps the
  newest 300 entries
- Excluded from the log: `add_note`, `search_notes`, `delete_note`, `list_categories`, `set_cron_context`, `list_cron_jobs`, `alert`, `search_web`, `search_rag`, `search_experience`, `read_file`, `list_dir`, `get_credential`, `list_credentials`, `get_otp`, `get_agentic_config`, `get_todo_context`, and the code reads (`code_index`, `code_read_smart`, `code_read_range`, `code_search`, `code_deps`, `code_references`)
- A tool run from an ephemeral tab leaves no `cmd_log` note

### What the MCP's console is telling you

The server prints a running commentary on its own health. Every line below is
deliberate, and the reason it exists is that **quiet and stuck must never look
alike** — a console that says nothing while a socket is dead hides a failure.

| Line | Every | What it means |
|---|---|---|
| `[SESSION-LOOP] tick · ws=up · last catch-up Ns ago` | ~15 min, and whenever the transport changes | The federated-session loop is ALIVE. `ws=up/down` says which transport an incoming turn would arrive by; the catch-up age says how long since REST last swept for envelopes the socket may have missed. Both numbers, so «nothing is happening» and «I stopped listening» are distinguishable at a glance |
| `[MCP] fed_code_pull(…)` | 90s | Polling for code bundles a contact shared, and serving the offers you accepted. Cheap; it is a poll because there is no reverse MCP→GUI push channel |
| `[MCP] fed_notices(…)` · `fed_shared_overview(…)` | 5 min | Catch-up for server notices and shared folders that arrived while disconnected. The server already pushes these over the socket — this only picks up what was missed |
| `[MCP] fed_sync_pull(…)` + `fed_sync_push(…)` | `[MCP] sync_every_min` (15) | The DEVICE snapshot: your chats, notes, facts, lessons, cron and whiteboards mirrored between your own machines. Pull first, push after, so bringing down never steps on what the other machine did |
| `[OK] … loaded from SQLCipher` ×8 | only on a pull that MERGED | The managers re-reading the stores because something actually arrived. **If you see this on a cycle with nothing new, that is a bug** |

None of it is an error. `[MCP] tool(...) → Ns` is simply how every tool call is
timed, whoever asked for it — the model, the GUI or a timer.

## Bilingual interface (i18n)

Every visible surface (GUI, system messages, dialogs, tray, menus, errors, help) is translated through `hoplita_i18n.py` + `lang/es.json` / `lang/en.json`. The Go CLI uses the **same** JSON files via `i18n.go` (a single source of truth). Switch it with `[APP] language = es | en`.

- The LLM's internal prompts (planner, synthesizer, extractors, …) also live in the JSON files, in both languages.
- The **interface** language is independent from the **LLM's answer** language: an injected directive makes the LLM reply in the user's language even when the internal prompts are in another one.
- The MCP server's console logs are always in English (they are not UI).
- `es.json` and `en.json` keep the **same key set** (paired).
