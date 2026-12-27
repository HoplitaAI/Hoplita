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
<td width="50%" valign="top"><img src="docs/media/canvas-mark.png" alt="A shop page the agent drew, with a button and the title rounded by hand and numbered"><br><b>Point at it.</b><br>Round what you mean, say what you want, and only that changes. <a href="docs/CANVAS.md">The canvas →</a></td>
<td width="50%" valign="top"><img src="docs/media/ask-bar.png" alt="A bar over a web page: a question about the page, and its answer"><br><b>Ask from any program.</b><br>One key, one line, and it knows what you are looking at. <a href="docs/WINDOW.md#ask-from-any-program">The bar →</a></td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/media/team.png" alt="Three agents write notes side by side and a fourth waits to put them together"><br><b>Big job? It brings a team.</b><br>You approve the plan. Agents work side by side, and the last one puts it all together. <a href="docs/TEAM.md">Agents together →</a></td>
<td width="50%" valign="top"><img src="docs/media/code.png" alt="A change to a Python file, added lines in green, removed ones in red, with a discard button"><br><b>It writes the code. You keep what you like.</b><br>You see every edit, and one click discards the ones you don't want. <a href="docs/CODE.md">Code →</a></td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/media/machine.png" alt="A live map of a turn: calls to the model as points of light, the tools they start below"><br><b>Nothing happens behind your back.</b><br>The Machine draws every call, tool and token as it happens. <a href="docs/WINDOW.md#the-machine-over-the-transcript">The Machine →</a></td>
<td width="50%" valign="top"><img src="docs/media/memory.png" alt="Facts grouped by subject and linked to each other"><br><b>It remembers. You decide what.</b><br>What it learns about you is a map. Drag a memory where it belongs, correct it or erase it. <a href="docs/MEMORY.md">Memory →</a></td>
</tr>
</table>

And **hands**: a form, a shop, a game. It does it on your screen, on Linux,
macOS or Windows, and one click stops it. [Hands on the desktop →](docs/HANDS.md)

## 🧠 Your agents know each other

Put an agent on another machine and tell it, in a sentence, what it is for. Do
it with a few, and each one knows whom to ask. You can see all of it, and go
back from any answer to what began it.

<p align="center">
  <a href="docs/TEAM.md"><img src="docs/media/case.png" alt="A case and its route: the agent that reads the mail asked the one that runs the network, which asked the inventory, and the answer came back" width="860"></a>
  <br><sub>An example: a supplier writes asking for access, and three agents on three machines find out that nobody knows them.</sub>
</p>

<table>
<tr>
<td width="33%" valign="top"><b>They tell each other</b><br>Two tabs on the same file find out, and one's fix saves the other's afternoon.</td>
<td width="33%" valign="top"><b>They work while you sleep</b><br>A child on another machine keeps going until it is done, and asks when it needs you.</td>
<td width="33%" valign="top"><b>They answer to you</b><br>Each keeps its own memory of what it did. You have all of them, and you set the limits.</td>
</tr>
</table>

[Agents that work together →](docs/TEAM.md) · [Put one on another machine →](docs/FEDERATION.md#7-children)

---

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

Press **Configuration** in the window. It opens on **Models**: add one
model (name, model id, server URL, key) and it becomes the base everything runs
on. Add a web search key under **Search**. Everything else has a working
default. What the model must support and which search providers there are:
**[docs/FIRST-STEPS.md](docs/FIRST-STEPS.md)**.

## The guide

- **Start**: [Installing](docs/INSTALL.md) · [First steps](docs/FIRST-STEPS.md) · [The window](docs/WINDOW.md) · [Commands](docs/COMMANDS.md)
- **Get things done**: [Canvas](docs/CANVAS.md) · [Agents together](docs/TEAM.md) · [Jobs and terminals](docs/AUTOMATION.md) · [Hands](docs/HANDS.md) · [Web and other tools](docs/WEB.md) · [Code](docs/CODE.md) · [Research](docs/RESEARCH.md)
- **Make it yours**: [Models](docs/MODELS.md) · [Memory and skills](docs/MEMORY.md) · [What it may do](docs/SAFETY.md) · [Federation](docs/FEDERATION.md)
- **Look things up**: [Configuration](docs/CONFIG.md) · [Tools](docs/TOOLS.md) · [HTTP API](docs/API.md) · [Definition of done](docs/DEFINITION-OF-DONE.md) · [How it is built](docs/ARCHITECTURE.md) · [Troubleshooting](docs/TROUBLESHOOTING.md)

All of it, with a line on each page: **[the guide](docs/GUIDE.md)**. Or ask
HOPLITA: it reads its own manual.

## License

GNU General Public License v3.0 — see `LICENSE`.
