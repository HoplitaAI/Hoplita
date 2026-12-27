# The web, and tools from outside

How it searches, how it browses, and how to plug in other people's tools and
your Google accounts.

- [Web search](#web-search--four-engines)
- [Web browsing](#web-browsing-browser-use)
- [External MCP servers](#external-mcps)

## Web search — four engines

`search_web` has a provider layer: one function per engine, one entry in a
registry. `[SEARCH] provider` picks which.

| Engine | What it gives back |
|---|---|
| `perplexity` | A written answer with citations (`kind:answer`) |
| `firecrawl` | Raw sources in markdown, the agent synthesises (`kind:sources`) |
| `exa` | Retrieval-first: the passage that answers, not the page that ranks. Sources by default; `mode = answer` has it write the answer instead |
| `tavily` | Both halves — the sources, and a written answer on top if you want it |

`kind` is not decoration: it tells the agent whether it is holding somebody
else's summary (judge it) or raw material (synthesise it, and be checkable on
the quotes).

**The trade-off.** Tavily answers in ~2.5s because it hands
back a written answer plus short extracts — less material, and the model
usually has to `scrape_url` afterwards for the actual page. Exa brings the page
text: more to work with, and big enough to cross the distiller's threshold,
which is where the minutes go. Neither is throwing anything away; they return
different things.

## Web browsing (browser-use)

- Library: `browser-use>=0.13.4,<1` (0.13.4 detects LLM truncation and allows the rescue with `fallback_llm`; 1.0 replaced the engine and the API, and browse_web is written for 0.13)
- The library's anonymized telemetry is switched off before it is imported (`ANONYMIZED_TELEMETRY=false`, unless the environment already says otherwise)
- Client: `browser_use.llm.ChatOpenAI` (any OpenAI-compatible endpoint)
- `[BROWSER] structured_output = auto` FORCES the schema on the server (local or cloud): small models are exactly the ones that ramble out of a schema. `off` is the escape hatch for a server that does not support it
- `[BROWSER] use_vision = auto` follows what the model declares: it gets screenshots only if its pool line (or `[CHAT] vision`) says it sees. `true`/`false` force it
- `BrowserSession` with `viewport`, `user_agent` (Mac UA by default), `locale`, `wait_between_actions=1.2`, `wait_network_idle=3.0`
- `extend_system_message` with 6 injected rules:
  1. Prefer `click_element_by_index` over `evaluate_javascript` for UI (it pierces shadow DOM via Playwright locators)
  2. `select_dropdown_option` for `<select>`; click + wait + click for custom dropdowns
  3. `evaluate_javascript` only to READ the DOM, never to mutate the UI
  4. If an action seems to fail, wait 1-2s and re-check (SPAs re-render)
  5. Verify the final state by extracting the text/attribute before declaring done
  6. If the same action repeats 3+ times, stop and change approach
- Vault credentials injected via `sensitive_data`: the LLM sees `{site_username}`/`{site_password}`/`{site_otp}` placeholders and browser-use substitutes the real values at runtime
- Real success detection with `history.is_successful()` (not the false positive from `final_result()`)
- Returns `{result, success, steps_used, max_steps}` so the caller can act on the success flag

## External MCPs

Add one line per server to `[MCP_SERVERS]` in `config.ini` and restart the MCP;
its tools are registered next to HOPLITA's own and show up in the firewall.

Or ask: «I installed this MCP server, it starts with `<command>`; set it up». The
assistant reads its own manual (`read_my_docs`), shows you the exact line it wants to
add and, once you allow it, writes it (`edit_my_config`) and connects the server right
away — its tools are usable in that same turn, no restart.

```ini
[MCP_SERVERS]
; name = stdio:<command line>   or   name = http:<url>   or   name = sse:<url>
files = stdio:uvx my-mcp-server --some-flag
files_key = sk-...               ; passed as FILES_API_KEY (stdio) or as the auth key (sse)
files_base_path = /tmp           ; any other name_xxx is passed as env var NAME_XXX
remote = sse:http://localhost:9100/sse
```

- Supports stdio (subprocess), Streamable HTTP and SSE, with OAuth sign-in for remote servers
- **Configuration → Connections** lists the servers with their state, **Sign in**, **Sign out** and **Remove**; **Add a server** takes a name and an address and connects it at once. A server that asks for a sign-in opens its page in the window's own browser.
- **Google** (Gmail, Calendar, Drive, Docs, Sheets, Slides, Tasks, Chat) has a section of its own there, for several accounts: one OAuth client made in Google's console, the products ticked, and **Add a Google account** once per account. With more than one account, each tool takes the account to use. Step by step in [CONFIG.md](CONFIG.md), `[MCP_SERVERS]`.
- Generic env vars: `name_xxx` → `NAME_XXX`; `name_key` → `NAME_API_KEY`
- Stdio processes are restarted automatically if they die
- Process cleanup on exit (atexit)
- Bundled media post-processor: when an external MCP returns `http(s)://` URLs with audio/image/video, `data:audio/...;base64,...` data URIs, or large base64 blobs (>10KB), the MCP downloads and saves the file to `/tmp/{server}_{tool}_{ts}.{ext}` and replaces the value in the response with the local path. Detection by extension, content-type and magic bytes.
