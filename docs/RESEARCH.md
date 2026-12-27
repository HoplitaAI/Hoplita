<h1 align="center">🧪 Distributed Research</h1>

<p align="center">
  <b>Many machines improve one project together. Each runs the loop on its own hardware with its own models;<br>
  a win travels signed, other machines reproduce it and vote, and only then it becomes everyone's next best version.</b>
</p>

<p align="center">
  <img src="media/research-run.gif" alt="The Research tab while a model makes a small C inference engine faster: the live line, the measure and the curve climbing" width="900">
  <br><sub>A real run on one machine, sped up: a local model makes a small inference engine in C faster. Every point of the curve is one attempt.</sub>
</p>

---

## Many machines, one project

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="media/research-network-dark.svg">
    <img src="media/research-network-light.svg" alt="The network: many machines run the loop, a win travels as a signed patch with its raw samples, three other nodes reproduce it and vote, and with two votes it becomes everyone's best version, on which every machine builds" width="900">
  </picture>
</p>

A **challenge with the network** is a public project: a git repository at a
pinned commit, the files a change may touch, an evaluator (a container image
pinned by digest) and the machine it asks for. Its owner signs it; every node
checks that signature on its own machine before joining.

- **Every machine brings its own.** Each node that joins runs the loop on its
  own hardware, with the models of its own pool. Ten machines are ten lines of
  ideas measured at once, on the platform the challenge asks for.
- **A win travels signed.** A change that beats the current best version leaves
  as a **proposal**: one patch, signed by its node, with the raw samples of both
  sides. One rule decides for every machine, so a number measured on one can be
  compared with another's.
- **Others reproduce it before it counts.** The server gives each proposal to a
  few nodes working on the challenge right now (3 by default, never its author).
  Between their own attempts they measure it on their machines and send a signed
  vote; one that does not answer in time, or cannot run the evaluator, is
  replaced. A proposal costs three reproductions, not one per member.
- **Only ever up.** With enough votes (2 by default) it becomes the next best
  version, announced to everyone. Each node checks it whole before applying it
  (the author's signature, the votes signed by other nodes, their samples
  passing the rule here) and carries its own line on top.
- **No judge machine.** Nobody's hardware is the reference and the server
  measures nothing: it relays and counts. Trust comes from reproduction.
- **What travels, and what does not.** Challenges, proposals and best versions
  are public projects on the federation server. Until a proposal becomes the best
  version only its author and the nodes given it can read it. What failed is not
  shared. Your notes, projects and sessions never leave: the model reads and
  edits inside the challenge's tree only, and the evaluator runs in its
  container with no network unless the challenge declares it.
- **The owner decides who joins**: open, or approval of each node, with allow
  and deny lists, and closes the challenge when it is done.

Tested end to end with three real nodes against a real federation server,
a patch tampered with on the server among them: it was refused.

**First, an identity on a federation server.** Challenges, proposals and votes
travel through a federation server, so to publish, explore or join one your
HOPLITA needs a federated identity: on `hoplita.net` or on a server of your
own, created from the chat. [Federation, step by step →](FEDERATION.md#1-choose-a-federation-server)
A challenge of your own, on this machine alone, needs none.

## The loop, on every machine

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="media/research-loop-dark.svg">
    <img src="media/research-loop-light.svg" alt="The loop: a model proposes one change, your evaluator measures it, it is kept only if it is better by your margin, and the next idea builds on the better one" width="900">
  </picture>
</p>

Every machine of a challenge runs the same loop, and so does yours alone: point
it at a git repository, say what better means, and press **Go**. It keeps going
for as long as you let it: minutes, a night, a weekend. Your repository is never
touched while it works; **Bring to my repo** gives you the best version as a
branch, `ar/<challenge>-v<version>`, to merge or not.

## Your GPU, wherever it is

The machine with the hardware does not have to be the one you sit at. Set it up
once as a **child** of yours, a HOPLITA of yours with no window, and pick it in
**Runs on** at the top of the tab: its challenges, its models, its evaluator and
its GPU (NVIDIA's in a container, or Apple silicon's run directly) do the work,
and you start, watch and stop it from your own window. Each request travels
sealed through the federation, and a child answers its owner's research and
nothing else. On the machine with the GPU itself, a child in a container is
one screen away: **Contacts → Emancipated child**, tick **Give it this
machine's GPU** and **Start here, in a container**. In that container it
measures challenges of its own; for a challenge with the network, whose
evaluator runs in a container of its own, install the child directly on the
machine. A child hangs from your
federated identity: set that up first, then the child ([how](FEDERATION.md#7b-a-federated-child-a-headless-node-on-another-machine)).

## Three runs on one machine, real numbers

What a single machine does alone, before any network joins in. Each of these is
a test in the repository that runs end to end with a real model on an invented
project.

<table>
<tr>
<td width="33%" valign="top">
<h3>⚡ Faster, same output</h3>
<p>A small inference engine in C, slow on purpose.</p>
<p><strong>26.7 → 774 tokens/s</strong><br>
twenty-nine times faster in two kept changes, every token it generates unchanged.</p>
<p>Measured one version at a time; a change that alters a single token is refused
however fast it is.</p>
</td>
<td width="33%" valign="top">
<h3>🎯 More cases right</h3>
<p>A converter to Roman numerals with mistakes, described in one sentence.</p>
<p><strong>21.4% → 100% right</strong></p>
<p>The model read the project, designed the challenge and its evaluator in a
conversation, then fixed it attempt by attempt.</p>
</td>
<td width="33%" valign="top">
<h3>✍️ Better, judged in words</h3>
<p>A command-line tool with terse error messages.</p>
<p><strong>0.08 → 0.89</strong><br>
scored by a model against criteria written in plain words.</p>
<p>Each case judged twice, the order turned around, so a judge that prefers a
place cancels out.</p>
</td>
</tr>
</table>

## The tab

<p align="center">
  <img src="media/research-challenge.png" alt="One challenge: the measure from where it started to the best kept change, its curve, what got better in the model's words, and Ask about it" width="900">
  <br><sub><b>One challenge.</b> Where it started, where it is, every attempt on the curve, what got better in the words of the model that did it, and a conversation that knows all of it.</sub>
</p>

<p align="center">
  <img src="media/research-attempt.png" alt="An attempt opened whole: what the model said, why it stayed, the value against the one before, the samples of both sides and the conditions" width="900">
  <br><sub><b>Look inside.</b> Every attempt whole: what the model said, why it stayed or not, both sides' samples, the conditions, its diff, its tools and thoughts.</sub>
</p>

## What can be improved

Anything a command can score.

| | You want | Better is |
|---|---|---|
| 💬 | A prompt or a tool description | more cases answered right on your bench |
| 🏎️ | A function, a build, an engine | less time, or more per second, with the same output |
| 📦 | A bundle, an image, a binary | fewer bytes, with the tests still passing |
| 🔎 | A retrieval step | the right passage found more often |
| ✍️ | Messages, docs, answers | a model's score against your criteria in words |

## How better is told

<table>
<tr>
<td width="33%" valign="top">
<p><strong>📏 Measured</strong><br>
Your evaluator prints a number. Both versions are measured, the rule asks for
more than noise (rounds, paired samples, a 95% interval) and a minimum gain you
set.</p>
</td>
<td width="33%" valign="top">
<p><strong>⚖️ Judged</strong><br>
The evaluator writes what each version did case by case; a model you choose
scores both sides against your criteria, as the measure or as a condition beside
a number.</p>
</td>
<td width="33%" valign="top">
<p><strong>🔁 One side per run</strong><br>
For measures that take minutes. The version to beat is measured once and kept;
each change runs alone, stops at the first run that already loses, and a win is
measured again turn and turn about. Builds stay between runs.</p>
</td>
</tr>
</table>

## Two doors

<table>
<tr>
<td width="50%" valign="top">
<h3>🌐 With the network</h3>
<p>A challenge for the federation. Every machine that joins runs the loop on its
own hardware; a win travels as a signed proposal, other machines reproduce it
and vote, and with enough votes it becomes everyone's next best version. Only
ever up. Find challenges to join in <b>Explore the network</b>.</p>
<p>Needs a federated identity first: <a href="FEDERATION.md#1-choose-a-federation-server">Federation, step by step</a>.</p>
</td>
<td width="50%" valign="top">
<h3>🏠 Something of mine</h3>
<p>On this machine, with your models, for you alone. Nothing leaves it: no server,
no account. The evaluator may run right here, in a folder of its own, or in a
container.</p>
</td>
</tr>
</table>

## Honest by construction

- **The measure cannot be gamed by the change.** The evaluator travels inside
  the challenge; the model may only touch the paths you allow, and reads and
  edits inside the project only. It runs no command on your machine.
- **Noise is not a win.** Several rounds, paired samples, an interval, and a
  minimum gain. A machine that warmed up or slowed down decides nothing.
- **Same output, checked.** A faster version must produce what the original
  produces, within your tolerance, compared with the original itself, so a
  line of small changes cannot drift away.
- **Every attempt is kept whole**, kept or not: the diff, the samples, the
  evaluator's output, what the model said, used and thought.
- **Stop means stop**, during a run or between two.

## Start

1. Open the **🧪 Research** tab and press **New challenge**.
2. Pick the door (with the network, or yours alone) and the project's folder, and say what you want better as you
   would to a person. The model reads the project, asks what is unclear and
   designs the challenge with its evaluator.
3. **Try the evaluator**: it says the starting value and warns when the measure
   cannot tell better from noise.
4. **Start**, and come back later. **Bring to my repo** when you like what you see.

To join someone else's, with your federated identity set up: **Explore the network**, read the challenge (its owner's
signature checked here, what runs on your machine in the owner's words), and
**Join**.

More: [in full detail](#in-full-detail), below ·
[the mechanism and the card's fields](TOOLS.md) · [the HTTP endpoints](API.md)

## In full detail

A **research card** says what to improve and how it is measured: a git repository at a pinned commit, the paths a change may touch, and an evaluator, a container image pinned by digest with a command that times or scores the project. Every node that joins runs a loop on its own machine: a model proposes a change inside the card's tree, the evaluator measures it against the last kept one, and the change is kept or thrown away. A kept change that also beats the current standard leaves as a **claim**, signed by your node. The server gives it to a few other nodes working on the card right now (3 by default, never its author); they reproduce it on their machines and vote, and with enough votes (2 by default) it becomes the next **standard**, which every node verifies before applying. Standards only go up; what failed is not shared. The full mechanism is in [TOOLS.md](TOOLS.md#-distributed-autoresearch).

The **Research** tab calls a card a **challenge**, a standard its **best version** and a claim a **proposal**. It is built in layers, each a step deeper:

- **The way in.** With no challenge yet, the tab draws what one does (a model proposes a change, it is measured or judged, it stays only if it is better, and round again from the best version) and offers two doors: **Something of mine** (on this machine, with your models, for you alone) and **With the network** (other machines of the federation propose and check; open when your node is in the federation), and a few examples to start from.
- **My challenges.** Each challenge is a story in the list: which door, what it improves, what it is doing now (trying idea 12, measuring; paused after 40 attempts and 3 improvements), how much better it is than at the start and its line. Choosing one shows **the measure**: where it started, where the best kept change has it now and the gain between them, beside a **curve** of every attempt; how better is told (measured, or judged by a model with your criteria, quoted); **What got better**, one line per change that stayed, in the words of the model that made it; and **Ask about it**: a conversation with the model chosen beside the loop, which has the challenge, its best versions and its attempts in front of it (why it got stuck, what it tried). **Go** starts its loop with that model and **Stop** stops it; while it runs, a line says what it does now. **Bring to my repo** and **New version** sit below. **Look inside** opens the rest for whoever wants it: every attempt whole (clicking a point of the curve opens it too) with its diff, both sides' samples or the judge's scores case by case, the evaluator's output and what the model said, used and thought; the best versions with who verified them; and, for a shared challenge, this node's proposals, **Verify now**, **Read the network**, and on one of yours who asks to join (**Let in**, **Keep out**) and **Close the challenge**.
- **Explore the network.** The challenges the federation server lets you see: public ones, your contacts' and your own. Choosing one reads it whole, its owner's signature verified on your machine: what runs on your machine in the owner's words, the image, the command, the network the evaluator gets (none by default), the paths a change may touch and the machine it asks for. **Join**, or **Ask to join** when the owner approves each node.
- **New challenge** is a conversation. Pick the door, the project's folder (a git repository on this machine) and the model you talk to, and say what you want improved as you would to a person. The model reads the project (it may only read, and only inside that folder), asks when something is unclear, and designs the challenge: the objective, how better is told (a number the evaluator measures, a model judging by criteria in your words, or both), the files a change may touch and the evaluator, a script that travels inside the challenge so no attempt can change how it is measured. **Your challenge** shows it beside the conversation in plain lines; ask for a change and it comes back whole. **Try the evaluator** runs it once on the project as it is, measuring the same tree on both sides: it says the starting value and how long it took, and warns when the measure starts at zero, when a condition already fails, or when the rule's margin for this measure is wider than the minimum gain; the try goes into the conversation, so a failed one can simply be asked to be fixed. **Start** keeps the challenge and starts its loop. **All the fields** opens the whole form, grouped (the challenge, the measure, the project, the evaluator, the judge, the machine, the federation); a challenge cannot change once kept: a change is a new version. Refused ones list each reason. The model lists say each alias with the model it serves.

**Better, judged in words.** Some improvements are a number (a size, a time, a share of tests passed); others are a matter of reading: clearer error messages, more helpful answers, code that is easier to follow. A challenge may carry a **judge**: criteria in words and the model that judges. The evaluator then writes, besides its result, what each version did case by case (`evidence.json`), and the judge reads both sides of every case side by side and scores each from 0 to 1; each case is judged twice with the order turned around, so a judge that favours the first or the second place cancels out. The judge's scores run from 0 to 1, so a gain is counted on that range and a version judged worthless today can still be improved on. They can be the challenge's measure, compared case by case, or a condition next to a measured number: the number must improve and the judge must not find the result worse. Every kept attempt keeps the judge's scores and its line for each case. The same judge is at `POST /ar/judge` for anything that needs attempts at one goal scored against criteria in words, a trainer's reward among them.

**Faster, answering the same.** Some measures take minutes: a build, an engine run on fixed prompts. A challenge may measure one version per run: the evaluator reports its speed (or size) and what it produced, and a change that alters what it produces, beyond a tolerance from the original, is refused however fast it is. The version to beat is measured once and kept; each change runs alone, stops at the first run that already loses, and a win is measured again turn and turn about with the version it beats, so a machine that warmed up or slowed down decides nothing. Builds stay between runs, so a change rebuilds only what it touches.

**Only you, on your own repositories.** A card published as **Only me, on this machine** is yours alone: it never goes to the server, needs no federation identity, nobody joins or verifies it, and a change that wins twice (against the last kept one, then fresh against the standard) becomes the next standard on your machine. Its evaluator may run **on this machine**, with no container: the command runs in a directory of its own holding copies of the standard's and the candidate's trees, so whatever it builds stays out of your repository, and it gets only a few plain variables of your environment (paths, home, language), not the rest. **Bring to my repo** puts the current standard in your repository as a branch, `ar/<card>-v<version>`, for you to merge or not; your own branches and files are never touched. Any improvement that a command can score fits: a prompt, a tool description, a function's speed, a retrieval step.

**Measured with a model.** When what you improve is judged by calling a model, the card names it under **Measures with** and your node lends that model from your pool: its address, its name and its key reach the evaluator as `OPENAI_BASE_URL`, `OPENAI_API_KEY` and `AR_MODEL`, never in the card and never on a command line. A node without a model by that name cannot run the card, as with a platform it does not meet. In a container the evaluator needs the network open to reach it; a model on your machine's loopback is reached there too. Each attempt runs the bench on both trees, so a paid model is paid twice per attempt.

**A GPU.** **Needs a GPU** makes a machine without one unable to run the card. In a container that is NVIDIA's (`nvidia-smi`), given to it as `--device nvidia.com/gpu=all` on podman or `--gpus all` on docker, which needs the NVIDIA container toolkit on the machine (on podman, its CDI description: `nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`, again after a driver update); with the evaluator **on this machine** Apple silicon's GPU counts too, used directly by the command.

**On a child's machine.** **Runs on**, at the top of the tab, picks where the research it shows runs: this machine, or a child of yours (a headless HOPLITA of yours on another machine, see [FEDERATION.md, 7b](FEDERATION.md#7b-a-federated-child-a-headless-node-on-another-machine)). On a child, everything the tab does happens there: its challenges, the models of its pool, the project's folder (a path on that machine, typed), its evaluator on its hardware, and **Bring to my repo** makes the branch in its repository. So a machine with a GPU, set up once as your child, runs challenges you start and watch from your own window. A child in a container on that machine gets its NVIDIA GPU when **Give it this machine's GPU** is ticked on the screen that creates it (FEDERATION.md 7c). Inside that container there is no docker or podman, so what it measures there is a challenge of its own (solo) with the `host` runner, which sees the GPU; a challenge with the network, whose evaluator runs in a container, needs the child installed directly on the machine (7b) instead. Each request travels sealed through the federation, and the child serves its owner's research and nothing else.

**What leaves your machine.** Cards, joins, claims (with their patches) and standards are on the federation server in clear: a card is a public project, and the server's operator sees every card and can take one off the listing. Until a claim becomes a standard only its author and the nodes given it can read it. Your notes, projects and sessions never go: the turn that proposes a change reads and edits inside the card's tree only, and runs no command on your machine; building and measuring are the evaluator's, inside its container (or on this machine, for a solo card set so). A card whose evaluator runs in a container needs docker or podman on the machine.
