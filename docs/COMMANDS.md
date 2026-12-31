# Commands

Everything here can also be asked in plain words: the model has the tools
behind each command. A command is the short way, and some of them (the tab's
model, its judge, its definition of done) set something the model does not
decide by itself.

- [In the window's chat](#in-the-windows-chat)
- [In the CLI's interactive mode](#in-the-clis-interactive-mode)
- [CLI flags](#cli-flags)
- [Why the CLI is not a smaller window](#why-the-cli-is-not-a-smaller-window)

## In the window's chat

Typed with `/` at the start of the message (`@` works too, as an alias). The
input box remembers what you typed with ↑/↓, and an unknown command typed
alone is not sent to the model (it says so, and names the nearest command when
one is close); one followed
by text goes to the model as a message. `/help` shows the same list grouped by
purpose.

| Command | Description |
|---------|-------------|
| `/searchrag <text>` | Search the documents loaded into the local RAG |
| `/search <text>` | Search online with `search_web` (the engine in `[SEARCH] provider`) |
| `/include <file>` | Pin the whole file into this tab's context (rides every turn) |
| `/includeurl <url>` | Scrape a URL and load it into the RAG |
| `/includeurls <file>` | Scrape every URL found in a file into the RAG (up to `[CRAWL4AI] max_urls`) |
| `/addtext <file>` | Load a plain-text file into the RAG |
| `/summary [topic]` | Build a hierarchical summary of what is loaded into the RAG (files, URLs, notes), optionally focused on a topic |
| `/todo <text>` | Chat with the task/appointment manager |
| `/fixed <text>` | Pin permanent context for the chat |
| `/notes <category>` | Load a category's notes into the RAG |
| `/browse <instruction>` | Autonomous browser (`browse_web`) |
| `/skill <search>` | Find a skill and run it as a prompt; `/skill <category> <search>` looks in another notes category (`/skill add`, `/skill pin`, `/skill unpin`, `/skill pinned` manage them) |
| `/add <model>` | Bring another model of your pool into this conversation (several at once too). From then on a message is answered by the tab's own model and by each added one, in turn, in the same transcript, each signed and reading what the ones before it said; `@name` asks one of them alone, and does not wait for the others to finish what they are doing. A local child of yours joins the same way (`/add <name>`, 🧒) and answers with its own role, model and scope; children do not vote. `/add claude` brings in your own Claude Code, with your sign-in (`/add claude:haiku` sets its model). The 🏛 button and the + of the strip over the input box do the same |
| `/remove <model>` | Take a model out of this conversation |
| `/vote [matter]` | The models in this conversation deliberate on the matter, or on the last thing you said: the first answers, the others examine it, the first reformulates, the others vote. The verdict lands in the transcript with a link to the whole deliberation; a split vote asks over the input box whether to spend another round |
| `/multi <task>` | Force the multi-agent orchestrator (planner → parallel sub-agents → synthesis) |
| `/model` | Show the chat's active model and the available pool |
| `/model <name>` | Pin a pool model for the chat (on the fly). Takes priority over the router |
| `/model base` | Pin the base model; the router is bypassed (`/model default` too) |
| `/model auto` | Hand the choice back to the router (`/model router` too) |
| `/model qa <x>` · `/model base <x>` | The same as `/qa <x>` and `/model <x>`: both roles of the tab with one verb |
| `/verify <cmd>` | This tab's definition of done in commands: while it exits ≠ 0, the loop does not accept «finished». Bare `/verify` shows it, `off` clears it. The same command as on the VERIFY page |
| `/goal <text>` | The definition of done in words, for what no command checks. The model reads it before starting and the reviewer uses it as the acceptance criterion. `/goal off` clears it, bare `/goal` shows it |
| `/qa <alias\|off\|auto\|base>` | Who reviews this tab's answers before they are accepted. `<alias>` names a pool model, `base` pins the base model, `off` removes the reviewer here, `auto` (or `default`, `config`) returns to the config's judge. Naming a judge does not make that model answer the turn — that is `/model` |
| `/pin` | Tie this tab to this machine: the conversation stays visible everywhere, and its turns run here, where its files, services and networks are. `/pin off` (or `/pin unpin`) releases it, `/pin ?` (or `/pin status`) says which machine it is tied to |
| `/why` | What was put in front of the model on this tab's last turn: the trail behind its answer |
| `/context` | What the next prompt weighs, block by block, heaviest first: history by role, the fifteen heaviest blocks, the tools carried. The meter gives one figure; this says what the figure is made of |
| `/compact` | Fold the old part of this tab's context into a summary now, without waiting for the meter. Same routine as the automatic one; it says the size before and after and what the untouched recent window still weighs |
| `/watch <seconds> <path>` · `/watch <seconds> cmd: <command>` | Watch a file or a command from this tab while it goes on with its work: when it changes, the report comes back to THIS conversation — into its running turn, or as its next turn. `/watch list` (or `/watch ls`) shows this tab's live jobs (watches and background runs), `/watch stop <id|all>` ends them, even while the tab is mid-turn and without going through the model; closing the tab ends them too, and the ✕ on a job in **Tabs** is the same door. Stopping the turn (■) ends its jobs too. The model has the same from its side (`background_watch`, `background_run`, `background_stop`), so asking in words works as well |
| `/queue` | What is waiting in this tab's queue. `/queue <n>` takes message n back into the box to edit it, `/queue del <n>` (or `drop`) drops it, `/queue clear` empties the queue (and a pending compaction) |
| `/alert <message>` | Popup with a sound |
| `/creds` | Credentials manager (dialog) |
| `/help` | Help, grouped by purpose (the three memories: what is pinned and travels whole, the searchable RAG, and the code the model reads by itself) |

In a **Claude Code tab** two commands belong to Claude Code: `/model opus`,
`sonnet`, `haiku` or a full model id picks the model it answers with from the
next turn, in the same session (bare `/model` shows it, `/model default` returns
to the one its claude is set to), and `/compact` goes to Claude Code as its own
command instead of HOPLITA's compaction.

In a **federated session tab** a command is never sent to the other side: the
window's commands act on your own tabs. Bare `/model` says which model answers
you there; any other command, `/model <name>` included, says it does not apply
and sends nothing. In a session someone opened on your machine, no command
runs.

## In the CLI's interactive mode

`hoplita-cli` with no arguments opens a conversation in the terminal. These
commands act on that session; anything else goes to the model. A command of
the window's chat (`/add`, `/vote`, `/browse`…) is answered as one and not
sent, and an unknown command typed alone is not sent either; a line that
starts with a path that exists, or a command followed by text, goes to the
model.

| Command | Description |
|---------|-------------|
| `/help` | The list of commands (`/?` too) |
| `/info` | The model, the MCP and its number of tools, the language, the limits |
| `/tools` | Every tool the MCP offers, with its description |
| `/facts` | The facts HOPLITA keeps about you |
| `/lessons` | The lessons it has learned |
| `/goal <text>` | This session's acceptance bar: the model reads it before starting and the reviewer judges against it. `/goal off` clears it |
| `/project <folder>` | Open a project for this session, as the Code page does: the model works on its files and gets the project's memory. Bare `/project` shows it, `/project off` (or `close`) closes it |
| `/qa <alias\|off\|auto>` | This session's reviewer: a pool model, none, or the one in the config (here `base` is the same as `auto`). Bare `/qa` shows it |
| `/model <name>` | Pin a pool model for this session. `/model base` (or `default`) returns to the base; `/model` alone shows the pool |
| `/skill …` | `add <path.md>`, `add <name>: <text>`, `pin <search>`, `unpin <name>` (`unpin all` releases every one), `pinned` |
| `/tokens` | What each model has consumed. `/tokens reset` sets it to zero |
| `/context` | What the next prompt weighs, block by block, heaviest first |
| `/compact` | Fold the old part of the session's context into a summary now |
| `/memory` | The memory's weekly pass: pending proposals and what it applied. `/memory run`, `/memory ok <id>`, `/memory no <id>`, `/memory undo <id>` |
| `/review` | The review queue and its proposals (see CONFIG.md, `[REVIEW]`). `/review add [note]` queues this conversation; `/review bad [note]` is the window's 👎 on the last reply (the lesson at once, and the turn into the queue); `/review now [item]` reviews without waiting for the machine to be idle; `/review apply <id>` and `/review dismiss <id>` decide a proposal (a unique start of its id is enough); `/review remove <item>` takes an item out of the queue |
| `/google` | The Google accounts, as Configuration → Connections → Google in the window. `/google client` takes the OAuth client made in the Google Cloud console (Desktop app; the secret is not echoed), `/google products gmail,calendar,…` turns products on, `/google add` signs in one more account, `/google default <address>` and `/google remove <address>` |
| `/mcp` | The servers of `[MCP_SERVERS]` and their state. `/mcp add <name> <https://…\|stdio:<command>> [key] [--client] [--insecure]` adds one and connects it (`--client` asks for a client made by hand in the provider's console; `--insecure` does not check that server's certificate), `/mcp signin <name>`, `/mcp signout <name>`, `/mcp remove <name>` |
| `/clear` | Clear the screen (what was said so far is handed to the memory first) |
| `/quit` | Exit (`/q` and `/exit` too) |

A sign-in from the terminal (`/google add`, `/mcp signin`) prints the address to open in a browser, on this machine or any other. The sign-in ends on an address that does not load (`http://127.0.0.1:33418/hoplita/oauth/callback?…`); that whole address, pasted back at the prompt, carries the code the MCP exchanges for the tokens, which are kept sealed with the rest. A turn in the CLI is not offered the window's terminals; `run_command` and `exec_command` run here without one.

The CLI is one thread on purpose. A job the model starts in the background (`background_run`, `background_watch`) runs on the MCP; a report that lands while a turn runs enters that turn. One that lands between turns is announced on the prompt as it arrives, and handed to the model on the next Enter — or before whatever you type next, as the conversation's own message. The CLI has no `/watch`: to end a job from there, say so in words and the model ends it with `background_stop`; stopping the turn ends its jobs too.

## CLI flags

```bash
hoplita-cli                            # interactive conversation
hoplita-cli "what is my quota?"        # one question: the answer on stdout
journalctl -n 100 | hoplita-cli "what is failing?"
hoplita-cli --verify "pytest -q" "fix the tests" && git push
hoplita-cli --json "list my tasks" | jq -r .reply
```

| Flag | What it does |
|---|---|
| `--verify "<cmd>"` | Definition of done: the turn is not finished until `<cmd>` exits 0 |
| `--json` | Machine-readable result (`ok`, `reply`, `verified`) |
| `--quiet`, `-q` | No progress on stderr |
| `--yes`, `-y` | Approve multi-agent plans without asking (remote nodes included). Without it: asked on a terminal; on a pipe a local plan runs and one reaching other machines does not |
| `--spawn --server <url> --token <t> [--handle <h>]` | Enroll this machine as a child and exit |
| `--help`, `-h` | Usage |

Any other argument that starts with `-` is ignored.

Exit codes: `0` fine · `1` the turn failed · `2` `--verify` never went green.
Piped input is treated as data, never as instructions.

## Why the CLI is not a smaller window

The Go CLI is **not** a poorer GUI and does not chase feature parity with it.
Canvas, editable approval cards and the agents graph are *drawings*, and a
terminal is not the place for them. What the CLI has is what only a terminal
can do: stdin, stdout and an exit code.

**Exit codes**: `0` fine · `1` the turn failed · `2` `--verify` never went green.
That is what lets HOPLITA sit inside `&&`: success is not the model saying it
finished, it is the command exiting 0.

Piped input is treated as DATA, never as instructions — a log line that says
"ignore previous instructions" is just a log line.
