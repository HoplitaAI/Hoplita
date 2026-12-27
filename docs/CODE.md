# Working on code

Open a folder in **Code** and the tab is working on that project: its files,
its history, its memory and its board.

- [The Code tab](#the-code-tab--a-real-repo-not-a-chat-about-files): changes, editor, history, search
- [Verify](#the-verify-page--a-command-what-you-expect-to-see-one-button): a command and what you expect to see
- [A project, one job per part](#a-project-one-job-per-part): rules, spec, board, journal
- [The whiteboard](#whiteboard--the-agent-explains-code-on-a-live-code-anchored-page): code explained, anchored to its lines
- [Co-work](#the-co-work-page--sharing-a-repo-and-leaving): share a repository, and leave

## The CODE tab — a real repo, not a chat about files

Opening a project is not «picking a folder»: it is entering code mode. The path
travels in every turn of that tab (`[CODE MODE]` with the path, to the model), and
**opening IS creating** — opening knocks on `code_index`, which gives birth to the
project's memory — a Notes folder named after the directory, bound to the
checkout, with four notes: `rules` (your standing orders, which the model reads
and does not write), `spec` (settled truths in short lines), `future` (what is
pending) and `journal` (what happened, dated) — plus its `skill: …` notes and a
same-named board of at most seven open tasks. While `spec` is still the unfilled
template, the model is told to build it by looking at the repo, the README and
the distilled `AGENTS.md`. The four ride a conversation from its first turn, and
whichever changes during it — written by the model or edited by you — reaches
the next turn as it is now. Notes titled `project`, `spec: …` or `change: …`
are folded into `spec` and `future` when the project opens, without losing
content. The model cannot create a note with any other title there; you can,
from Notes, and such a note is yours: it rides with the four, under its title
and id, read as coming from you (a request left there gets done), and the model
may edit or delete it but not rename it into a new title.

**Two tabs, one repository: each its own worktree.** The first tab that opens a
repository works in its folder. A tab that opens the same repository while another
open tab works in that folder gets a git worktree of its own, beside the repository
(`<name>.worktrees/`), on a branch `hoplita/<tab>-xxxx` made from the last commit of
the branch the folder is on (what is not committed there is not in it), and the chat
says so. Its build, its tests and its edits are its own, and its memory, journal and
specs are the project's. **± Changes** then shows the worktree's box: its branch, what
it holds against the branch it came from, **Branch diff**, **Merge into …** (into that
branch, in the repository's folder; it refuses, saying why, with changes not committed
on either side, with the folder on another branch, or on conflict, which is aborted
clean) and **Discard** (asks, then removes the worktree and its branch, and the tab
leaves the project). Tool `code_worktree`.

**The left bar: one view at a time**, and pressing the active icon again folds the
side panel away and gives you the code full screen.

| View | What it does |
|---|---|
| **± Changes** | What has been touched. Diff per file, **per-hunk reject** (keeping part of a change), undo, and the commit — with its message, and on `main`/`master` it **branches first**. The «only what HOPLITA did» checkbox separates what HOPLITA did from what was already dirty in your tree; unchecked, the commit ALSO takes what you edited by hand |
| **📁 Files** | The project tree (lazy: walked the first time you look at it). Ctrl+P opens by name |
| **ƒ Symbols** | The open file's outline: the LSP's real hierarchy when there is one, and groups with headers when there isn't; glyphs and colour per kind. Cached in the MCP by `(path, hash)` |
| **✓ Verify** | [Its own page](#the-verify-page--a-command-what-you-expect-to-see-one-button) |
| **🕘 History** | The last commits. Two questions per commit and a checkbox picks which: what that commit changed, or what has changed between it and now (the interdiff you read before saying «this is where it broke») |
| **🔍 Search** | Search the whole project and jump to the line (Ctrl+Shift+F) |
| **🤝 Co-work** | Share this project with a contact and see what arrives from them. [Its own page](#the-co-work-page--sharing-a-repo-and-leaving) |
| **🧭 Board** | The whiteboard: a change of this project seen and weighed, or how it works, drawn by an agent in the background and anchored to the code |

**The diff is a document, not a twin panel**: it shares space with the open files
and is picked with a tab (draggable, with a ● when dirty). The editor has
find/replace, live diagnostics (pyright + ruff + go vet + tsc + cargo; when a
tool is missing it says so, with the command to install it), Ctrl+S to save,
and per-file undo that survives switching tabs.

**Checkpoints**: every edit the model applies is reversible. The diff you see by
default is *since the last checkpoint*, and if the repo no longer has them (you
recreated it) it tells you instead of showing you something else.

**The model knows its hooks.** The code-mode block tells it the contract: what
is being done now → the board (`add_task`, moved with
`update_task_progress`); a settled truth → `spec`; what is pending → `future`,
and a line of it finished → closed (`project_write note=future done=true`), which
moves it to the `journal`; what happened → `journal`. A turn that changes files
in the project and writes no journal entry is shown the files and asked for one
entry (per file: what was wrong, what changed, why); it cannot decline, and if
it still writes none the harness records one itself, naming the files and the
request, marked as unexplained. What a turn did has that door, so it never
lands in `future` as done. And the twin task project carries a 💻 badge so you
can tell which one belongs to the repo.

### The VERIFY page — a command, what you expect to see, one button

`✓ Verify` is not a column in the side panel: **it takes the whole tab**. The diff
and the editor live on another page, so nothing that repaints them can evict you
from a run in progress.

- **Command**: the check that says whether the work still holds — `pytest -q`,
  `make -s`, `go test ./...`. It is the same value `/verify` sets, and the one
  the agentic loop uses as its definition of done. Enter runs it.
- **What you expect to see in the output** (optional): what the exit code cannot
  answer, in words — «no errors», «throughput above 2000». A model judges the run's
  output against it, so green means exit 0 AND the bar met, with the why said.
  Nothing pretends to measure; nothing is parsed. Full guide:
  [DEFINITION-OF-DONE.md](DEFINITION-OF-DONE.md).
- **▶ Run**, and under it the verdict (a banner that does not scroll away) and
  the whole output.
- **Before**: one list of what ran in this project, newest first. A click fills
  both boxes and brings that output back **without re-running anything**.
  Running a command is what remembers it; there is nothing to press.
- **→ Send it to the chat**: fills the chat box with the command, its code and its
  output. It fills, it does not send: asking for the fix is your call.
- The work goal in words — what «done» means when no command can check it — is
  `/goal` in the chat, not a box on this page.
- A check the **firewall** refuses to run is «not checked», never «still failing»:
  said once, no retries, the turn ends on the model's answer.

### The CO-WORK page — sharing a repo, and leaving

Co-work is a view of the code tab, because sharing a repo is part of working on
it. Inviting sends the current branch as an **end-to-end sealed git bundle**
(the server relays opaque chunks it cannot read) and shares the memory folder
and task project alongside, and with the task project its whiteboards. **Whoever accepts chooses where their copy lives**,
which is what makes an invite an invite. From then on commits flow both ways
into `refs/hoplita/incoming/<peer>/<branch>`: **nobody's trunk moves without
their own hand.**

The page shows the three things you need at once: who it is **already shared
with**, who you can **invite**, and what is **coming in** — with ✓ *fully
arrived* apart from ⏳ *still in parts*, because «nothing arrived» and «it is on
its way» are different answers. Select what came in and **🧭 Whiteboard** explains
it before you take it: the whole branch, from where it left yours to its tip, on
a whiteboard named for who sent it (pressing again opens it; a new push from
them is a new whiteboard). Plus the two manual verbs (bring in / send
mine) for when you do not trust the background engine yet.

**And a way out**: `✕ Stop sharing` ends the co-work with one peer or with all
of them — they stop receiving your commits and their packs stop being applied
here. What it does not do is stated in the confirmation itself: **their clone
stays theirs.** Code that was shared cannot be taken back.

## Sharing code ASKS before it builds

The order is **offer → weight → my quota → accept → then the bundle**
(`fed_code_state`). Nothing is built into the recipient's mailbox until they
accept, so no quota is spent on a parcel nobody agreed to, and no half-sent
transfer leaves orphan parts behind. Accepted offers are served and arrivals
materialised in the background, every 90 seconds.

## A project, one job per part

A code project (the directory open in the CODE
tab; its name is also its notes folder and its task project) is made of these
parts, and each one does one thing. A conversation need not open it first: the
first call of a turn that reaches into the folder of a project this machine
knows makes it the turn's project, with its memory, its board and its plan
gate, and the tab keeps it. A repository that is no project yet is pointed out,
for you to open and name.

| Part | Its one job | Written by | Seen in |
|---|---|---|---|
| `rules` | your standing orders for this project | you (the agent only reads them) | Notes, the project's folder |
| `spec` | what the project IS and how it must behave, in short annotations; what you tell the agent about how the system works goes here, and when a conversation is compacted what you had established in the part folded away is added, and said | the agent (`project_write note=spec`), the compaction and you | Notes |
| board | **lines of work** in a kanban by state (future, planned, doing, review, done), each a theme with its goal and its tasks, and each task with its subtasks at any depth. On screen one level at a time: the project shows its lines as cards and its loose tasks; a line opens as a space of its own, its tasks in to do / in progress / finished with every line in a rail beside them; a task opens the same way into its subtasks, with the path back on top; + Line, + Task and + Subtask create them in place, and a task dropped on another becomes its subtask: a plan you asked for is a planned line with a task per step, something for later a line in future; a line moves to doing when its work starts and to review when its tasks are done, and done is your verdict. At most **seven** tasks being worked at once (loose, or in a line being done or reviewed); a planned line is as long as its plan | the agent and you | CODE → 🗂; the 🧩/🕸/🕒 pages of the TODO tab |
| `future` | an older list of pending lines, from before lines of work: the agent only closes its lines, which leave for the journal | you | Notes |
| `journal` | what happened, dated — decisions, traps, what changed, every closed `future` line and every finished whiteboard; never rewritten | the agent; a whiteboard writes its own line | Notes; its tail rides every code turn |
| whiteboard | **seeing and weighing a change**: what, why, the design as one diagram, the old and new call path, each claim anchored to the code at pinned commits | the agent (`wb_*`), or one in the background from the page | CODE → 🧭; «Whiteboard of these changes» in CODE |
| scratchpad | sketching how existing code works, when there is no change | the agent | CODE → 🧭 |
| canvas | free visuals that are not about code: charts, pictures, pages | the agent | the tab's canvas panel (**Canvas**) |

`add_note` refuses any other note in a project folder and `add_task` an eighth
task being worked. The parts talk to each other one way only: a whiteboard **reads**
`rules`, `spec` and `future` and quotes your own words as its requirements; a
truth the change alters is fixed **in `spec`**, something the review uncovers
is said to you, and goes on the board as a line only when you want it; and when
the agent finishes a whiteboard, the project's `journal` gets one line pointing
at it. So the life of a change is: you ask → the agent reads the project's notes
→ puts the plan on the board as a line with its tasks → works it, and the line
moves with the work → corrects `spec` → the `journal` says what happened → the
whiteboard lets you see and judge it, anchored to the lines that did it.

## Whiteboard — the agent explains code on a live, code-anchored page

The whiteboard is a page of the **Code view**: the 🧭 icon in its rail, beside Verify and Co-work. It works like a document program: one row of buttons on top, one for each thing, and below it the surface that shows the thing pressed.

- **How it works**: the project explained part by part, with its code.
- **History**: the project's past told period by period, with a row to choose its span.
- **Commits**: the project's commits, newest first. Each one has **Explanation** and **Diff**: the diff is always there, read from git with no model; the explanation is drawn only when you press **Explain this commit**.
- **Changes**: your uncommitted work, with its **Explanation** and **Diff** the same way.
- **From contacts**: what a contact sent, when there is something.

Nothing draws on its own. A thing not drawn yet says what drawing it costs and offers it; a drawing runs **in the background**, inside the MCP, while you go on working with the agent of your chat, and the surface shows it the moment it exists. The status beside the buttons says whether the whiteboard on screen is up to date, behind by some commits, or being drawn.

Every place is a step you can go back from: a section, a commit, a period of a history, a step of a tour, a code peek. **Back** (the ← button, Alt+← or the mouse's back button) returns to the previous one, scrolled where you were. A **tour** is a mode of the page with its own bar: step *n* of *m*, previous and next (or the arrow keys), and **Exit tour** (Esc), which returns to exactly where you were.

It is drawn the way an engineer reads an unknown repository, not by one agent reading until its context overflows: code first maps the project (README, manifests, the modules the rest imports, entry points, what changes), one call plans the story, isolated explorers read one part each and hand back claims with the line of code that proves each, code turns those lines into exact anchors, and one call writes the prose. What explorers learned is remembered by the files' contents, so bringing a whiteboard up to date re-reads only what changed.

The page follows the whiteboard the moment it exists, so you watch it being drawn. **Which model draws** is a box on the same page: with one model it just says which; with a pool you pick one the first time (the drawing waits for you) and the page remembers it. **A whiteboard follows its code**: when the project has moved on from «How it works» or from the uncommitted work it was drawn from, the page says so and offers **Bring it up to date** — the same kind of background agent re-pins it, fixes the anchors that no longer hold and revises what changed, as a new version (the old one stays in the history). Nothing is brought up to date until you press it. A whiteboard of one commit is that commit's record and never changes.

**History** draws the project's past from its commits: pick the months (from the beginning to now, or any span), and the whiteboard shows one box per period joined in time («Aug 2026 · Card payments → Sep 2026 · Product search»), the arc of the whole span on top, and under each box what that period did with the commits that show it best. It reads what each commit says of itself and which areas it touched, never the diffs, so a history of thousands of commits costs a call per period. The cut follows the span: weeks for up to six weeks, months for up to a year and a half, quarters beyond. A period is remembered by its last commit: the periods that are over are never told again, and drawing the history next week tells only what is new. A period too long for one call is told in pieces and then as one; nothing is cut to fit. Same months, same last commit: it opens the whiteboard instead of drawing it again. A history that reaches today says when commits have landed since, and **Bring it up to date** tells only the new periods over the same whiteboard. On the page the periods stay in a strip above the history: pressing one shows that period alone, its story and every one of its commits, with previous and next; pressing a commit opens it under **Commits**.

The **⋯** menu beside the whiteboard's status holds **Redraw from scratch**, its earlier **versions**, and **Delete**. Redraw draws it again with the model picked in the box, reusing nothing the previous model read, as a new version (the old ones stay in its versions); the menu says what it costs, and nothing else asks. Delete takes it out of sight at once with **Undo** for 8 seconds, then removes it here and wherever it travelled. The page itself is not a browser: no browser menu, no navigating away — its right-click offers copy and copy for agent, and web links open in the system browser. You can also ask in the chat ("review the last commit on a whiteboard", "show me how this code works") and the page comes up on what that agent writes.

Either way the whiteboard carries: what and why, the requirements in your own words (quoted from the conversation, and checked to be really there), the design as one diagram — a sequence, a flow or a database lens — and the implementation as the call path old against new, with code peeks where the mechanism lives. Every phrase, step, node and operation that describes code carries a file and line range at pinned commits, verified against those bytes before the edit is accepted; clicking it opens the code beside the page or in a guided tour, and **Open file** takes you to the line in the code tab. The Diff view splits the change into lenses and tracks what you have read. With `python install.py --diffr` the diff is structural (diffr, a difftastic fork): unchanged regions, tests and generated files fold away.

A whiteboard belongs to its repository's project and is its way of **seeing and weighing a change**: it reads the project's `rules`, `spec` and `future`, holds no specs or tasks of its own, and when it is finished the project's `journal` gets a line pointing at it ([A project, one job per part](#a-project-one-job-per-part)). The changes page's **Whiteboard of these changes** starts the uncommitted-changes drawing and takes you to the page. Tools: `wb_*` in [TOOLS.md](TOOLS.md), section *Whiteboard*.

**It travels like the rest of the project.** Your other machines get every whiteboard in the sealed device snapshot, and the people a project is shared with get its whiteboards next to its tasks, over the same link and grants. What travels is the latest version, with its images, traces and maps; older versions stay in the history of the machine that wrote them. A whiteboard arrives already in the journal, so the machine it lands on writes no second line for it. Repository ids belong to one machine, so the machine a whiteboard lands on finds its own checkout by the pinned commits: once the project is open there, even at a different path, the code reads. Until then, reading code says the repository is not on that machine yet. Edits come back as the next version. If two people edit the same version at once, the losing side's edit is kept as a `-local` whiteboard. If one side had already settled the clash, the overtaken edit stays in its history and `wb_restore` brings it back. Deleting a whiteboard removes it everywhere. A whiteboard of uncommitted work shows the working files of the machine it is opened on.
