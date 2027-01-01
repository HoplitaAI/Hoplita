# Agents that work together

One agent is a conversation. HOPLITA runs as many as you like, and they are
not strangers to each other. This guide is about all the ways they share work,
and how you see it.

| You want | Use |
|---|---|
| Several things going on at once | [Tabs](#tabs-that-show-they-are-working-and-the-overview): each is an agent of its own |
| To see who does what, and how something came about | [Neural](#neural-every-agent-and-what-passed-between-them) |
| To watch it, or to have a case told | [The camp](#the-camp-the-same-told) |
| One big job done in parallel | [A plan](#a-plan-sub-agents-side-by-side): sub-agents with the pieces, after your OK |
| Several opinions on one matter | [The council](#the--council--other-models-in-the-conversation-and-a-vote) |
| An agent that knows its job, here | [A local child](#children-local-packs-and-remote-nodes): a role, a scope, a model |
| An agent on another machine, always on | [A child of its own](FEDERATION.md#7b-a-federated-child-a-headless-node-on-another-machine) |
| A job that repeats | [A worker](AUTOMATION.md#workers--a-job-with-a-tab-of-its-own) |
| Your own Claude Code among them | [A Claude Code tab](MODELS.md#claude-code-tabs--your-claude-code-in-a-tab) |
| Someone else's agent | [Ask a contact's](FEDERATION.md#6-ask-a-contacts-agent-and-tie-a-tab-to-one-of-your-machines) |

## Neural: every agent, and what passed between them

**Tabs → Neural** draws every agent of yours as one picture.

<p align="center">
  <img src="media/neural.png" alt="Agents as points of light: four on other machines, a test run with two sub-agents, and two tabs joined by the two files they share; beside them, the list of cases" width="860">
  <br><sub>Two tabs are on <code>store.py</code> and <code>cache.py</code> at the same time, so those files are lit. The four above live on other machines.</sub>
</p>

- **A core of light is an agent**: bright while it works, dim at rest. Under
  its name, what it is doing now. The sub-agents of a plan stand around the
  turn that runs them, and your children on other machines are there too:
  click one for what it is for, what it was asked and what it last answered.
- **A line joins it to the files it touches.** A file two agents share is lit.
- **A message travels** along its line when one tells or asks another something.
- **Click an agent and see what came out of its work**: a picture of its canvas
  or of the image it made, what it said of it, the files it left and, in amber,
  **what is left to check**. Under it, only its cases. Double click opens its tab.

<p align="center">
  <img src="media/outcome.png" alt="An agent picked on the map; beside it, its card: a chart it made, what it said of it, and two things left to check" width="860">
</p>

What is left to check comes from facts, not from what the agent claims: a file,
a picture or a canvas it made and did not look at again, a goal it did not
close, what the reviewer held against it, an error, or that you stopped it. When
there is nothing, nothing is said. A case that ended opens on the same card.

### Cases: how did we get here?

Everything that came of one request is **one case**, whichever agents and
machines it went through. Nobody opens a case: it makes itself. The list has a
search, which also reaches what was said.

<p align="center">
  <img src="media/case.png" alt="A case opened as its route: mail asked network, network asked inventory, inventory answered, network answered; the same agents are lit on the map" width="860">
  <br><sub>The last step was clicked, so only what led to it is left: how it came to «nothing was opened».</sub>
</p>

Open one and you read its route, from the words that began it to where it is.
**Click any step to go back from it**: only what led to that step stays, on the
list and on the map. **The whole case** brings the rest back, and **Forget**
takes the case out, on every machine of yours.

Cases are kept for 30 days in your encrypted store and travel to your other
machines.

### The camp: the same, told

**Tabs → Camp** is the same agents and the same cases as a camp at night.

<p align="center">
  <img src="media/camp.png" alt="A camp at night: a fire and a tent for each machine, a hoplite for each agent, the eight sub-agents of a plan in two ranks by a fire of their own, and one machine that is off, with no fire" width="860">
</p>

- **A fire is a machine**, and a machine that is off has none. **A hoplite is an
  agent**, with light rising from it while it works. The sub-agents of a plan
  fall in together; a council sits in a ring.
- **An arrow with a letter is one agent asking or telling another something**:
  amber on the way there, blue with the answer. It stays where it fell for a
  while, so you see who has just heard from whom. Nothing moves that is not
  happening.
- **Open a case and it is told**, arrow by arrow, with what each one said.
  Click a step to see that one alone.
- **Full screen** leaves the camp alone on the screen, and a case ends there with
  what is left to check. Esc brings it back.
- Drag to turn, use the wheel to come closer, click a hoplite for its card.
  **Follow what happens** decides whether the camera goes with each arrow.

<p align="center">
  <img src="media/camp-errand.png" alt="A hoplite with a bow has just let go an arrow with a letter rolled round it, and a line of light behind; under it, what one agent asks the other" width="860">
</p>

It draws up to a hundred agents, those at work first. It lowers its own
resolution on a slow computer, and stops drawing when you are not looking at it.
It needs 3D graphics, those built into any laptop are enough; where there are
none it says so, and Neural shows the same. With the effects off nothing is
animated.

### Tabs that tell each other

You do not have to carry news from one tab to another.

- **Two agents that meet on the same file are told so**, once. The crash one is
  chasing may be what the other has just changed.
- **An agent can look at another**: what it is doing, its list, its last steps,
  and search what it has found (`sibling_agents`, `sibling_search`).
- **And tell it something it needs** (`sibling_tell`). The other reads it at its
  next step, or when its next turn starts. It arrives as a colleague's word,
  never as yours, and it gives no permission for anything.
- A tab answered by **Claude Code** takes part like any other, so what an agent
  tells it goes to Anthropic.
- A **council** can be seen but not spoken to while it deliberates, so each
  seat thinks on its own. What it concluded can be read afterwards.
- **Locked, unlogged and shared tabs stay out**: they neither see nor are seen.

### Children that ask each other

Give each child on another machine a card, in one sentence: «the network is
yours: routes, rules and traffic». From then on each one finds whom to ask for
what it is not, and so does your own chat: it looks the cards up by words
(`agents_lookup`), «vpn» or «database», the way it looks up its memory. The cards
are never listed in the conversation, so a hundred agents weigh what three do. A
child without a card is found by its name. The one that reads the post asks the one that runs the network,
gets the answer and goes on, with nobody watching and no plan to write.

Each keeps a record of its own of what it was asked and what it did, and looks
in it when asked again days later. They do not read each other's record: they
ask. You have all of it. How to set it up, and how to limit what one child may
have another do: [FEDERATION.md, 7b](FEDERATION.md#7b-a-federated-child-a-headless-node-on-another-machine).

## Tabs that show they are working, and the overview

A tab with a turn running wears a small arc turning before its title, the
same mark the overview page draws, so a tab you are not looking at still
tells you it is busy; nothing else of the tab moves for it. ⏸ in amber is a
tab waiting for your OK.

**Tabs** on the federation line (it reads `Tabs 2/5` when two of five tabs are
working) opens every tab on one page: down the left, one row per tab with
its colour, whether it works, waits or rests and for how long, and its title;
at the right, the tab you pick (the page opens on the one you are in): its
state, the job it works for and its next run, its goal, the last thing it
said, and a tree of its work the way a process tree reads: the turn with its
tool calls and their arguments (each ticked with its clock when it ends, the
running one turning), the plan it keeps and the item it is on, its sub-agents
with where they run, their model, their own calls and their own list, and
the background jobs alive for it with their last probe. A ✕ on the turn
stops it, a ✕ on a job ends it. A click on the card, or a double click on a
row, opens the tab; six tabs or twelve read the same, one at a time. The
tree moves by three rules: a call lands
once (its line enters with a band of its colour that fades), a finished
call's mark settles once, and the running mark is the only thing that keeps
turning; when nothing works, nothing moves and no frame is painted.

A tab can also leave work running and go on, or end its turn and be woken.
The model starts any tool in the background (`background_run`: a test suite,
a build, a slow fetch), watches a file, a command or a tool for a change
(`background_watch`), and runs shell commands outside the shared terminal,
several at once (`exec_command`); you do the same from the keyboard with
`/watch`. Their reports come back to the conversation that started them,
never to another tab, and never into the queue of what you typed: into its
running turn, or, with nothing running, all the reports that arrived
together start one turn, shown as a line of that turn's tool usage. A job a
model at the conversation's table started reports to that model, not to the
conversation's own. An idle tab with jobs alive wears ◉; `/watch list`
shows them, `/watch stop <id|all>` ends them, as does closing the tab, and the
model has `background_stop` for the same, so saying so in words works too,
mid-turn or not. Stopping the turn (■) ends them too: a job or a watch left
alive would come back later and wake the conversation with a turn nobody
asked for. `[CHAT] max_threads` caps how many may be alive at once.

The calls the model asks for together in one answer run together: five
builds, five terminals waited on, five pages read take the time of the
slowest, and their results come back in the order they were asked for. Two
calls on the same terminal, the desktop hands or the browser still run one
after the other.

## A plan: sub-agents side by side

For a big job (`/multi <task>` or the `plan_and_orchestrate` tool) the planner breaks the task into sub-agents, assigns each sub-task the pool model that fits best (the `model` field in the plan) and, optionally, a machine (`target`: local, `child:<handle>` or `friend:<handle>`), shows you the plan for approval, runs the sub-tasks in parallel with a dependency graph and retries, and synthesizes. Each card shows which model its sub-task uses (🧠).

**Before it runs**, the plan asks for your OK on the **Agents** page, as
`[CHAT] plan_approval` says: `always` (every plan asks, the default), `auto`
(only a plan that reaches another machine, or goes over the limit) or
`off`. A plan of a single sub-task is not handed out: the model does it
itself, and the chat says so. A scheduled job nobody watches runs a local
plan by itself and never launches one on a remote node.

**While it runs**, every sub-agent has a line of its own in the chat,
under the turn's: «⚙ sub-agent [a] · its model · its role». A click
opens its panel, as for the turn: each of its tool calls numbered, with
what the tool answered whole, and the line keeps counting while it works,
so ten sub-agents are ten lines you can open at any moment. Their calls
also land in the turn's own tool panel marked `[a]`, `[b]`… A step that
was refused or failed is said in red with the sub-agent's name and why:
blocked by the firewall (the general one or the tab's), or a tool that
agent was not given.

With a project open in git, each local sub-task works in a git worktree of its own, made from the project folder as it is (its last commit, its changes not committed, its untracked files), so they run at once without sharing files, build or tests; its paths into the folder, and its commands, are moved into its worktree, and only what is drawn on the screen goes to the window. When it ends, what it changed is applied to the folder, one sub-task at a time, and the chat says so; what does not apply over the folder as it is then stays committed on the sub-task's branch, in its worktree, named in the chat and in the result; a sub-task that did not finish has its changes thrown away, said. A sub-task that depends on another starts after that one's changes are in the folder. With a project outside git they run one at a time, said. A command with a project open and no folder given runs in the project. In the plan, `code` is reading and analysing code and `write` is creating or changing files, code included.

## The 🏛 COUNCIL — other models in the conversation, and a vote

It is not a page. Other models of your pool join **the chat tab you are in**:
`/add <model>` (several at once too), the **Council** button on the federation
line, or the **+** of the strip that appears over the input box. From then on
the strip shows a small round button per model in the conversation, the input
box says who you are talking to, and every message you write is answered by
all of them **in turn**, in the same transcript, each signed with its name: the
tab's own model first (or the one marked to answer first), then the rest, each
reading the conversation and what the ones before it said to that same
message, so the second voice can build on, correct or contradict the first. A
model with nothing to add says so in one quiet line instead of a paragraph that
repeats the others. Write **`@name`** and only that one answers (and, named, it
may not pass); `@all` is everybody. Your local children join the same way
(`/add <name>`, shown as 🧒): each answers with its own role, model and scope,
and none of them votes. Your own **Claude Code** joins with `/add claude`
([MODELS.md](MODELS.md#claude-code-in-a-conversation-with-others)). `/remove <model>`, or its button, takes it
out, and with nobody else left the tab is its own model's again. The models
are different models, not one model given different roles: one model told it
is two people disagrees with itself in the same places. Every one is a full
sub-agent with its tools. What they say stays in the conversation, signed, so
it can be asked about later.

**Several at work at once.** A message that names a model is that model's
alone, so it starts now if that model is free, whatever the others are doing:
give one a long job with `@name`, and go on with another. Each answer appears
signed when it is ready, next to its question in what the conversation keeps,
and each one that starts is told who else is at work and on what. Write to one
that is busy and it reads it on the way (**Ctrl+Enter**, at once). A message for
everybody waits for the ones at work, and nothing sent after it overtakes it;
the queue says whom each message waits for. **Stop** stops them all; the button
of one, in the strip, stops that one and leaves the others. Two that touch the
same file are told, and a command never goes into a terminal where another
model's is running: that model gets a terminal of its own, with its name.
Models on the same server share its speed. In a conversation shared with
contacts they still go one after another.

**`/vote`**, or the strip's vote button, puts the last thing you said (or
`/vote <matter>`) to their **deliberation**, below. Its verdict lands in the
transcript with a link that opens the whole deliberation in a window of its
own; a split vote asks over the input box whether to spend another round.

**It is not about code, nor about anything else in particular.** A decision,
a text, a plan, a diagnosis, a doubt, a purchase, an argument. Nothing in the
prompts names a subject, so nothing slants the deliberation toward one.

**Who sits is who is in the conversation**, stored per TAB like the project
and the pin: the tab's own model and the ones you added. A model the config
keeps off councils (`council = false`) cannot be added; when it is the tab's own
model it goes on answering there, and does not vote.

**The round**:

1. the first member **answers** in full;
2. the others read question + answer and **examine** it on two criteria — are
   there errors in it? can it be done better? They judge **independently**: none
   reads another's critique first, because a panel whose second voice is
   anchored to the first is a panel agreeing with itself. They run at the same
   time, which is a consequence, not the reason;
3. the first member reads the feedback and **reformulates** — the whole answer
   again, not a patch, holding its ground where a critique was wrong;
4. the others read it and **vote**: *placet* or not.

Every member is a full sub-agent with its tools: one that cannot check a thing
is one giving an opinion.

**The reviewer stays on inside every member.** The council and the quality reviewer do different jobs and neither replaces the other: the members judge the content against two criteria, while the reviewer refuses an answer that is not an answer — a turn reporting on itself, a pasted record — so a status report never reaches the bench as the first speaker's answer.

**Nobody sitting has read your conversation.** Each member receives the matter framed explicitly as somebody else's request, so no member mistakes an earlier turn for its own history and replies that it already answered. The tail of the conversation goes in as a briefing, shown at the top of the deliberation's window, and the whole of it sits behind `search_conversation` for any seat that wants to look something up.

**A split vote does not silently repeat.** The council stops and asks: another
round, or leave it here? Spending more models is the one thing here that is
nobody's to decide alone. With nobody watching — a cron at four in the morning —
it is not asked at all: one round, and **the disagreement comes back in writing,
signed by whoever holds it**. A council that hides its dissent is a council that
agreed with itself.

**What comes back is not only the verdict.** The answer goes on screen; the
deliberation — who examined it, what they argued, who voted and why — goes
into the conversation's context, the same split `/multi` uses. Ask «and why
did that one not accept it?» a message later and the chat knows, instead of
the arguments having lived in a window it never sees. The answers themselves
are not duplicated into it: the final one is right there, and a superseded
draft was replaced on purpose. The deliberation's window keeps everything, whole.

**The model can convene it too.** `call_council` is always in the model's tool
list from the first turn, never left for the model to discover, because it is the
tool you reach for precisely when you are stuck. The model stands where you
stand: it states the matter and names who sits. It cannot convene a council from
inside a council (nor from a sub-agent), which would leave a round waiting on the
round it started.

**What it costs.** One call per member per phase; a full round of three seats on
local models takes minutes. What rides into the conversation's context is the
deliberation without duplicated drafts, not the whole transcript. Two knobs,
both in `[CHAT]`: `council_max_rounds` (4) is a ceiling on the gate, not a
policy, and `council_gate_timeout` (900s) is how long it waits for your decision
before stopping and handing you the disagreement.

**When a turn is stuck, it is offered.** The model can convene a council on its own with `call_council`. With two or more models and the tool not blocked, the metacognition's first question in a stall offers it explicitly: tell them what you are doing, what keeps happening and what you have, and ask whether to stop or what else to try. It is offered, not forced, because the question alone often unblocks the turn. One model talking to itself is no council, so with a single model it is not offered.

## Children: local packs and remote nodes

There are two kinds of child. An **emancipated** child is a headless node on
**another** machine (or in a container on this one), with its own identity on
the server. It boots from a single-use token that carries its model, sealed so
the server cannot read it: one command, nothing typed.

An **unemancipated** child is a personalisation **pack** that runs *here*, as a
sub-agent. No identity, no keys, no quota, no envelopes, nothing to enroll — it
works with the server down and with no federation at all. The pack is its name,
its role, its model, its capabilities, the note folders it may look at, its
skills folder and its avatar.

- **It shows up as a contact.** The contacts list is a fusion — the server's
  contacts plus your local children, marked 🧒, with no presence dot and no
  verified badge, because there is no server for them to be on. With no network
  the Contacts tab still lists them.
- **You teach it by talking.** «give my child MarketingManager the sales-notes
  folder to search, sales-skill as its skills folder, and reinforce its role as
  an expert» → the model calls `child_teach` with named fields and **answers
  with the diff**. `role_append` adds to its role (the normal way to reinforce
  it); `role` replaces it, and only when you ask for a rewrite. Lists come in
  two flavours: `add_notes_folders` / `add_projects` / `add_capabilities` add,
  the plain names replace. There is no free-text rewrite of the whole pack.
- **You give it work like any other node**: `fed_ask_agent`, a plan's
  `target: "child:<name>"`, or a CRON job. All three roads resolve in the SAME
  place, and a local child has no presence gate — a cron aimed at a remote peer
  fires only when that peer is online; one aimed at a local child always fires.
- **It can think and it can split work — with one line between the two cases.**
  The intent list is in EVERY profile (thinking is not a capability: it calls
  nothing and it is what you watch live). Orchestrating is not: a LOCAL child
  never does it, because its plan would fan out inside yours, which is
  recursion. A NODE wearing the pack does, on any profile — its plan runs on
  its own machine, so specialising a node does not take that away. And a pack that declares `projects` gets the task
  tools even on a narrow profile: declaring the scope IS asking for the
  capability. Creating or deleting a project never comes with it.
- **Its scope is a real boundary**, not a line in its prompt. Two lists: the
  note folders (the note tools refuse outside them, reads *and* writes) and the
  **task projects** — it sees the pending tasks of those, does them and updates
  them, and the plate it reads is filtered to them. Every refusal names what it
  CAN reach, because a sub-agent told «not allowed» with no list retries until
  its iterations run out. Its memory, though, is the **global** one: facts and
  lessons are not sliced per child, so every child draws on everything you have taught HOPLITA.
- **The planner knows what each one is FOR.** Children are offered to it in a
  block of their own, each with its role and its scope — a pool model carries
  its `profile` for the same reason. Given a task with a security half and a
  poetry half, it aims the first at a security child and keeps the other local.
- **Its whole pack is editable on screen** — right-click it in Contacts → «Edit
  its pack…»: the role as a paragraph, the capabilities as checkboxes, and the
  scope as checkboxes over the folders that really exist (typed free-hand, a
  scope is one typo away from silently matching nothing). Talking to it still
  works and still APPENDS; the screen shows you the whole thing, so what you
  save is what it becomes.
- **Your family comes with you.** A pack rides in the device snapshot, so it
  appears on your other machines and works there with no extra setup.
- **Emancipating one is ONE FIELD**: «where it runs». Empty = here, as a
  sub-agent. A federated child's handle = there, on that node — the pack is
  pushed to it, sealed, and the node wears it: its role and its tool
  profile; it answers with the node's own model. `--spawn` still creates a **generic** node (a box is not born
  knowing); specialising it is writing its role. Saving again re-pushes, which
  is what overwriting means, and picking «here» again brings it home. There is
  only ever one copy of the pack.
  A node accepts a pack from **its owner and nobody else** — that envelope
  rewrites who the agent is, and from a contact it would be prompt injection.
- **Careful with what changes when it moves out**: a local child reads your
  vault directly and its scope is a *filter* — nothing is copied, nothing
  leaves. A node is another machine: giving it your notes means **sharing** them
  (`fed_share_folder`), so a copy travels and unsharing does not un-copy. And a
  folder you have marked as skills **arrives as skills**: your own child
  applies the mark by itself, a friend is only offered it (their context budget
  is theirs).

Worth knowing before you build three: turns to a remote peer serialise per peer,
but local children are sub-agents — three tasks to three children are three
turns at once, competing for the same GPU.
