# What changed

## Changelog — January 2027

**Answers cut in half**
- **Fixed**: a conversation, a note or a file that has `</think>` in it as a word no longer confuses the model's server. The tag travels to the model as another word and comes back as itself: it can be talked of, and written to a file, like any other text.
- **Fixed**: an answer that named the `</think>` tag lost everything before it, and one that named `<think>` everything after. When the model sends its thinking in a field of its own, its answer is not searched for tags at all.
- **Fixed**: when a model writes that tag inside its own thinking, the rest of the thinking no longer comes out as the answer: the answer is asked for again.
- **Fixed**: when that tag is inside what a tool was going to write (a project's spec, a file), the call was lost and its text came out as the answer, turn after turn. The call is put together and made, or asked for again.
- **Fixed**: when the connection to a model dropped in the middle of its answer, the piece that had arrived could be shown as the whole answer. Now the call is made again.
- **Fixed**: a tool call that DeepSeek writes as text is read and run as a call; the loose end of one is no longer shown as the answer.

**Everything a conversation did, whole**
- **New**: every tool call is kept in the encrypted database with all its arguments and all it answered, and the thinking before it, with no limit of turns. It used to be the last 60 turns, and answers were shortened when the conversation was closed. Compacting or reopening changes nothing of it: **view** works on any turn, and *What it ran* has the whole conversation. Turns from before this update keep what they had.

**Several models in one conversation**
- **Fixed**: adding a model to a tab whose own model is kept off councils (`council = false`) made every message fail, also one with `@name`. The tab's own model goes on answering in its conversation.

**Code in an anonymous tab**
- **Fixed**: an anonymous tab has the notes of the code project open in it (rules, spec, future and journal), reads them and writes them like any other tab. Your own notes, and those of other projects, stay closed to it. Before, it was asked for a journal it could not write, and made a `JOURNAL.md` in the repository to get by.
- **Fixed**: a tool closed in one tab is no longer announced to the model of that tab.

**Project journal**
- **Fixed**: the journal no longer gets entries made of your own message when the model explains nothing. The model is told the journal lives in HOPLITA and is not a file of the repository; what it writes in a `JOURNAL.md` all the same is kept as the entry.
- **Fixed**: a folder is no longer listed among the changed files.
- **Fixed**: the first lines written in a project's spec are shown to the model. Some were taken for the empty template.

## Changelog — December 2026

**Your Claude Code in the conversation, with your other models**
- **New**: `/add claude` brings your own Claude Code into a chat, with your sign-in and no API key. It answers, is corrected by the others and corrects them, works in the open project, and votes; `@claude` asks it alone.
- **New**: in a Claude Code tab, `/add` brings your other models in with it.
- **Fixed**: with several models in a conversation, each one now reads what you asked the others by name, and what you had said to the tab's own model; some of it was missing.
- **Fixed**: when a model of the conversation cannot answer, the chat says why.

**The fence can hide folders**
- **New**: besides where a tab may write, its fence says what it may not read. One click hides your home folder; the project in it is still worked on. The operating system holds the commands and terminals to it (Linux and macOS), and HOPLITA its own tools and Claude Code's.
- **New**: *What a fence hides*, in the settings: what every new fence starts with.

**Anonymous chats**
- **New**: an anonymous chat, in the sidebar. Its model knows nothing of your facts, lessons, notes or other conversations, adds nothing to them, and the conversation leaves no log. Everything else works as in any tab, under its firewall. It is anonymous from its first word to its last; closing or clearing it wipes what was said.
- **New**: an anonymous chat can also be kept, to go on with it another day. It still reads nothing of yours and adds nothing to your memory; the conversation stays encrypted in the History of that machine, out of sync and out of reach of every other conversation, until you delete it. The tab's menu turns one kind into the other.
- **Fixed**: an incognito tab did leave things. Closing it distilled facts and lessons from what was said; the full text of big results went to the vault, the output of its commands and its background jobs were kept, its calls were in the server's log and its terminal wrote the shell's history. Whatever an incognito tab left before this is still where it was.
- **Fixed**: the bin of the History page asks before it deletes, and still offers Undo after.

**A guest's work is seen whole**
- **Fixed**: what a model added to a conversation, or sitting in a council, thinks is in Tool usage, under its name. Its reasoning was thrown away, and so were the calls the server runs itself (the whiteboard, talking to other agents, changing the config) and the ones the firewall refused. In the terminal client none of its calls were shown.

**Nothing goes with one click**
- **New**: the memory graph has Undo and Redo, forty steps of them (Ctrl+Z, Ctrl+Shift+Z): an arrangement, a fact moved, a package renamed or taken apart, a line, the boxes put somewhere by hand and all of them tidied up. The only undo it had took the whole arrangement back and could not be reversed.
- **Fixed**: one note, one task, an appointment, a saved canvas, a job's log and everything loaded in RAG were deleted with no question.
- **New**: a tab closed or emptied by mistake is offered back, and one whose conversation is saved nowhere is asked about first.

**An empty folder opened in Code**
- **Fixed**: with the repository just made for you, the page still said in red that there was none. What changed in the project is read after the question about the repository, not before. A folder left without one is told as what it is, not as a failure.

**Background jobs are kept in the vault**
- **Fixed**: what a watch runs and the start of what it last saw were kept in `background.json`, unencrypted, with any key its address carried. They are in the encrypted database with everything else. The old file is not used any more: delete it.

**A message no longer waits before its model is asked**
- **Fixed**: with many skills and notes, every message waited for seconds before anything was asked of the model, and longer the more notes there were. The key that opens the notes was worked out again for each one of them. It is worked out once.
- **Fixed**: choosing the skill for a message took as long as an answer on a llama.cpp model that reasons at its highest effort by default. That question, and the others HOPLITA asks on its own, now go without reasoning on those too.
- **New**: a turn that stands still for more than three seconds, waiting for neither its model nor a tool, writes in the log at which point of the code it is. A failed call to the model is written there too.

**What it ran**
- **New**: every call of a turn on one page (or of the whole conversation, if you ask for it), by family of tool (`terminal_*`, `git_*`, `fed_*`), just as it was made. Search them, tick a family or single ones, copy them, or ask another model what you want about them, in a tab of its own with no tools. The button is beside the chat, and it works with conversations of other days. See [WINDOW.md](docs/WINDOW.md#what-it-ran).
- **Fixed**: a turn's panel and its saved copy kept only the beginning of a long command run by a sub-agent or by the server. They keep it whole.
- **Fixed**: with several tabs at work, a saved conversation lost the steps of its older turns: the sixty kept were the newest of all the tabs, not of each.

**The server asks who is there**
- **Fixed**: any web page open in a browser of your machine could send HOPLITA's server an order and have a tool run, with no model in between and without a question. The server now answers only its own window and terminal, which bring a key that only your install has. Nothing to set up; restart HOPLITA whole after updating. A script of yours that asks the server needs the key: see [API.md](docs/API.md) and [SAFETY.md](docs/SAFETY.md#who-can-talk-to-the-server).

**Scheduled jobs**
- **New**: a job works in the tab of a conversation you already have: right-click the tab, **Schedule this work…**, or ask for it there. Each run is its next turn.
- **Fixed**: a job with a tab, set to go on with a conversation that was open, started an empty tab of its own instead.
- **Fixed**: a job's own tab did not use the model chosen for the job.

**Remote MCP servers**
- **New**: **Ignore SSL errors** when adding one, for a server of your own whose certificate cannot be checked. It covers that server alone, and its row says so. In the terminal, `/mcp add … --insecure`.
- **Fixed**: a recent install connected to no remote MCP server: it had picked up version 2 of the MCP library, which HOPLITA does not work with yet. New installs take version 1, and `--update` corrects the ones that have the other.

**Shared conversations**
- **Fixed**: a guest saw each turn's *tool usage* line and a click on it opened nothing. It opens what the tools did: each call and the start of what it returned, with keys covered. The host decides, with a tick in the invitation or later in the tab's menu. Both machines have to be updated. See [FEDERATION.md](docs/FEDERATION.md), 5.9.
- **Fixed**: an invitation to a conversation whose tab had no name of its own said "Local". It says its first words, or none.

**Notices from outside**
- **Fixed**: the block of notices could bring the program down as its window closed.
- **Fixed**: what HOPLITA says of itself was still written into whatever conversation was on screen: the configuration being reloaded (up to five lines each time), the sync, a session or a canvas saved, a tab renamed, a scheduled job changed, a note folder locked. They are rows over the conversation that go by themselves, one for each matter. In the conversation stay what its turns do and the answers to the commands typed in it.
- **New**: an invitation, a shared folder, a session turned away or a contact using your model no longer write into the conversation on screen, nor open a window over it. Each is a row over the conversation: it slides in and goes when you answer; one that only tells you something goes by itself once you have had it in front for a while.
- **Fixed**: how a child's update ended was written there too. It is on the child's row in Contacts.

**Changing the configuration from the chat**
- **Fixed**: `edit_my_config` refused a model whose name has spaces or accents.
- **Fixed**: extra options given as an object were written in a form no request carried, and the answer said all was well. They are written as they should be, and options that are not valid are refused before anything is saved.
- **New**: how to choose the provider at OpenRouter, in [FIRST-STEPS.md](docs/FIRST-STEPS.md).

**Files in the message box**
- **New**: any text file goes in (`.log`, `.json`, code…), also in the encodings Windows writes. One that cannot go is said, with why; it used to be ignored in silence.
- **Fixed**: a text, PDF or Office file put in the message box reached the model cut at its first 8,000 characters, and nobody was told. It goes whole. If it does not fit in the tab's model, the chat says so before anything is sent.
- **Fixed**: a message with a file, queued while its tab worked, was sent without the file if you were looking at another tab by then.

**Several models at work in one conversation**
- **New**: with other models in a conversation (`/add`), `@name` no longer waits for the others. Give one a long job and go on with another: each works in parallel and signs its answer when it has it, knowing who else is at work and on what. Write to a busy one and it reads it on the way; its button in the strip stops only that one. See [TEAM.md](docs/TEAM.md).
- **Fixed**: in a tab you were not looking at, a message queued for the models of the conversation was answered by the tab's own model alone.

**What works for a fenced tab is fenced**
- **Fixed**: a sub-task given to Claude Code from a fenced tab, and a Claude Code tab with a fence, ran their commands unfenced. They are sealed, and write only in the tab's folders.
- **Fixed**: a hook written in the repository by a fenced command ran unfenced when HOPLITA's own git committed or made a worktree. HOPLITA's git and code checkers are sealed with the tab's fence when they work on its folders.
- **Fixed**: a fenced command could ask HOPLITA's own server to run something for it, outside the fence. It is refused (Linux; not checked yet on macOS).
- **Fixed**: a cron job made by a fenced tab ran unfenced. It keeps the tab's fence; its form shows it and lifts it.
- **Fixed**: a fenced tab's file tools could write HOPLITA's settings and program. They cannot. See [SAFETY.md](docs/SAFETY.md#the-fence-of-a-tabs-commands).

**The fence and git**
- **Fixed**: in a fenced tab, git could not commit, branch or switch when the project was a part of a repository or a worktree of it (what a second tab on the same repository gets): the repository itself was outside. It is inside now, and the fence's window names it.
- **Fixed**: the terminals of a fenced tab could not write in the tab's project, only its commands could. They can, and when the tab's project changes, those with nothing running get a new shell for it, in the folder they were in.
- **Fixed**: the sub-tasks of a plan in a fenced tab could not write in the worktrees made for them.

**Permissions while a turn works**
- **Fixed**: a tool opened or closed, in a tab or in general, now holds for the turn that is already working and for its sub-agents. They kept what they had started with, and the model was never told: now it is, and it uses the tool from its next step. The tab's fence follows too.
- **Fixed**: a plan's sub-agents could not use the conversation's terminals when the tab had a project in git open, nor what the tab opened when their role did not include the shell.
- **Fixed**: an agent that tried to tell or look at a child on another machine without a card was answered that nobody had that name. It is told how to ask it, and `agents_lookup` finds it by its name.

**Children say which version they run**
- **New**: each child's row in Contacts has its version, and whether it is behind this window. *Update it* now says how it goes and how it ends (from which version to which, or why it failed, with what the install printed).

**The memory graph**
- **New**: *Forget*, on a fact or on a package with everything in it, also with the Delete key, and *Undo* at the foot of the page.

**Closed everywhere, open in one tab**
- **New**: a tab's firewall opens too. Close the shell in general, tick it in the one conversation that needs it (right-click the tab, *This tab's firewall…*) and no other tab, job or contact has it. The tab wears 🔑. See [SAFETY.md](docs/SAFETY.md#tool-firewall).
- **New**: *Fence the commands of new tabs*, in Settings, off by default: they write only in the tab's project, the temporary folders and your caches. Each tab's menu changes it. Linux and macOS.
- **A watch follows its tab**: one that runs a command stops when the shell is closed, and it runs inside the tab's fence; one armed through `exec_command` ran outside it.

**The camp**
- **New**: **Tabs → Camp**, beside List and Neural: your agents as a camp at night. A fire for each machine, a hoplite for each agent, and an arrow with a letter when one asks or tells another something. Open a case and it is told, step by step; full screen if you like. Nothing moves that is not happening. See [TEAM.md](docs/TEAM.md).
- **Clicks lost over another window**: with the window not maximized, a click in a dialog or in the camp on the full screen could be taken as resizing the window beneath, and *Leave full screen* did nothing.
- **Neural**: two agents could be drawn on the same spot, with one name over the other; each now has room for its words. Under a child of yours there is its state, and what it is for is in its card, whole.

**What came out of it, and what is left to check**
- **New**: in **Tabs → Neural**, an agent you click shows a picture of what it made (its canvas, an image), what it said of it and what is left to check: things it made and did not look at again, goals it did not close, what the reviewer held against it. A case that ended opens on the same. See [TEAM.md](docs/TEAM.md).

**A child works while you are away**
- **The conversation with a child on another machine is kept there**: close HOPLITA in the middle and it goes on; open it, here or on another machine of yours, and its tab comes back with everything it did.
- **New**: *Keep going until it's done*, in that tab. The child works on an objective by itself for hours or weeks, waits when there is nothing to do, asks when it needs you, and checks the result before saying it is done. See [FEDERATION.md](docs/FEDERATION.md), 7b. Children have to be updated.

**The hands, on anything on your screen**
- **What does not describe itself is read off its picture**: a game, a video, a remote screen. Each text in it can be pressed, also by a model without vision.
- **Every action answers with what is on the screen afterwards**, or only what changed. The same errand in a browser went from 37 calls to 16, and from 202 seconds to 36.
- **New**: `hands_steps`, up to 16 actions in one call (a form, a menu and its option, a run of shortcuts), each checked before the next; it stops where the screen is not what was expected. And a child of yours can have hands too, on Linux, Windows or macOS: see [FEDERATION.md](docs/FEDERATION.md).
- **New**: `hands_show` (a window from any virtual desktop, a tab by its name), `hands_drag`, `hands_scroll`, `hands_watch` (captures over time, for a video) and `hands_wheel`, which gives you the wheel for a password or a code and waits for you.
- **The HUD is the hoplite's eyes**, with what it is doing in words and Stop; it gets out of the way of what has to be pressed.
- **Virtual desktops**: the eyes and the bar are on all of them, and when the work ends you are back where you were. On a Mac, over another program's full screen too, and what is open in another Space is found. A scheduled job whose time would never come is refused when it is asked for, and a weekly one takes its days. A child takes its owner's rule for sending the screen to a model on the internet.
- **On Wayland** the pointer, the keyboard and the captures come from the desktop's portal: the system asks once.

**The terminal, on a Mac and everywhere**
- **On macOS it finds what you installed**: opened from the Dock, HOPLITA had the system's PATH alone, and `tmux`, `node` or `gh` from Homebrew were "command not found", in the terminal and for the model. Your shell is asked for its own.
- **A command the shell cannot read ends at once**: an unclosed quote, a syntax error, a `!`, a comment at its end or, in zsh, an address with a `?` used to hold the turn for the whole timeout.
- **A terminal in the background is read as it is now**: on macOS, one that was not on screen drew once a second, and the model read an old screen.
- **Output with no newline at its end** (`printf`, many answers of `curl`) reaches the model; it came back empty.

**One window, one look**
- **Everything is in the left column**: the pages by name, then **New chat**, **History** and every open conversation, however many (the list scrolls; none goes behind a menu), and **Configuration** at the foot. History and Configuration are pages like the others, and what still has to stop you to ask something does it inside the window, over it dimmed, not as a window of the system's. A conversation is reached from any page. The column's edge can be dragged, and its width is kept.
- **The chat starts higher.** Six rows stood over it; now one line does, with the federation on the left and Tabs, Canvas, Machine, Agents, Code, Council and **More** on the right. More holds, by name, what is used less: save this conversation, bring from the server, send to the server, token usage, the browser's visibility, the RAG and `/fixed`, reload the configuration and clear the conversation.
- **Each thing is told once**: the build beside the name in the title bar, the context in the machine panel (beside Send when the panel is not on screen).
- **It is alive.** In a conversation nobody has spoken in yet, the hoplite takes shape out of thousands of points, follows your pointer with its head, lights its eyes as you type and bursts when you send. All but its eyes: they cross the window and stay in its corner, before the name, which the first burst's dust has just written: red while the model thinks, green while a tool runs, amber while it waits for your answer, blue as you type and when it ends (right-click them: alive, still or off). When the conversation stops to ask you something, the whole hoplite comes over the window, amber, and waits there until you are back. While something works and the red line over the entry box is not in sight (another page, or another conversation), a short scanner in the middle of the window's top edge says so; when a conversation ends its work, that stretch opens in green, once. `[APP] effects = false` leaves everything here and below still.
- **The Machine shows cause and effect.** What happens travels: a light leaves what caused it and arrives as a flash; a model at work gathers light and throws it off; what fails breaks into sparks; a curtain of light stands where the present is, live or in a replay. At rest, the light crosses every turn on screen in order now and then, in a conversation of one turn or of a hundred. A long conversation shows its last turns at a size that reads and goes with the one that runs, where the newest used to fall off the right edge; **⤢** shows the whole session. The page uses less processor than before.
- **Tabs has a pulse.** Each working tab carries a line that runs, with a beat for every call it starts and another when it comes back, orange if it failed. In the card, light comes down the tree from what started a call to the call still running, and a finished one leaves a ring.
- **Google accounts are on all your machines.** The client, the accounts, the products that are on and the default one travel with the device sync, sealed to your own key; an account removed on one goes from the others. An account signed in before this travels on the next sync.
- **A thumb keeps what you asked, in your words.** What the harness adds to a message was being stored as the request, and the lesson was drawn from it. Under **What was tried**, each one now says what you said of it, what was done and what was answered.
- **Agents that know about each other.** Two tabs working on the same file are told so, and one can see what the other is doing, search what it found and tell it what it needs: the crash one is chasing may be the bug the other has just seen. The Tabs page has a **Neural** view: every agent at work, the files that join them, and what they told each other. A tab answered by Claude Code takes part like any other, so what an agent tells it goes to Anthropic; a council is seen but not spoken to, so each seat thinks on its own, and its conclusion can be read afterwards. Locked, unlogged and shared tabs stay out.
- **Children that ask each other.** Say in a sentence what each of your children on other machines is for, and each one knows whom to ask for what it is not: the one that reads the post asks the one that runs the network, with nobody watching and no plan to write. Every request keeps where it came from: a case opens as its route, and from any step of it you go back to what began it.
- **Point at what you mean.** **✎ Mark** on the canvas bar: round something with the mouse, say what you want there, and send. The model gets the picture with your marks and, in words, what is under each. It works on a child's canvas too.
- **A child's canvas is yours.** What a child on another machine draws appears in its tab, with its pictures, and waits for you if you were not there. Pictures travel the other way too: paste one, or attach it. Children have to be updated.
- **Each agent keeps its own record.** A child remembers what it was asked and what it did, and looks in it when asked again days later. Agents ask each other instead of reading each other; you have all of it.
- **What you say while it works is answered once.** A message sent with Ctrl+Enter, or with Enter during a turn, could be answered twice.
- **A light piece of page on the canvas is read.** Titles and text on it took the canvas's own light colour.
- **Agents are looked up, not listed.** The chat finds which of your agents is for something by words, as it does with its memory. Every card used to go with every message; now a hundred agents weigh what three do. Children have to be updated.
- **The guide is a set of short pages**, one for each thing you want to do, with an index in `docs/GUIDE.md`.
- **What was tried reaches your other machines.** Experiences were kept by position, so a second machine received one of them; each has its own identity now, and a deletion travels too. What you say when rating an answer is kept whole, however long the answer was.
- **Memory is one page.** Five tabs of tables became one list of sentences with one search, which also finds what was said in any conversation. Each memory is a point in a strip along time, sits under what is to become of it (always, in progress, passing), and opens where it is to see where it came from, correct it, pin it or forget it. Forgetting can be undone while its notice lasts; several go at once; no box jumps out.
- **The memory graph thinks.** It unfolds from its middle when opened; then a fact fires now and then, and the light goes down its line and along its links to the facts it touches. Under the pointer, a node fires at once, so what it reaches is seen travelling. It wears the window's colours.
- The panel of a turn's reasoning and tools stays inside the transcript, never over the working note or cut at its left on a narrow window, and nothing of the chat shows through it.
- The agents board changes only what changed: a card that starts or ends no longer makes the others blink. The memory graph and the board open dark, never on a white flash, a page drawn on the canvas has dark scrollbars, and the names on the line over the chat stay whole while a turn ends.
- One set of colours, sizes and line icons in every page and dialog, and an empty list says what goes in it.
- On a narrow window the controls drop their icons and keep their names, and the federation line leaves out the meters far from their limit; one near its limit stays.

## Changelog — October 2026

**Federation protocol 3: everything that travels is proved by who sent it**
- **A contact's trust and permissions are signed by you** into the contact's attestation, with its keys. The session gate, appointments and auto-accepted shares read that signature, never the server's row: a contact planted in the server's database, or one raised there from «review» to «auto», is a stranger. Contacts made before keep their level, signed once on the first start. A child obeys the owner it wrote down at enrollment.
- **Every envelope is sealed by its sender**: folder and project content, a folder's dissolution, code, notes, skills, a child's pack, appointments and session turns. Each is opened only with the key you signed for that sender (your own for your other machines). One that does not open with it, or whose inner type is not the outer one, is refused, and a refused session turn tells the sender no instead of letting it wait.
- **Your sync copy is sealed by you, to you.** A copy on the server that you did not seal is not merged, and the next upload replaces it.
- Subscribing to a public folder pins and signs its owner's key.
- **Older clients are turned away in words.** A protocol-2 HOPLITA sealed anonymously and read trust from the server, so it cannot share with this one. A server set to `HOPLITA_MIN_PROTO=3` answers it «update HOPLITA (install.py --update)». Every machine, children included, has to be updated.

**A narrow window**
- The window can be made narrow again (about 790 px; it could not go below 1370 px with one tab open). The header row gives way: the status line is cut first, then the least used buttons drop their words one at a time and keep their icon, and what still does not fit goes under **⋯**, whose menu presses the real button. Wide again, everything is as it was. The whiteboard's header does the same; the sticky note's line and the long hints in Memory are cut or wrapped.

**Sync says why it failed**
- A background upload that failed is reported at the next start as «your last automatic upload» (it said «on close» whatever upload it was), with its cause underneath: refused, cut or timed out, how long it took and how big it was. The same line goes to the MCP's log as `[SYNC] push failed after …`.

**The working memory is searched, not reread**
- A large result reaches the model as an extract; its full text was kept, but read back once in months, because nobody rereads a whole text they only have the extract of. Now `search_working_memory` looks inside it for any words, a name, a figure or a pattern, and returns the passages around each hit with their lines. It always travels with the model, and every extract and the per-turn list of kept texts lead with it. A JSON result is kept indented, so it has lines, and two results kept in the same second no longer share a title.
- **The RAG holds what you load, and only that.** Every `search_web` and `scrape_url` result was also dumped into it, for every tab and for ever, so it filled with old searches and `search_rag` rode hot as if documents had been loaded. Those results stay in their own conversation's working memory; empty what is already there with 🗑 RAG.
- **One engine finds things inside texts.** Notes, attached documents and the working memory answer with the passage where the words are, a paragraph either side and its lines. `search_notes` used to show a note's first 500 characters wherever the match was. A note is also found by its title, and the action log only when asked for by name.

**The configuration: a basic path and a fine one**
- The config opens on **Models**.
  - **Your models**: one line per model (name · model · server · sees images · on), with a blue BASE badge on the base; ✎ opens its details with plain labels and 🔌 tests it.
  - **Who uses which model**: the base, the router, browser and backup browser, background work, vision, planner, reviewer, the one that takes over when stuck, and the hands.
  - **Pictures**: the picture server.
- The other tabs are subjects (Conversation, Plans, Web, Search, Hands, Memory, App), not INI sections, and «Advanced» is gone. The tool rounds per turn (`agentic_max_iterations`) sit beside the tool timeout.
- **There is always a base while any model is on.** The first model you add is the base. A base switched off moves to the first active model. With no model, saving says so. The template's placeholder (`your-model`) is not made a model.
- **`[API]` is off the screen.** What each model inherited from it (URL, key, `extra_body`) is written on that model's own line when the dialog opens, so nothing changes server. A hand-typed `[BROWSER]`/`[MEMORY]` endpoint becomes a pool model the role points at. Keys no code reads are not shown and stay in the file.
- **One base everywhere.** `hoplita_llmcfg.resolve_endpoint` is the one rule for the MCP, the GUI, the editor and the Go CLI. The hands, the «Configuration» button tooltip, `/model base`, `/qa base`, a cron on «base» and the CLI used to read `[API]` and kept running the model you had just replaced.
- **The answer review sees the work, is off by default, and never a model reviewing itself.** When on, the reviewer gets every step whole — full arguments and everything the tools returned — and judges whether the answer is supported by it (and whether code written holds up). It used to get only «tool → ok, N chars», which caught little for its cost. If the whole does not fit `qa_budget_chars`, it reviews the steps only and says so. A turn whose reviewer would be the model that worked is not reviewed, and the chat says so. The CLI now reads `qa_review` too.
- **A picture you attach is read by the base model**, and it is the base's vision that is asked: a tab on a blind model still gets its picture read by a base that sees. The general «models that do not say whether they see images» answer (`[CHAT] vision`) sits on the Models tab, under your models.
- **A blind model gets the picture described.** When a picture goes to a model that cannot see, a model that does («Vision» on the Models tab: automatic = the base if it sees, else the first of your models that sees) describes it, and the description takes its place. Each picture is described once and kept by its hash, so the history sent again carries the same text. The chat says it (👁).
- **The chat says what happened to a large result.** «🧪 digested by <entry>»: the «Background work» model (`[MEMORY]`, the base if unset) digested it — always that model, even when it is the one you are talking to. «✂ the start goes in (lines 1-N of M)»: a file, a command, a code search or a diff is cut on lines, never summarised, and the full text is kept. The model is named by its entry in your list of models.
- **Git diffs, commits and logs are cut on lines, never summarised.** Past `tool_result_max_chars` (8000 characters by default) a large `git_diff` was digested by another model: a summary of a patch is not the patch. Now it is cut on a line boundary like a file read, saying which lines and how to fetch the rest.
- **A model declared without vision never receives an image.** At the one door every request to a model passes, each image (an earlier turn's capture still in the history, a pasted picture, a tool's attachment) becomes a note saying it was not sent. Before, a model switched to «no vision» kept getting the history's captures, and its server answered 400 (`started without the vision encoder`).
- **«Does it see images?» has one reader** (`hoplita_llmcfg.model_sees`) for the hands, the browser and the GUI. Before, the first line with that model id decided, and an empty `vision =` counted as «no»; the GUI read only `[CHAT] vision`. When the hands refuse, they name the model they judged.

**config.ini is written the way it is read**
- The dialog patches the file through ConfigParser's own reading of each line (`hoplita_llmcfg._scan`). Multi-line values stay indented, a line starting with «[…]» inside a value stays text, indented keys and comments inside values are understood. Before, a profile holding pasted log lines («[20:04:40] …») became sections, and HOPLITA would not start.
- An unreadable result is never written: the save is refused and the reason said.
- An unreadable config.ini no longer kills the start. The GUI mends what the old editor broke (or puts the `.bak` back), keeps the broken file aside, and says so.

**The model knows its machine**
- Every turn carries a `[MACHINE]` line in its tail: the system, the shell, the home folder and the path separator of the machine its tools run on. On Windows the model took itself for Linux, because only `run_command`'s description named the system, and it travels only when the tool is hot.

**Fixed**
- **Notes: «Save changes» shows what it saved.** The note was stored, but each row of the list kept the note as it was painted, and an edit moves no folder count. Clicking it again loaded the old text, so only «Add note» seemed to work, which left a duplicate.
- In a shared folder, a second edit in a row read as a conflict and landed as a «-local» copy.
- A refused save now says why. An old note in a project folder keeps its own title.
- The Tools tab on Windows: a ticked box loaded its tick from a path with backslashes, which a stylesheet reads as escapes, so it showed as a near-black square.
- The Tools list is one tone per row (no zebra, no box under each cell).
- Token usage left the config dialog: it is not a setting. It opens from its own header button, now named «📊 Usage» so it is no longer a second «Stats» beside the RAG's.
- Chat tabs: each tab is one piece with a legible ×. «+» is a round accent button that reads as an action, not one more tab. Switching tabs no longer nudges the neighbours.

**Desktop hands and the stuck turn**
- **A click lands where the model saw it.** The model is shown a shrunk capture (a 2560×1440 screen arrives 1600×900), sometimes cropped. `hands_click(x, y)` and a capture's `region` are now read in the last image shown, and the hands undo the scale and the crop. Before, they were taken as screen pixels, and a click landed a third of the way off.
- **Stuck means asked first.** The fourth identical call with the same result used to hand the turn over or cut it outright. Now the model is first asked what it is doing wrong. If it is still sterile after the question, the turn goes to another pool model. Only if the same call sticks again is the turn stopped.
- The hand-over that hung off a second nudge never fired: a nudge re-arms only on progress, and a stuck model never progresses.
- **A stuck turn is offered the council.** With two or more models, the first question of a stall (and the one for a repeated call) offers `call_council`, spelled out in the question itself. The tool sat among ~220 listed by name only, and the stall questions never mentioned it. The model decides whether to convene it. The chat line says it was offered.
- **With only one model, or nobody else to hand to:** the step after the question is a second, firmer question. If it stays sterile after that, the turn closes honestly: one pass without tools in which the model says what it tried, what blocks it and what it would need, instead of grinding the rest of the budget.

**Cron**
- New schedule type **When HOPLITA starts** (⏻), for a machine that is not on all day. It runs once per start and waits for the next one.
- The job editor names every type in words.

**The answer review, readable whole**
- Under every verdict («✅ Review passed», «❌ …») the chat shows **see the review**. A click unfolds, in place, what the reviewer said and the answer it judged, both whole. A pass keeps its reason too. It is screen only: the transcript's HTML never reaches a prompt.
- The lines a turn paints while it works (the model calls, each tool and what it answered, the loop's notices) do not pile up between your question and the answer. The chat keeps **one line** per turn, «tool usage · 3 tools · 12 s · view ›», updated in place while the turn runs. A click slides the turn's panel over the transcript, as the canvas and the machine do: the turn told from top to bottom, each time the model thought and each tool it called, with what each took and the failed ones in red. A strip across the top is the whole turn in time; a click on a piece goes to it. A click on a step opens it where it stands: what was asked, whole, and what came back. **All**, **Thinking**, **Tools** and **Failed** filter it. While the turn still runs the steps land in the panel as they come; the transcript is never touched for them, however long the conversation. Its left edge drags its width, and **Widen** puts it over the whole page, with each step's time drawn beside it; **Beside the chat** brings it back. Another turn's line takes the panel over; «hide», or the panel's own ✕, slides it out. A turn that hit an error says so on its line. Saved sessions keep the lines, so the links work after a restore; a thought is not copied into the saved session, which already carries the reasoning in the conversation for the model, and the panel says so for a restored turn.
- **The answer you get is the one the loop's notice interrupted.** The plan gate, the open-list chase and the check after an aside ask the model something in the middle of a turn. What the model answers to that notice — «written into the project's future», «the list is done» — is bookkeeping for the loop, never the answer to your question, whether or not it did what the notice asked.
- **Nothing the model was sent is taken out of the history.** Those notices and the answer they interrupted used to be cut from the turn's transcript once answered, which broke the server's cached prefix at that message on the next request. They stay, tagged as the harness's, and the reviewer and the next turn read past them.

**Stalls and unknown tools**
- **A failed call reported as text counts as a failure.** A face reports a failure as «❌ …» (an unknown tool, the firewall, an HTTP error). Those results counted as progress, so a model guessing one tool name after another reset the stall counter every time and the nudge never fired. It fires on the fourth now.
- **An unknown tool is said not to exist.** The model gets «Tool 'x' does not exist. Do not guess names: use one from the catalogue.» instead of a bare «HTTP 404», and the GUI passes the MCP's words on instead of the status code.
- The firewall line in the chat names the tool it refused, not the `use_tool` bridge it was called through.
- A turn that is not offered `plan_and_orchestrate` or `intent` (the firewall, global or the tab's) says so under the «🤖 Agent» line.

**Token usage**
- Each model is named by its alias in the config and its model name as written («<alias> · <model name>»). A local server answers with the path of the weights file; the meter keeps which id it was sent, so the alias is found. A model the config does not name shows its model name, and only a bare path shows its file name. The full id is in the tooltip. Same in the CLI's `/tokens`.

**Screen**
- The transcript never scrolls sideways: a line that cannot break at a word breaks anywhere, and there is no horizontal bar under the last message. Other horizontal scrollbars are styled like the vertical ones.
- The whiteboard's model picker lists the base once, by its alias.
- «Who uses which model»: the background-work role is named in two words; what it does is in its tooltip.

## Changelog — September 2026

**Seeing and weighing code**
- **Whiteboard** (a page of the CODE tab, 🧭 in its rail; `wb_*`): the agent writes a live explanation of a change anchored to pinned commits — sections, sequence/flow/database diagrams, old-vs-new call paths, code peeks, trace quotes — every range verified at the commit before it is saved. Side peeks, guided tours, **Open file** to the code tab (read-only at the commit when the file moved on), **Copy for agent**, a Diff view with lenses, viewed marks, per-commit scope, split layout and version history. `install.py --diffr` adds the structural diff. It belongs to the project, reads its `rules`/`spec`/`future`, never stores specs or tasks, and journals itself when finished. It travels: to your other machines in the device snapshot, and to a shared project's members with its tasks. The receiving machine finds its own checkout by the pinned commits, and a clash keeps the losing edit. From the page, **Uncommitted changes**, **Last commit** and **How it works** are drawn by an agent in the background while you keep working; a project with no whiteboard gets «How it works» the first time you open the page. The page speaks your language.
- **A hit is an address, not a number.** `code_search` and `code_symbols` say which function or class holds each line, its first and last line, and the exact `code_read_range` that reads it whole; when the function cannot be told, the hit says so instead of guessing. The code-mode note states up front how many characters one tool result carries this turn, and a `code_read_range` past it cuts itself on a whole line saying how many lines of that file fit. A list-shaped result over the cap (hits, a listing, a log) is cut on whole items; it used to ride whole with a false «lines 1-1 of 1» on it. A search rolls up and divides: the counts are exact whatever the size of the tree (the Linux kernel answers «printk» in 8 seconds: 40,081 lines in 4,888 files, and where they are by directory), and the hits come in pages grouped by function, each page sized to what one result may carry, with the call that fetches the next; the model decides from the roll-up whether this is the text it is after, and if so pages through with patience. Fifty lines of one function used to fill a 50-hit list, the other functions never appeared, and the model fell back to grep and to windows of lines; with the functions listed, a thinking model read the three functions by their spans and nothing else. The line a search paints in the chat says those addresses.
- The code editor's line numbers sit on their lines; `code_symbols` answers for one file; `git_switch` and `git_merge` bring a branch opened with `git_branch` back to main.

**Memory that keeps itself**
- A write gate judges every new fact against the ones it overlaps (new / same / update / a newer truth that archives the old), facts are archived instead of deleted, the review applies what it finds and each change can be undone, the pass also wakes when the live memory outgrows its catalogue, a fact learned mid-conversation reaches the next turn, and the newest dictated rules survive the cut. Measured with a real model.
- The archive travels (an archival, an update or an undo wins the sync over the other machine's copy) and empties with one button: **Empty archive…** deletes only it, on every machine.

**Fixed the same night**
- A picture pasted in the chat reaches `edit_image(refs=["attached"])` again. The window runs a turn's tools itself and answers through `/call`, which knew nothing of the turn; the turn's state (the pasted picture, the conversation, the tab, the project) now travels with every delegated call.
- «Attached» means the pictures you pasted last in the conversation, so «darker, at night» a message later edits the same photo instead of sending the model to look for it on disk. And `use_tool` posted straight to `/call` is opened there too: it had answered 404 for every tool reached through it.
- The canvas answers about the page it was asked about: reading its console or its live values waits for that render to finish loading (a cold engine under load could take seconds and answer «nothing happened»).
- Each tab's context meter is its own: every measurement comes from the MCP with the window of the model that actually served the turn (pinned or routed), a tab switch repaints the meter at once, and the compaction decision reads the window of the tab that measured. A tab no longer inherits another tab's limit, nor compacts because of it.
- A compaction slice has its own clock, `[CHAT] compact_timeout` (unset: never less than `[CHAT] timeout`, nor than 15 minutes). It was 300 s written in the code. A slice that runs out still compacts nothing and destroys nothing.
- A reply to the loop's own question after a mid-turn message («is the original request done?») that did no work is set aside: the answer written before it reaches you. A drafted e-mail was being replaced by «the e-mail is ready», and the review approved that.
- Lessons and dictated rules ride in the conversation's picture, like the facts: computed each turn, they sat in the cached top and a lesson learned, retired or reaffirmed broke the prefix mid-conversation (a cold prefill of everything). What is learned during a conversation reaches it in the small block at the end, and applies at once.
- Editing pictures: «that was not it» starts over from the picture you pasted, «keep going» builds on the last result, and each edit's line says which one it started from. A picture the turn made and did not look at is looked at before it is described.
- The context meter says «/ ?» when a server does not report its window, instead of a 20k placeholder painted as the limit; the window is also read from `context_length`-style fields of the model's own `/v1/models` entry and from `/info`.
- The reply is part of the window: a compaction is decided on prompt + reply reserve (`[CHAT] max_tokens`), and a turn the server refuses for its size compacts the conversation and asks the question again, once — nothing is cut to make it fit. A compaction that fails says so in the chat, and the window waits for it without a total clock (each slice has its own).
- Compaction is one call over the prompt the model already holds: the same system, tools and history as the conversation's last turn, to the model that served it, with one instruction at the end and nothing per call (a thinking switch of its own reshapes the prompt head on some servers, and the whole conversation is read again) — the backend serves the prefix from cache. Measured with qwen 27B on a 50k-token conversation: 28 s, against 629 s for the old slice-by-slice summary, which remains only for a conversation that no longer fits its window. A 400 for the size of a prompt no longer disables the thinking switch of that endpoint for good.
- The history the window sends is append-only: a failed turn's record is never cut from a message the model was already sent (the prefix broke there), and a picture the turn looked at stays as the model saw it; pictures leave only a saved session and a compaction.
- Stop means stop: it reaches the MCP the moment it is pressed (it waited for the stream's next line, so after a long tool the loop called the model once more and ran what that asked for), nothing delegated runs after it, and the tool that was running is not reported as a lost result.
- With no picture server (`[IMAGE] base_url`), `generate_image` and `edit_image` are not offered at all, and the turn is told: asked for a picture, the model says there is no picture model here and that `[IMAGE]` adds one, instead of calling a tool that can only fail.
- A project's notes are read as they are NOW: `rules`, `spec`, `future` and `journal` ride a conversation from its first turn, and one that changes during it — written by the model or edited by you — reaches the next turn whole, in the tail, while the cached top stays as it was. A month-long conversation used to work from its first day's copy.
- A new tab is a new conversation. Tabs were numbered from zero each time the window opened, and a conversation's working memory was filed under that number, so a new tab could inherit another day's texts. Every conversation now carries an id of its own from birth, and the working memory filed under a bare tab number is dropped at boot.

**A machine away for months**
- Tombstones live 60 days; a laptop can sleep for two hundred. Each machine now remembers which rows the server held at its last sync: back from the drawer, a row the server had and no longer has, untouched here since, was deleted elsewhere and goes — with no tombstone needed. What it wrote while away stays and is pushed; an edit made while away beats the deletion. A snapshot from an older client never speaks for a store it does not list, a folder locked on the other machine is not a deletion, and a server restored to an older snapshot drops nothing.

**A project's memory**
- Four notes and a small board: `rules`, `spec`, `future`, `journal`, at most seven open tasks; everything older folded into them without losing a line, and a board over the cap comes down on open.
- The board rides at the end of the turn, never in the cached head; a fact about the project goes to its memory, never to the person's.

**Pictures and the canvas**
- `generate_image` / `edit_image` over the OpenAI Images dialect (`[IMAGE]`), shown on the canvas as figures whoever ran the tool; the chat links to them; **Save as…**; pictures are loaded from disk by URL (no size ceiling, the blank-canvas bug gone).
- `see_image`: the model looks at a local picture; local images paint on the canvas and in PDFs.

**The loop and the model**
- Every internal message to the model is tagged as internal and read by one reader; the loop never speaks for the user; notices say what to do and nothing more.
- Side-calls (memory pass, distiller, judge) ask for JSON the standard way, switch thinking off, re-ask a model that thought and stopped, and run on the chat's token budget; an endpoint that refuses a per-call field is detected once.
- The prefix is the cache: nothing above the question moves mid-turn or between turns; the date rides with the question as `[TODAY]`.
- A turn out of tool budget still answers in words; no verdict is never a pass; the final pass never overrules a definition of done.

**Chat, tabs and commands**
- `/compact` frees the tab it runs on; a compaction stops its tab and runs when the turn ends; `/context` shows what the next prompt weighs.
- The queue: click a waiting message to edit it, ✕ to drop it, `/queue`; a message handed to the running turn comes back the same way while the turn has not read it.
- Every chat tab keeps its transcript alive in a view of its own: coming back to a tab shows it exactly as you left it, scroll offset included, with nothing parsed or laid out again; a tab's view follows the bottom until its reader scrolls up.
- Firewall per tab, by families; the VERIFY page (a command, what you expect to see, one button).

**Models**
- The pool is the list of every model, and the base is elected among the active ones; the model typed into `[API]` is seeded as a pool row.

**Memory**
- The weekly pass sizes itself, has three distinct endings, runs on reasoning models; proposals can be accepted all at once.
- `search_rag` rides hot when the knowledge base holds something, and says what it searches.

**Notes**
- A paste is judged by the round trip it really takes (HTML part or not); a line break typed is a line break shown; a long note is read by lines and edited in place.

**Cron**
- Attaching a conversation to a cron means continuing it: the whole chat, compacted when it must be, written back where it lives; a live run appears in its tab.

**Desktop hands**
- The model works on the screen through elements and pixels, verified, behind a hoplite that stops it with one click; Windows through UI Automation; `install.py --desktop`.

**Federation**
- An idle client costs the server about one request a minute (it was 152): delta pushes, a socket-rung sync with a five-minute parachute, one headers look per pass, bodies downloaded once; the mailbox is read in pages the server bounds.
- One code pull at a time, and an incoming project appears whole or not at all.
- Remote sessions: events leave from an outbox thread, in order, stamped.
- Server: no per-connection state outlives its socket, one worker's load is bounded, glibc gives memory back, the worker count is bounded by RAM.

## Changelog — 26/27 August 2026

**Deleting now travels.** `sync_store` — the only write path the managers use —
expressed a removed row as a bare `DELETE` with no tombstone, so no note, task
or credential ever deleted through the app left any trace that it had been:
the peer still had it and the next pull sent it back. And the saved-session
Delete hid the row while keeping the conversation text in its payload (which
rode the encrypted snapshot to the other machines) and never touched the
searchable log. See [What DELETE means](docs/WINDOW.md#what-delete-means-and-what-clear-means).

**One log for everything, and no second copies.** What was said, what the tools
did (each turn's record, its own role) and what a compaction summarised all
live in the same FTS store. The `compaction` note folder is gone: it held a
duplicate of what the log already had, in another store with another delete —
measured returning the same datum from two drawers on one `recall`. Search
gives you what was SAID by default; `session_search(include_machinery=true)`
adds the machinery, so «what command did I run» stops being a re-run.

**Compaction stopped eating conversations.** It fired on the tool spike of a
mid-turn iteration — a `code_read` of a big file doubles the prompt in one
step — and then folded the conversation to make room for something the
conversation never held. One turn, one measurement, taken on the first call,
whose prompt is the conversation and nothing else. It also no longer
re-summarises its own summary, it persists (a compaction you lose on close is
a compaction you pay for twice), and a reload says since when its context runs.

**`code_read_smart` stopped swallowing files.** Its ceiling was
`([BROWSER] num_ctx // 2) * 4` — the browser's window, an unrelated setting —
so on a 100k value it read files of 200.000 characters whole, which then
crossed the digest cap and came back as PROSE about the code. Line-oriented
tools are exempt from the digest now: cut on a line boundary, saying which
lines of how many and the exact call for the rest.

**One name for one thing.** `num_ctx` as an alias of `context_length` is dead
(four places wrote one number and whichever was read first won), a context
window under 1024 tokens is refused out loud instead of obeyed, and vision is
DECLARED (`[MODEL:X] vision` → `[CHAT] vision`, with `[BROWSER] use_vision`
overruling) instead of guessed from a substring of the model's name.

**`/model base` PINS.** It wrote «no pin», which is exactly what tells the MCP
to route — so naming your own model handed the turn to the router. `/model
auto` is the new way to ask for the router on purpose. `/qa <alias>`, the form
nobody had ever tested, is covered.

**The notes editor got honest.** The formatted view is only offered when it
does not lie, `<>` is a real switch that opens a code block and keeps it open,
a hostile paste lands where it survives, and `Ctrl+Y` redoes. See [The notes editor](docs/WINDOW.md#the-notes-editor-rich-on-screen-plain-in-the-store--and-honest-about-it).

**The checks are stricter.** The build stamp is checked to the
MINUTE (it read 08:10 with code from 18:47 and passed, because only the day
was compared); every `self.method(...)` call is parsed against its own
signature (a `TypeError` in a Qt slot core-dumped the GUI on one checkbox, and
its twin failed silently inside a `try/except` so the working-memory sweep on
clear had never once run); and `t_conf` now covers the `[MODEL:*]` fields it
was blind to — it reported ALL OK while two vision knobs were unreachable
from the config dialog.

## Changelog — 23 August 2026

**The COUNCIL.** Several of your models deliberating by turns on ANY matter —
a decision, a text, a plan, a diagnosis, a purchase, an argument. Not a tab: a
PAGE of the chat (**Council**, next to **Agents** and **Code**), because the chat already has the
input, the `/commands`, the history and the loop, and a tab of its own would
have been a second place with none of that. You pick who sits and who starts;
the bench belongs to the TAB, like the project and the pin. The round is:
answer → the others examine it on two criteria → reformulate → vote. Critics
judge INDEPENDENTLY — none reads another's critique first, because a panel
anchored to the first voice is a panel agreeing with itself. Every member is a
full sub-agent with its tools: one that cannot check a thing is one giving an
opinion. And the model can convene it too (`call_council`), offered from the
start and never behind the shelf, because it is the tool you reach for when you
are stuck and a stuck model does not go browsing for help it does not know
exists. Measured with three of real models — a 27B, a flash and a 35B
reasoner — at 120-446s per round, and the votes came back SPLIT: one placet,
one refusal. Two families disagreeing about the same text is the thing a
council of two cannot give you.

**A split vote does not silently repeat.** It stops and asks: another round, or
leave it here? Spending more models is the one thing here that is nobody's to
decide alone. With nobody watching — a cron at four in the morning — it is not
asked at all: one round, and the disagreement comes back in writing, signed by
whoever holds it. A council that hides its dissent is a council that agreed
with itself.

**The deliberation reaches the CONTEXT, not just the screen.** The answer goes
on screen; who examined it, what they argued and who voted rides on
`turn_record`, the same channel every other turn uses. Without it you could ask
«and why did that one not accept it?» one message later and the model would
have nothing — the arguments lived on a page it never sees. The answers are
deliberately not duplicated into it. Measured on a real three-seat round: 10.067
characters of deliberation, a 2.829-character answer, and 3.831 characters into
the context — 62% less than shipping everything, and none of it by truncating
the reasoning.

**«It produced nothing» is not «it answered badly», and there are three ways to
produce nothing.** A reformulation that ran out of tokens mid-reasoning replaced
a perfectly good answer with a diagnostic, and the council then correctly voted
no placet on a matter it had already solved. A first speaker that burned its
ITERATIONS handed back a placeholder, and two other models spent a full round
writing careful critiques of a sentence saying «I did not answer». Both were
found by running it, not by reading it. `fed_agent.produced_nothing()` now names
all three, and a reformulation that produced none leaves the good answer
standing.

**Zero votes is not unanimity.** `not []` is True, so a council cut short
mid-round came back reporting agreement it never had. That is the one moment a
council must never do that.

**The whole encrypted database was being rebuilt to reflect nothing.** The
periodic device sync reloads every manager after a pull so the GUI sees what
arrived — and it did that on EVERY pull, merged or not. At `sync_every_min = 15`
that is notes, facts, lessons, credentials, cron and the RAG chunks re-read and
re-decrypted four times an hour for no change, with eight lines of «loaded from
SQLCipher» in the log each time saying so. It now reloads only when something
actually merged; the tool's own timing line already proves the pull ran, so the
quiet does not mean it did not happen.

**Three that were not the council's.** `_svg_icon` only ever looked in
`python/icons/`, which exists installed and not in the repo — so in development
every tab icon came back empty, silently, and had for as long as the function
existed. The QUESTION of a `/multi` or council turn was not being logged while
its answer was, leaving replies in the searchable log with nothing above them.
And the live half of a suite must not go red because somebody else's GPU was
slow: it now scales its clock with the bench and SKIPS loudly if it overruns
while still talking, failing only if the stream goes quiet.

## Changelog — 20/21 August 2026

**Children that were never emancipated.** A child used to mean a headless node
on another machine. The other kind is a personalisation PACK that runs here as
a sub-agent — no identity, no keys, no quota — shows up as a contact you hand
work to, and is taught by talking. Its scope is real (note folders and task
projects the tools ENFORCE), its memory is the global one, and it is painted
with the same card as any sub-agent. Emancipating one is a single field: pick
a node and the pack goes to live on it; pick «here» and it comes home. Measured
with a real model: from a one-line request for a cybersecurity expert child it wrote the
role itself and did not invent a model; the planner then aimed the security half
of a task at it and left the poetry half local.

**Data stopped being traded for latency.** Three places were cutting text — the
search providers, the distiller's 60,000-character window, and the trimming of
sources ahead of it. All three are gone: nothing is cut on
the way in and a long result is digested in parts so every page is read.

**Exa and Tavily** join Perplexity and Firecrawl as search engines.

**The answer is not a report on the turn.** A model could close its own list of
intents and send that status as the answer. The intent list now says it is never
the answer, and the reviewer rejects an answer whose subject is the work rather
than the question.

**Federated sharing carries what it meant.** A folder marked as skills now
arrives as skills. A child knows whose it is (the server always said so and the
client threw it away). Revoking a node brings its packs home instead of leaving
broken pointers, and both delete paths say what they do NOT undo.

**The device snapshot got its first test at all** — two devices of one identity,
the real seal/merge path — which is how a bug that collapsed an entire store
onto one key was found after living there since it was written.

## Changelog — 17/18 August 2026

**The CODE tab, nearly all of it.**
- The project's memory is **born ON OPEN** (the `ensure` lives in `code_index`), not on whatever message you happen to send later.
- A virgin `project` note **orders its own creation**: while it is still the template, the model's block carries the order to build it by looking at the repo, the README and `AGENTS.md` — structural detector, do-it-and-say-so.
- **The hooks contract, told to the model** (goal→`add_task`, established truth→`spec:`, session→`journal`, change→`archive`): it was not aware of its own hooks.
- **Symbols** with the LSP's real hierarchy, or groups with headers, plus glyphs and colour per kind; outline cached by `(path, hash)` in the MCP (LRU 64). The regex fallback is NOT cached: it froze «functions only» in Go.
- **Document swap** per buffer when switching tabs (kills the 1.5 s), with per-file undo intact.
- **Hand-made commits**: with «only what HOPLITA did» unchecked, the files YOU edited travel too.
- **The RUN page takes the whole tab**: 🎯 goal + checks with their verdict + run ALL + a banner that does not scroll away + a clickable run log + «send it to the chat». And structurally theft-proof: the diff lives on another page.
- **Seed templates that EXPLAIN the system** (journal/changes/specs/skills are born with use) and a twin TODO project with a 💻 badge.

**Legibility.** Real zoom in the chat and in CODE (`Ctrl+wheel`, `Ctrl+±`, `Ctrl+0`, base in `[CHAT] font_size`), persisted per machine. The first attempt moved a phantom font: the stylesheet was winning. Now the zoom IS a stylesheet, and reading surfaces are painted without an embedded `font-size` so it reaches them.

**CRON.** Its own lazy ⏰ tab (born on a fire, or when you open it), a live board, its own model per job, a supervisor with a gate, 👎 that regenerates, 🚨 warnings on self-disable/self-delete, and a brake of 3 fact deletions per pass. Fixed the boot pull that **overwrote the cron's jobs wholesale** (one Agenda fired ten times in a day of restarts): merge by id with `run_count` as the revision.

**Timeout doctrine.** No total clocks: an expired delegated tool → an error result and the turn goes on; the LLM → 3 retries with backoff; a 30 s heartbeat in the stream; the Go CLI swapped its TOTAL timeout for between-event watching.

**Boot and ini reliability.** `configure()` first and the knobs in their own `try` (a setting cannot kill the brain it tunes), and all **four** `ConfigParser`s with `inline_comment_prefixes`: a `= 120  ; seconds` in your ini used to blow up the whole agentic loop, while the GUI's editor did strip them.

**The judge was reading the question amputated** at 240 characters and calling invention what the model had quoted correctly. Now it travels whole (8000) from the messages, and round 2 is judged against the question, not against round 1's feedback.

**PDFs**: `pdf_info` (an X-ray: pages, outline, forms, and printed-folio detection — the two-up scan with an offset) + `pdf`, a **pipeline** of steps in order (`split_two_up`, `select`, `merge`, `rotate`, `crop`, `scale`, `n_up`, `stamp`, `watermark`, `page_numbers`, `overlay_pdf`, `fill_form`, `encrypt`) that narrates every automatic decision. Zero new dependencies.

**Federation**: what is public can be clicked (public folders + one-click subscription) and presence 🟢 is a flag **and** a heartbeat (TTL 180 s).

**Build watermark** with a lock: a dirty tree ⇒ TODAY's BUILD (commits on a new day were passing with the old mark).

## Changelog v1.0

- **Multi-model**: `[MODELS]` pool + `[MODEL:name]` with `profile`. Automatic router (`auto_route_models`), `/model` command, and per-sub-task model assignment in the multi-agent.
- **Multi-agent as a tool** (`plan_and_orchestrate`) + the `/multi` command. The planner invents dynamic roles, declares capabilities (→ tool profile) and a pool model per sub-task.
- **Spanish and English** in the window and the CLI.
- **Memory consolidation**: a weekly pass that runs on its own — rules merged (applied, undoable), facts only ever proposed with the literal quote behind them. `[MEMORY]` in config.ini; the Memory page shows both halves.
- **Weekly CRON**: a new schedule type by day(s) of the week + time, which does not depend on continuous uptime.
- **Memory with refresh** when you click the tab.
- **Appointment urgencies** with stable internal keys (`low`/`normal`/`high`/`critical`) and translated display — stored data does not break when you switch language.
- **Token counter** with colours and automatic context compaction as the limit approaches.
- **context_length auto-detection** from the server (llama-server `/props`, vLLM `/v1/models`).

## Migrating from earlier versions

If you are coming from the old schema (with `[API] type=ollama|openai`, `ollama_url`, `openai_url`, …), you need to migrate your `config.ini` by hand. The following keys **were removed**:

- `[API] type`, `ollama_url`, `ollama_model`, `openai_url`, `openai_token`, `openai_model`
- `[RAG] embedding_provider`, `embedding_url`, `openai_embedding_model`
- `[BROWSER] llm_provider`, `llm_model`, `disable_security`, `max_steps`, `screenshot_quality`
- `[VISION] url`

And these were added:

- `[API] base_url`, `api_key`, `model`
- `[BROWSER] base_url`, `api_key`, `model`, `wait_between_actions`, `wait_network_idle`, `max_steps_default`, `max_actions_per_step`, `locale`

The picture describer is a pool model named in `[CHAT] vision_model` (there is no `[VISION]` section), and `[RAG]` takes no model endpoint: it is word search.

Tools removed: `edit_file` (use `code_apply_patch`).

### From before 27 September 2026: memory and sync

- Update **every** machine. An older client treats an archived fact as live,
  and it does not record what the server held, so the drawer rule (see [the federation guide](docs/FEDERATION.md)) cannot protect it.
- Your stored facts predate the write gate: run the pass once and review it
  (see [Memory](docs/MEMORY.md)).
- Nothing else migrates: no config key changed; `[MEMORY] review_facts = 0` is
  the default and means self-sized.
