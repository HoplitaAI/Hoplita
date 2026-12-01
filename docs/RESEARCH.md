<h1 align="center">🧪 Research</h1>

<p align="center">
  <b>Say what you want better. A model tries one change at a time, your evaluator measures it,<br>
  and only what is better stays. You come back to a branch.</b>
</p>

<p align="center">
  <img src="media/research-run.gif" alt="The Research tab while a model makes a small C inference engine faster: the live line, the measure and the curve climbing" width="900">
  <br><sub>A real run, sped up: a local model makes a small inference engine in C faster. Every point of the curve is one attempt.</sub>
</p>

---

## What it does

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="media/research-loop-dark.svg">
    <img src="media/research-loop-light.svg" alt="The loop: a model proposes one change, your evaluator measures it, it is kept only if it is better by your margin, and the next idea builds on the better one" width="900">
  </picture>
</p>

You point it at a git repository, say what better means, and press **Go**. It
keeps going for as long as you let it: minutes, a night, a weekend. Your
repository is never touched while it works; **Bring to my repo** gives you the
best version as a branch, `ar/<challenge>-v<version>`, to merge or not.

## Three runs, real numbers

Each of these is a test in the repository that runs end to end with a real
model on an invented project.

<table>
<tr>
<td width="33%" valign="top">
<h3>⚡ Faster, same output</h3>
<p>A small inference engine in C, slow on purpose.</p>
<p><strong>41 → 2,638 tokens/s</strong><br>
over sixty times faster, every token it generates unchanged.</p>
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
<h3>🏠 Something of mine</h3>
<p>On this machine, with your models, for you alone. Nothing leaves it: no server,
no account. The evaluator may run right here, in a folder of its own, or in a
container.</p>
</td>
<td width="50%" valign="top">
<h3>🌐 With the network</h3>
<p>A challenge for the federation. Every machine that joins runs the loop on its
own hardware; a win travels as a signed proposal, other machines reproduce it
and vote, and with enough votes it becomes everyone's next best version. Only
ever up.</p>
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
2. Pick the door and the project's folder, and say what you want better as you
   would to a person. The model reads the project, asks what is unclear and
   designs the challenge with its evaluator.
3. **Try the evaluator**: it says the starting value and warns when the measure
   cannot tell better from noise.
4. **Start**, and come back later. **Bring to my repo** when you like what you see.

More: the [Research tab in the guide](GUIDE.md#-distributed-autoresearch--improve-a-project-together-measured) ·
[the mechanism and the card's fields](TOOLS.md) · [the HTTP endpoints](API.md)
