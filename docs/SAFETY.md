# What it may do

What the model is allowed to use, what its commands may touch, and where your
passwords are.

- [Tool firewall](#tool-firewall)
- [The fence of a tab's commands](#the-fence-of-a-tabs-commands)
- [Encrypted vault](#encrypted-vault)
- What each of your contacts may do: [FEDERATION.md, 4](FEDERATION.md#4-contacts)
- What leaves for the server, and what it cannot read: [FEDERATION.md, 9](FEDERATION.md#9-how-it-works)

## Tool firewall

- Visual panel in the 🛡 Tools tab: the general policy, by families (one tick
  takes a whole family), with search on top
- State persisted in the encrypted SQLCipher store (`firewall`)
- Blocked tools are neither exposed to the LLM nor executed
- A tool that opens the same door as another under a different name is blocked
  with it: blocking `run_command` also blocks `exec_command` (the shell without
  the terminal) and the shell probe of the watchers
- It applies everywhere: chat, CRON, CLI
- **Per tab**: right-click a chat tab → «This tab's firewall…». A tick there is
  what that conversation may use, sub-agents included, and it works both ways:
  - **Open only here**: a tool the general firewall closes (marked *closed in
    general*), ticked here, is open in this conversation and in no other. Keep
    `run_command` closed in general and open it in the one tab that needs it.
    The tab wears 🔑
  - **Blocked only here**: unticked, this conversation does without it. The tab
    wears 🛡
  - What is open or blocked only in the tab is written above the list, by name,
    and in the tab's tip. It is saved with the conversation and comes back with
    it; resetting a conversation closes what it had opened
  - **It holds at once**, here and in the general list: a turn that is already
    working, and its sub-agents, are told what they have gained or lost and go
    by it from their next step. No need to stop it and ask again
  - What you open here reaches every sub-agent of the conversation, whatever
    role the plan gave it. The terminals too, also when each one works in a
    git worktree of its own
  - A background job or a watch follows its tab: close the tool in the tab and
    its next round is refused
  - Someone you invite to write in a conversation writes with what that
    conversation has open. The agent of a contact never gets it
  - Mind the shell: blocking the web family does not stop `run_command` from
    reaching the internet with `curl`: block «System» too when the web must
    really be off
- Tools from external MCPs appear automatically, in a family of their own per
  server
- Two badges, nothing else painted: «system» for what can run commands or write
  files, «external» for what comes from an MCP server you configured

### The fence of a tab's commands

The firewall says which tools a conversation may use; the fence says what its
commands may touch. Right-click a chat tab → *Fence this tab's commands…*:

- **Folders it may write in**: *Add folder…* adds them. Always writable as
  well: the project open in the tab, the temporary folders, your caches
  (`~/.cache`, `~/.local`, `~/.npm`, `~/.cargo`, `~/go`…) and the terminal.
  Everything else can be read, not written. When the project is a part of a
  git repository, a worktree of it or a submodule, the repository's own `.git`
  is writable too, or git could not commit there; the rest of the repository's
  files are not. A second tab on the same repository works in a worktree
  HOPLITA makes beside it (`<name>.worktrees/…`): that is its project, and
  where it may write.
- **Folders it may not read**: none unless you add them; *Hide my home folder*
  adds yours. Neither the tab's commands nor HOPLITA's tools read there, a link
  to it included. Inside it they still read the open project, the folders of the
  first list, and what programs need: language tools and the settings of the
  shell and git (`~/.bashrc`, `~/.gitconfig`…; add one of those to the list to
  hide it too). On Linux the commands cannot list the folders above it either
  (`ls /home`). *What a fence hides*, in the settings, is what every new fence
  starts with (`[CHAT] fence_hide`).
- **Allow the network**: unticked, its commands open no TCP connection.

**By default**: off. *Fence the commands of new tabs*, in the settings under Conversation → Tools
(`[CHAT] fence_by_default`) makes every new tab start fenced, with no folders
of its own and the network on, and also a tab in which you open the shell when
the general firewall closes it. Each tab's menu changes it or takes it off.
When it cannot be done as you open the shell (the machine cannot fence, or
something runs in one of the tab's terminals, which fencing would end) the
chat says so.

From then on `run_command`, `exec_command`, the command of a background job
and the shells of the tab's terminals are sealed by the kernel before they
start (Landlock on Linux 5.13 or later, the network from 6.7; Seatbelt on
macOS, where opening an app, Apple events and launchd jobs, which would run
outside the seal, are refused too): a write outside
the folders, or a connection with the network off, is refused by the system
itself, and the result tells the model it was the fence. A sealed process
cannot be unsealed, so changing the fence gives the tab's terminals a new
shell, and the chat says how many. Opening another project does the same to
those with nothing running; one at work keeps the fence it had, and the chat
says so. On a machine that cannot fence, a fenced
tab's commands are refused, never run unfenced (`GET /fence/state` says what
this machine can do).

HOPLITA's own tools that write files (writing or patching a file, office
documents, PDFs, downloads, moving, deleting) run inside the MCP, not as
processes, so the kernel cannot seal them per tab. While a fenced tab works
they are held to the same folders by a check of HOPLITA's own, an audit hook
every file write of the MCP passes through. That one is not the kernel's: a
library writing from C does not pass it.

**What works for the tab wears the fence too**: the sub-agents of its plans, on
your models or on Claude Code; a Claude Code tab (its commands are sealed and its
file tools write only inside; hooks and settings the project carries for Claude
Code are not run); the cron jobs it makes, whose form shows the fence and lifts it;
and the git and code checkers HOPLITA runs on its folders, because a hook or a
build script there is a file a fenced command can write. The worktrees of a plan's
sub-tasks are made by HOPLITA beside the project (`<name>.worktrees/sub-…`) and
removed when their work comes home. A fenced tab cannot add a tool server to
HOPLITA's settings, nor write its program. On Linux, a fenced command that asks
HOPLITA's own server to do something is refused; on macOS that is not checked yet.

**What it does not reach**:

- a program that was already running outside the fence and takes orders, such as
  a `tmux` server, the session's `systemd` or Docker: what it is asked to do, it
  does unfenced;
- another machine you `ssh` to, a child you ask, and the desktop hands, which use
  the programs on your screen, a file manager included: close those tools in the tab if you do not want them;
- what you run yourself later in the project's folder: a hook, a makefile or a
  script written there runs as you.

The fence is saved with the conversation and travels with each turn. The tab's
menu reads *🔒 This tab's commands are fenced…* while it holds; the same entry
changes it or takes it off. Details in [CONFIG.md](CONFIG.md), «The fence of a tab's
commands».

### Going over what was run

[**What it ran**](WINDOW.md#what-it-ran) lists every call of a turn, by
family of tool, and hands the ones you tick to another model to judge: whether any was
dangerous, sent data out, or went beyond what you asked.

## Who can talk to the server

The window and the terminal talk to a server of the same machine, on
`127.0.0.1`. That address keeps other machines out, not the web pages open in a
browser of this one: any of them can send a request there. So the server answers
only who brings its key, a file of the install's folder (`server.key`) that only
your user can read. The window and the terminal read it by themselves; there is
nothing to set up. A page in your browser, in the agent's, or on the canvas does not
have it, and gets nothing: it runs no tool and reads no data.

A program of your own user can read the file, as it can read the rest of your files.
To change the key, delete the file and restart HOPLITA whole.

## Encrypted vault

- **SQLCipher**: one encrypted database, `hoplita.db` in the HOPLITA data folder,
  with row-level writes and a key derived from the master password
  (PBKDF2-SHA256, 600,000 iterations, derived once per start)
- It stores: TODOs (appointments + tasks), notes, credentials (site + user +
  password + URL + OTP secret), CRON jobs, facts/lessons/experience, the
  firewall, saved sessions and canvases
- The only separately encrypted file is `fed_identity.json.encrypted`: the
  federated identity, portable on purpose
- The password is requested when the MCP starts (every manager shares the same one)
- It can be changed with the server running, from **Configuration → App →
  Vault** or `python/hoplita_passwd.py` (`POST /vault/password`, this machine
  only, never a tool), all or nothing: the identity file sealed under the
  new password is written beside the old one and read back, the database is
  re-keyed in one transaction with its note bodies, and the file takes its
  new seal in one rename; a copy of both that opens with the old password
  goes to `backups/` first. It is this machine's password: another machine
  carrying the same identity keeps its own
- Adding and deleting credentials is yours alone, in the credentials dialog
  (`/creds`): no tool does it
- One implementation for every store: the `EncryptedStorageManager` base class
- The database keeps rolling backups (the newest 30)
- Note bodies carry a second, content-level encryption layer inside the
  database
