# Models

Which model answers, who does what, and how a turn behaves while it works.
To add your first model: [First steps](FIRST-STEPS.md).

- [Several models](#several-models)
- [Claude Code tabs](#claude-code-tabs--your-claude-code-in-a-tab)
- [Metacognition](#metacognition--thinking-while-doing): what it does when it is stuck
- [No total clocks](#timeout-doctrine--no-total-clocks): timeouts, and what Stop does
- [Context and cache](#context-and-cache--the-prefix-contract)
- [Streaming](#streaming)

## Several models

HOPLITA can use **several models at once**, each on its own endpoint, assigning the most suitable one to each task. The **base model** — elected in the pool (`[MODELS] base`), or `[API]` while none is — is the default brain and has priority.

**Which models, and who uses which.** **Configuration** opens on «Models»: first **Your models**, one line per model (name, model, server, whether it sees images, on or off, which is the base; a click opens its details, **Test it** asks it something), then **Who uses which model**: the base model, whether the chat picks by itself (router), and each job that can use another model — browser and backup browser, background work (memory, curation, lessons, digesting large tool results), planner, answer reviewer, the one that takes over when stuck, the one that describes pictures for a model that cannot see them — plus the hands, said in words; then **Pictures**, the picture model on its own server. Each follows the base (or the conversation's model) until you pick another; the desktop hands always run on the conversation's model. In the INI a role names a pool alias: `[BROWSER] model = coder`. `[API]` is not shown: when the page opens, what a pool model inherited from it is written on that model's own line, and its model becomes a pool model. The other subjects — Conversation, Plans, Web, Search, Hands, Memory, App — are not INI sections; then **Connections** (the external MCP servers and Google), **Other** (any remaining key of your config.ini, when there is one) and **The file**. A search over all of them finds a setting by its name, by what it does or by its key in the file. What you change is counted and marked until you save it, and saving leaves you where you were. GUI, MCP and CLI resolve all of this through one rule (`hoplita_llmcfg.resolve_endpoint`).

**Configuration:** the pool in `[MODELS]` + `[MODEL:name]` sections with a plain-language `profile` ([CONFIG.md](CONFIG.md#models--modelalias--multi-model-pool)). Adding a model = adding its section, no code changes.

**Four ways to use it:**

1. **Automatic router** (`[CHAT] auto_route_models = true`): before each chat turn, a short call (no tools, temperature 0) decides which model gets the request. The router answers a name and the code routes. You will see `🧭 Routed to «X» (auto router)` in the chat. It does not depend on the LLM calling any tool.

2. **`/model <name>`** (manual): pins the chat's model on the fly. Takes priority over the router. `/model base` pins the base, `/model auto` hands the choice back to the router, `/model` alone just shows the state.

3. **Multi-agent** (`/multi <task>` or the `plan_and_orchestrate` tool): the planner breaks the task into pieces, gives each to the pool model that fits best, and runs them side by side after your OK: [A plan](TEAM.md#a-plan-sub-agents-side-by-side).

4. **The council** (`/add` and `/vote` in a chat tab, or the `call_council` tool): the same pool, but nothing is routed and nothing is split. YOU pick who is in the conversation and who answers first, and they deliberate on ONE matter — the first answers, the others examine that answer on two criteria (are there errors? can it be done better?), the first reformulates, the others vote *placet*. Where the orchestrator asks «who is best for each piece», this asks «what do several of you make of this one thing». [How it goes](TEAM.md#the--council--other-models-in-the-conversation-and-a-vote).

The planner and the router READ each pool model's `profile` to decide. The clearer the profile (e.g. "for heavy CODE work"), the better the routing.

## Claude Code tabs — your Claude Code, in a tab

Right click on **New chat** in the left column → **New Claude Code tab**: a tab whose turns
are answered by your own Claude Code instead of HOPLITA's loop. Claude Code
brings everything it is — its tools, its sub-agents, its system prompt, its
`CLAUDE.md`, memory and skills — and the tab paints it the way it paints any turn: the
steps in the turn's panel and the machine, its to-do list on the intent strip,
its thinking when it hands it over, the context meter, and the cost it reports.
The tab keeps Claude Code's session: the next turn, and the tab reopened from
History, resume the same conversation. A project open in the tab is its working
folder (a worktree of its own when another tab has the folder).

**Its context is its own.** Claude Code keeps and folds its conversation itself:
the meter shows the window it reports for its model, HOPLITA's compaction never
runs on the tab, `/compact` typed there is Claude Code's own, and when it folds,
on its own or asked, the chat says so.

**Your memory goes with it.** Claude Code runs on its own system prompt, and
after it the tab hands it what HOPLITA keeps about you, the same picture a
HOPLITA turn carries: your facts and the notes of the project open in the
tab, and with each message the lessons that bear on it. The picture is taken on the
conversation's first turn and kept as it is, so Claude Code's prompt cache
holds; what is learned or changed since, and the facts the message touches,
come in front of the message. HOPLITA's memory searches (`recall`,
`search_facts`, `search_notes`, `read_note`, `session_moments`,
`session_search`, `search_lessons`) are tools of its own, `mcp__hoplita__*`,
each behind its own door. What is said in the tab is distilled into your
memory like any other conversation. Your memory travels to Anthropic with the
turn, as everything in the tab does; a local-only conversation never reaches
Claude Code.

**Its model.** The tab answers with the model your `claude` is set to;
`/model opus`, `/model sonnet`, `/model haiku` (or a full model id) changes it
from the next turn, in the same session, and `/model default` goes back.

**In a plan.** With Claude Code in place and the conversation not local-only,
a plan's sub-task can go to it: the planner may give one the target `claude`,
or `claude:<model>`, and the plan's board offers them for every card. It runs
in the sub-task's worktree like any local sub-task, its steps show on its
card, and only the doors of the sub-task's capabilities are open to it; its
work comes home into the folder the same way.

**Your plan, your sign-in.** It uses the `claude` you installed, or the one the
SDK carries, signed in as Claude Code signs in, or `ANTHROPIC_API_KEY`. Claude
Code's sign-in is its own: being signed in to the Claude desktop app is not it.
Whether it is signed in is asked to Claude Code itself (`claude auth status`).
When it is not, the tab opens **Sign Claude Code in**, which runs Claude Code's
own sign-in (`claude auth login`), with a Claude subscription or an Anthropic
Console account: the window opens Anthropic's page in your browser, and the
code the page shows is pasted back in the dialog. Any browser works, on any
machine (the dialog copies the address): Claude Code is kept from opening its
own, whose sign-in returns to a port of the machine the MCP runs on. It
closes itself once Claude Code is signed in, and a turn refused for want of a
sign-in opens it too. HOPLITA never sees your password or token, and never
reads or stores your credentials. It needs Anthropic's Claude Code SDK, which
is not part of HOPLITA's install (some 180 MB, as it carries a Claude Code of
its own): the first Claude Code tab asks, and installs it. On Windows every
`claude` HOPLITA starts runs with no console window.

**The firewall is the permission.** Every tool Claude Code would run is decided
by the HOPLITA door it opens — Bash is `run_command`, Edit and Write the code
write tools, Read, Grep and Glob the readers, WebFetch and WebSearch the web
ones — with the general firewall and the tab's own; an open door is a yes,
including what Claude Code would otherwise stop to ask. A conversation kept
local-only is not sent to it: Claude Code sends what it is given to Anthropic.

### Claude Code in a conversation with others

`/add claude` in any chat tab (or the **+** of the strip) brings your Claude
Code into the conversation as one more model, with your sign-in and no API key:
it answers in its turn, reads what the others say, is read by them, and votes.
`@claude` asks it alone, while the others work. `/add claude:haiku` sets its
model; that one also answers to `@haiku`. In a Claude Code tab it is the other way round: `/add`
brings your models in with it.

It keeps a session of its own there, so each time it is given only what was
said since it last read. When the conversation is compacted, or its project
changes, it starts afresh from what the conversation says. It works in the tab's
project under the tab's firewall and fence, and HOPLITA's memory searches are at hand.
What it reads goes to Anthropic, so it is refused in a local-only conversation,
and every answer spends your Claude plan. In an anonymous or incognito tab
Claude Code is told to keep no session. What you write to it while it works
waits until it ends.

## Metacognition — thinking WHILE doing

Three layers: the **plan** (before, the orchestrator), the **verification** (after, `/verify` and the optional review) and the one in between, metacognition: the turn thinking about itself while it works.

- **Intent list (tool `intent`)**: on multi-step tasks the model sets its plan (`set=[3-6 goals]`, each ending `→ tool` with the tool it plans for: the turn's panel draws them as boxes), crosses off what it achieved (`done`) and what failed (`failed`), marks what it is on (`doing`) and REWRITES the list when the plan changes. It shows **live**: a 🧭 strip over the transcript (click = open the board), its own band in the Agents panel (the same cards with LED and strike-through, an indigo stripe: not an agent, the turn thinking) and a line in the CLI. Always available, never delegated, and above the restrictive sub-agent profiles — planning out loud grants no capability.
- **Stall watch**: never by number of iterations (three normal rounds are nothing; one browser round is an hour). By **progress and time**, evaluated between tools — it never interrupts one in flight: `metacog_stall_seconds` with no new data OR `metacog_stall_tools` sterile tools in a row → a generic nudge that **asks** (is this path producing data? another source, another angle, another of your tools?) and does not dictate. **A productive turn is never interrupted.**
- **A ladder, not a cut**: a stuck model is first **asked**. The stall watch above can ask, or the model can repeat **the same call with the same result four times**; then it is asked which assumption is failing and to try another way, and the count starts again. **With two or more models, that first question also offers a council** (`call_council`), spelled out in the question: tell them what you are doing, what keeps happening and what you have, and ask whether to stop or what else to try. The model decides; the question alone often unblocks it, and a council costs several calls. If it is still sterile **after the question** for `metacog_stall_tools` tools, the turn is **handed to another pool model** (`[CHAT] escalate_model`, «Takes over when stuck» on the Models tab): once per turn, said in the chat. **With a single model, or nobody else to hand it to,** that step is a **second, firmer question**: a truly different approach, or stop and say what blocks it. If it stays sterile after that, the turn **closes honestly**: one tool-free pass in which it tells you what it tried, what blocks it and what it would need, instead of grinding the rest of the budget. If the same call sticks four more times, the turn is cut. Any real progress clears the ladder. A call refused before it runs counts as sterile like any other. **A model that stops answering** (three tries) is handed over the same way, once per turn and said in the chat; with nobody to hand to, the turn ends with the error.
- **Sterile-streak cut** (`heavy_sterile_cut`, default 3): an expensive tool (the browser) is switched off only when it comes back empty/error/repeated N times **in a row** — that source is not yielding the data that way — and the model is told in the result itself (and you in the chat: ✂). A result that pays resets the streak: if every browse pays, it can do a hundred. There is no fixed numeric cap on how often a tool may be used.

Settings in `[CHAT]`, all hot-reloaded (the GUI editor or the ini): `metacog`, `metacog_stall_seconds` (default 120), `metacog_stall_tools` (default 4), `heavy_sterile_cut`. Keys: [CONFIG.md](CONFIG.md) · stream events (`intent`, `metacog_nudge`, `model_escalated`, `metacog_close`): [API.md](API.md).

## Timeout doctrine — no total clocks

A timeout measures **one action**, never a job. If an action overruns its time,
that action is retried or dropped; the turn goes on.

- An expired delegated tool returns an error result and **the turn continues**.
- An LLM call is tried up to 3 times with backoff, so one network hiccup does not
  end a long run.
- The MCP emits a heartbeat every 30 s inside the stream, so the client's read
  timeout does not bite long, silent actions.
- The Go CLI has no total timeout on the turn stream; it watches the time
  between events instead.

A turn only stops for: its answer (with a green check when one is set), its
iteration budget, or your stop.

**Stop is a kill.** ■ does not ask the turn to stop at its next checkpoint: it
ends what the turn has running, at once. The connection to a model still
thinking is closed, a page being fetched is dropped, every command and
browser the turn started is killed with its whole process tree, and its
sub-agents with them; anything the dead turn tries to start afterwards is
refused. The conversation's background jobs and watches end with it.

## Context and cache — the prefix contract

The backend reuses the work done on a prompt's prefix as long as it does not
change, so the prompt is arranged for that: everything static up top, everything
that moves at the bottom, and nothing above the newest message ever rewritten.

- **Tools block built once per turn, never rebuilt.** Hot schemas + the catalogue
  by name; what `load_tools` brings arrives in its result, at the bottom; a
  catalogue tool is called through the static bridge `use_tool(name, arguments)`.
  The prompt says which tools carry their schema, how many more there are and
  how to load and call them. A call with wrong arguments, to any tool, is
  answered `bad arguments` with the tool's usage, and nothing runs.
  The hot set is frozen per MCP process. A tool cut for a sterile streak stays
  listed and its call is refused with a result, never dropped in silence.
- **The history is the transcript.** Tool calls, tool results, the reviewer's
  notes, rejected drafts and your mid-turn asides stay in the history exactly as
  the model saw them (`[CHAT] history_transcript`, default on). The next prompt is
  the last one plus a message.
- **The memory picture.** The first turn of a tab freezes the facts catalogue and
  the project memory in the system prefix; later turns reuse the same bytes. What
  is written during a conversation shows up in the next one, or after the tab is
  reset or closed.
- **What varies goes last**: the working-memory inventory, the per-question
  skill, and — with no conversation id — the facts and the project memory.
- **An aside typed mid-turn** (a git request in the middle of a job list, say) is framed as one:
  handled, then the original request is finished. It never replaces the task.
- **Compaction** is rare, cuts on a message you typed, and keeps a contract:
  what you asked and decided, done/pending/failed, literal identifiers, what the
  tools returned that still matters and its `read_note` locators.

## Streaming

- Non-agentic chat: token-by-token SSE streaming (`/v1/chat/completions` with `stream=true`)
- Agentic chat: non-streaming answer (it needs complete `tool_calls` to iterate)
- RAG and summaries: non-streaming answer
