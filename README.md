<p align="center">
  <img src="hoplita.png" width="128" alt="HOPLITA">
</p>

<h1 align="center">HOPLITA</h1>

<p align="center">
  <b>The AI agent that answers to you.</b><br>
  It chats, codes, remembers and gets chores done.<br>
  On your computer, with the model you choose.
</p>

<p align="center">
  <a href="https://hoplita.net"><img src="docs/media/hoplita.gif" alt="HOPLITA at work, sped up: it draws a budget from notes, changes code, runs a team of agents, asks a friend's agent about dinner, and shows its work and its memory" width="860"></a>
  <br><sub>The real app with a real model. Only the clock is faster.</sub>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-GPLv3-blue" alt="GPLv3"></a>
  <img src="https://img.shields.io/badge/Linux%20%C2%B7%20macOS%20%C2%B7%20Windows-0f172a" alt="Linux, macOS, Windows">
  <img src="https://img.shields.io/badge/models-any%20OpenAI--compatible-10b981" alt="Any OpenAI-compatible model">
  <img src="https://img.shields.io/badge/tools-200%2B-38bdf8" alt="Over 200 tools">
  <img src="https://img.shields.io/badge/data-encrypted%20at%20rest-8b5cf6" alt="Encrypted at rest">
</p>

<p align="center">
  <a href="#install">Install</a> ·
  <a href="docs/RESEARCH.md">Distributed Research</a> ·
  <a href="docs/FIRST-STEPS.md">First steps</a> ·
  <a href="docs/GUIDE.md">Guide</a> ·
  <a href="docs/FEDERATION.md">Federation</a> ·
  <a href="docs/TOOLS.md">Tools</a>
</p>

## Install

Linux and macOS:

```bash
curl -fsSL https://raw.githubusercontent.com/HoplitaAI/Hoplita/main/install.sh | sh
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/HoplitaAI/Hoplita/main/install.ps1 | iex
```

No Python needed first; the same line updates. Then add one model in
**Configuration → Models** and a search key under **Search**:
[First steps](docs/FIRST-STEPS.md).

It works with llama.cpp, Ollama, vLLM, LM Studio, llama-swap or any cloud with
an OpenAI-style API.

<details>
<summary><b>Everything in one go, or in pieces</b></summary>

That line is the core: the agent, the window, the coding environment, the
memory, the federation. **Everything in one go** — the web browsing stack, the
desktop hands, the editor's language server and the structural diff; only the
CLI stays apart, it needs Go — is the same line with `--full`:

```bash
curl -fsSL https://raw.githubusercontent.com/HoplitaAI/Hoplita/main/install.sh | sh -s -- --full
```

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/HoplitaAI/Hoplita/main/install.ps1))) --full
```

**In pieces**: the plain line first, then the same line with `--browser`,
`--desktop`, `--lsp`, `--diffr` or `--cli` whenever you want that part; `--all`
is every part, the CLI and the system packages included. The installer ends by
listing which parts are in.

When the machine has no Python 3.11+ that can make a virtual environment, the
installer fetches a standalone one into the install folder. It creates the app
folder (`~/hoplita` on Linux and macOS, `%APPDATA%\hoplita` on Windows: your own
folder, no root or sudo; `--prefix` picks another), a virtual environment with
the core dependencies, `config.ini` and the desktop shortcuts.

To remove it, `python install.py --uninstall` takes away the program, its
virtual environment and its shortcuts and keeps your data (config, encrypted
store, memory, notes); add `--purge` to delete those too. The manual install
from a clone, every flag and what each system needs:
**[docs/INSTALL.md](docs/INSTALL.md)**. Every command: [docs/COMMANDS.md](docs/COMMANDS.md).

</details>

---

## A closer look

<table>
<tr>
<td width="50%" valign="top"><img src="docs/media/team.png" alt="Three agents write notes side by side and a fourth waits to put them together"><br><b>Big job? It brings a team.</b><br>You approve the plan. Agents work side by side, and the last one puts it all together.</td>
<td width="50%" valign="top"><img src="docs/media/code.png" alt="A change to a Python file, added lines in green, removed ones in red, with a discard button"><br><b>It writes the code. You keep what you like.</b><br>You see every edit, and one click discards the ones you don't want.</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/media/machine.png" alt="A live map of a turn: calls to the model as points of light, the tools they start below"><br><b>Nothing happens behind your back.</b><br>The Machine draws every call, tool and token as it happens.</td>
<td width="50%" valign="top"><img src="docs/media/memory.png" alt="Facts grouped by subject and linked to each other"><br><b>It remembers. You decide what.</b><br>What it learns about you is a map. Drag a memory where it belongs, correct it or erase it.</td>
</tr>
</table>

## 🌐 Your agent has friends

Two people, two computers, two agents. Whatever happens in one window, watch
the other.

<p align="center">
  <a href="https://hoplita.net/#friends"><img src="docs/media/federation.gif" alt="Alice's window and Bruno's side by side: they become contacts, share a folder and a date, one agent asks the other, both write in one conversation, a plan runs on both computers, a commit crosses, one finds a faster version and the other proves it, and Alice uses Bruno's model" width="860"></a>
  <br><sub>Two real apps through a real server, sped up. <a href="https://hoplita.net/#friends">The whole film, chapter by chapter</a>.</sub>
</p>

<table>
<tr>
<td width="25%" valign="top"><b>Share</b><br>A folder of notes or a date turns up on the other side.</td>
<td width="25%" valign="top"><b>Ask</b><br>Your agent asks theirs, and theirs looks it up and answers.</td>
<td width="25%" valign="top"><b>Talk</b><br>One conversation, several people, one agent.</td>
<td width="25%" valign="top"><b>Team up</b><br>One plan, run on several computers.</td>
</tr>
<tr>
<td width="25%" valign="top"><b>Code</b><br>A commit crosses. You decide if it stays.</td>
<td width="25%" valign="top"><b>Research</b><br>One machine finds it faster, another proves it.</td>
<td width="25%" valign="top"><b>Lend</b><br>Your friend's model, in your chat.</td>
<td width="25%" valign="top"><b>Allow</b><br>Friend by friend, what each may ask, see or use.</td>
</tr>
</table>

Everything leaves your computer sealed, and the server in between carries what
it cannot read. Use hoplita.net or [run your own](https://github.com/HoplitaAI/Hoplita-server):
[Federation, step by step](docs/FEDERATION.md).

---

## 🧪 New: Distributed Research — many machines improve one project

> Say what better means. Every machine that joins runs the loop on its own
> hardware with its own models; a win travels signed, other machines reproduce
> it and vote, and only then it becomes everyone's next best version. Or keep it
> on your machine, for you alone, while you sleep.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/media/research-network-dark.svg">
    <img src="docs/media/research-network-light.svg" alt="The network: many machines run the loop, a win travels signed, three other nodes reproduce it and vote, and with two votes it becomes everyone's best version" width="860">
  </picture>
</p>

No judge machine and no trust in the server: it relays and counts, and a win
counts only when other machines have reproduced it on their own hardware.
Joining the network takes a federated identity first, on `hoplita.net` or a
server of your own: [Federation, step by step](docs/FEDERATION.md#1-choose-a-federation-server).

**What one machine does alone**, before any network joins in:

<p align="center">
  <a href="docs/RESEARCH.md"><img src="docs/media/research-challenge.png" alt="The Research tab: a small C inference engine made twenty-nine times faster, the measure, its curve and what got better" width="860"></a>
</p>

<table>
<tr>
<td width="33%" valign="top"><b>⚡ 29× faster, same tokens</b><br>A small inference engine in C: 26.7 → 774 tokens/s in two kept changes, every generated token unchanged.</td>
<td width="33%" valign="top"><b>🎯 21% → 100% right</b><br>A buggy converter, its challenge designed in a conversation from one sentence.</td>
<td width="33%" valign="top"><b>✍️ 0.08 → 0.89</b><br>Error messages, scored by a model against criteria in plain words.</td>
</tr>
</table>

Real runs with a local model, each a test in this repository.
**[How it works →](docs/RESEARCH.md)**

---

## What's inside

<p align="center">
  <img src="docs/media/every-chore.png" alt="One agent, every chore: mail, office, PDF, web, calendar, jobs, canvas, pictures, code, memory, desktop, council" width="860">
</p>

<table>
<tr>
<td width="33%" valign="top">
<h3>🔐 Yours, encrypted</h3>
<p>Notes, tasks, credentials, memory and sessions in one SQLCipher database, with
a credential vault the model uses without seeing the passwords, and a tool
firewall at every door.</p>
</td>
<td width="33%" valign="top">
<h3>💬 Chat that does the work</h3>
<p>Tabs that are each their own world, two hundred tools, web and browser,
Office and PDF, a live canvas, and a definition of done the turn has to meet.</p>
</td>
<td width="33%" valign="top">
<h3>🧠 Several models, one assistant</h3>
<p>A pool of models with a router, a planner that splits a task into sub-agents,
and a 🏛 council where models deliberate and vote.</p>
</td>
</tr>
<tr>
<td width="33%" valign="top">
<h3>💻 A real coding environment</h3>
<p>A repository open in the 💻 Code tab, changes per hunk, commits that branch
first, and a 🧭 whiteboard that explains code anchored to its lines.</p>
</td>
<td width="33%" valign="top">
<h3>🌐 Federation</h3>
<p>Share notes, projects and code with your contacts, signed by you and sealed to
them: the server relays what it cannot read.</p>
</td>
<td width="33%" valign="top">
<h3>🧪 Distributed Research</h3>
<p>Many machines improve one project: each measures changes on its own hardware,
and a win counts once others reproduce it. Or alone, on yours.
<a href="docs/RESEARCH.md">More →</a></p>
</td>
</tr>
</table>

<details>
<summary><b>Everything, in detail</b></summary>

### Your data, encrypted and yours
- **Everything in one SQLCipher database** — notes, tasks and appointments,
  credentials, cron jobs, facts, lessons, sessions, the firewall — encrypted
  with a key derived from your master password, asked for when the MCP starts.
- **A credential vault**: sites, users, passwords and TOTP secrets. The agent
  gets a credential without the password in its answer, generates OTP codes,
  and the browser agent logs in with the secrets kept out of the prompt.
- **Private notes**: mark a notes folder **local-only** 🔒 and it is never
  shared, never published and never leaves the machine — and in that project's
  turns the agent does not even get the federation tools.
- **A tool firewall**, global and per tab, enforced at every door: the tool
  list, the call endpoint, the loop, delegation and the GUI.

### Chat that does the work
- **Tabs, each its own world**: its conversation, its model, its reviewer, its
  firewall, its project and its queue of pending messages.
- **Agentic by default**: web search (Perplexity, Tavily, Exa, Firecrawl),
  scraping, autonomous browsing with browser-use and Playwright, files, shell,
  PDF and image input, Word, Excel and PowerPoint read and edited, notes, tasks
  and calendar, generated pictures and charts on a live canvas.
- **A definition of done**: `/verify <command>` keeps the turn going until the
  command passes; `/goal <text>` states the bar in words; a **reviewer model**
  checks the answer before you see it, and you can open its review — the
  verdict, what it asked for, and the answer it judged.

### ⏰ Cron jobs that think
Scheduled tasks — fixed time, interval, daily, weekly, or at every start — run
as full agentic turns with their own log. Their output lands in a chat tab of
its own, with a supervisor scoped to your jobs: dislike a result and it
rewrites the job.

### Several models, one assistant
- **A pool of models** with one elected as the base. Every job — browsing,
  background memory work, planning, reviewing, vision, taking over when stuck —
  can run on its own model.
- **A model router**: before each turn a short call reads the request and the
  plain-language profile of each pool model (heavy coding, vision, quick
  chat…) and sends the turn to the one that fits, or keeps it on the base. The
  chat says where it went. `/model <name>` pins one by hand, `/model auto`
  hands the choice back.
- **The 🏛 Council**: several models deliberate on any matter by turns —
  answer, examine, reformulate — and vote. A stuck turn can convene one itself.
- **Multi-agent orchestration**: a planner splits a task into sub-agents, each
  on its own model, shown as cards with a dependency graph, and runs them after
  you approve the plan.
- **Metacognition while it works**: the model keeps a live intent list you can
  watch; a stall is detected by progress and time, not by a step count, and
  answered with a question, then a council, then another model, then an honest
  close that says what blocked it.

### A coding environment, not a chat about files
- The **💻 Code tab** opens a real repository: changes with per-hunk reject,
  commits that branch first on `main`, history and interdiffs, symbols from the
  LSP, project-wide search, and git checkpoints.
- **RUN / Verify**: a command, what you expect to see, and a model that judges
  the output against your words.
- **The 🧭 Whiteboard**: the agent explains code on a live page — what and why,
  the design as a diagram, the call path old against new — where every phrase is
  anchored to a file and line at a pinned commit and verified against those
  bytes. It follows the code and offers to bring itself up to date.
- **A project's memory**: its `rules`, `spec`, `future` and `journal` notes and
  its task board, read by the agent before it touches anything.

### Memory that keeps itself
- **Facts, lessons and a journal**, searched by words — no embedding server.
- A **write gate** meets each new fact with the ones it overlaps: new, the
  same, an update, or a newer truth that archives the old one. A periodic pass
  curates the rest, and every change it makes can be undone.
- **Working memory per conversation**, and `/why` shows exactly what was put
  in front of the model on the last turn.

### Federation: share without trusting the server
Optional, and built so that the server is a **relay that cannot read what it
carries**. The server is [Hoplita-server](https://github.com/HoplitaAI/Hoplita-server);
run your own or use a public one.
- **Signed trust**: every user has an Ed25519 identity. A contact or a share is
  valid because *you* signed it, not because the server says so.
- **Share what you choose** with each contact — a notes folder, a task project
  with its whiteboards, appointments, skills — encrypted to the recipient's key,
  with explicit acceptance on the other side and permissions per share. Edits
  travel within seconds, pushed over a WebSocket.
- **Public folders** anyone can subscribe to with one click.
- **Co-work on code**: share a repository with a contact, see what arrives from
  them, take it or discard it, and leave when you are done.
- **Ask a contact's agent**, and pilot a session on another of your nodes.
- **Your own machines in sync**: everything that is yours travels between your
  devices as one snapshot sealed to your own key, with tombstones for deletions,
  so a laptop that comes back after a long time away does not undo what
  happened meanwhile.
- **Children**: headless nodes on other machines with their own identity, or
  personalised packs — a role, a model, a few folders, an avatar — that run
  here as sub-agents and show up in your contacts.

### Hands on the desktop
The model can see the screen and act on it — windows, the accessibility tree,
clicks, keys and screenshots — with an on-screen hoplite that stops it on one
click, and a gate that asks before the screen goes to a model outside your
network.

### And more
- **External MCP servers** (stdio or SSE) add their tools to the catalogue.
- **Skills**: reusable instructions, pinned or found on demand.
- **Prefix-cache friendly**: the history is append-only and the tool block is
  frozen per turn, so a local server reuses its cache across the conversation.
- **English and Spanish** interface (`lang/*.json`).

</details>

---

## Run

The installer creates desktop shortcuts: start **HOPLITA MCP Server** first (it
asks for the vault password), then **HOPLITA**. On Windows a single shortcut
starts both. From a terminal, in the install folder:

```bash
venv/bin/python hoplita-mcp.py --port 9077   # the brain; asks for the vault password
venv/bin/python hoplita-gui.py               # the desktop GUI
./cli/dist/hoplita-cli "your question"     # or the CLI
```

## Configure

Press **Configuration** in the window. The dialog opens on **Models**: add one
model (name, model id, server URL, key) and it becomes the base everything runs
on. Add a web search key under **Search**. Everything else has a working
default. What the model must support and which search providers there are:
**[docs/FIRST-STEPS.md](docs/FIRST-STEPS.md)**.

## Documentation

- [Installing](docs/INSTALL.md) — Linux, macOS and Windows, step by step.
- [First steps](docs/FIRST-STEPS.md) — the model and the search key HOPLITA
  needs, and where they go.
- [Commands](docs/COMMANDS.md) — every `/command` of the chat and the CLI, and
  the CLI's flags.
- [User guide](docs/GUIDE.md) — install, configuration, every tab and page,
  models and roles, external MCP servers, memory, federation, the CLI and
  troubleshooting.
- [Distributed Research](docs/RESEARCH.md) — many machines improve one
  project, each win reproduced by others before it counts, or a loop of your
  own; what can be improved, how better is told, the two doors.
- [Federation, step by step](docs/FEDERATION.md) — your account, your own
  machines, contacts, sharing, co-working on code, and children: a pack that
  runs here or a node of its own on another machine.
- [Configuration reference](docs/CONFIG.md) — every `config.ini` key with its
  real default.
- [Tools](docs/TOOLS.md) — every tool the model can call, with its arguments.
- [HTTP API](docs/API.md) — the MCP's endpoints and the turn's event stream,
  for writing another face.
- [Definition of done](docs/DEFINITION-OF-DONE.md) — how the Code tab decides
  that a job is finished.

## License

GNU General Public License v3.0 — see `LICENSE`.
