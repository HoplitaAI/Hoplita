# Hands on the desktop

The model can use what is on your screen, the way you would. Another door to
the same thing is the bar that [asks from any program](WINDOW.md#ask-from-any-program).

<p align="center">
  <img src="media/hands.png" alt="A game in which the model has moved a slider and pressed Confirm; in the corner, a small pill with the hoplite's green eyes, the words Pressing Confirm, and Stop" width="860">
  <br><sub>A made-up game on a Mac. The model moved the wage limit and pressed Confirm; in the corner, the eyes, what they are doing, and <b>Stop</b>.</sub>
</p>

## Desktop hands — the model on your screen, and two eyes to stop it

Ask for something that happens on your screen, and it is done there: *cancel my subscription* (it finds the browser, on whatever virtual desktop it is, the tab where you are already signed in, and goes through the site), *how do I sign this player in the game I have open?* (it looks, meets the wage limit, finds the menu where it is raised, and completes the signing), *watch this video with me: is the trick real?* (it presses play, takes captures as it goes, and looks closely at the ones that matter). Full list of `hands_*` tools: [TOOLS.md](TOOLS.md), section *Desktop hands*.

- **It reads what describes itself, and looks at what does not.** Applications and pages tell what they show through the accessibility layer (AT-SPI on Linux, UI Automation on Windows, the AX API on macOS), and are pressed and filled in through it, without moving your pointer. A game, a video or a remote screen says nothing: its picture is read on this machine, and each text in it can be pressed. So even a model without vision can play it; one with vision sees the picture too.
- **Every action answers with what came of it**: what is on the screen once it stops changing, and `verified: true/false` (or `null` when nothing could measure it). The model never has to ask what happened.
- **Coordinates are read in what the model saw.** A capture is shrunk to `[HANDS] screenshot_max_width` and may be cropped; a point or a region read in the last image is taken back to the screen for it.

What happens on screen while the hands work:

- **HOPLITA steps aside.** On the first hands tool of a turn the window retires to the tray and never raises itself, activates itself or opens a modal dialog until the turn ends (alerts wait). The model never sees the app's own windows.
- **The eyes stay.** A small pill in a corner, always on top, draggable: the hoplite's eyes, what it is doing in plain words, and **Stop**. The eyes are red while it thinks and green while it acts. One click anywhere on it stops everything, no confirmation. Right button: pause, resume, bring HOPLITA back. If it is where the hands have to press, it hops to another corner.
- **It gives you the wheel.** A password, a code sent to your phone, a captcha: the eyes turn amber, the pill says what you have to do, and nothing moves until you press **Done**. It never asks for a password to type it itself.
- **One turn holds the hands** per machine; a second turn asking for them is told who has them.
- **Your screen does not leave silently.** Everything these tools return is your screen, and it goes to the turn's model. A model on this machine or your local network gets it; one out on the internet only if you allow it — a dialog once per turn (`[HANDS] remote_model = ask`), always (`allow`) or never (`deny`). Unattended turns are refused.

`python install.py --desktop` (also inside `--all`, and on an existing install with `--update --desktop`) installs what reads pictures and, on Windows and X displays, the pointer library, and ends by printing what the hands actually have. On a Wayland session the screen, the pointer and the keyboard come from the desktop's own portal: the system asks you **once**, in its own dialog, and that permission is kept. It needs packages of your distribution: `--system-libs` (the installer's one flag that asks for sudo) installs them, otherwise the exact command is printed. On macOS, Accessibility and Screen Recording are granted per application. `hands_status` tells at any time what there is and what is missing. Linux is the primary platform; a browser started before the hands were first used may describe only its frame until it is restarted (its pages are read off the picture meanwhile). Windows is written against its binding's documented surface: treat it as experimental.

A child of yours on another machine can have hands on that machine's screen too:
[FEDERATION.md, 7b](FEDERATION.md#7b-a-federated-child-a-headless-node-on-another-machine).
