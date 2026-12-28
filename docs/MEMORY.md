# Memory and skills

What HOPLITA remembers of you, what it learns from how things went, and the
know-how you give it. All of it is on your machine, encrypted, and yours to
correct or erase.

- [The memory keeps itself](#memory-it-keeps-itself)
- [What a conversation digested](#working-memory-what-a-conversation-digested-kept-whole)
- [Review and improve](#review-and-improve--what-went-wrong-found-and-rehearsed)
- [Skills](#skills)

## Memory: it keeps itself

A memory that only grows stops being a memory: facts said twice, a city you
left still riding next to the one you moved to, an errand from one afternoon
kept as a fact about your life, and past a size the newest ones no longer fit.
It is kept the way a person keeps what they know — by updating it as it
arrives, not by pruning it once a week.

- **The write gate.** Every new fact — from the agent's `add_fact`, from the
  conversation distiller, from the page — meets the stored facts that overlap
  it before it is written. Code finds them by words; one call judges: **new**,
  the **same** (it reinforces the one there), an **update** (the stored fact is
  rewritten with both, its old words kept in its history) or a **newer truth**
  (a move, a new job) that **archives** the old one. A fact
  about something new costs no model call; a model that is down never loses a
  fact. The distiller is shown the facts related to what it is reading, not the
  fifty oldest, so it stops extracting again what is already known.
- **Live and archived.** An archived fact stays in the store — it travels to
  your other machines, it is never injected, it comes back with one undo.
  Nothing in this system deletes a fact on its own.
- **Emptying the archive is one button.** Memory → More… → **Archive**
  says how many facts it holds, why each one left and what they weigh, and
  **Empty archive…** deletes them after one
  question — live facts untouched. The deletion reaches your other machines on
  their next sync (every deletion leaves a dated tombstone), and a curation
  change that touched a deleted fact says it can no longer be undone instead of
  bringing it back.
- **Packages and lines, drawn by hand.** Memory → **Graph** shows the
  same facts as a map: **Memory** at the root, its packages branching out of
  it (they nest, up to three levels: *food → japanese*), each branch in its
  own colour, the facts at the ends in one column, and the links between facts
  as arrows on its right with a few words on them. A package folds into a
  count with one click; a memory of more than 40 facts opens with its packages
  folded. Drag a fact or a package onto a package to put it inside, onto
  **Memory** to take it to the top, or onto empty space to leave it there;
  double-click to rename or rewrite; drag the dot on a fact's edge to another
  fact to link them. A fact opened with a click can be **forgotten**, and so can
  a package with everything in it; the notice at the foot undoes it. **Tidy up** puts every piece back in its place on the map.
  **Organize** has the model propose packages and lines for the facts in none
  yet; nothing is written until you apply it, and **Undo arrangement** puts
  everything back. Packages and lines are written on the facts and travel with
  them; where a piece was moved by hand stays on this machine.
  The model reads its facts the same way: a package is a heading with its facts
  under it, and a fact found by a recall brings its package-mates and the facts
  linked to it.
- **Every fact has a life.** *Permanent* (who you are: name, family, IDs,
  your machines' addresses), *relevant* (something ongoing: a project, a trip,
  a purchase) or *volatile* (one moment: a search, a troubleshooting step).
  The extractor gives it when it writes the fact; an hourly clock gives one to
  the rest. The Memory page groups the facts by it, each with the days it has
  left before it is forgotten or asked about.
- **A fact is printer ink.** Every word said is kept in the conversation log
  and recall finds it, so the extractor writes a fact only for who you are or
  something ongoing; a moment of a conversation (a search, a troubleshooting
  step, the parts of the device being fixed) stays in the log. A lesson rides
  only into the turns it is for: before each turn the same call that picks
  the skill reads the whole list of lessons and names the ones that bear on
  the task, so there can be a hundred without one more line in a turn they
  have nothing to say to. What you dictate with a thumbs-down is a lesson
  like the rest, born trusted, and picked the same way. A fact is a note: when the detail
  matters, the agent recalls what was actually said.
- **What reaches a turn.** Only the permanent facts ride the stable top of the
  prompt. The rest come in when the words of your message touch them, in a
  small block at the end, and the agent is told to `recall` before answering
  when you bring up something of your life that neither covers. Every log
  search result carries a marker (`at`) and `session_read` reads the
  conversation around it, the way a file is read from a line.
- **What passes, passes.** A volatile fact that has not come up for
  `[MEMORY] volatile_days` (3) is archived by the clock; a relevant one silent
  for `ask_after_days` (30) becomes a question in Memory → Review, «still
  on with this?»: *No longer* archives it, *Yes* keeps it and restarts its
  clock. «Come up» means stored again, returned by a search, or spoken of in
  the log. Who you are never expires this way.
- **The review applies, and can be undone.** Merging look-alikes (read in
  groups of related facts once the list outgrows one prompt), retiring what
  the conversation log shows ended, and archiving a session's errand kept as a
  fact are applied by the pass itself, each one logged in `Memory →
  Review` with the button that puts it back. Rules are merged and
  deactivated the same way. What the agent proposes with
  `propose_memory_change` still waits for you.
- **Pressure, not only a calendar.** The pass still runs weekly, and also as
  soon as the live facts outgrow the catalogue — at most once an hour.

**Cleaning up a store that grew without the gate** (facts imported or written
by hand, duplicates, noise). Nothing has to be done by hand, but this is the
order that works:

1. **Run the same HOPLITA version on every machine that syncs.** A client that
   does not know what an archived fact is shows it, injects it and syncs it as
   live.
2. **Run the pass**: `Memory → Review → Review it now` reviews the whole
   live store at once — facts an earlier pass judged recently included,
   archived ones never (the automatic runs size themselves to a third of it
   and leave a fact alone for 21 days after judging it). Pending proposals
   stay in that page for you to accept or reject. With many rules, press it
   two or three times: a pass merges at most four groups of rules, so a review
   stays reviewable.
3. **Read what it did** in the same page: every change, with its undo button.
   An undone change is never applied again.
4. **Look at `Memory → More… → Archive`**: what left the live memory and why
   (superseded, merged, stale, said nothing).
5. **Empty the archive when you agree** — not before: a change that touched a
   deleted fact can no longer be undone.

It runs on `[MEMORY]`'s model («Background work» on the Models tab; empty = the
base model). Naming a different server there keeps the chat's prompt cache warm
while the memory works.

**Nothing on this path can delete.** Not a policy a prompt is asked to honour:
there is no destructive call on it, and the tests booby-trap those functions
and run the whole pass over them. A move or a new job archives the old
city or the old job; look-alikes are merged; and one undo puts a merge back.

**What counts as chaff.** Each fact is asked one question: a month from now,
will this still be worth knowing about you? Three kinds of sentence are
archived — the trace of one moment of one conversation (something you asked
for, looked up, tested or said about today, even when it names a place), a
remark about you with no content («shows interest in X»), and how you use the
assistant itself. Everything about your life stays, including plans such as
looking for a flat or a job and what you want to be called; in doubt, it
stays.

```ini
[MEMORY]
base_url =                 ; the model the distiller, the write gate and the
api_key =                  ; pass talk to; empty = the base model. A pool
model =                    ; alias in `model` takes that whole pool model
auto_review = on
review_every_hours = 168   ; weekly. It checks the clock two minutes after
                           ; the app opens and every 15 min after that, so a
                           ; pass owed while it was closed runs soon after
review_facts = 0           ; facts per automatic pass; 0 = a third of the
                           ; pending pool (6 to 60), so the whole store is
                           ; seen each window
volatile_days = 3          ; a passing moment is archived after this long
                           ; without coming up again (undoable); 0 = never
ask_after_days = 30        ; something ongoing becomes a «still on with
                           ; this?» question after this long; 0 = never
```

The schedule is configuration, not a CRON row, on purpose: a row can be edited
into something else, and the review must not be lost that way.

## Working memory: what a conversation digested, kept whole

When a tool result is too big for the context it is **not amputated**. The
model reads it whole in a side-call and the conversation receives a dense,
data-first extract; the FULL text is kept as a note in that conversation's
**working memory**, and the extract points at it. The inventory of it rides in
every turn, so the model knows what it is holding and does not re-fetch the web
for something it already has.

An extract is a selection, and nobody reads a whole text they only have the
extract of. So the store is **searched**, not reread:
`search_working_memory(query)` takes any words, a name or a figure and returns
the passages that mention them, with the paragraph before and after and their
line numbers, ranked by how many of the rarer words each covers. It is the
one engine every text search uses (`find_passages`): notes, attached
documents and the working memory answer with the passage where the words are,
never with a text's first lines, and the conversation log's moments are the
same grouping with time as the axis. `regex=true` makes it grep, `title=` keeps
it to one text, and `read_note('working-memory', <title>, start_line,
end_line)` reads around a passage. The tool always travels with the model,
and a JSON result is stored indented so it has lines to find.

A sub-agent of a plan has the same door, and one more. It is born from its
brief, the planner's summary of a conversation it never saw, and a summary
loses: a figure said three turns earlier, a condition the person put once.
Carrying the whole conversation into every sub-agent keeps all of that at the
price of the whole prefix per sub-agent, a full prefill each on a local
server. So the sub-agent searches instead: `search_conversation(query)` looks
inside the messages the turn put in front of its model, and
`search_working_memory` inside the texts that conversation digested; its
prompt says the brief is a summary, to search before assuming, and that the
conversation wins over the brief. A plan typed as `@multi` sends the
conversation with it, as any turn does, and so does a council convened from
its page with the context tick on; where nothing is filed behind a turn, no
door is promised.

Three rules it lives by:

- **Nothing is cut on the way in.** If the tool returned 100k, that is the
  output: `[EXA]`/`[FIRECRAWL] max_chars = 0` by default. A cut at the provider
  destroys the text before the store, the RAG or a later `read_note` can hold
  any of it.
- **Everything is read.** A result longer than one pass is split on paragraph
  boundaries and EVERY part is digested; the extracts are joined and the reply
  opens with «digested in N parts — ALL of the result was read».
- **It belongs to its conversation and dies with it.** Reset the chat or delete
  the session and the working memory goes too. It is not a global bucket. A
  note carries every id its conversation answers to (the tab's id and, once
  saved, the session's uuid), and a reset forgets all of them.

  **A note with NO conversation tag belongs to nobody.** It is never injected
  into any conversation, and orphans are deleted
  (`working_memory_forget` with `orphans=true`), not adopted.

  The folders the app fills for itself — `working-memory` and `cmd_log` —
  sit on their own shelf in the Notes tab (`⚙️ FILLED BY HOPLITA`), each one
  saying in its tooltip what it is and when it goes. Nothing is guessed onto
  that shelf: a folder one of your crons writes is your folder, and you can
  move it there yourself with a right-click.

  A compaction summary is not a note: it is a row in the conversation log,
  under its own role, next to the verbatim messages it summarises.

The knob that decides whether the distiller runs at all is
`[AGENTIC] tool_result_max_chars` (8000). Raising it trades context for latency
— on a 262k model that is often the better trade, because the distilling pass
is what costs the minutes, not the search.

## Review and improve — what went wrong, found and rehearsed

A reply that missed gets 👎; a conversation that went wrong gets *Review and
improve this conversation* in its tab's menu (or the 🔍 on its card in
History), with a note on what bothered you if you want. Nothing is reviewed
that you did not ask for. A turn whose answer passed its quality review
while the reviewer said its work was manifestly improvable (steps clearly
wasted, a clearly better route) is offered in the queue with the reviewer's
words and waits for your **Review it**: the turn alone, its request, what it
did and its answer, never the rest of a long conversation. A rehearsal runs
for real only reads that stay on this machine; a web search, a page fetch,
the mail, a vision model or another MCP server's tool is recorded, not run.
All of them wait in one queue on this machine. After two minutes with no turn
calling the model, counted from the app opening too (or at once, with *Review
now*), a reviewer reads the conversation, finds the moments of
friction (a correction, a request made twice, a stopped turn, a tool that
kept failing) and says what each one was: a **lesson** for the model, a
**skill** it lacked, a **bug of HOPLITA**, the **model** reaching its limit,
or nothing.

A lesson or a skill is not proposed on its word: the turn that went wrong is
run again twice from the same point, without the fix and with it, where
reads run for real and anything that would change something is recorded
instead of done. A judge compares the two attempts against what you showed
was wrong, and only a fix that clearly does better reaches **Memory →
Review**, with both attempts to look at, for you to apply or discard. For
a turn whose work the review called improvable, the answer was already right:
the fix is a lesson or a skill with the better route, and it is proposed only when its
attempt answers clearly better, or as well in at most three quarters of the
calls. A bug is
reported, never papered over with a lesson. Keys in [CONFIG.md](CONFIG.md),
`[REVIEW]`; from the chat, `/review`.

A turn that went well can be kept too. Its panel (the **view** on the turn's
tool line) opens with the plan, the intent list as the model set it, and at its
foot offers to keep what worked: the calls that brought something, in order,
leaving out what failed, came back empty or repeated. **Keep as skill** and **Keep
as lesson** have the model write the route up for this kind of task; it
waits in **Memory → Review**, marked as a route you kept, for you to read
and apply.

## Skills

Skills = notes in the `skills` folder (or any folder marked with
`skill_folder`) that teach the LLM a workflow — recipes for tasks where the
generic answer is not good enough. HOPLITA ships none; you write your own.

- Add one: `add_note(category="skills", title="name", content="the recipe")`,
  or create the note in the Notes tab.
- Before each turn the model is shown the skills index and asked ONE short
  question: which of these is for this task? If none, none is loaded
  (`[SKILLS] ask_which = true`; `false` = only the ones you pin with
  `/skill pin`).
- The model can also fetch one by title with `use_skill`, and you can run one
  with `/skill <search>`.

## Skills are a SET of folders, and the index has a ceiling

Skills are not one fixed folder. The default one (`[BROWSER]
default_skill_category`, `skills`) is always in, and `skill_folder` marks any
other folder in or out — a folder a contact shared, a public one you
subscribed to, a project's own — so know-how that arrives is visible to the
skill picker. The marks live on the notes blob, so they travel to your other
machines.

**The index rides in the context of every turn.** At ~91 chars per skill, 500
skills are ~12,600 tokens on every single message. Past `[BROWSER]
skills_index_budget` (6000 chars; 0 = no ceiling) the index stops being LISTED
and starts being SEARCHED — by words, weighting the rare ones, no model and no
server — and it **says** that what travelled is a selection. An index silently
truncated would teach the model that the right skill does not exist.

A folder shared with you **arrives as skills** if its owner had it marked.
Your own child applies the mark by itself; a contact only gets it OFFERED,
because that index is their context budget to spend.
