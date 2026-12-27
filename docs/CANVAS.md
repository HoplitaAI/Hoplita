# The canvas

The canvas is where the agent draws: a page, a chart, a table, a picture, a
Word file to look at. You can point at it with a pencil, and the agent knows
what you mean.

- [A canvas for each tab](#a-canvas-for-each-tab)
- [Point at it: ✎ Mark](#point-at-it--mark)
- [A child's canvas is yours too](#a-childs-canvas-is-yours-too)
- [The agent sees what it drew](#the-canvas-is-not-a-one-way-mirror)
- [Pictures](#pictures--made-by-a-picture-server-shown-on-the-canvas)
- [Word, Excel and PowerPoint](#word-excel-and-powerpoint--read-edit-shown-on-the-canvas)

## A canvas for each tab

Work in one tab never takes the screen from you. Every chat tab has a canvas
of its own: a curtain that slides over its transcript from the right edge (**Canvas**
on the federation line shows or hides it; drag its left edge for its width, which is
kept) and holds the page its turns drew, with whatever the model built in it
by `canvas_eval` still running when you come back. The curtain covers and takes
no width: the transcript is never laid out again for it, however long the
conversation, so it opens and closes in a frame; the machine (**Machine**) is a curtain
too, at the edge, with the canvas left of it. ⤢ on the canvas's bar puts it
over the whole page, as a tab of the window, with its page as it stands; ⤡
slides it back at the width it had. It comes up only for a canvas you open, or for what the tab you are in draws while
nothing is half-typed in its box; anything else (another tab drawing, a
remote session's canvas) leaves you where you are and marks that tab with ▣
until its canvas is on screen. Closing a tab drops its canvas. All the tabs'
pages live in one renderer process of the embedded Chromium, so a tab that
painted costs a few megabytes and switching between them is immediate. A
task finishing in another tab does not move your view either.

## Point at it: ✎ Mark

<p align="center">
  <img src="media/canvas-mark.png" alt="A small shop page on the canvas with two things rounded by hand and numbered, and in the box: 1 in blue, and it says Sold out. 2 bigger." width="860">
</p>

Saying *which* button is harder than pointing at it. Press **✎ Mark** on the
canvas bar and round what you mean with the mouse:

1. Round one thing, or several, up to nine. Scroll and go on: each mark stays
   with what it rounds.
2. Write what you want, using the numbers: «1 in blue, and it says Sold out.
   2 bigger».
3. Send. The marks go with the message and the page is clean again.

The **right button** takes the last mark back; **✎ Mark** again takes them all.

The model gets a picture with your numbered marks and, in words, what is under
each one: `button "Order" ← "Wide bowl"`. So a model that sees no pictures
still knows what you pointed at.

## A child's canvas is yours too

What a child on another machine draws appears on your canvas, in its tab, with
its pictures. If you are not there it waits: **▣** marks the tab until you have
seen it. You can mark on it like on your own, and send the child a picture:
paste it or attach it. The details are in
[FEDERATION.md, 7b](FEDERATION.md#7b-a-federated-child-a-headless-node-on-another-machine).

## The canvas is not a one-way mirror

`render_html` hands back what the page said: its JavaScript errors come back in
the tool result (`js_errors`), in the same round trip. A model that cannot see
whether its page threw on line one can only write effects that cannot be wrong.
Two more tools reach into the LIVE page:
`canvas_eval` runs JS in it (build the base once, then grow it, fix it, and ASK
it where things are) and `canvas_see` takes a screenshot the model can actually
look at, so it can judge what numbers cannot — composition, overlap, whether
the scene reads as intended (it needs a vision-capable chat model).

## Pictures — made by a picture server, shown on the canvas

Ask for a picture ("make me a picture of…", or attach one and ask to change it) and the agent calls `generate_image` / `edit_image` against the server in `[IMAGE]`: any endpoint that speaks the OpenAI Images API — OpenAI, xAI, LocalAI, or stable-diffusion.cpp's own server with a local model such as Qwen-Image. `base_url` is the server **up to `/v1`** (`http://host:port/v1`); the tools add `/images/generations` and `/images/edits` themselves.

- The picture is saved under `<HOPLITA_HOME>/media` and lands **on the canvas** as a figure; several pictures of one turn stand side by side. The chat gets one line naming the file, and a picture the model writes into its answer becomes a link that paints it on the canvas — the transcript never carries bitmaps.
- The canvas loads the file from disk by URL (no size limit, nothing embedded), and the kept canvas refers to the file.
- **Save as…** on the canvas bar copies the pictures to a file (one) or a folder (several), or saves the page as HTML when there are none. **💾 Save** keeps the canvas as a snapshot inside HOPLITA.
- The model gets the path, never the bytes; `see_image(path)` lets it look at a picture when it must judge it, and `render_html` composes around it.
- Video generation is out of scope.

## Word, Excel and PowerPoint — read, edit, shown on the canvas

`office_info` reads `.docx`, `.xlsx` and `.pptx` (and their macro twins `.docm`, `.xlsm`, `.pptm`): a document's paragraphs with their style and its tables, a workbook's sheets with values **and** formulas, a deck's slides with every shape and the speaker notes. `find` says where a text lives. With `view=true` the whole file is painted on the canvas as one page: the content is faithful, the layout approximate.

`office` edits with a **pipeline of steps** applied in order (replace keeping the format, paragraphs, tables, cells, formulas, rows and columns, sheets, slides, notes) and writes the result to `output`, or over the source to edit in place.

- **Nothing half-written.** The result is built in a temporary file next to the output; a step that fails writes nothing.
- **Nothing silently lost.** Every write measures what the library cannot carry (the source opened and saved with no step, its parts counted by kind). If something would be dropped it is named, and the source is not overwritten without `accept_loss`.
- **A backup.** Overwriting a file keeps the previous one in `<HOPLITA_HOME>/office-backups`.
- **Formulas.** Moving rows or columns, or renaming a sheet, does not rewrite the formulas that point at them, and the result says so. A formula written here gets its value when the file is opened in Excel or LibreOffice.
- **Formats refused by name.** Legacy `.doc`, `.xls`, `.ppt` and OpenDocument files are refused with a hint to convert them; a password-protected or damaged file is reported as such.
- **Attachments and folders.** An office file attached in the chat, or found by `read_folder`, is read as its text.

The three libraries are plain `pip` packages with prebuilt wheels for Linux, Windows and macOS (Apple Silicon and Intel): no compiler and no LibreOffice. On Windows, a file open in Word or Excel is locked: `office` reports that it could not write and the original stays untouched.
