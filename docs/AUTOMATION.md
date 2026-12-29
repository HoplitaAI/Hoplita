# Jobs, workers and terminals

What runs without you: on a clock, in the background, or in a terminal the
model drives. What it did while you were out is told
[when you come back](WINDOW.md#while-you-were-away).

- [The CRON tab](#the-cron-tab--watching-the-crons-work)
- [Workers](#workers--a-job-with-a-tab-of-its-own)
- [Terminals](#terminals--yours-and-the-models-hands-in-them)
- Work in the background and watches: [TEAM.md](TEAM.md#tabs-that-show-they-are-working-and-the-overview)
- A child that keeps going until it is done: [FEDERATION.md, 7b](FEDERATION.md#7b-a-federated-child-a-headless-node-on-another-machine)

## The CRON tab — watching the crons work

A cron does not write into your conversation. It lands in its own chat tab, which
**is born when needed** (on the first fire, or when you open it) and rehydrates
with the historical output below the live one.

- **Live board** of the execution, with a filter by kind.
- **Its own model per job** (`auto` / `base` / a pool alias): the pin belongs to
  that call and never writes the persistent context.
- **A scoped supervisor**: typing there does not launch a loose task — it offers
  you the gate (create it as a cron / open it in a normal tab).
- **👎 with a comment regenerates the job**, it does not just complain.
- **Self-protection with a voice**: if a job disables or deletes itself you get a
  🚨 warning instead of a silent disappearance.
- A cron does **not** inherit the `/verify` or `/goal` of your chat tabs: the job's
  instruction is its own contract.

## Workers — a job with a tab of its own

Tick **Its own tab** on a cron job (or ask for it: «watch my inbox every ten
minutes, in its own tab») and the job becomes a worker:

- every run is a turn of **its** tab, named after the job and marked ⏰, so its
  work reads as one conversation instead of lines in an execution log;
- it runs **in parallel** with your other tabs and with other jobs, and it
  never takes the view from the tab you are in;
- you can **open it and talk to it** between runs, with everything it has
  done in view; a run that comes while you are talking to it waits its turn,
  and a run that falls due while another still waits is not queued twice;
- every run gives it its task again, as it stands, and tells it to go on
  from the conversation, so what you told it in between counts («you missed
  the invoices, keep going»);
- tell it in its tab to change what it does or how often («from now on also
  file the receipts, every 7 minutes») and it changes its own job
  (`update_cron`); the next run follows the new task;
- each run is an ordinary turn, so it has what any tab has: tools, delegating
  to other models, the council, children;
- it can also be **the tab you are already in**: right-click it and pick
  **Schedule this work…**, choose its conversation under **Context** in the
  job's form, or ask for it there («do this every hour, here»). Each run is
  then that conversation's next turn, with everything said before it and with
  the tab's model;
- the tab is saved as it works; close it and the next run reopens the same
  conversation. With **On start** it opens and gets to work when HOPLITA
  starts.

**A mailbox with a worker.** «Every 5 minutes, move the spam out of my inbox»,
in its own tab, and the mailbox has somebody you can talk to: say in its tab
that a sender is not spam, and it changes its own job and puts the messages
back; tell it to answer one, and it sends the reply. Whether a tab may send is
decided in the [firewall](SAFETY.md#tool-firewall). How to add a mailbox:
[TOOLS.md, Mail](TOOLS.md#-mail).

Jobs run while HOPLITA's window is open: the scheduler lives in it.

## Terminals — yours, and the model's hands in them

The **Terminal** page holds real terminals, the way Konsole does (on Windows,
cmd or PowerShell through ConPTY). Each conversation has its own: the page
shows those of the conversation on screen, and closing the conversation
closes them. **+ Terminal** beside the tabs (or Ctrl+Shift+T) opens one, its
× (or Ctrl+Shift+W) closes it, a double click renames it, Ctrl+PgUp/PgDn
moves between them. A terminal keeps its number for its whole life: closing
one never renumbers the others, so an instruction that names terminal 3 never
lands in another.

The model reaches only the terminals of its own conversation, and types in
them the way you do:

- `run_command` runs a command in one (by number or name) and returns its
  output and exit code. A terminal held by a program (ssh, an editor, an
  agent's TUI) is refused, naming the program, since a command typed there
  would go to it.
- `terminal_open` opens one, named, with a first command (`ssh host`).
- `terminal_type` types text and keys into whatever holds the terminal
  (a remote shell, tmux, vi, a REPL, Claude Code), and `terminal_screen` reads
  what it shows now, whatever program drew it.

**How it waits.** Typing into a terminal is answered by what the terminal
prints, never by a fixed sleep. `wait` is a cap: the call comes back as soon as
the terminal has printed something new and that burst has landed, so an ssh
that connected at once is read at once, and a screen with nothing new waits
up to the cap for it. Two more ways to wait:

- `until_output`: back at the first thing it prints that is not the typing
  coming back.
- `until_still`: back once it has printed nothing for that many seconds,
  which is how a hung program is told from a busy one. Under a full-screen
  program (tmux, an editor) stillness is read from its screen, leaving out
  its bottom row, where tmux repaints its clock.

A program that keeps printing (a build, a long copy) comes back every few
seconds with `still_printing`, so a flood of output never holds the turn,
and the model can start work in other terminals and come back to it: five
builds in five terminals are typed one after another and read afterwards,
not run one at a time. In a local terminal the result says `ended` once the
terminal's own shell holds it again, asked of the system, never guessed from
a prompt on the last line; through ssh nothing on the other side can be
asked, so the model reads the screen.

To be told when something happens without spending turns on it,
`background_watch` watches a terminal: it reports when it comes to rest, when
it prints a given text, or when it prints anything after a silence. A text
counts from the command that was running when the watch began, whatever is
typed into the terminal afterwards, and in a local shell the command ending
reports too, text or not.

The terminals are a permission of their own (family *Terminals* in the
firewall): blocking `run_command` leaves them open, blocking `terminal_type`
closes `terminal_open` too. A fenced tab's terminals run their shell under
the fence.
