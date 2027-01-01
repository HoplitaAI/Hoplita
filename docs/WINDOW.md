# The window

Everything is in one window: the pages down the left, your conversations under
them, and the conversation you are in filling the rest. This guide goes
through it, from what you see first to the small things worth knowing.

- [The hoplite](#the-hoplite)
- [The pages](#the-pages)
- [The chat has tabs](#the-chat-has-tabs)
- [History](#history)
- [Ask from any program](#ask-from-any-program)
- [While you were away](#while-you-were-away)
- [The machine over the transcript](#the-machine-over-the-transcript)
- [Pasting files into the chat](#pasting-files-into-the-chat)
- [The notes editor](#the-notes-editor-rich-on-screen-plain-in-the-store--and-honest-about-it)
- [What DELETE means, and what CLEAR means](#what-delete-means-and-what-clear-means)
- [The size of the text](#legibility--the-zoom)

## The hoplite

<p align="center">
  <img src="media/hoplite.png" alt="An empty conversation: the hoplite drawn in points of light, its eyes lit" width="860">
</p>

A conversation nobody has spoken in yet has the hoplite in it, made of
thousands of points. It follows your pointer with its head, its eyes light up
as you type, and it bursts when you send. Its eyes stay, in the window's
corner, before the name, and they say what is going on:

| Eyes | What it means |
|---|---|
| red | the model is thinking |
| green | a tool is running |
| amber | it waits for your answer |
| blue | you are typing, or it has just finished |
| nearly closed | at rest |

When the conversation in front of you stops to ask you something, the whole
hoplite comes over the window, amber, and stays until you move the pointer or
press a key. While something works out of sight (another page, another
conversation) a short light in the middle of the window's top edge says so,
and it opens once in green when that ends.

Right-click the eyes to choose: alive, still or off. `[APP] effects = false`
stills everything that moves in the window.

## The pages

Down the left column, by name:

| Tab | What it holds |
|-----|---------------|
| **CHAT** | LLM chat (streaming), in [tabs of its own](#the-chat-has-tabs). Image/PDF paste. Token counter with auto-compaction |
| **TODO** | Two sides, chosen in the sidebar. **Appointments**: a calendar of their own, month, week and the agenda (every appointment in order, past and future), the urgency as a colour (translatable, stable internal keys), the federated ones waiting under **Pending**; a day or an hour clicked is a new appointment at that moment. **Projects**: tasks with status/progress and per-project sub-tabs: 📋 list, 🧩 **boxes** (tasks colored by priority, the % edited in the box — stepper, bar click or typed, no dialog), 🕸 **dependency tree** (deps stored by `uuid` so they survive federation; cycles shown in red, never auto-broken; a dependency whose task was deleted elsewhere is shown as such, not hidden) and 🕒 **timeline** (append-only `project_events`: who, what, from which machine — it syncs across devices and logs federated edits under their author's handle) |
| **NOTES** | Notes by category, edited as rich text and stored as plain markdown |
| **CRON** ([guide](AUTOMATION.md)) | Scheduled tasks (`fixed`/`interval`/`daily`/`weekly`/`startup`). Agentic execution with its own log. `startup` («When HOPLITA starts») runs once each time the app opens — for a machine that is not on all day |
| **Tools** ([guide](SAFETY.md)) | The firewall: enable/disable tools globally |
| **Memory** ([guide](MEMORY.md)) | One page for everything it remembers, with one search that also reaches every sentence ever said. At the top, a strip with **one point for each memory**: further right the later it last came up, brighter the more life it has left; a click opens it, and a search dims what it leaves out. Below, the memories as sentences, under what is to become of them: **Always**, **In progress** (it asks you when it stops coming up), **Passing** (it goes by itself), then **How you want it** (lessons) and **What was tried** (experience). A click opens one where it is: where it came from, and **Correct**, **Pin**, **Forget**. Ctrl or Shift picks several, Del forgets them, and **Undo** brings them back for a few seconds. What waits for your yes or no comes first, only when there is something. **Review** holds all of that, what the memory pass did on its own, each change with **Undo**, **Review it now** to run the pass over the whole store, and what **Review and improve** proposes, with its queue. **Graph** is the map you arrange by hand. The archive, with its size, and the wipe-alls are under **More…**. While something newer than what you last saw waits, Memory shows a red **!** |
| **Canvas** ([guide](CANVAS.md)) | The agent's free visual surface, one per chat tab, as a curtain that slides over its transcript from the right (**Canvas** on the federation line, the line above the chat, shows or hides it; ⤢ on its bar puts it over the whole page): charts, pages, generated pictures (as figures; **Save as…** writes them to files); `canvas_eval`/`canvas_see` let the model check what it drew |
| **Terminal** ([guide](AUTOMATION.md#terminals--yours-and-the-models-hands-in-them)) | Terminals in tabs, like Konsole (Linux, macOS and Windows, where cmd or PowerShell run through ConPTY, in UTF-8): each conversation has its own, the page shows the ones of the conversation on screen, **+** beside the tabs or Ctrl+Shift+T opens one, its × or Ctrl+Shift+W closes it, the right button has both, a double click renames it, Ctrl+PgUp/PgDn moves between them; each keeps its number while it lives (closing one never renumbers the others, nor is a number given again), and closing the conversation closes them. Its model reaches only its own: `run_command` by number or name, and the `terminal_*` tools to drive what runs in one (ssh, tmux, an interactive agent) |
| **Contacts** ([guide](FEDERATION.md)) | Federation: identity, contacts, presence, permissions |
| **Research** ([guide](RESEARCH.md)) | Autoresearch: a way in that shows what a challenge is; your challenges as stories (the gain, its line, what it does now), each with its measure and curve, what got better in words, a model to ask about it, and every attempt whole inside; the federation's challenges, read whole before joining; and a new challenge talked through with a model, measured or judged in words, its evaluator tried before it runs |

On the line above the chat, three buttons (Machine, Agents, Code)
switch the chat area to a page of the active tab, and pressing one again returns to the conversation; a third, [**Council**](TEAM.md#the--council--other-models-in-the-conversation-and-a-vote), brings other models into the conversation itself:

| Page | What it holds |
|------|---------------|
| **Machine** | The conversation drawn as what happened: a cascade with a lane each for its turns, its model calls, its sub-agents and council seats, its tool calls and how each ended, every node glowing where it happened in time and hung from what started it (the idle time between turns folded away), with a scrubber that replays it; the conversation's figures on top (time, turns, calls, tools, agents, tokens out, cache hits, failures); beside it the highlights (failures, slow tools, finished agents, each joined to its node by a line), the log and the detail of any node; and under it the dashboard: tokens per model call (read from cache, new, written), the speed that arrives in tokens per second (each call's tokens over its whole time, waiting included) and, apart, how fast the model wrote and read the prompt (the server's own figures when it gives them, as llama.cpp does; otherwise measured from the streamed answer, where reading also holds the network and any queue), the context each call carried and how much of it the cache served, and the time spent in each tool with its failures. Beside the transcript itself, a narrow panel keeps the running turn's clock, speed, context and tools in sight, its speed being the turn's tokens over the time waited for them, and under it how fast the model wrote, how fast it read the prompt and, when the turn ends, the time spent outside the model's calls |
| **Agents** ([guide](TEAM.md)) | The multi-agent board: sub-task cards + dependency graph, with the model assigned to each. On top, the 🧭 band with the turn's intent list (metacognition), crossed out live |
| **Code** ([guide](CODE.md)) | The code view of the active chat tab: project, changes, editor, symbols, history, search, the VERIFY and CO-WORK pages, the 🧭 whiteboard page and the 🗂 board of the project's lines of work |

And one special chat tab, **CRON**: where the crons land — their output, and a supervisor scoped to your jobs. It is born when something happens, not at startup.

## The chat has tabs

Each one is a conversation with its own context, its model
(`/model`), its judge (`/qa`), its code project, its `/verify` and its `/goal`.
Turns are serialized per tab — talking in one does not interrupt another's work;
what you type while a turn runs is handed to the turn, or waits in the tab's
queue when it carries files; both show above the box, where a click on a line
takes it back to edit (out of the turn's hands while it has not read it) and
✕ drops it. It is read before the next step starts, it outranks the plan the
model had, and what it answers you shows at once while the work goes on.
**Ctrl+Enter** does not wait for that step: the reply it was writing, the
command or the search it had running are cut, it reads you, and the same turn
goes on with everything it had —
and the session is stored encrypted and synced. The CRON tab is a special case:
a singleton, and it only exists from the moment a cron fires or you open it.

## History

Conversations save themselves. **History**, in the left column, is their page:
the list by when each was last used, and beside it the one you picked, read
before it is opened. The search looks at titles and at what was said. **Open**
brings one back in a tab, **Delete** takes it from every machine of yours; the
row closes where it stood and there is a moment to **Undo**, before anything is
told to the server. **Clean up** marks in the list what it would take by date.
The star keeps a conversation at the top whatever its date, on every machine
of yours, and the clean-up leaves it alone.

## Ask from any program

<p align="center">
  <img src="media/ask-bar.png" alt="A web page about a battle, and over it a dark bar with the hoplite's eyes, a question about the page and its answer" width="860">
  <br><sub>On a Mac, over a page open in the browser: the question is about what is in front, and so is the answer.</sub>
</p>

Press **Ctrl+Alt+J** (⌃⌥J on a Mac) in any program. A bar comes over whatever
is on the screen; type your question and the answer appears right there.

- **It knows what you are looking at.** «Who won this battle?» is about the
  page in front: it reads the screen when the question needs it. A model
  outside your network asks you first, in the bar itself.
- **It is one of your tabs.** The question runs in a tab of its own, with that
  tab's memory, firewall and history. **Open in HOPLITA** takes you to it.
- **It goes on.** Called again within five minutes, the bar continues the same
  conversation. Later than that, it is a new one.
- **Esc** closes it; **Stop** ends what it is doing. While the model uses the
  screen, the bar folds and leaves only the small eyes with their Stop.

Where the key works:

| System | The key |
|---|---|
| macOS, Windows | It works as it is |
| Linux with Plasma (KDE) | It works as it is, and shows in the system's shortcuts under HOPLITA; a key chosen there is kept |
| Other Linux desktops | The desktop owns its keys: give one, in its settings, to `hoplita_launch.py --ask` |

Another key, or none: `[APP] ask_key` ([CONFIG.md](CONFIG.md#app--application)).
A second key, `board_key`, opens the project's whiteboard in a window of its
own over any program.

## While you were away

Leave the window for ten minutes or more and, when you come back, a line over
the conversation says in one breath what happened: *1 waits for you · 1 failed
· 3 done*. It appears only when there is something to say.

**See it** opens a page with one row for each thing, what waits for you first:
the turns that ended in your tabs, with the last thing they said; the
scheduled jobs that ran, with the reason if one failed; the appointments whose
hour went by; and what waits for your yes or no in Memory. A click on a row,
or Enter, takes you to it.

## The machine over the transcript

**Machine**, over the chat, turns the page into the active tab's work as it
happens: lanes for its turns, model calls, sub-agents, tools and how each
ended, every point hung from what caused it, with a replay, a log and the
tokens, speed, context and time in tools below. A long conversation shows its
last turns and goes with the one that runs; **⤢** shows the whole session and,
pressed again, the last turns; the wheel zooms where the pointer is and a drag
moves along. Where there is no web view to draw it, a dial takes its place.
A session with a contact or an emancipated child has its Machine too: the turn
that runs over there drawn in your tab, on that machine's clock, and on their
side the same work in theirs.

## What it ran

A turn can make hundreds of calls, too many to follow in a log. **What it ran**
puts the turn's on one page: the turn you open it from, else the last one. The
list at the top goes to another turn, or to the whole conversation.
It opens with the button beside the chat, from a turn's panel, and from the menu
of the tab. It works backwards too: open a conversation of another day from
**History** and its page is there.

**Nothing is cut and nothing goes.** Every call is written in the vault's
database, encrypted, as it starts, and completed when it ends: its arguments
whole, its answer whole (a command's entire output, not the end the model is
given), and the thinking before it, a sub-agent's included. Compacting,
closing or reopening the conversation changes none of it, and there is no limit
of turns. A call you stopped is there, with no answer. It goes when you delete
the conversation; an anonymous one writes nothing. It stays on the machine that
ran it: it does not travel with the sync.

- **By family, on the left**: the family is the beginning of the tool's name
  (`terminal_*`, `git_*`, `fed_*`), with how many calls it has and its tools
  under it (`terminal_type` 99, `terminal_screen` 22). A tool alone in its family
  goes by its own name.
- **Just as they were made**: each call is its tool and what it was given, with
  nothing taken out. A click opens it whole, with what came back.
- **Sift**: search inside the calls and their results, or see only those that
  failed.
- **Tick** a family, a tool, a turn or single calls, and at the foot: **Copy** them as
  text, or write your question and **Analyze with…** one of your models. It
  opens a tab where that model gets those calls, whole, and your question as you
  wrote it; with no question, the tab opens with the calls attached and you ask
  there. Ask what you want: what was dangerous, wrong, inefficient. That tab
  has no tools:
  nothing written in a command or in a result can make the judge do anything.

Each call keeps its number, so *[98]* in the answer is found by searching `[98]`.
With **With what came back**, the start of each result goes too (1500 characters).

A model's judgement is an opinion. And a conversation that was compacted keeps
the beginning of the commands from before if they ran in an earlier version;
those are marked *only its beginning is kept*.

## Pasting files into the chat

- **Ctrl+V screenshot** → image to the vision LLM
- **Multiple Ctrl+V** → a queue of files, all sent when you press Enter
- **Drag & drop** → same effect
- Supported: PNG, JPG, GIF, WEBP, PDF, DOCX, XLSX, PPTX and any text file (a log,
  JSON, code…), up to 20 MB each. One that cannot go is said, with why
- Images → `image_url` data URI to the chat model. A model declared blind never
  receives an image: when a model that sees is at hand (`[CHAT] vision_model`,
  «Vision» on the Models tab), it describes each picture first and the
  description stands in its place
- PDFs → text extracted with `pdftotext` where it is installed, PyPDF2 otherwise, whole
- Office files → their text, whole
- Text → inline in the context, whole
- A document that does not fit in the tab's model is not sent: the chat says how
  much it takes and how much the model holds, and the message stays in the box.
  A second Enter sends it all the same; a link takes the files off

## The notes editor: rich on screen, plain in the store — and honest about it

One editor, formatted in the hand, markdown in the store. The invariant lives
at the door: notes are loaded with `setMarkdown` and saved through
`_note_editor_markdown()`, so the store never holds rich HTML.

**A line break you typed is a line break.** In plain markdown a single newline
is a SPACE, which would turn a note of commands, one per line, into one
run-on line. The pane renders the way GitHub renders a comment: every newline inside a paragraph is a hard break
(fenced blocks, list items, headings, quotes and table rows are left to their
own syntax). A save from the pane gives you back the lines you had adjacent,
without the blank lines Qt writes between hard breaks; a blank line you typed
stays.

**And the formatted view is only offered when it is TRUE.** What the pane
still cannot carry — indentation, backslashes, globs (`*` is emphasis to
markdown) — opens in RAW, with its exact bytes, editable, and a line saying
why; the Raw button's flip back to the pane goes through the same door. The
check is not byte equality (Qt re-wraps long prose and writes `1.  ` for
`1. `, which loses nothing) — it is whether LINES or CHARACTERS are lost.

Everything that follows from the same rule:

- **`<>` is a switch.** Press it with nothing selected and a code block opens
  right there, with the caret inside; type or paste and every line stays code;
  press it again and it closes. Enter and multi-line pastes stay inside the
  block.
- **A paste is judged before markdown gets it.** Prose is pasted as prose; text
  markdown cannot carry (indent, backslashes, one command per line) goes into a
  fenced block, which carries every byte. Same verdict that chooses the pane.
- **`Ctrl+Y` redoes**, on every platform, as well as `Ctrl+Shift+Z`, in the
  three editable boxes (notes, chat input, code editor).

## What DELETE means, and what CLEAR means

Two different words for two different things.

| gesture | reaches |
|---|---|
| **Clear** (the chat's ↺) | this tab's transcript, its pinned context, its open project, its agent cards, its intent list **and its council board**. NOT the conversation log: clearing empties a context, it does not say the conversation never happened |
| **Delete** (a saved session) | the session row, its working memory, **its payload on disk** and **its messages in the searchable log**. It says it never happened |
| **Memory → Conversations → Forget this conversation, or More… → Wipe the conversations…** | the log of one conversation, or all of it. Still there for when you want only that |

How a deletion behaves:

- **A deleted session keeps no body.** Its tombstone — which exists so the
  deletion PROPAGATES on sync instead of the row coming back from another
  machine — carries the row's identity and date, never the conversation text.
- **Delete purges the log too**, so nothing of the conversation stays
  searchable after it has left the list.
- **Every deletion travels.** The storage layer, which every deletion passes
  through, records a dated tombstone for each removed row of a synced store (notes,
  tasks, credentials, sessions, …), so your other machines delete their copy
  instead of sending it back.

## Legibility — the zoom

`Ctrl+wheel`, `Ctrl+±` and `Ctrl+0` govern the size **live**, and `[CHAT]
font_size` sets the base. The adjustment is stored per machine (it does not travel
in the config). It reaches the chat, the diff, the run console, the history and
the code blocks: the zoom is applied as a stylesheet, and reading surfaces carry
no font size of their own, so nothing overrides it.
