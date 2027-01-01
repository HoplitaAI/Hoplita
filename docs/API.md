# HOPLITA — the MCP's HTTP surface

This is the contract between the brain and its faces. The MCP does the
thinking; the GUI and the CLI consume **these endpoints and nothing else** —
neither of them has an agentic loop, an orchestrator, a context assembler, a
model router or a memory distiller of its own. If you are writing a third
face, this page is the whole API you need.

Base URL is `[MCP] url` (default `http://127.0.0.1:9077`). Every endpoint
takes and returns JSON unless it says otherwise. A complete index is at the
end: [All endpoints](#all-endpoints).

**Every request brings the install's key**, in the `X-Hoplita-Key` header (or as
`Authorization: Bearer <key>`). The key is in `server.key`, in the folder of the
install, made by the server the first time it starts and readable by its user
alone. Without it the answer is `401`, for reads too; only `GET /health` answers,
with `{"status": "ok"}` and nothing else.

```
curl -H "X-Hoplita-Key: $(cat ~/hoplita/server.key)" http://127.0.0.1:9077/tools
```

A face on another machine (through an ssh tunnel, say) needs a copy of that file in
its own install's folder.

---

## `POST /agent/turn` — one turn, streamed

The centre of everything. Returns **NDJSON**: one JSON object per line, ending
in exactly one terminal event. Do not buffer it; the whole point is that you
paint as it happens.

### Request

| Field | Default | What it does |
|---|---|---|
| `messages` | — | The complete message list. Wins over `message`/`history`/`system`. |
| `message` + `history` + `system` | — | The loop assembles the messages itself. For a simple caller. |
| `max_iterations` | `[CHAT] agentic_max_iterations` | Tool rounds before it gives up. |
| `verify` | — | **Definition of done**: a shell command that must exit 0. While it fails, the loop refuses to accept "I'm finished" and feeds the failure back. Bounded by the SAME iteration budget — it adds no loop of its own. |
| `verify_goal` | — | The bar of the CHECK itself, for what its exit code cannot answer, **in words**: «pp512 above 2000», «no errors in the log». Judged against the verify command's own output by a model (`fed_agent.judge_output` — the same judge `POST /code/judge` asks, so the button and the loop get the same reader). Green means exit 0 **and** the judge calling the bar met; the judge's one-line why is fed back, so a model that came up short is told why. A bar nobody could judge is handed on saying exactly that and never changes the verdict. |
| `goal` | — | Definition of done **in words**, for what no command can check — "at least 3 breeds backed by veterinary sources". `verify` is an oracle for code; this is the acceptance criterion for everything else. It goes to the model up front (finding out the bar AFTER failing costs a whole loop) and to the quality reviewer as the bar to clear. Without one the reviewer can only judge coherence, so a tidy useless answer passes. |
| `qa` | `off` | Quality review: `auto` (turns whose work is worth reviewing: tools used, or a long answer) · `always` · `off`. |
| `qa_endpoint` | resolved here | Who reviews. Omit it and the MCP expands `[CHAT] qa_model` itself — do not expand the alias on the client, that is how two faces end up judging by different standards. |
| `endpoint` | the router decides | `{base_url, api_key, model}`. Send it **only when the user pinned a model** (`/model X`, `/model`). Without it `route_turn_model` picks a pool specialist, once, here. |
| `compact` | `false` | A compaction run as a turn of the conversation: the same preparation, tools and model (the one that served the conversation's last turn when no `endpoint` is sent), no log, no review, one iteration, every tool refused. The request differs from the turn's only by its last message: no field of its own, since a thinking switch reshapes the prompt head on some servers and the cached prefix is lost. The reply is the summary; the face hands it to `/memory/compact` as `summary`. |
| `delegate` | `[]` | Tool names the CLIENT executes, or `["*"]` for all. See below. |
| `client_tool_timeout` | `900` | How long to wait for a delegated tool. |
| `inject` | `false` | Build the context here: lessons, skills, facts, language, identity, model pool. Both faces send `true`. |
| `pinned_skills` | `[]` | `[{title, content}]` — skills pinned in YOUR session. The one piece of context the MCP cannot know on its own. A pinned skill may also carry its own definition of done: a line `hoplita-verify: <command>` in its text sets `verify` for the turn, so a skill that states how it is judged does not need the user to retype it. Only PINNED skills may — pinning is the explicit act; a skill matched by relevance arming the verifier would mean any note could get a command run. An explicit `verify` in the request wins, and the choice is announced as a `prep` note. |
| `code_project` | `""` | Path of the project the caller has open in its code view. Injected as a `[CODE MODE]` block so the model knows WHERE it is working and uses it as the default path for the `code_*` and `git_*` tools, instead of asking or being told the path on every message. It also states the two habits that keep the work reviewable: `code_apply_patch` over shell redirection (it validates before writing and leaves an undo point), and a branch before a substantial change. In the GUI it is per chat TAB, so two tabs on two projects do not cross. Announced as a `prep` note. |
| `rag_docs` | `0` | How much the caller's knowledge base holds for this conversation (attached documents, URLs, dumped notes). With something loaded, `search_rag` rides among the hot tools — the tool the cut of a long document points at must not sit on the shelf. |
| `blocked_tools` | `[]` | Tool names THIS turn may not see or run, on top of the global firewall. The GUI sends the calling tab's own policy (right-click on the tab → firewall): the model is not offered them, a delegated call to one is refused before the `client_tool_call` event leaves, and every sub-agent the turn spawns inherits the same set. Empty keeps the turn on the global firewall alone. |
| `opened_tools` | `[]` | Tool names the global firewall blocks and THIS conversation may use all the same: offered to the model, run by the loop, by `/call` with this `turn_id` and by the turn's sub-agents. `blocked_tools` wins over it, a local-only turn still has no federation tool, and a turn that comes from another machine never has any. |
| `window` | `true` | The caller is the HOPLITA window. A face without one (the CLI) sends `false`, and the tools that live in the window (the terminals: `terminal_tabs`, `terminal_open`, `terminal_type`, `terminal_screen`) are added to `blocked_tools` for the turn. |
| `local_only` | `false` | The calling tab's lock (🔒 on the conversation). A locked turn is offered no `fed_*` tool, its sub-agents neither, and the model is told why; the project folder's own local-only mark has the same effect, and either one suffices. |
| `engine` | `""` | Who answers: `""` is HOPLITA's loop; `"claude_code"` is the user's own Claude Code through Anthropic's Agent SDK (`hoplita_claude_engine`). Its turn takes the last thing the user said, runs in `code_project` (else the home folder) with Claude Code's own tools, sub-agents and memory, and streams the same events a turn of the loop does: `llm_call`, `thought`, `tool_call`/`tool_result` (never delegated), `intent` from its to-do list, `tokens`, and `reply` carrying `engine_session` and `engine_cost_usd` (the cost Claude Code reports). Every tool it would run is decided by the HOPLITA door it opens (Bash → `run_command`, Edit/Write → the code write tools, Read/Grep/Glob → the readers, WebFetch/WebSearch → the web ones), with `blocked_tools` and the global firewall, in a hook that runs for every tool; an open door is a yes. A local-only turn is refused, as Claude Code sends what it is given to Anthropic. Without the SDK the turn ends in an `error` saying so. |
| `engine_session` | `""` | The Claude Code session to resume; the face keeps the one each `reply`, `cancelled` or `error` hands back. |
| `engine_since` | `[]` | `[{who, text}]`: what other models said in the tab since the Claude Code session last read it, put in front of the message. |
| `engine_model` | `""` | The model Claude Code answers with (`opus`, `sonnet`, `haiku` or a full id); `""` is the one its `claude` is set to. |
| `ack_mode` | `""` | `"stream"` = you read this stream and will answer a `plan_ack`. Anything else means nobody can approve, and a plan resolves without blocking (local runs, remote is cancelled). |
| `unattended` | `false` | Nobody in front of the screen (a cron). Never blocks on approval. |
| `orchestrate` | — | Run the multi-agent orchestrator DIRECTLY as this turn, instead of letting the model decide. This is `/multi`. |
| `council` | — | Run a COUNCIL directly as this turn: `{topic, members[], first, context}` deliberates; `{mode: "chat", message, thread[], members[], first, context, working[]}` puts one message to the council's table instead (see the `council` event below). Same idea as `orchestrate` and the same reason — in a conversation the seats are already chosen (the models added to the tab), so no LLM round trip is spent deciding any of it and the router gets no vote on who sits. `members` are pool aliases (`base` = the endpoint this turn is pinned to), `first` is who answers, `context` is a briefing that travels with the matter, `working` is what others are doing in the conversation meanwhile (`[{who, text}]`, the words each was asked with). Send `messages` with it, as on any turn, and the conversation is filed behind the seats' `search_conversation`; send none and no door is promised. A seat answering a `chat` message is a sub-agent under this turn's `blocked_tools` and `local_only`, and with `code_project` set it works in code mode in that project (the same note and gates as the turn's own model). On a later turn without `council`, a reply in `messages` that pool models signed (`**alias:** …`) reaches the turn's model split by who said it: what its own alias signed stays an assistant message, what the others signed is a user message that says whose answers they are. |
| `turn_id` | generated | So you can cancel it. |
| `log` | `true` | Whether this conversation is kept. `false` = nothing of it is: not in the searchable log, the working memory (held in the process until `POST /agent/forget`), the background jobs, the output files of its commands or the server's own log. |
| `anon` | `false` | An ANONYMOUS conversation: `log: false`, and the person's memory is not known to it nor written from it. No facts or lessons are put in front of the model, and the tools that read or write facts, lessons, experience and other conversations (`MEMORY` in `python/private_tabs.py`) are neither offered nor run. The notes of the code project open in it are the project's: it has them, reads them and writes them, and no other folder of notes. Every other tool is as in any tab, under the firewall. |
| `session` | `""` | Which conversation this turn belongs to, so the searchable message log can group it. Every turn is logged verbatim here in the MCP — not in the face — because the GUI, the CLI, cron and turns arriving from another machine all come through this door. Empty still logs, just ungrouped. |
| `session_uuid` | `""` | The SAVED conversation this turn belongs to (a `chat_sessions` uuid). NOT the same as `session` above: that one only groups the log, this one is the row. It is what lets a tool point at «THIS conversation» — `add_cron(context_session="this")` — without the model having to know the tab's title, which a fresh tab does not have. Empty when the tab has never been saved, and then attaching it says so instead of guessing. |
| `tab_title` | `""` | The tab's name, as the other agents at work see this one (`sibling_agents`). |
| `job_id` | `""` | The cron job whose own tab this turn runs in, in a run and in what the person types there between runs. `update_cron` and the `*_current_cron_job` tools act on it when no job is named, so a worker told to change its task changes its own job. |
| `mirror_tab` | `""` | The tab's `sync_id`, sent by the window when the tab is tied to THIS machine and the turn is typed here. Its events go by the live lane, sealed to your own key, to your other machines; one that has the tab open paints them as they happen and, when the tab is saved, reloads it from this machine. |
| `conv` | `""` | A conversation this machine hosts and shares with contacts (`POST /agent/conv/invite`). Its events (`user_message`, `tool_call`, `reply`, `error`, `cancelled`) go to the guests by the live lane, sealed to each; the whole transcript follows by `POST /agent/conv/state` after the turn. |
| `conv_author` | `""` | Who wrote this turn's message in a shared conversation: a guest's handle, or empty for the host. Sent to the guests with `user_message`. |

### Events

Non-terminal, in no guaranteed order except that `turn_start` is first:

| Event | Payload | Meaning |
|---|---|---|
| `turn_start` | `turn_id`, `tools`, `max_iterations`, `shelf`, `carried` | Keep the `turn_id`: you need it to stop or to answer tools. `carried` names the tools that travel with their full schema this turn; `shelf` counts the rest, available by name through `load_tools`. |
| `tab_saved` | `uuid`, `sync_id` | Only to the window of the machine a tied tab lives on: another of your machines saved that tab here through `/tied/…`; an open window takes the saved copy. |
| `proxy_response` / `proxy_end` | `status`, `ctype`, `body_b64` / `status` | Internal to `/tied/…`: the answer of a request that does not stream, and the end of one that does. A client of `/tied/…` receives the answer itself, never these. |
| `prep` | `note:{key,args}` | What the MCP put in front of the model. **An i18n key, not text** — it does not know your language. |
| `iteration` | `n`, `max` | |
| `injected` | `message`, `n`, `kind` | Something arrived on `/agent/inject` while this turn was running and was appended as a user message on iteration `n`: `kind: "user"` is the person's aside (framed `[WHILE YOU WORK — the user says:]`), `kind: "background"` a report of one of the turn's own background jobs (framed as such, never as the person). |
| `client_tool_call` with `background` | `call_id`, `tool`, `args`, `background` | The model started a tool YOU own through `background_run`. Run it on a thread of your own and answer on `POST /agent/background/done` with that job id — not on `tool_result`: the loop is not waiting, it already told the model the job started and went on. Send the job id as `background_job` on every `/call` the tool makes, so a stop can reach its process. |
| `tool_call` / `tool_result` with `background` | `tool`, `background` | The same, for a tool the MCP runs itself: `tool_call` carries the job id, the `tool_result` that follows (`background: true`) is the «started» answer the model got. |
| `background_live` | `n`, `jobs` | The turn ends with `n` of its background jobs still alive (`jobs`: id, label, kind). The conversation stays connected: their reports will wake it. Its open intent items are left as they are, waiting, not marked unfinished. |
| `tools_expanded` | `tools`, `total` | The model asked for schemas with `load_tools`. The manual travels in the tool RESULT (a message at the bottom); the tools block up top is NOT rebuilt — it is the prompt's prefix and it is built once per turn. The model calls a catalogue tool through the static bridge `use_tool(name, arguments)`, which the loop unwraps before every gate (firewall, profile, sterile cut, delegation, record). `total` is the size of the unchanged block. |
| `max_iterations` | `max`, `was` | The budget changed **mid-turn**: `[CHAT] agentic_max_iterations` was edited and reloaded while this turn was running. The loop re-reads it every round, so a raise reaches the turn already spinning. |
| `llm_call` / `llm_done` | `model`, `n_messages`, `n_tools`, `payload_kb` / `duration_s` | **Label the call with `model`, never with your own config.** Only the MCP knows where the turn went: when its router picks a pool specialist the client has no endpoint at all. |
| `tokens` | `prompt_tokens`, `estimated`, `iteration`, `context_limit`, `model`, `cached_tokens`, `completion_tokens`, `duration_s` | For the context meter and the machine panel: `cached_tokens` is what the server read from its prompt cache (its `prompt_tokens_details.cached_tokens` or llama.cpp's `timings.cache_n`; absent when it does not say), `completion_tokens` and `duration_s` give the call's speed. `context_limit` is the window of `model`, the model that served the turn (pinned or routed), so the meter measures against the right window; a turn run for a federated session carries the window of the executing machine's model too. |
| `engine_compacted` | `trigger`, `pre_tokens` | Claude Code turns only (`engine: "claude_code"`): Claude Code folded its own conversation, asked or on its own when the window filled (`trigger`), and it held `pre_tokens` before. |
| `tool_call` / `tool_result` | `tool`, `args_preview`, `args_whole` / `result_preview`, `delegated` | Ran **here**. `args_preview` is a line to read; `args_whole` is what the call was given, whole (JSON, up to 20000 characters), for whoever goes over what was run. A contact who follows the turn gets the line alone. |
| `thought` | `iteration`, `chars`, `text` | The round's reasoning as the model produced it (`reasoning_content`, `reasoning`, or a think block in the content), before its calls or before its answer. For the screen: the `transcript` already carries it for the prefix. |
| `client_tool_call` | `call_id`, `tool`, `args` | Ran **by you**. Several may be in flight at once: the calls of one model answer are all handed out before any result is awaited (two on the same terminal, the hands or the browser one after the other), so run each on a thread of its own. Answer on `/agent/tool_result` with **exactly this `call_id`** — a sub-agent's is prefixed (`<sid>~<id>`) because parallel sub-agents would collide, and echoing anything else means the loop waits for an answer that reached nobody. |
| `client_tool_slow` | `tool`, `call_id`, `waited`, `ceiling` | **The MCP is waiting for you.** `waited` seconds so far, `ceiling` before the wait gives up (`client_tool_timeout`). Sent once, ~20s in. Nothing is cut — a delegated tool may legitimately take an hour — but a deaf or crashed client is otherwise invisible: the stall watchdog checks BETWEEN iterations and a turn blocked on a delegated tool never reaches one, so this is the only clock that can see it. Show it. |
| `loop_broken` | `tool`, `times` | The same call returned a byte-identical result `times` in a row, so the turn was cut short instead of burning its iteration budget. The reply says which tool it got stuck on. Warned from the second repeat inside the tool result itself. |
| `tool_progress` | `key`, `args` | Mid-tool truth: a running tool narrates what it is REALLY doing when that differs from its name — e.g. a scrape escalating to the real browser (`scrape.escalating`, minutes ahead). `key` is a lang key the face renders localized. |
| `intent` | `items` | The turn's own intent list — the model planning itself out loud with the `intent` tool. Full state on every change: `[{id, goal, status: pending\|doing\|done\|failed}]`. The GUI paints it live (🧭 strip over the chat, band on the agents board); the CLI prints it as one line. |
| `metacog_nudge` | `n`, `sterile_tools`, `stalled_s`, `reason?`, `tool?`, `council?` | `council: true`: the question also offered the model a council (`call_council`) — there are two or more models and the tool is not blocked on this turn. `reason: "loop"` (with `tool`) when it was the same call returning the same result four times: the model is asked what it is doing wrong instead of the turn being cut. `reason: "last"`: there was nobody to hand the turn to, so after the first question came a second, firmer one. Otherwise: the stall detector asked the model to stop and rethink on iteration `n`: `sterile_tools` consecutive tools brought nothing new, or `stalled_s` seconds passed without progress. The question itself already reached the model as a user message — this event only lets the face say so. Note it needs **at least one sterile tool**: `stalled_s` alone never fires it, because a model thinking or working long is not stalled. |
| `plan_gate` | `iteration` | Code mode only. The model wanted to finish a turn that wrote nothing — neither into the project's memory nor into the code — with a reply shaped like a list of steps. The loop asked it once, as a user message, to WRITE the plan when it was asked for or agreed to (the project's `future` note, one line per pending item, and at most a couple of `add_task` for what starts now), or to say it is not a plan (ideas still under discussion, options it offered, or what it did), in which case the original reply stands. The same event for the two other shapes of the gate: code landed with open tasks and none moved (mark what finished, or `[no task landed]`), and files changed with no journal entry: changed as git sees them since the turn began (an edit, a commit or a command), the nudge lists them and asks for one entry saying, for each file by its path, what was wrong, what changed and why, with the open tasks too when none moved; it cannot be declined. Once per turn. |
| `thinking_leaked` | `iteration`, `chars` | The model wrote the tag that ends a thinking as a word, inside its thinking or inside a call, and its server handed the rest over as the answer — `chars` of it. It is not shown as the reply: the answer, or the call, is asked for again, twice at most, and what came is told as a `thought`. |
| `reasoning_only` | `iteration`, `chars` | The model answered with reasoning only — `chars` of it — and stopped without a visible reply (not a cut by length: that one carries its own warning). The loop asked it once, as a user message, to answer in words; a second silence is reported as such. |
| `reasoning_cut` | `iteration`, `chars` | The model's reasoning — `chars` of it — used the whole reply budget and was cut by length before it said or called anything, with iterations left and real output spent (a cut with almost none is `context_full`). The cut reasoning stays in the context and the loop asks once, as a user message, for the next step now; a second cut ends the turn with the token warning. |
| `turn_folded` | `iteration`, `folded`, `prompt_est`, `window` | The next request of this turn would pass 85% of the model's window (`prompt_est`: the server's last count plus what was appended since): the turn's `folded` oldest messages — its own tool calls and results, never what came before the turn — were summarised into one message with the conversation compactor, and the turn goes on with its recent rounds (up to a quarter of the window) as they were. A later fold carries the earlier summary forward. Also said as `tool_progress` key `chat.turn_folded`. |
| `turn_fold_failed` | `iteration`, `prompt_est`, `window` | The summary for a fold failed: nothing was folded and the request goes out as it is; tried at most twice in a turn. |
| `canvas_shot_attached` | `n` | canvas_see answered with a screenshot and the loop turned it into a real image message (`n` captures this round), appended AFTER the round's tool results — the base64 never reaches the digest and the model actually SEES the canvas. |
| `hands_begin` | `turn_id`, `session`, `own_pids` | The turn took the DESKTOP HANDS (first `hands_*` tool of the turn). A face with a window retires it (to the tray) and puts up its control (the HUD): from here on the model is clicking on the person's screen and the face must not raise, activate or open modal dialogs. `own_pids` are the processes whose windows the model never sees. |
| `hands_doing` | `tool`, `target` | What the hands are about to do, before they do it: `target` is the name of what they touch. Say it on the control. |
| `hands_wheel` | `turn_id`, `why` | Something only the person can do (a password, a code, a captcha): `why` says what. The turn waits, touching nothing, until `POST /agent/hands` with `resume`. |
| `hands_aside` | `at` | The hands are about to press at `[x, y]` of the desktop, where the face said its control is: move it away, and say where to (`hud`). |
| `hands_action` | `tool`, `target`, `ok`, `verified` | One desktop action happened. `verified` is `true`/`false` when something could measure it (pixels changed, an element's state or text), `null` when nothing could. Paint it on the control's tooltip and one line in the transcript. |
| `hands_end` | `turn_id`, `actions`, `stopped` | The turn released the hands (it ended, or was stopped): the face comes back. Emitted BEFORE the terminal event, because a face stops reading at `reply`. |
| `hands_consent` | `ack_id`, `turn_id`, `model`, `host` | The turn's model is NOT on this machine or the local network and a hands tool wants to send it the screen. Ask the person and answer on `POST /agent/plan_ack` with `decision: run` (allow, for this turn) or `cancel`. Only sent when `ack_mode` is `stream`; otherwise the tool is refused and told why. |
| `config_consent` | `ack_id`, `turn_id`, `changes`, `runs_program` | `edit_my_config` wants to write `config.ini`. `changes` is a list of `{section, key, old, new, delete}` with secrets already covered (`old: null` = a new key). `runs_program: true` = one of them is a `stdio:` line in `[MCP_SERVERS]`, a program that will start on this machine. Ask the person and answer on `POST /agent/plan_ack` with `decision: run` or `cancel`; nothing is written before the answer. Only sent when `ack_mode` is `stream`; otherwise the tool refuses. |
| `share_consent` | `ack_id`, `turn_id`, `tool`, `args` | The model wants to share, accept, publish, subscribe, add a contact, set a permission, make a child or delete something shared for everybody (`tool` names which, `args` with what). Answer on `POST /agent/plan_ack` with `decision` `run` or `cancel`. Asked every time; on a turn nobody can answer (a job, a request from another machine) the tool is refused without asking. |
| `config_changed` | `changes` (`[{section, key}]`) | `edit_my_config` wrote `config.ini` and the MCP reloaded it. A face that keeps its own copy of the config re-reads it. |
| `tools_withheld` | `tools`, `firewall` | `load_tools` asked for a tool this turn may not call, and the name was cut from the request before it left: blocked by the firewall (the global one or the tab's; those names are in `firewall`), or outside THIS turn's allowed set (a sub-agent's profile, or a tool reserved for a terminal sub-task because it owns a shared surface). The model is told so in the tool result itself, with what to do instead — a manual shown while the tool is hidden is how a turn grinds to `loop_broken`. |
| `tools_changed` | `came`, `went`, `n` | The person opened or closed tools, in the tab or in general, while this turn (or sub-agent) worked. The model is told both lists in a message at the end, and they hold from this round on; the tools and the catalogue above it are not rewritten, so the cached prompt stays. |
| `intent_open` | `n`, `iterations` | The model was about to answer with `n` items of ITS OWN intent list neither done nor dropped, so it was asked once to close them — finish them, or mark what failed and what no longer applies. Once per turn, never a loop. A plan nobody closes is not a plan. |
| `intent_chase_ignored` | `iterations` | The reply to the open-list chase did no work — no tool ran, the list did not move — so it was a comment on the notice, not an answer: the answer the chase interrupted stands and the chase pair leaves the transcript. A chase fires only over real work (a list decorating a plain answer is not chased). |
| `resume_chase_ignored` | `iterations` | The reply to the question put after a mid-turn aside («is the request that started this turn done?») did no work — no tool ran — so it was a comment on the question, not an answer: the answer written before it stands, and the question with its reply leaves the transcript. |
| `look_check` | `n`, `iterations` | The turn made pictures (a result's `must_look`) that no `see_image` looked at, and it was about to answer: it is asked, once per unseen picture and three times a turn at most, to look before it describes them. |
| `context_overflow` | `prompt`, `reply`, `window` | The server refused the prompt for its window (prompt + reply reserve). The loop does not retry the same prompt; the face compacts the conversation and asks the question again, once. |
| `plan_gate_ignored` | `iteration` | The reply to the gate neither carried its keep-token nor did what it asked (the plan's lines, a task moved, or for the journal gate the entry; a remark about the gate is not that): it was an answer to the notice, not to the person, so the answer the gate interrupted stands and the pair leaves the transcript. |
| `code_project` | `path` `name` | A turn with no project open reached into the folder of a code project this machine knows: from that call on it is the turn's project, its memory added to that result. The window makes it the tab's project. |
| `code_project_unknown` | `path` | A turn reached into a git repository that is no project yet; said once per repository, for the person to open and name it. |
| `intent_left` | `n`, `goals` | The turn is ending with `n` items of its own intent list still open, after the one chase. They are marked `unfinished` in a final `intent` event (sent just before this one) and their goals are listed here: a plan nobody closed is shown as such, never as work still coming. Arrives before `reply`. |
| `resume_check` | `iterations` | The user said something mid-turn (`/agent/inject`), the model handled it and was about to answer: it is asked once whether the request that STARTED the turn is complete, and told to carry on if not. Injected text itself arrives framed as an aside (`[WHILE YOU WORK …]`), never as a bare new request. Once per turn, never a loop. |
| `tick` | — | Heartbeat, every ~30s while the turn lives (emitted by the MCP's stream, not the loop). Paint nothing; it exists so a face's between-events read-timeout never mistakes a LONG SILENT ACTION for a dead turn. A stream with no tick for minutes means the MCP itself is gone. |
| `model_escalated` | `to`, `n`, `after`, `sterile_tools` \| `tool`+`times` | The turn was handed to another pool model, once. `after: "asked"`: the model was asked to rethink (a nudge, or the same call stuck on the same result) and stayed sterile after the question. `after: "loop_broken"` (with `tool`, `times`): the same call stuck again after it had been asked. Never a silent swap: show it. |
| `model_unavailable` | `model`, `handle`, `why`, `fallback` | The model chosen for the turn is a contact's (a pool line with `via`) and cannot serve it: `why: "local_only"` (the conversation is locked to this machine and must not travel) or `"offline"` (its owner is away). `fallback` names the model of this machine's own that answers instead; empty, none is configured and the turn fails. Said before the first call, never a silent swap. |
| `model_lent` | `peer`, `alias`, `model` | By `GET /agent/session-events` (direction `in`), not the turn stream: a contact started using one of this machine's lent models through the federation. Once per contact and model, then again after ten minutes of use. |
| `model_lent_done` | `peer`, `alias`, `status`, `prompt_tokens`, `completion_tokens`, `seconds` | By `GET /agent/session-events`: one call of a lent model ended, with what it cost. Every call; the window counts them on the federation line, and the meter has a row `<alias> → <peer>`. |
| `reply` | `reply`, `iterations`, `turn_record`, `transcript`, `chain`?, `last_user_sent`?, `from_final_pass`? | The terminal event. `chain` is the route that worked: `[{tool, args}]`, the calls that brought something, in order, without failed, empty or repeated ones nor `intent`; the turn's result carries it too. `last_user_sent` is the newest question AS IT WAS SENT to the model when `inject` glued this turn's blocks in front of it (the skill chosen, the working-memory inventory): **store it in place of the bare question**, or the next prompt diverges right there. Also on `cancelled` and `iteration_limit`. `transcript` is every message the loop appended this turn — assistant tool calls, tool results, the reviewer's notes, rejected drafts, framed asides — exactly as the model saw them. **Keep it in your history, before the final answer, verbatim**: the next prompt is then the last one plus one message, and the backend's prefix cache serves. Assistant messages in it are **as the model generated them**: content untouched, `reasoning_content` (or `reasoning`, whichever key the server used) and `tool_calls` as returned — a re-entered turn rendered into different tokens is a prefix cut exactly there. Keep the fields; never strip the reasoning. When no `transcript` comes, fuse `turn_record` into the answer instead. `from_final_pass: true` means the answer came from the tool-free final pass (the tool budget ran out, or `metacog_close`). The event carries no verdict of the definition of done: read it from the `verify_result` events (`ok`, `blocked`). A Claude Code turn's `reply` also carries `engine`, `engine_session` and `engine_cost_usd`. |
| `context_full` | `prompt_tokens`, `completion_tokens`, `iterations` | The completion was cut by length with (almost) nothing written: the context is full. An `error` follows at once — nothing is reviewed or redone, because a redo cannot buy tokens. |
| `tool_call_unread` | `cut`, `tool`, `completion_tokens`, `chars`, `iteration` | The reply is a tool call written as text that nobody read: `cut` true, the output limit cut it before it closed (the reasoning spent the budget) and the server passed the fragment on as content; `cut` false, it arrived whole in a shape neither the server nor the loop's rescue reads. The loop reads the usual text shapes itself (a JSON object, a `<tool_call>` block with JSON or key/value pairs, a `<function=name>` block, `[TOOL_CALLS]`, DeepSeek's own tokens) and runs them as calls; this event is what is left. With `cut` false the same request is made once more; the second time, or with `cut` true, an `error` follows at once — a fragment of a call is not an answer, and a redo of a cut cannot buy tokens. |
| `metacog_close` | `n`, `sterile_tools` | Nobody to hand the turn to, the model was asked twice (the question, then a firmer `metacog_nudge` with `reason: "last"`) and stayed sterile: one tool-free pass follows whose words — what it tried, what blocks it, what it would need — are the `reply`. |
| `image_described` | `by`, `for`, `n` | `n` pictures were sent to a model that cannot see (`for`): `by` described them and the descriptions stand in their place. Said only when a picture is described the first time — the description is kept by the picture's hash and reused. |
| `image_not_seen` | `model`, `server`, `path`, `n` | A picture could not be shown to `model` and nobody described it: the model is declared without vision, or (`server` true) its server says it takes no images, or turned a request away for carrying one (that request is repeated without the picture, and the model is remembered as blind). The picture is kept as a file at `path`, the model is given that path, and the person is told once per turn. |
| `qa_skipped` | `why`, `iterations` | `why: "self"`: the reviewer would have been the very model that did the work (no `[CHAT] qa_model`, or the same one), and a model grading itself approves itself — so the turn was not reviewed, and the face says so. |
| `escalate_failed` | `why` | There was somebody to hand it to and the hand-over itself failed. Said, not swallowed; the turn carries on with the model it has. |
| `verify_run` / `verify_result` | `command`, `attempt`, `iterations` / `ok`, `attempt`, `output_preview`, `blocked`? | The definition of done. `blocked: true` (with `ok: null`): the check could not run. |
| `qa_run` / `qa_result` | `round`, `iterations` / `ok`, `round`, `why`, `next`, `mode`, `reviewed`, `said` | The reviewer. `ok` is `true` (passed), `false` (failed, a redo follows) or `null` (NO verdict: the reviewer answered without an object or failed — the answer stands unreviewed, never approved). `why`/`next` are the reviewer's doubt and the improvements it recommends, on a pass too. `reviewed` is the answer it judged, whole; `said` is the reviewer's own text as it wrote it. `mode` is `grounded` (it read every step whole), `contract` (the work did not fit `qa_budget_chars`: it read the steps only) or `echo` (no reviewer ran: the reply was the internal turn record pasted as the answer, so `ok` is `false` and `round` is `0`, and the model is asked again). |
| `qa_discrepancy` | `why`, `held`, `round` | The model kept its answer against the reviewer's doubt and gave its reasons (`held`); the reviewer read them and was not convinced (`why`). The answer goes with the disagreement written under it, and the review ends. When the reviewer is convinced there is no such event: its `qa_result` passes. |
| `orch` | `orch:{type,…}` | The orchestrator. Types: `start`, `plan`, `snapshot`, `subtask_start/done/retry/failed`, `subtask_acted` (`id`, `tools`: how many tool calls it made; `seat: true` on a council seat, whose job is its words), `expansion_requested/approved/rejected` (a running plan asking to grow, see `allow_expand`), `replanning`, `synthesis_done`, `complete`, `cancelled`, `tick` (heartbeat, paint nothing), `note` (an i18n key again), `intent` (a sub-agent's own list, `id` + `items`), `step` / `step_done` (a sub-agent's tool call — `id`, `tool`, `args`, `background` — and its end — `duration_s`, `ok`: what the window's overview draws under each sub-agent), `tokens` (a sub-agent's or a council seat's model call — `id`, `member`, `model`, `prompt_tokens`, `cached_tokens`, `completion_tokens`, `duration_s`, `context_limit` of that model: for a panel; the conversation's own context stays with the bare `tokens` event). |
| `plan_ack` | `ack_id`, `turn_id`, `subtasks` | **A plan is blocked waiting for you.** Answer on `/agent/plan_ack`. |
| `canvas` | `html`, `tool`, `append` | **The shared canvas.** A `render_html`/`dashboard_render` from inside a federated session does not go to the MCP: it becomes this, and it reaches the executor's GUI AND the originator's, so BOTH paint the same page, each on the session tab's own canvas. A local child (a headless agent on this machine) emits it too. |
| `alert` | `title`, `message` | Same shape, same reason: the popup fires on both screens instead of running in the MCP with no visible effect. |
| `council` | `council:{type,…}` | The council deliberating (`members`, `first`, and `round`, `member` on the per-seat types). Types: `convene`, `speak_start`, `speak_done` (carries the member's whole text and `produced`, which is false when it spoke and produced NOTHING), `speak_failed`, `vote` (`verdict` is `placet`, `no` or `""` — and `""` is never counted as agreement), `round_done`, `note` (an i18n key), `done`, `cancelled`. A message to the table (`mode: "chat"`) emits `chat_open` (`members`, `first`, `message`, `named[]`: the seats it addresses by `@alias`, empty = all, `where`), then `speak_start` / `speak_done` with `phase: "chat"` for each seat in turn (`speak_done` also carries `passed`: the seat had nothing to add), and `chat_done` (`spoke[]`) or `chat_cancelled`. |
| `seat` | `member`, `ev` | What a model at the council's table thinks and calls on the server, as it does it: `ev` is that model's own `thought` (with the `n_messages` it was asked with and the `duration_s` it took), `tool_call` or `tool_result`. A call the client runs for it comes as its own `client_tool_call`. It stays between the server and the client that asked: a shared conversation's guests and the mirror on other machines do not get it. |
| `council_ack` | `ack_id`, `round`, `answer`, `dissent[]` | **A council's vote came back split and it is blocked at its gate.** Answer on `/agent/council_ack`. It is never an approval to START — a council is convened deliberately — only whether to spend ANOTHER round. |

A message to the council's table ends in a `reply` whose text is every seat's answer, signed with its alias, and which carries `chatted: true` and `table`: `[{member, text, produced, passed, failed}]` in the order they spoke. A `failed` seat could not speak and its `text` says why. The member `claude-code` (or `claude-code:<model>`; `claude` for short) is the user's Claude Code: its row also carries `session`, to be sent back as it is in the next request's `council.sessions` (`{member: session}`), so that it goes on with its own conversation and is given only what is new. `thread` in the request is what was said at that table before, oldest first, as `{who, text}` with `who` = `"person"`, a seat's alias, or `""` for an entry that is already signed (an earlier answer of the whole table): the table keeps no state of its own in the MCP. The window sends the tab's conversation as the thread, so a model added to a conversation reads it from the start. A seat named `base` (the conversation's own model when the pool does not hold it) answers under its pool name or model id, which is also the `name` each `table` entry carries.

A council's terminal `reply` also carries `deliberated: true`, `placet`
(whether the last vote was unanimous) and `turn_record`: the
DELIBERATION — who examined the answer, what they argued, who voted and
why. It goes to the conversation's CONTEXT, not to the screen, which is the
same split `/multi` uses, so the model can answer «why did that member not
accept it?» later on. The answers are deliberately NOT in it — the final one
is the reply it hangs off, and a superseded draft was replaced on purpose.

Terminal, exactly one: `reply` (`reply`, `iterations`) · `cancelled` ·
`iteration_limit` · `error` (`error`, and `code` / `retryable` when the
server's failure has one). All four carry `turn_record` when there is one.

### Delegation, which is not about remote machines

When you list a tool in `delegate`, the MCP decides to call it and then hands
it **back to you** to run, so your interceptions survive — the GUI's embedded
terminal and its canvas. It happens on your own machine, every turn. The GUI
delegates `["*"]`; the CLI delegates nothing, because a terminal has no
terminal to intercept.

Three rules that are not optional:

- **`plan_and_orchestrate`, `intent`, `call_council` and `edit_my_config` are
  never delegated**, whatever you ask for (`fed_agent.NEVER_DELEGATE`): the
  orchestrator, the turn's intent list, the council and the config writer's
  consent live in the MCP only. Neither is any `wb_*` tool (the whiteboard
  store and its drawing jobs are the MCP's).
- **`hands_*` tools are never delegated** either: they keep turn state on the
  server (the machine's one hands session, the element ids they hand out, the
  events they emit), and through a client's bare `/call` every call would be a
  fresh session with no turn. A face asks for them like any other tool and the
  server runs them.
- **Execute delegated tools off the reader thread.** The orchestrator's
  sub-agents run in parallel and each may be waiting on one; doing it inline
  serialises them onto one pair of hands. Their `call_id` is namespaced per
  sub-task (`<sid>~<id>`) precisely so they cannot collide.

---

## `POST /memory/curate`

The facts half of the memory pass (`/memory/review` runs it too). Goes **fact by fact**: takes the fact's own words,
searches them in what was said *after* it was recorded, and only when something
turns up does it spend one model call asking "did this happen?". Minimum
context and a concrete question, instead of handing months of chat to a
model and asking what changed.

The quote is not written by the model. It is shown numbered lines and returns
**numbers**; the quote is assembled here, from the log. Making up evidence
stops being possible rather than being something the prompt asks it not to do.

`{"limit": 0, "kinds": [], "recheck_days": 21}` — `limit` 0 = self-sized (a
third of the pending pool), -1 = all, a number = that many; `kinds` empty = what
expires. Oldest expirable facts first (intentions and states, then durable ones
over 90 days).
A fact that has been asked about is not asked again for `recheck_days`.
Every fact carries a `life`: `permanent`, `relevant` or `volatile`, given by
the extractor when it writes it, or by the pass/hourly clock (one model call
per 30 facts) for the rest. Only permanent facts (and unsorted ones) ride in
every prompt; the others come in when the words of a message touch them, or
through `recall`. The clock (hourly, and at the start of `/memory/review`)
archives a volatile fact silent for `[MEMORY] volatile_days` (3) as action
`fade`, and turns a relevant one silent for `ask_after_days` (30) into a
pending `ask` proposal: accepting it archives the fact, rejecting keeps it and
restarts its clock. "Silent" = not stored again, not returned by a search, not
spoken of in the log. No model call for that. This clock is not run by
`/memory/curate`: what it faded or asked is reported by `/memory/review`
under `expired`.
Every model call here waits as long as the chat does (`[CHAT] timeout`), never
less than 60-90 s.
Returns `{asked, checked, traced, untraced, proposals[], reviewed[], no_trace[],
pool, pool_stats, pending}` (plus `errors` and `error_last` when reviews failed) —
including what it looked at and got nothing from, because a review that only
shows its hits cannot be judged. It writes nothing to memory: everything it
finds lands in the proposals below.

## `POST /memory/review`

**The whole weekly pass, on demand.** The same function the scheduler runs, so
a manual run and the scheduled one cannot drift apart. Split by
REVERSIBILITY, not by confidence:

- **Lessons are merged, and the merge is APPLIED.** Every move is recoverable:
  the superseded rules are deactivated (`stale`, recoverable) and never
  deleted, the consolidated one is a new row, and `/memory/autolog/{id}/undo`
  puts the group back whole. Waiting for approval on something one click can
  take back is friction that buys nothing.
- **Facts are proposed and then applied by the pass itself**: an expired or
  vacuous fact is ARCHIVED, never deleted, logged in `/memory/autolog` and
  undoable from there. What the model files with `propose_memory_change` during
  a conversation is different: it waits in `/memory/proposals` for your answer.
- **Duplicated facts the same way**: the model GROUPS facts that say the same
  thing twice, the proposal carries every involved fact verbatim as its
  evidence, and applying it merges — the freshest row is rewritten with the
  merged text and absorbs the rest, undoable like any other change. This keeps
  the always-injected facts index from swelling. The row that stays takes the
  package and the links of the ones it absorbs.
- **The graph is kept.** A fact that takes another's place (a newer truth at
  the write gate, a merge) takes its package and its links, and every link
  that pointed at the old one points at it. When what a fact says changes or
  the fact is deleted (the gate, `edit_fact`, `delete_fact`, `PATCH`/`DELETE
  /facts/{id}`, a sentence edited in the graph view, a fact this pass
  retires), the change is kept with the facts filed with it (its package, its
  links), and this pass judges them: ONE call puts every change kept since the
  last pass (what each fact said, what it says now) and the facts filed with
  them to the memory model, along with what was added meanwhile. What only held because of
  an old sentence is archived; what states one as if it still held is
  rewritten. A change this step makes is not followed further.
- **Loose facts are filed.** The facts in no package that no pass has looked
  at are put to the same call as the graph's Organize, and its packages and
  links are written (one `facts_arrange` entry in the autolog, undone whole).
  A fact is asked about once: left loose by the model, taken out by the
  person, or put back by an undo, it stays loose.

Nothing in this pass can delete anything — not as a policy a prompt is asked to
honour, but by which functions it calls.

It also runs by itself on a thread, set by `[MEMORY] auto_review /
review_every_hours / review_facts` in config.ini (see CONFIG.md).

`{"limit": 0}` (facts per pass, same meaning as in `/memory/curate`) →
`{at, lessons:{looked_at, merged[], deactivated}, sorted, expired:{faded, asked[]},
facts:{…as /memory/curate},
duplicates:{looked_at, proposed[]}, applied,
related:{changes, applied[], waiting}, arranged:{looked_at, filed, entry}}` — `applied` is what the pass
applied of its own proposals. The «🔎 Curate memory» button runs THIS
endpoint.

## `GET /memory/review/progress`

Where a running pass is, for whoever watches it (the window's pilot light):
`{running, phase: lessons|classify|facts|duplicates|apply|related|arrange, done, total, current,
elapsed, still, limit}`. `done`/`total` and `current` (the fact being judged)
move in the facts half; `still` is seconds since the pass last advanced and
`limit` how long one model call may take, so a stuck pass can be told from a
slow one. The scheduled pass reports here too.

## `GET /stats/tokens` · `POST /stats/tokens/reset` · `POST /stats/tokens/add`

The token meter: what each model has eaten, accumulated across restarts and
resettable. `GET` → `{since, total, models: [{model, name, sent, calls, prompt,
completion, total}], days: [{day, model, name, sent, calls, prompt, completion, total}]}`
— per-model totals most expensive first, PLUS the daily series: the store
keeps days (400 days of retention, oldest fall off), and weeks/months are
grouping, done in the page over this series. `reset` zeroes every row and
stamps `since`, so «how much since I started measuring X» always has an
answer. `add` takes `{model, prompt_tokens, completion_tokens}` — the GUI's
few direct model calls (session titles, the cron supervisor) report in
through it, so there is one meter. Counted at the funnels every call goes through
(`_llm_chat_with_tools`, `_llm_call_json`, Perplexity), keyed by the model id
the server says answered. A local server answers with the path of the weights
file, so the id it was SENT is kept beside it (`sent`, persisted), and `name`
is the alias of the config's `[MODEL:x]` whose model is that sent id (empty
when no section names it). Shown by **More → Token usage** on the line above the chat.

## `GET /memory/autolog` · `POST /memory/autolog/{entry_id}/undo`

What the pass did **by itself**, newest first, each with what it takes to put
it back: `GET /memory/autolog?limit=20` → `{entries[], pending_undo, last_run}`.

`POST …/undo` reverses one entry whole — the merged rule is removed and the
rules it superseded go active again, an archived or rewritten fact is as it
was, and the facts an arrangement filed have the package and links they had
→ `{ok, reactivated, removed}`. An entry
already undone is refused rather than applied twice.

## `GET /memory/proposals` · `POST /memory/proposals/{pid}`

What the weekly pass wants to change about your memory, and your answer. It
**proposes and never decides**: the pass reads the conversation log, and when a
stated intention looks resolved it files a proposal — with the LITERAL quotes
from the log that support it. Without quotes the proposal is refused at the
door: an old intention is not evidence that it happened.

`POST` takes `{"accept": true|false}`. Accepting is the only thing that touches
the memory (retire the fact, or replace it — "wants to visit Lisbon" becomes
"has been to Lisbon", and its kind stops being an intention). Rejecting is
remembered: the same proposal is never filed again.

## `POST /agent/tool_result`
`{turn_id, call_id, result}` → `{accepted}`. The result of a `client_tool_call`.
The loop is blocked on it.

**Read the answer.** `{"accepted": false, "error": "nobody is waiting (…)"}` means
this result went to an address with no reader — a `call_id` that is not the one the
loop filed, or a turn already cancelled or timed out. It is not a network hiccup:
the work was done and thrown away, and the turn behind it is either dead or about
to hang for the whole `client_tool_timeout`. Check the response and report it.

## `POST /agent/plan_ack`
`{ack_id, decision, feedback, goal, subtasks, allow_expand}` → `{accepted}`.

`decision` is `run` | `edit` | `cancel`. `feedback` is what to change, for
`edit`. `goal` is a definition of done for the whole plan, written in the
approval dialog; it reaches the turn that is already waiting. `subtasks` is **what you left in the
cards**: goals you rewrote, models and nodes you reassigned, minus the ones you
removed. An empty list is a legitimate answer — you emptied the plan, and the
orchestrator reads that as a no. `allow_expand` is the re-scaling tick, and it
is answered once, here: a plan can only grow by itself if you saw the box.

No answer within `[CHAT] plan_ack_timeout` (900s) cancels: losing a plan beats
fanning out to other machines with nobody watching. An unknown or expired
`ack_id` answers `{accepted: false, error}`.

## `POST /agent/council_ack`
`{ack_id, decision}` → `{accepted}`.

`decision` is `again` | `stop`. Asked ONLY when a council's vote came back
split, and never to start one: convening is deliberate, spending more
models on a matter that already has an answer is not.

No answer within `[CHAT] council_gate_timeout` (900s) stops the council and
hands back the answer with the disagreement signed by whoever holds it.
With no transport to ask on (`ack_mode` is not `stream`) or with nobody
watching (`unattended`), it is not asked at all and the same thing happens:
one round, and the dissent in writing.

## `POST /agent/stop`
`{turn_id, jobs, own_jobs}` → `{stopped, turn_id, killed, jobs_stopped}` (or `{stopped: false, error}`).
A kill, not a stop at the next checkpoint: the turn's open HTTP connections
are shut (a model's endpoint still thinking among them), every process it
started is killed with its whole group (a command, the browser of
`scrape_url` or `browse_web`), its asyncio tasks are cancelled, and nothing
new can start inside it. `killed` counts `{sockets, processes, tasks}`. A
`/call` that carries the `turn_id` of a live turn is part of it. The
background jobs and watches of the turn's conversation are stopped too, and
`jobs_stopped` lists them: left alive, one would wake the conversation later
with a turn nobody asked for. With `jobs: false` they are left, and with
`own_jobs: true` besides, only what this turn started is stopped: another turn
of the same conversation goes on. `/agent/turn` takes the `turn_id` from the client, so a Stop can
reach the turn before its first event. A client that cuts the stream kills
the turn the same way.

## `POST /agent/hands`
`{turn_id?, action, rect?}` — the person's control over the desktop hands from outside the turn: `pause` (every `hands_*` call waits), `resume`, `stop` (every further call refuses; the turn itself is stopped with `/agent/stop`, as always) `status`, or `hud` with `rect: [x, y, w, h]`: where on the desktop the face's own control is, so that its words are not read as part of the screen and no press lands on it. Empty `turn_id` addresses whoever holds the hands. Answers `{ok, turn_id, actions, paused, stopped}` or `{ok: false, error}` when nobody holds them.

## The agents at work: `GET /agent/siblings`

`GET /agent/siblings?since=` → `{agents, story, n}` (`siblings.py`): every turn alive and the last turn of each conversation (id, conv, title, parent for a plan's sub-agent, live, what it is doing, its intent list, the files its calls named), and what passed between them after `since`: `met` (two on one file), `told` (a message, `read_now` or waiting for the next turn), `changed` (a list that changed after a message), `concluded` (what a council came to), `asked`, `answered` and `failed` (work asked of an agent on another machine). `kind` is `council` or `seat` for those, `far` for a child on another machine that has a card (with `card` and `online`), and `key` names the same agent from one turn to the next. `n` is the `since` of the next poll.

Every line carries the `case` it belongs to: all that came of one request, on whatever machine. The first of a case carries `why`, the words it began with; a line `joined` says the `case` is part of `into` from then on. `wt` and `ot` are the turns at its two ends, `wk` and `ok` what goes on at each end from one turn to the next: with them the way back from any line is found (`agent_cases.py`). The lines are kept in the vault for 30 days, at most 2,000, and travel to the person's other machines.

`POST /agent/siblings/forget` with `{case}` takes a case out, on every machine: `{ok, forgotten}`.

## Background jobs: `GET /agent/background` · `POST /agent/background/watch` · `POST /agent/background/stop` · `POST /agent/background/done` · `POST /agent/window/result`

Work that goes on without the turn (`hoplita_background.py`): a tool started with `background_run`, a watch on a file, a command or a tool (`background_watch`), the shell runs they hold (`exec_command`). Every job belongs to the conversation that started it — the turn's `session_uuid`, or its `session` key for a tab never saved — and what it has to say goes back there: into a live turn of that conversation through the same door as `/agent/inject` (`kind: "background"`), or, with no turn running, onto the poll below for the face to start the conversation's next turn with.

- `GET /agent/background?conv=&tab=` → `{jobs, ceiling}`: every job, or a conversation's (id, kind, label, tool, state `live|done|failed|stopped|lost`, age, rounds, fires, last probe, output file).
- `POST /agent/background/watch` `{conv, tab, label, every_s, file | command [+cwd] | tool + arguments | terminal [+text], wake, until_s}` → `{job_id, label, every_s, wake, now}`: the person's `/watch`, bound to the tab the face names.
- `POST /agent/background/stop` `{job_id}` → `{stopped: [ids], found}` or `{conv, tab}` → `{stopped: [ids]}`: one job, or every live job of a conversation (its tab closed).
- `POST /agent/background/done` `{job_id, result, error?}` → `{accepted, state}`: the face ran a delegated job's tool and this is its result. Refused (`accepted: false`) for a job stopped meanwhile: its result has nowhere to go, as asked.
- `GET /agent/background/events?conv=&tab=` → `{events, live}`: ONE conversation's pending reports, for a face that holds that conversation and has no tab strip to drain everything for (the CLI polls it between turns). Polling it claims the conversation for half a minute, so the general drain on `session-events` leaves its events alone.
- The poll `GET /agent/session-events` carries `background` (the reports no live turn took, each with `conv`, `tab`, `what`, `text`, and `message` already framed for a new turn) and `background_live` (`[{conv, tab, n, labels}]`, for the strip's eye), and `window_calls` (`[{id, conv, tab, tool, args}]`): a watch on a terminal reads it through the window, which runs the tool (`terminal_screen` or `terminal_tabs`) in the tab of that conversation and answers `POST /agent/window/result` `{id, result}` with the result as JSON text. With no window polling for five seconds, a terminal watch reads an error.
- A `terminal` watch reports when the terminal comes to rest (its screen the same as the round before) or, with `text`, when the screen shows it; not when it starts moving again. Closing HOPLITA ends its jobs, as a Stop does: at the next start the runs alive at the time are marked lost and the watches stopped, without a report, so no conversation is woken by them.

## A conversation sent or shared: `/agent/conv/…`

| Endpoint | Body | What it does |
|---|---|---|
| `POST /agent/conv/copy` | `to`, `title`, `history`, `html`, `canvas`, `tools` | Sends a copy. `tools` is what the tools did, by turn, as a saved conversation keeps it. Over one envelope (about 3.4 MB packed), the tools, the canvas and then the history are left out, and `dropped` says which. |
| `POST /agent/conv/invite` | `conv` (new if empty), `to`, `mode` (`write`/`read`), `title`, `html`, `canvas`, `history`, `tools` | Invites a contact to a conversation hosted here. Returns `conv` and `guests`. |
| `POST /agent/conv/state` | `conv`, `html`, `canvas`, `title`, `history`, `tools` | The whole conversation to every guest, after a turn. |
| `POST /agent/conv/say` | `conv`, `text` | A guest writing; refused when invited only to watch. |
| `POST /agent/conv/remove` · `POST /agent/conv/leave` · `POST /agent/conv/end` | `conv` (+ `handle` to remove) | The host takes a guest out, a guest leaves, the host ends it. |
| `GET /agent/conv/offers` | — | Copies and invitations waiting in the mailbox: `id`, `kind`, `from`, `title`, `mode`. |
| `POST /agent/conv/take` | `id`, `accept` | Opens one (its `history`, `html`, `canvas`, `tools`; an invitation also joins, giving `conv`, `host`, `mode`) or declines it. Either way it leaves the mailbox. |
| `GET /agent/conv/hosted` | `conv` | Its title and guests. |

What arrives comes through `GET /agent/session-events`: `conv_offer`, `conv_state` (`html`, `canvas`), `conv_event` (`ev`, a turn event of the host's), `conv_say` (`from`, `text`) and `conv_end` (`from`, `why`: `removed`, `left` or `ended`).

## `POST /agent/inject`
`{turn_id, message, kind}` → `{injected}`. Says something to a turn that is **already
running**: the text is appended as a user message at the top of the next
iteration and the stream emits `injected`. `kind` is `user` (the default:
what the person typed, framed as an aside) or `background` (a background
job's report the face hands to the live turn, framed as such). `{injected: false}` means that turn
is not running — queue the message instead. `{turn_id, message, withdraw: true}`
→ `{withdrawn}` takes a message of the person's back out of the mailbox while
the loop has not read it; `withdrawn: false` means it already reached the model
or the turn is gone. At a table's turn (`council` with `mode: "chat"`), `seat`
is the model the words are for: they enter while it is the one answering, and
`{injected: false}` says it is not.

## `POST /agent/forget`

`{ids[]}`: a conversation that was not kept (`log: false`) is over; `ids` are the ones it went by (`session`, `session_uuid`). What the server still held of it in memory goes: the full texts of its big results, its jobs, its picture of the memory. The pictures made for it go too, unless `keep_files`. Answers `{ok, gone}`.

## `POST /anonymous`

The anonymous conversations the person keeps to go on with, in a store of their own in the vault. They are not synced, not in the searchable log and not behind any tool, so no other conversation reads them. `{do, …}`:

| `do` | With | Answers |
|---|---|---|
| `list` | | `{sessions[]}`: what they are, without what was said |
| `load` | `uuid` | `{session}`, and the full texts of its big results back in the process |
| `save` | `session` | `{ok, uuid}` |
| `star` | `uuid`, `starred` | `{ok, starred}` |
| `search` | `query` | `{moments[]}`: the ones that say every word |
| `delete` | `uuid`, `files` | `{ok}`; with `files`, the pictures made for it too; the row is gone, no tombstone |

## `POST /agent/memory_snapshot`
`{session, action: "reset"}` → `{reset, held}`. Drops a conversation's MEMORY
PICTURE. The first turn of a conversation (identified by `session`) freezes the
facts catalogue and the project memory block in the system prefix; every later
turn reuses the very same text, so the top of the prompt never moves and the
backend's prefix cache serves. What memory extraction writes during the
conversation shows up in the NEXT conversation — or after this reset, which the
GUI sends when a tab is reset or closed. A turn with no `session` computes the
blocks each time and places them at the end.

## `POST /agent/qa`
`{request, reply, tool_trace, endpoint, given?, prior?, asides?}` → `{ok, why, next, mode}`. `asides` is what reached the agent while it worked, `[{"kind": "user"|"background", "text"}]`, shown to the reviewer as evidence. Reviews an
answer produced **outside** the loop. A reviewer that fails or answers without
an object gives `ok: null` (no verdict, never an approval); with no model to
review at all the answer is `{ok: true, why: "", next: ""}`, so a missing
reviewer never blocks a good answer.

## `GET /agent/context_limit`
`?base_url=&api_key=&model=` → `{limit, source}`. In order: `[MODEL:x]
context_length` for the pinned alias, then what was already found for that
endpoint and model (`source: "cache"`), then the server itself (llama-server
`/props`, Ollama `/api/ps`, `/v1/models` as vLLM and other OpenAI-shaped
servers answer it, then text-generation-inference `/info`), then `[CHAT]
context_length` as a last resort. A leftover `[CHAT] num_ctx` is not read:
it answers `limit: 0` with a `source` saying to rename it. That order matters with a pool: one global number cannot describe
several windows. Cached per endpoint+model for a minute, then asked again: a
server restarted with another window (llama-server `-c`) is believed on the
next turn after that, with no restart of HOPLITA.
`limit: 0` means it could not tell — fall back, do not invent.

## `GET /agent/prompt_budget`

`?text=hello` → `{question, total_tokens, deferred_schemas, messages:{tokens,chars,blocks},
tools:{carried,of,tokens,heaviest[]}, by_block[]}`. **Where the tokens of a
«hello» go**, before blaming any part of it. Runs the real `prepare_turn_messages`
and assembles the tool payload the turn would actually carry — with deferred
schemas on that is a dozen manuals plus the shelf, not the whole registry.

`by_block` names each block by its own first line, heaviest first, so the facts
catalogue, the shelf and the identity prompt are separate numbers instead of one
total nobody can act on. Read-only: it prepares a turn and throws it away.

## `POST /memory/distill`
`{history, kinds:["facts","lessons"]}` → `{facts:N, lessons:N}`. Mines a stretch
of conversation for durable facts about the user and behavioural lessons, and
stores them. Chunked at ~6000 chars on message boundaries, each chunk told what
the previous ones already found.

## `POST /memory/compact`
`{messages, keep_recent, summary, endpoint, conv, turn_id}` → `{compacted, messages, replaced,
summarised_total, since, tokens_before, tokens_after, recent_tokens,
recent_heaviest, why}`. Replaces the old part of a conversation with a
summary; the originals stay where they were, as rows of the conversation log.
The old part is summarised in slices of whole messages, the running summary
carried into each next slice, so a heavy head (tool results included) is
covered whole — nothing of it sits behind a fixed cut. `summary` is a summary
the face already has (the reply of a `compact: true` turn); without it the MCP
writes one. `conv` lists every id the conversation answers to, so what the
compaction archives belongs to that conversation and goes with it. With a
`turn_id`, `POST /agent/stop` with that id kills it: the history comes back
untouched, with `stopped: true`. Call this BETWEEN turns only, never while a loop is reading the
history: the GUI decides on the turn's first token report and compacts when the
turn has ended, with that tab's input blocked and its queue held (a `/compact`
typed during a turn waits in the tab's queue).
If the summary fails it returns your history untouched and `compacted:false`:
a half-summarised context is worse than a long one. **Say the sizes**:
`tokens_before` → `tokens_after` (estimates), and what the recent window that
stays untouched still weighs (`recent_tokens`) with its three heaviest blocks
(`recent_heaviest`: `{role, head, tokens}`), so a compaction that left the
recent window heavy can be told apart from one that did nothing.

## `POST /agent/context_map`
`{messages, code_project?}` → `{total_tokens, history: {messages, tokens,
by_role}, messages: {tokens, chars, blocks}, tools: {carried, of, tokens,
heaviest}, by_block: [{role, head, chars, tokens}], deferred_schemas}`.
What the face's NEXT prompt weighs, block by block, heaviest first: the
history is prepared exactly like a turn (fixed blocks, memory, skills, code
note) and thrown away. Estimates at ~4 chars per token; the meter has the
measured figure. Read-only. The faces expose it as `/context`; `GET
/agent/prompt_budget?text=` is the same weighing for a bare question.

## `POST /code/judge`

The Verify page's judge. Body: `{command, expect, output}` — `expect` is an
expectation **in words** («no errors», «go from 50 to 60 tok/s»); a model
reads the output and says whether it holds. Returns `{judged, ok, why}`:
`judged:false` (with `ok:null`) means nobody could judge — no endpoint, or an
unreadable answer — and the caller must say so instead of inventing a verdict.
Same judge the agentic loop's `verify_goal` uses.

## The whiteboard canvas: `GET /wb/app` · `/wb/api/…`
The page the CODE tab's 🧭 whiteboard page loads, and its reads, all at a whiteboard's pinned commits.
- `GET /wb/app?id=<id>&lang=<xx>` the canvas (no id: the list, the project at `root=` first); `GET /wb/static/…` its assets; `GET /wb/api/strings?lang=` the page's words (keys `wbc.*` of `lang/*.json`).
- `GET /wb/api/list[?project=|?root=]` · `GET /wb/api/{id}?version=` · `GET /wb/api/{id}/history`.
- `GET /wb/api/find?root=&what=[&ref=][&since=&until=]` → `{whiteboardId, running, head}`: the whiteboard of that kind for that project (`overview`, `commit` at HEAD or at `ref`, `changes`, `incoming` at `ref`, `history` over `since`–`until`), if one with content exists, and the job drawing that kind right now — what the page's buttons open before drawing anything.
- `GET /wb/api/months?root=` → `{months}`: the months the checkout's history has commits in, what a `history` may span. `GET /wb/api/{id}/periods` → `{periods, grain}`: a history whiteboard's periods, each with its commits.
- The repository itself, no whiteboard needed: `GET /wb/api/repo/log?root=&skip=0&n=60` → `{commits: [{sha, parents, author, date, subject, whiteboardId}], more}` (newest first, `whiteboardId` the one that explains that commit, if any; `n` at most 200) · `GET /wb/api/repo/files?root=&commit=` the files one commit changed against its parent (`commit=worktree`: the uncommitted work against HEAD) · `GET /wb/api/repo/filediff?root=&commit=&path=` → `{path, mode, status, previousPath, rows, bands}`.
- `GET /wb/api/{id}/staleness` has the code moved on: `{kind: overview|changes|commit|history|scratchpad, updatable, stale, pinned, current, ahead, worktreeChanged}` — a review of one commit is never `updatable`.
- `POST /wb/api/draw {root, what, model?, whiteboardId?, ref?, since?, until?, blocked?, remoteOk?}` an agent draws one in the background with `model` (a pool alias; `base` or empty = the base) (`what`: `changes` · `commit` (`ref`: a commit sha, else HEAD) · `overview` · `incoming` (`ref`: a branch under `refs/hoplita/incoming/`) · `history` (`since`, `until`) · `update` with `whiteboardId`, which brings that whiteboard up to date and is done only when it is no longer behind · `redraw` with `whiteboardId`, which draws it again from scratch reusing nothing read before, as a new version; one job per project and kind at a time) · `GET /wb/api/draw?root=` the jobs (`state` running/done/failed/cancelled, `whiteboardId` as soon as it exists, `alias` and `model` it draws with, `error`: `no_changes` / `no_parent` / `model_unknown` / `up_to_date` / `not_updatable` / `still_behind` / `empty` (it read and wrote nothing; the empty whiteboard is removed) or the reason) · `POST /wb/api/draw/{job}/cancel`.
- `GET /wb/api/{id}/watch` NDJSON: the snapshot (with `activity`) at once, then one line per change; a slow reader gets only the newest.
- `GET /wb/api/{id}/peek?file&startSide&startLine&endSide&endLine[&repositoryId&head&base]` the aligned rows of one selection ±3 (structural with diffr, else textual).
- `GET /wb/api/{id}/files` · `GET /wb/api/{id}/filediff?path=` every row of a file with diffr's collapsed bands · `GET /wb/api/{id}/file?file&side` · `GET /wb/api/{id}/commits`.
- `GET|POST /wb/api/{id}/progress` changed lines per file and lens, viewed marks (`{path, viewed, lensId?, ranges?}`).
- `GET /wb/api/{id}/resource/{rid}` a retained trace, image or map · `POST /wb/api/{id}/copy-context` the text "Copy for agent" puts on the clipboard.
- `GET /wb/host/{action}` answers 204: the page asks the application for `open` / `copy` / `external` by navigating there, and the host intercepts it.

A turn that creates or opens a whiteboard emits `tool_progress` with key `wb.open` and `args.id`; the GUI shows the tab.

## The memory graph: `/memory/graph…`
The facts as packages and lines, for the memory page's Graph view. A package is a fact's `group` (a path, `food/japanese`, at most three levels) and a line is one of its `links` (`{to, label}`), both written on the fact itself; where things sit on screen is this machine's alone and never travels.
- `GET /memory/graph` → `{groups: [{id, label, parent, count}], nodes: [{id, text, group, life}], edges: [{from, to, label}], view: {positions, folded}, can_undo, can_redo}`: the live facts.
- `POST /memory/graph/op` one edit, answered with the graph as above (or `error`): `{op: "move", id, group}` (`""` takes it out of every package) · `{op: "rename", group, to}` (a package and everything in it; moving it inside itself is refused) · `{op: "unpack", group}` (its facts and sub-packages go up one level) · `{op: "link", from, to, label}` (adds, or relabels an existing line) · `{op: "unlink", from, to}` · `{op: "text", id, text}` · `{op: "forget", id}` or `{op: "forget", group}` (the fact, or every fact inside the package, off the memory; `n` says how many) · `{op: "remember"}` (puts back what was forgotten last, with its links, for a minute after it).
- `POST /memory/graph/view {positions, folded, step?}` keeps how this machine left the view: `positions` maps `pin:f:<fact id>` or `pin:p:<package path>`, a node put somewhere by hand, to `[x, y]`; `folded` lists the packages shown as their hub alone, as `c:<path>`. Everything else is laid out by the page each time, the same way for the same memory and window. With `step: true` it is a change that Undo takes back.
- `POST /memory/graph/organize {}` a model proposes packages and lines for the facts that sit in no package yet, and nothing is written: → `{proposal, preview: {path: [texts]}, links_preview: [[text, text, label]]}` (or `message` when there is nothing to arrange). `POST /memory/graph/organize {apply: proposal}` writes it.
- `POST /memory/graph/undo` takes back the last change made on the graph (an edit other than a sentence or a forgotten fact, an arrangement applied, boxes moved) and `POST /memory/graph/redo` puts it again; both answer with the graph. The last 40 changes are kept.
- `GET /memory/graph/app` the page (`?still=1` draws it with no moving light); `GET /memory/graph/static/{name}` its files; `GET /memory/graph/i18n` its words (keys `mg.*`).

The prompt's catalogue of facts shows packages as headings with their facts indented under them and a line as `→ label [id]` after its fact; the block of facts for this message is laid out the same way, and holds what the message's words found, then for each find (strongest first) the facts linked to it either way and the rest of its package, then the facts of a package the message names.

## Distributed autoresearch: `/ar/…`
The window's side of the research cards (see TOOLS.md, 🧪). Errors come back as `{error}` with status 200.
- `GET /ar/cards` → `{cards: [{key, objective, owner, solo, judged, metric, platform, standards, joined, mine, loop, phase, finished, story, platform_misses}], me}`: the cards this node holds, and this node's handle (empty outside the federation); `story` tells each in numbers: `start`, `best` (the metric where the best kept change has it), `gain_pct` between them, `spark` (the best so far after each attempt, up to 40 points), `attempts`, `kept`, `last_ts`; `phase` is what the running loop does now. `GET /ar/card?key=<id@version>&last=20` one whole: `card`, `standards` (`seq`, `explanation`, `gain_pct`, `author`, `verifiers`, `line_survived`), `claims` (`status` ready / sent / stale / not sent / superseded / refused / standard / local, `server_id`; `standard` with its `seq` when this node's own claim became that standard), `attempts` (`status` keep / discard / refused / crash / verify), `loop`, `solo`, `platform_misses` (what this node lacks to run the card: its platform, the model its evaluator measures with, a container runtime when it runs in one).
- `POST /ar/card/publish {card}` the owner signs the card with this node's key, puts it on the federation server and holds it, joined → `{key}`. A card with `solo: true` is held here only, signed when this node has a key, never sent; it needs no verification, joins, visibility, expiry or risk notice, and its `evaluator.runner` may be `host` (the command on this machine, on copies of both trees, with `AR_STANDARD`, `AR_CANDIDATE` and `AR_OUT` and a few plain variables of the environment). `evaluator.model` names the model it measures with (a pool alias or the model id an entry serves), handed over as `OPENAI_BASE_URL`, `OPENAI_API_KEY` and `AR_MODEL`; `evaluator.gpu: true` needs a GPU: NVIDIA's for a container (passed in as `--device nvidia.com/gpu=all` on podman, `--gpus all` on docker), NVIDIA's or Apple silicon's for the `host` runner. `POST /ar/pin {repo}` → `{repo, commit}` the repository's current commit; `POST /ar/pin {image}` → `{image}` the image by digest, pulled on this machine when it is not there yet.
- `POST /ar/loop {key, action: start|stop, model?}` stop and go (`model` a pool alias, `base` by default) → `{state, wanted, model, since}`. A loop left running starts again with its model when the MCP comes back.
- `GET /ar/explore?q=` the cards the federation server lets this node see, with `membership` (joined / pending / denied / null) and `held`. `GET /ar/peek?key=` one of them read whole before joining: `{card, owner, members, membership, standards, finished, finish_note, held, platform_misses}`, the card as its owner signed it with the signature verified here (one whose signature fails comes back as `{error}`). `POST /ar/join {key}` → `{status}`: `joined` fetches the card, verifies the owner's signature and the standards so far; `pending` waits for the owner. `POST /ar/leave {key}`.
- The owner: `GET /ar/members?key=` who asked and who is in · `POST /ar/decide {key, handle, allow}` · `POST /ar/finish {key, note?}` (a solo card is finished here).
- `GET /ar/attempt?key=&id=` one attempt whole: `status`, `description`, `reply` (what the model said), `why`, `gain_pct`, `ci95_pct`, `value` and `base_value` (the metric's own value with the change and before it), `samples` (`standard`, `candidate`), `constraints`, `eval_log` (the evaluator's output, its tail), `diff` (the change over the last kept state, new files included), `trace` (`thoughts`, `tools` with their arguments, `prompt_tokens`, `model_calls`), `duration_s`. `GET /ar/card` lists attempts light (without `diff`, `samples`, `eval_log`, `trace`, `reply`), each with its `id`, and adds `series`: every attempt of the card, light, for a curve; its `loop` carries `live` while the loop runs (`phase` starting / proposing / measuring / verifying, `attempt`, `tool`, `tokens`, `since`).
- `POST /ar/design {repo, messages, model?, draft?, door?}` → `{say, card, explanation, evaluator_py}`: one turn of the conversation that designs a card. `messages` is the conversation so far, oldest first, each `{role, text}` with `role` `person`, `model` or `try` (a try of the evaluator, which the model reads to fix it); `draft` the card as it stands, with its `evaluator_py`; `door` `mine` (a solo card, its evaluator on this machine) or `network` (a card for the federation, its evaluator in a container with `python:3.12-slim` pinned by digest, owned by this node, which must be in the federation). The pool model `model` (`base` by default) reads the git repository at `repo` in one agentic turn whose tools only read inside it and answers with a message (`say`) and, when it has one, the whole `card`, `null` while it asks. The card starts at the repository's commit; its evaluator travels inside it (`evaluator.script`); `evaluator.model` names the same model when the script measures with one, and `judge` (`criteria`, `model`, `use`) when better is a matter of reading. On the network door models are named by the model they serve. Nothing is published or run. `POST /ar/try {card}` → runs the card's evaluator once on its baseline, the same tree on both sides, before anything runs on it (and its judge, when it has one): `{ok, value, value_again, samples, constraints, failed, judged, spread_pct, zero, noisy, log, duration_s}` (`spread_pct` is half the rule's 95% interval for this measure, `noisy` when it reaches the card's minimum gain), or `{ok: false, error, log, duration_s}` when the evaluator fails; a card that does not validate, or that this machine cannot run, comes back as `{error}`.
- `POST /ar/export {key}` → `{standards, patch, branch, repo}`: the card's current standard as one patch over the baseline, and, when the baseline is a repository on this machine and there is a standard, a branch `ar/<id>-v<version>` there at the standard.
- `POST /ar/ask {key, question, history?, model?}` → `{say}`: a question about a card answered by the pool model `model` (`base` by default), which has the card (without its evaluator's script), its standards, the loop's state and its last attempts in front of it; `history` is the conversation so far, each `{role: person | model, text}`.
- `GET /ar/models` → `{models: [{alias, model}]}`: the models this node's loops and evaluators may use, each pool alias and the model it serves, `base` first. `GET /ar/children` → `{children: [{handle, online}]}`: the children of this identity whose research a window may drive (empty without a federated identity).
- `/child/<handle>/ar/<path>`, `GET` or `POST`: the same `/ar/` request, asked of a child of yours: it reaches the child's own server through the federation, sealed, and comes back as that server answered it, so a window runs challenges on the child's machine, its models and its hardware. Only `/ar/` paths (any other is refused, 403, here and on the child, and never run there as a turn) and only a child of yours (404 otherwise); a child that answers with a turn of its agent instead, a HOPLITA that does not serve it, is cut and said (502).
- `POST /ar/judge {criteria, items, model?, context?}` → `{scores: [{id, score, why}], model}`: attempts at the same goal scored from 0 to 1 against criteria in words, side by side, by the pool model `model`. `items` is `[{id, content}]`, `content` a text or a list of chat messages (a trajectory); `context` what every attempt shares. The judge a judged card uses, on its own: a trainer's reward, or any comparison of attempts.
- Cards: `evaluator.script` (Python source run beside the two trees; `evaluator.command` may then be left out), `judge` `{criteria, model, use: metric | constraint, repeat}` (each case judged `repeat` times, 2 by default, the order turned around each time; a judged metric is better when higher), and the evaluator's `AR_OUT/evidence.json` `{cases: [{case, input?, standard, candidate}]}` for the judge (up to 40 cases). `result.json` may carry `"paired": true` (the two lists are the same cases in order; the rule's interval is then the one of the per-case differences), `"scale"` (the measure's whole range, 1 for a share from 0 to 1: gains are then counted in percent of that range, so the measure may start at zero; a judge's score always has scale 1) and may leave `metric` out when the judge gives it. An attempt whole adds `judged` `[{case, standard, candidate, why}]`.
- Cards measured one version at a time: `evaluator.sides` `each` (default `both`) runs the evaluator on one version per run, found in `$AR_TREE` (`/ar/tree` in a container), and its `result.json` is `{metric: number or [numbers], constraints?, same?: {name: value}, scale?}`. `same` holds what must not change (outputs on fixed inputs, checksums, numbers): each name becomes the constraint `same as the standard: <name>`, held to the baseline's values within `evaluator.tolerance` (0 by default; numbers, lists and objects compared throughout). `evaluator.rounds` (1-50, default 1) runs each version that many times. The version compared with is measured once and kept per its files (its git tree, so a rebase or a new standard holding the same files keeps it) and per how the card measures (a kept attempt's measure becomes its version's); the next candidate runs alone, stops after a first run that fails a condition, changes what must stay the same or does no better, and a win against a kept measure is measured again with both versions turn and turn about, each round's two means a pair, before it counts. A judged card measures both at once. `evaluator.keep_work` (host runner only) keeps each side's copy of the tree between runs and copies again only the files that changed, with a fresh time, so a build inside it redoes only what a change reaches. An attempt adds `rounds` `{standard: n or "kept", candidate: n, side_by_side?: "new" (no kept measure of the version to beat) or "won" (a win confirmed)}`. With `keep_work`, `$AR_<NAME>_CHANGED` (`AR_TREE_CHANGED` for one side) names a file listing the paths changed since the last run in that copy, so an evaluator whose build would miss a change (a Makefile, flags) can start it afresh.
- `POST /ar/sync` reads the federation's feed now instead of at the next tick (every 30 s): new standards are verified and applied (by the loop's own thread while it runs), a finished card stops its loop, the owner's decision on this node is taken in. `POST /ar/verify {key}` says this node is working on the card, and reproduces one claim the server gave it now and sends the signed check → `{result}` (`null` when none is given); a claim whose evaluator fails here is handed back for another node. Refused while that card's loop runs, which verifies between its attempts and tells the server it is working on the card at every read of the feed.

## Review and improve: `/review/…`
The window's side of the review queue (see CONFIG.md, `[REVIEW]`). An item is `{uuid, kind: conversation | turn, session, title, note, state: asks | queued | reviewing | done | failed, created, reviewed_at, error, findings}`; `moments` how many moments of friction the review found; a finding is `{id, kind: lesson | skill | bug | model | none, at, request, what, quote, cause, fix, check, state: pending | applied | dismissed | dropped}` (a `none` finding, nothing worth fixing or no usable diagnosis, is always `dropped`), `fix` being `{text}` for a lesson, `{title, content}` for a skill, `{report}` otherwise, and `check` `{state: better | no_change | worse | unverified | not_applicable, standard, candidate, why, standard_attempt, candidate_attempt}`, each attempt `{reply, ran, would, error}` (`ran` the reads it made, `would` what it would have done and was not run).
- `POST /review/mark {uuid, on: true, note?}` a saved conversation into the queue (`on: false` takes a queued or failed one out) → `{ok, id, state}`. `POST /review/conversation {messages, note?, title?}` one that is not saved, with a copy of what was said. `POST /review/turn {messages, note?, title?, session?}` a thumbs-down: the conversation up to the rated reply; the turn reviewed is its last. `POST /review/save_chain {kind: "skill"|"lesson", request, chain, answer?, title?, session?}` keeps a turn's route that worked: the model writes it up from the request and `chain` (as the `reply` event gives it) and it waits among the proposals, pending, with `saved_route` (the tools in order) → `{ok, id, fix}`.
- `GET /review/items` → `{items}` (without the copies of the conversations) · `GET /review/proposals` → `{proposals}`: the pending findings, each with its `item`, `title` and `session` · `GET /review/status` → `{counts, pending, busy: {id, stage, since} | null, enabled, quiet_minutes}`.
- `POST /review/decide {item, finding, action: apply | dismiss}` → `{ok, state}` · `POST /review/remove {item}` · `POST /review/now {item?}` → `{started}`: review the next queued item, or the one named, now, in the background.
- `POST /review/approve {item}` the person's yes to review a turn whose state is `asks` (its quality review called the work improvable) → `{ok, state}`.
- `chat_session_list` carries each conversation's `review` state (empty when it was never queued).

## What waits for the person: `GET /attention`
→ `{memory, review, queued, asks, total, latest}`: the memory pass's pending proposals, those of Review and improve, the items queued, the ones that wait for a yes to be reviewed, `total` of what waits (`memory + review + asks`) and `latest`, when the newest arrived (epoch), so a face shows it has news until it has been looked at.

## Messages the loop writes to the model, and how they are marked
Everything the harness itself tells the model — a nudge, a gate, the final-answer pass, the date block — is a `user`-role message (chat templates such as llama.cpp's and MLX's accept one system message only), so it opens with a tag that says who is speaking: `<INTERNAL HARNESS MESSAGE — no human wrote this; …>`, and the QA reviewer's verdicts with `<AUTONOMOUS QA REVIEWER, NOT THE USER>`. `fed_agent.harness_msg(text)` builds one, `is_harness(message)` recognises one, and `user_said(message)` is the single reader that returns only the words a person typed in a message (no memory catalogue, no date block, no attachments' text). A third face that injects its own blocks should mark them the same way; the date rides as a bracketed `[TODAY]` block in front of the question.

## `POST /call`
`{tool, arguments, code_project?, turn_id?, background_job?}` → `{tool, result, duration_s}`. One tool, no
loop. If the tool turns out to be an orchestration it gets the safe context:
nobody to ask, so a local plan runs and one reaching other machines is
cancelled. `code_project` is the project open in the calling tab: with it, the
code/git tools and the shell-family file tools read an empty, `.` or relative
`path` inside that project (absolute paths are left alone). A delegated tool
reaches `/call` in its own request, so the turn's project has to travel with
it — the GUI sends it on every call. `turn_id` ties a delegated call to the
turn it belongs to, so tools that need the turn's state (attached images, the
working memory) find it. `background_job` is the id of the background job a
delegated `background_run` tool runs for, so a stop of that job reaches its
process.

## `GET /tools` · `GET /health`
`/tools`: the firewalled tool list in OpenAI format. `/health`: liveness and
which build is answering — `{status, version, label, started, pid, source,
platform, tools, tool_count, experience_count, notes_cats, cred_sites}`.

## `GET /fence/state`

What this machine can do with a tab's commands. `{"ok", "net", "hide", "abi", "why"}`: `ok` = it can fence them (Landlock on Linux, Seatbelt on macOS), `net` = a fence can also close the network (macOS; Linux 6.7+, Landlock ABI 4), `hide` = a fence can also hide folders (`fence.hide`), `abi` = the Landlock version (0 on macOS), `why` = why not. A turn carries the tab's fence as `fence` in `/agent/turn`: `{"write": [folders], "net": bool}`, or null.

## `POST /agent/tab_policy`
`{tab, conv, opened: [...], blocked: [...], fence, code_project}`: what one tab
opens over the global firewall, what it blocks on top, and the fence of its
commands. `tab` is the `session` its turns carry. The GUI sends it when any of
them changes and when a saved tab comes back: a turn of that tab that is
working, its sub-agents, and its background jobs and watches follow it from
their next step. `live` in the answer is how many turns took it. `blocked` left
out leaves theirs as it was. A turn starts with its own (`opened_tools`,
`blocked_tools`, `fence`).

## `GET /firewall` · `POST /firewall`
`{blocked: [...], off: [...], all_tools: {name: description}}` (`off`: what is off
in effect, with the tools that open a blocked door under another name) and, to set it,
`{blocked: [...]}`. The whole catalogue travels WITH its descriptions because
the screen that shows it groups by FAMILY — one tri-state tick per family, so
a policy is a handful of clicks — and searches by what a tool DOES on top of
that. The taxonomy is client-side (`tool_families.tool_category`): rules over
the registry, not a table of names. Persisted encrypted (store
`firewall`) and enforced on every route — `/tools`, `/call`, the loop,
delegation, a child's pack.

## Jobs this server runs on its own clock (`/cron/...`)

A window's scheduler hands each due job to the server as a turn; these are the
jobs the server runs itself, with no window: every job a child holds for
itself, and on any machine a job with `runner: "mcp"`. Each run is an
unattended `POST /agent/turn` of this server (`job_id` set, the job's `model`
as its endpoint), and its answer goes to the job's log here. A window's
`get_due_jobs` never returns them.

- `GET /cron/jobs` → `{jobs: [{id, name, instruction, schedule_type, interval_minutes, fixed_datetime, daily_times, weekdays, enabled, model, last_run, next_run, run_count, running, last}]}`, `last` the newest log entry `{timestamp, status, result}`.
- `GET /cron/log?job_id=&last=50` → `{job_id, log}`, oldest first.
- `POST /cron/add {name, instruction, schedule_type, interval_minutes?, daily_times?, weekdays?, fixed_datetime?, model?, enabled?}` → `{ok, job}`: `schedule_type` one of `interval`, `daily`, `weekly`, `fixed` (`YYYY-MM-DD HH:MM`, not already passed) or `startup`; a job missing what its type needs comes back as `{error}`.
- `POST /cron/update {job_id, …fields}` · `POST /cron/delete {job_id}` (a run in progress is stopped first) · `POST /cron/run {job_id}` → `{ok, started}` now · `POST /cron/stop {job_id}` → the run in progress killed, as `/agent/stop` kills a turn.
- `/child/<handle>/cron/<path>`: the same requests, asked of a child of yours through the federation, as `/child/<handle>/ar/` is.

## Credentials set from outside the window (`/cred/...`)

What a child's owner keeps in the child's vault, from the owner's window.
Secrets (`password`, `totp_secret`, `secret`, `number`, `cvv`) are written and
never returned.

- `GET /cred/list` → `{credentials: [{site, kind, url, notes, updated_at, has_secret, username?, smtp?, has_otp?, last4?, expiry?}]}`.
- `POST /cred/set {site, kind, username?, password?, url?, smtp?, notes?, totp_secret?, secret?, number?, expiry?, cvv?, holder?}` → `{ok, credential}` (the same view as the list). `kind` is `web`, `apikey`, `card` or `mail`; each needs its own (`username`; `secret`; `number`; `username` and `password`), or `{error}`. Over one of the same kind, a secret left empty keeps the one it had.
- `POST /cred/delete {site}`.
- `/child/<handle>/cred/<path>`: the same, asked of a child of yours, as `/child/<handle>/cron/` is.

## `POST /child/tools_for`
`{capabilities: [...]}` → `{tools: [...]}`. What the capability words
(`web`, `research`, `files`, `terminal`, `code`, `write`, `none`) resolve to,
answered in ONE place. A face offering to build a child (a headless agent of
yours) shows the starting point those words mean without keeping its own copy
of the mapping.

## `POST /child/design`
`{description, name?}` → the child created, or `{error}`. A local child from a
description: the model writes its pack (name, role, capabilities, folders and
projects, chosen from what exists) and it is created.

## `GET /child/gpu`
→ `{has, ready, gpus, runtime, why}`. Whether a child's container started on
this machine can be given its NVIDIA GPUs: `has` when nvidia-smi sees one,
`ready` when the container runtime can pass it in (podman: a CDI spec for
NVIDIA; docker: NVIDIA's runtime), `why` what is missing. The screen that
creates an emancipated child offers the GPU from this answer.

## Federated sessions
`/agent/session-send`, `/agent/session-inject`, `/agent/session-stop`,
`/agent/session-close-inbound`, `/agent/session-events`,
`/agent/pending-approvals`, `/agent/resolve-approval`. Piloting another node's
agent, or answering one that pilots yours; the work runs in the MCP because the
vault (identity and keys) lives there.

- `POST /agent/session-send {peer, message, pictures?}` opens or continues an
  OUTBOUND session with a contact. `pictures` is a list of `data:image/…`
  addresses (png, jpeg, gif, webp; 8 at most), made small enough here to fit in
  one envelope. The other side keeps them as files, gives them to its model and
  answers with a `pictures_in` event (`n`); a version without it sends none. The conversation with that peer is kept here as a
  saved chat (title `🟢 <peer>`): each turn that ends adds the message, the
  turn's `transcript` from the `reply` event and the answer, and the whole of
  it travels in the turn as `history` (tool results cut at 20,000 characters,
  pictures as a line, the oldest turns left out past 1.5 MB). The receiving
  machine starts the turn from it, cut to half its model's window.
- `POST /agent/session-inject {peer, message}` writes into an INBOUND session
  (one a contact opened with you): your own agent runs the turn, and its events
  go to your tab and back to the originator.
- `POST /agent/session-chat-open {peer, uuid}` makes a saved session chat
  (one whose row names a `peer`, reopened from the list) the one the next
  message to that peer continues, and answers `{ok, local, online}`: a local
  child is always online; a contact or a remote child only while its HOPLITA
  is on the server. Only turns the other side's agent got to run are added
  to the chat: a message that never left, waited unanswered or was stopped
  before it got there is not.
- **A child that keeps the conversation** (FEDERATION.md, 7b). For the
  window: `POST /agent/talk/scan {peer?}` brings up to date the conversations
  still open on your children (or on that one) and announces each as a
  `talk_open` session event; `POST /agent/talk/keep {peer, text, hours, tokens}`
  has the child work on that objective by itself (0, no limit); `POST
  /agent/talk/stop {peer}` stops it and what it is running; `POST
  /agent/talk/canvas {peer, conv}` → `{v, html}`, what it has on its canvas, or
  the last of it that reached this machine when the child is not there. On the child, which
  its owner alone reaches through `/child/<handle>/talk/…`: `GET
  /talk/state?after=<n>&conv=<id>` → `{talk, turns, more, events}`, and `POST`
  `/talk/follow {sid}`, `/talk/keep {text, hours, tokens}`, `/talk/stop`,
  `/talk/end`, `GET /talk/canvas?conv=<id>&start=<n>` → `{v, html, more}` (the
  page on its canvas, in pieces), `/talk/forget {convs}` (what the owner deleted leaves the
  child's record too).
- `POST /agent/session-stop {peer}` cuts an outbound session and ends its
  conversation: the next message starts a new saved chat;
  `POST /agent/session-close-inbound {peer}` closes an inbound one (the
  originator gets `session_closed`, the running turn is cancelled).
- `GET /agent/session-events` → `{events, shares, wake, background, background_live, lend_live}`: everything buffered
  since the last call, in both directions, delivered once. Poll it.
- `GET /agent/pending-approvals` → `{pending: [{id, peer, message, analyze}], expired}`:
  incoming requests waiting for your yes, and the ids of those that ran out
  of time (so a dialog still open can say so); `POST /agent/resolve-approval
  {peer, approved, id?}` answers one (`id` names which request; without it, that peer's oldest).
- `GET /fed/contact-key-change?handle=` → `{handle, changed, old_fp, new_fp}`: whether the key the server gives for a contact differs from the one the person signed (they reinstalled, or somebody else is answering), with both fingerprints to compare.
- `POST /fed/contact-accept-key {handle, new_fp}` signs the contact's new key, keeping the trust it had → `{ok, handle, fingerprint}`. `new_fp` is the fingerprint the person was shown: another key by then is refused. No tool does this, so a model cannot vouch for a key.
- `POST /fed/contact-verified {handle, verified}` marks a contact as checked
  (or not) after the person compared the safety code with them
  (`fed_safety_code`). For the window only: it is not a tool, so no model can
  vouch for a key. Signed into the contact's attestation.

Besides the loop's own events, session events include `session_open`
(`peer`, `session_id`), `user_message` (`from`, `text`: what the other side
typed), `queued` (`peer`: the peer's turn waits behind another one),
`session_closed` (`by`), `status` (`text`: e.g. the server asking to slow
down), `session_ack` (`state`: `awaiting_approval`, then `accepted`; `by`: the
handle of the side that received it), sent back to the originator of a new
session so its tab can tell sent from open, and `session_refused` (`why`:
`not_contact`, `no_permission`, `unverified`, `too_old` or `clock`), shown on
the side that turned a request away, which otherwise would see nothing.

A turn a peer asks for can orchestrate too, but strictly: `unattended`, no ack
channel, so a local plan runs and one that would reach a **third** machine is
cancelled.

---

### Session events (`agent.event` envelopes)
The executor of a remote session forwards the loop's events to the originator
one envelope each, **from an outbox thread, in order** — never from the
model's thread. A send that fails is retried (a 429 for what `Retry-After`
asks, anything else briefly) and, if it still fails, **counted and logged**,
never dropped in silence; the terminal event always drains before the turn is
declared over. Every event carries `t_exec` (the executor's clock when the
event was born); the originator adds `t_recv` (when it landed) and `t_server`
(the envelope's `created_at`). `t_recv - t_exec` is the transport's share,
the gap between two events' `t_exec` is the model's: the GUI prints
« · +Ns transport» on the session lines when the lag is three seconds or
more, so a slow remote turn can be told apart from a slow model.

## Writing a third face

The short version: prepare nothing, reason about nothing, and stream.

1. `POST /agent/turn` with your `messages`, `inject: true`, your pinned skills,
   `delegate` set to whatever you can actually execute, and `ack_mode` set
   honestly — `"stream"` only if you really will answer.
2. Read the NDJSON. Paint what you can. Translate `prep`/`orch` **notes** from
   their keys, in your own language.
3. Answer `client_tool_call` on `/agent/tool_result`, off the reader thread.
4. Answer `plan_ack` on `/agent/plan_ack`.
5. Stop at the terminal event.

What stays yours: how it looks, what you intercept, and your session state.

### The prefix contract (the cache is the prefix)

The backend reuses the work done on a prompt's prefix for as long as that prefix
does not change. Everything above is arranged so that nothing above the newest
message moves; a face must not undo it:

1. **Never rewrite an earlier message.** No trimming, no re-summarising, no
   stripping of records from old replies. Append only.
2. **Keep the `transcript`** the `reply` event hands you, before the final
   answer. It is what the model already prefilled. Do not fuse `turn_record`
   into the answer when a transcript came (the transcript is the record).
3. **Send a stable `session`** (one id per conversation). The first turn with an
   id freezes the facts catalogue and the project memory in the system prefix
   (the *memory picture*); later turns reuse the very same bytes. When your
   conversation ends or resets, `POST /agent/memory_snapshot {session}` so the
   next one takes a fresh picture.
4. **Compact rarely, and on a message the person typed**, never inside a tool
   exchange (`/memory/compact` already walks the cut back to one).
5. **Paint the honest terminals**: `context_full` (nothing to redo), a
   `verify_result` with `blocked: true` (the check could not RUN — not red), and
   `resume_check` (an aside was handled, the original request is being
   finished).
6. Per-conversation policy rides in `blocked_tools`; the tools block the MCP
   builds is static for the turn whatever the model loads.

---

## All endpoints

Every route the MCP serves. The ones not described above are the plumbing the
GUI's memory, notes and data screens use; a third face needs them only to
offer the same screens.

**The turn and its controls** — `POST /agent/turn` · `POST /agent/tool_result` ·
`POST /agent/plan_ack` · `POST /agent/council_ack` · `POST /agent/stop` ·
`POST /agent/inject` · `GET /agent/siblings` · `POST /agent/siblings/forget` · `GET /agent/background` · `GET /agent/background/events` · `POST /agent/background/watch` · `POST /agent/background/stop` · `POST /agent/background/done` · `POST /agent/hands` · `POST /agent/memory_snapshot` ·
`POST /agent/qa` · `GET /agent/context_limit` · `GET /agent/prompt_budget` ·
`POST /agent/context_map` · `POST /code/judge` · `POST /call` ·
`GET /agent/engine/claude/status` (the SDK, the user's `claude`, whether Claude Code is signed in as `claude auth status` says, with its `account`, and a key by presence only; nothing secret is read) · `POST /agent/engine/claude/install` (pip installs the SDK into the MCP's Python, some 180 MB: `{ok, output}`) · `POST /agent/engine/claude/login` `{console?}` (starts Claude Code's own sign-in, `claude auth login`, on the MCP's machine, which opens no browser of its own: `{ok, url}` gives the address of Anthropic's page, which ends with a code to send below, from any browser) · `GET /agent/engine/claude/login` (`{waiting, done, output, signed_in, account}`) · `POST /agent/engine/claude/login/code` `{code}` (the code Anthropic's page gives, for the sign-in waiting for it) · `POST /agent/engine/claude/login/cancel`. A Claude Code turn refused for want of a sign-in ends in an `error` with `sign_in: true`.

Google's MCP servers for several accounts: `GET /agent/google` (`{client, client_id, accounts, products: {name: {label, on, taken, state, tools, error, accounts: {email: {state, error}}}}}`, the default account first) · `POST /agent/google/client` `{client_id, client_secret}` · `POST /agent/google/products` `{products: [...]}` (written to `[GOOGLE] products`, reconnected) · `POST /agent/google/sign_in` (`{ok, url, redirect}`: one sign-in for every product on, with the account chooser) · `POST /agent/google/code` `{url}` (the address the browser was sent back to: `{ok, email}`) · `POST /agent/google/default` `{email}` · `POST /agent/google/remove` `{email}`. Every call answers with the state as `GET` gives it.

Remote MCP servers of `[MCP_SERVERS]` (`http:` / `sse:`): `GET /agent/mcp_ext` (`{servers: {name: {connected, tools, state, transport, error, sign_in}}}`; `state` is `connected`, `sign_in`, `connecting` or `failed`) · `POST /agent/mcp_ext/sign_in` `{name}` (`{ok, url, redirect}`: the authorization address to open and the address its sign-in ends on; `{ok, connected}` when it needs none) · `POST /agent/mcp_ext/code` `{name, url}` or `{name, code, state}` (the address the browser was sent back to, or its code: finishes the exchange and waits for the server, `{ok, state, tools}`) · `POST /agent/mcp_ext/sign_out` `{name}` (forgets its tokens, keeps a client made by hand, and reconnects) · `POST /agent/mcp_ext/save` `{name, value, key?, client_id?, client_secret?, insecure?}` (a server added in the window: an address (`https://…` taken as `http:`) or `stdio:<command>`, written to `[MCP_SERVERS]` and connected at once, with what came of it: `state`, `tools`; `client_id`/`client_secret`: an OAuth client made by hand for a provider that does not let clients register, kept sealed with the tokens and used by the sign-in; the server's status then carries `own_client`; `insecure`: true leaves that server's certificate unchecked, and its status carries `insecure`. A server refused for its certificate carries `bad_certificate`) · `POST /agent/mcp_ext/remove` `{name}` (out of `[MCP_SERVERS]` and of the registry, its tokens forgotten). The window opens `url` in a browser of its own and catches the navigation to `redirect`.

**Review and improve** — `POST /review/mark` · `POST /review/conversation` · `POST /review/turn` · `POST /review/save_chain` · `GET /review/items` · `GET /review/proposals` · `GET /review/status` · `POST /review/decide` · `POST /review/remove` · `POST /review/now`.

**Distributed autoresearch** — `GET /ar/cards` · `GET /ar/card` · `POST /ar/card/publish` · `POST /ar/loop` · `GET /ar/explore` · `GET /ar/peek` · `POST /ar/pin` · `POST /ar/join` · `POST /ar/leave` · `GET /ar/members` · `POST /ar/decide` · `POST /ar/finish` · `GET /ar/attempt` · `POST /ar/design` · `POST /ar/try` · `POST /ar/ask` · `POST /ar/judge` · `POST /ar/export` · `POST /ar/sync` · `POST /ar/verify` · `GET /ar/models` · `GET /ar/children` · `/child/<handle>/ar/…`.

**Another of your machines** — `/tied/<device>/<path>`, any method: the same
request, asked of the server of one of your own machines (`device` is its
`device_info` id). It reaches that machine's own server through the
federation, sealed, and comes back as that server answered it — the same
status and bytes, or the same NDJSON stream when it streams, as
`/agent/turn` does. A tab tied to another machine uses it for everything
about the tab: `/tied/<device>/agent/turn` runs the turn there with its whole
conversation, memory, skills, project and tools, and its `turn_id` is that
machine's, so `/tied/<device>/agent/stop`, `…/agent/plan_ack`,
`…/agent/council_ack` and `…/agent/inject` reach it. Compaction
(`…/memory/compact`), the saved conversation (`…/call` with
`chat_session_save` / `chat_session_load`), the project's files and git
(`…/call` with `code_*` / `git_*`) all run there. The optional header
`X-Hoplita-Tab: <sync id>` names the tab, so that machine's window paints the
turn in it and takes a saved copy. Only between machines of one federated
identity; `/shutdown`, `/vault/…` and a second hop are refused (403), and a
request over ~2.8 MB is refused (413).

**A contact's model** — `POST /lend/<handle>/<alias>/v1/chat/completions` and
`GET /lend/<handle>/<alias>/v1/models`: the endpoint every pool line with
`via = <handle>` resolves to (`hoplita_llmcfg.resolve_endpoint`), so the loop,
the router, the council, the browser and the window speak to a contact's model
as to any OpenAI-compatible server. The request is carried to that contact's
HOPLITA inside a sealed session turn (`lend_request`), served there against
their local model under their «Models» permission and their `lend = true`
line, and the answer comes back whole; a request with `stream: true` is
played back as a stream of one piece. A contact who is not online is answered
at once with 503 (`code: offline`), never waited for; their refusal is a 403
(`declined`, `not_granted`), a model they do not lend a 404; a body over
~2.8 MB is refused (413). No other path is served. `lend_live` in the poll
above lists the calls of this machine's own lent models in flight
(`[{peer, alias, age_s}]`).

**Tools and configuration**

| Endpoint | Body → answer |
|---|---|
| `GET /tools` · `GET /health` | See above. |
| `GET /fence/state` | See above. |
| `GET /firewall` · `POST /firewall` | See above. |
| `POST /agent/tab_policy` | See above. |
| `POST /reload-config` | `{}` → `{reloaded, api_model, api_url, warnings[]}`. Re-reads `config.ini` (see CONFIG.md); `warnings` says when a change needs a restart (`[MCP_SERVERS]`). |
| `POST /shutdown` | Closes the vault and exits cleanly. From localhost only (403 otherwise). |
| `POST /vault/password` | `{current, new}` → `{ok, backup, notes, unreadable}`. Changes this machine's vault password with the server running, all or nothing: a copy of the database and of the identity file goes to `backups/` first (it opens with the old password); the identity file sealed under the new password is written beside the old one and read back; the database is re-keyed in one transaction with its note bodies; the identity file takes its new seal in one rename. A step that fails leaves everything under the old password (500 with the reason). Another machine carrying the same identity keeps its own password. Refused with 400 and a code (`wrong_current`, `same`, `empty`, `open_vault`, `busy`, `no_store`); from localhost only (403 otherwise), never across machines, never a tool. The window (Configuration → App) and `python/hoplita_passwd.py` call it. |
| `POST /child/tools_for` · `POST /child/design` · `GET /child/gpu` | See above. |
| `POST /spawn/enroll` | `{server_url, token, handle}`: enrolls THIS instance as a child (a headless agent of its owner) with a spawn token generated in the owner's GUI. The CLI calls it at start with `--spawn`. |

**Memory: facts**

| Endpoint | Body → answer |
|---|---|
| `GET /facts/list` | → `{facts[], total, live, archived, archived_bytes, injected, outside, generic}`: every fact, and how many still reach the prompt (`injected`) or no longer fit its catalogue (`outside`). |
| `POST /facts/add` | `{text, tags[]}` → `{added, fact}`. Idempotent: the same text is not stored twice. |
| `POST /facts/search` | `{query, n_results: 3, min_score: 0.5}` → `{facts[]}`. |
| `POST /facts/inject` | `{query, n_results}` → `{facts[], count}`: what would be injected for that query (pinned facts first, then by relevance, within a budget). |
| `PATCH /facts/{id}` | `{text?, tags?, hits?}` → `{updated, fact}`. |
| `DELETE /facts/{id}` | → `{deleted}`. |
| `POST /facts/purge` | `{ids[]}` · `{archived: true}` (the whole archive) · `{all: true, confirm: "DELETE ALL"}` → `{deleted, left, archived_left}`. Deleting everything requires the typed word (`DELETE ALL` or `BORRAR TODO`). Deletions travel to your other machines on the next sync. |

**Memory: lessons, experience, curation**

| Endpoint | Body → answer |
|---|---|
| `GET /lessons/list` | → `{total, active, lessons[]}` (stale ones included). |
| `POST /lessons/search` | `{query, n_results: 3, min_confidence: 0}`. |
| `POST /lessons/add` | `{text, tags[], confidence: 0.7, source}` → `{added, lesson}`. An already-distilled lesson; a similar existing one is reinforced instead of duplicated. |
| `DELETE /lessons/{id}` | → `{deleted, remaining}`. |
| `POST /feedback` | `{goal, steps[], result, feedback, tags[], duration_s, partial_good_steps[], note}`. `feedback` is `ok` · `partial` · `fail` (`good`/`up`/`yes`, `bad`/`down`/`no` accepted). Stores the experience and queues lesson extraction (`[LESSONS]`); `note` is what the person said, kept apart. |
| `POST /experience/search` | `{query, n_results: 3}`. |
| `DELETE /experience/{id}` | → `{deleted, left}`. |
| `POST /memory/distill` · `POST /memory/compact` | See above. |
| `POST /memory/curate` · `POST /memory/review` | See above. |
| `GET /memory/proposals` · `POST /memory/proposals/{pid}` | See above. `GET` → `{proposals[], pending}`. |
| `GET /memory/autolog` · `POST /memory/autolog/{id}/undo` | See above. |
| `GET /attention` | See above. |

**Conversation log and notes**

| Endpoint | Body → answer |
|---|---|
| `GET /agent/calls?session=&turn=&line=&after=&also=` | → `{turns: {id: {line, ts, asked}}, rows[]}`: everything a conversation's turns did, whole. `session`: its ids, comma-separated; or one turn, by `turn` or by `line`. A row: `id`, `turn`, `who` (a sub-agent's id, or empty), `model`, `ts`, `dur`, `kind` (`call`, `thought`, `said`), `tool`, `args`, `back` (`null` while the call has not ended, or was stopped). `after`: only rows past that id, and those in `also`. Nothing of an anonymous or unlogged conversation is there. |
| `GET /log/sessions` | → `{sessions[], total}`: the conversations in the searchable message log. |
| `POST /log/purge` | `{session}` forgets one conversation · `{all: true, confirm: "DELETE ALL"}` forgets everything → `{deleted, left}`. |
| `POST /notes/search` | `{query, category?, n_results: 5}` → `{results: [{category, title, id, score, content}]}`. Skills are notes too. |
| `POST /data` | `{manager, method, args[], kwargs{}}` → `{result}` or `{error}`. Direct access to the stores behind the GUI's screens: `manager` is `todo`, `notes`, `cred` (the credential vault) or `cron`, and `method` one of that store's methods. A change to a shared task or note is pushed to the contact it is shared with. |

**The code view** — the GUI's file tree and editor over the open project:

| Endpoint | Body → answer |
|---|---|
| `GET /code/tree?root=&limit=4000` | → `{root, exists, dirs[], files[], truncated}`: the project's folders and files as relative paths, leaving out `.git`, virtual environments, caches and build output. |
| `GET /code/file?path=` | → `{path, b64, mtime}`: one file's bytes as the editor loads it (404 when it cannot be read). |
| `POST /code/stat` | `{paths[]}` → `{stat: {path: {exists, isdir, mtime, empty}}}`. |
| `POST /code/mkdir` | `{path}` → `{ok, path}` (400 with the reason). |
| `POST /code/git` | `{path, action}` → `{is_git}` for `check` (the default), `{ok, out}` for `init`; 404 for a folder that does not exist. |

**Token meter** — `GET /stats/tokens` · `POST /stats/tokens/reset` · `POST /stats/tokens/add` (see above).

**Federated sessions** — `POST /agent/session-send` · `POST /agent/session-chat-open` · `POST /agent/session-inject` ·
`POST /agent/session-stop` · `POST /agent/session-close-inbound` ·
`POST /agent/talk/scan` · `POST /agent/talk/keep` · `POST /agent/talk/stop` ·
`GET /agent/session-events` · `GET /agent/pending-approvals` ·
`POST /agent/resolve-approval` · `GET /fed/contact-key-change` · `POST /fed/contact-accept-key` · `POST /fed/contact-verified` (see above).

**Whiteboard** — `GET /wb/app` · `GET /wb/host/{action}` · `GET /wb/static/{name}` ·
`GET /wb/api/strings` · `GET /wb/api/list` · `GET /wb/api/find` · `GET /wb/api/months` ·
`GET /wb/api/repo/log|files|filediff` ·
`POST|GET /wb/api/draw` · `POST /wb/api/draw/{job}/cancel` · `GET /wb/api/{id}` ·
`GET /wb/api/{id}/staleness|history|periods|watch|peek|files|filediff|file|commits|resource/{rid}` ·
`GET|POST /wb/api/{id}/progress` · `POST /wb/api/{id}/copy-context` (see above).
