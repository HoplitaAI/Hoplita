# HOPLITA — Federation, step by step

Federation is optional. Without it HOPLITA works fully on one machine. With it
you get an identity on a federation server, and with that identity you can:

- keep your own machines in sync,
- add contacts and share note folders, task projects, appointments, skills and
  code repositories with them,
- ask a contact's agent to do a task on their machine,
- run headless agents of your own (children) on other machines.

The server is a relay: what you sync or share is sealed end to end with your
keys, and the server only stores and forwards blobs it cannot read. What happens
behind the steps is at the end ([How it works](#9-how-it-works)). A child can
also run on this machine, with no server at all
([Local children](TEAM.md#children-local-packs-and-remote-nodes)); the Code
tab's page to share a repository is [Co-work](CODE.md#the-co-work-page--sharing-a-repo-and-leaving).

**How to read the steps.** «Chat:» means you type the request in a chat tab and
the agent calls the tool named in brackets. The same request works from the
CLI, because the CLI talks to the same agent: `hoplita-cli "<the request>"`.
The CLI binary lives at `cli/dist/hoplita-cli` inside the install folder
(`install.py --cli` builds it); run it from there or put it on your `PATH`.
Every tool is described in [TOOLS.md](TOOLS.md).

---

## 1. Choose a federation server

You have two options:

- **The public server**, `https://hoplita.net`.
- **Your own server.** The federation server is a separate project:
  `github.com/HoplitaAI/Hoplita-server`. Its repository explains how to deploy
  it. A development instance listens on port 8600 (`http://localhost:8600`, or
  that machine's LAN address).

There is no config key for the server. You give the server URL once, when you
register (step 2). It is then stored inside your identity, and every later call
goes to it. All your contacts must be on the same server. To move to a
different server, leave the federation and register again on the new one
(step 2, *Leave the federation*).

On the server side:

- A server can be invite-only (it then asks for an invitation code) or open.
- A server mails the verification PIN when it has mail configured.
- A development server can return the PIN in the registration reply instead.

## 2. Create your identity

There is no registration form in the GUI. You register from the chat. The
**Contacts** tab says so until you do: *No federated identity. Register from
the chat…*

1. Install HOPLITA and start the MCP and the GUI, or the CLI
   ([Installing](INSTALL.md), [Starting it](INSTALL.md#starting-it)).
2. Register. Chat: «register me in the federation as `alice`, email
   `alice@example.com`, server `https://hoplita.net`, invitation code
   `ABC123`» (`fed_register`). Leave the code out if the server is open.
   - Your handle is a plain lowercase name, for example `alice`. Typed with capitals, it is used in lower case: that is the one name the server and your contacts know.
   - Two key pairs are generated on this machine. Only the public keys go to
     the server.
   - There is no password: you log in by proving you hold the private key.
3. Check the inbox of the email you gave. You get a 6-digit PIN, valid for 15
   minutes. If the reply says the server could **not** send the email, ask the
   server's operator for the PIN. Do not register again: the handle is
   already yours.
4. Verify. Chat: «verify my federation account with PIN 123456»
   (`fed_verify`).
5. Log in. Chat: «log me in to the federation» (`fed_login`). After that the
   session renews itself with your key whenever it expires.
6. Open the **Contacts** tab. The header shows your handle, *🟢 session
   active*, your fingerprint and the server URL.

### Where the identity lives, and what protects it

- The identity is one file, `fed_identity.json.encrypted`, in the HOPLITA data
  folder (the install folder, or `HOPLITA_HOME`). It holds:
  - your private keys: a Curve25519 key that seals content and an Ed25519 key
    that signs your contacts and shares,
  - your handle, the server URL and your session token,
  - the keys you have pinned for your contacts.
- The file is encrypted with the vault master password, the one the MCP asks
  for when it starts.
- Without that password the file is useless. Without the file you cannot be
  that handle. Back it up.
- The rest of the vault (`hoplita.db`) is a separate database. Your synced data
  travels in the device snapshot (section 3), not in this file.

### Use the same identity on a second machine of yours

1. Install HOPLITA on the second machine.
2. Before its first start, or with its MCP stopped, copy
   `fed_identity.json.encrypted` from the first machine into the second
   machine's data folder.
3. Start the MCP there with **the same master password** as on the first
   machine. The file is sealed with that password: a different one fails to
   open it, and the MCP asks for the password again. On its first start the
   window says the machine is **joining** your identity and asks for your
   other machine's password — it is not a new one to choose.

   If this machine was already started on its own, it has a vault of its own,
   sealed with whatever password you chose then. Either that password is
   already the same as on the first machine, or start it clean:
   `python3 install.py --uninstall --purge` (this deletes what that vault
   held), install again, copy the file, then start.
4. Start the GUI. About 3.5 seconds after launch it pulls your snapshot. Press
   **More → Bring from the server** if you do not want to wait.

Each machine is shown by its hostname. Nothing has to be named: work is routed
to a machine by an id of its own. To show it under another name, ask in the
chat («call this machine home»).

Do not run `fed_register` on the second machine: that would create a second,
different identity.

### Changing the password when the identity is on several machines

The vault password belongs to a machine, not to the identity. Changing it on
one machine (**Configuration → App → Vault**, or `hoplita_passwd.py`) seals
that machine's database and that machine's copy of the identity file under the
new password, and nothing else: your other machines keep opening with theirs.
Syncing does not depend on it either: the snapshot and everything that travels
are sealed with the identity's keys, which are the same on every machine, so
two machines with different passwords keep exchanging notes, tasks and the
rest. The only moment the password matters across machines is step 3 above:
the file you copy opens with the password of the machine it came from. To keep
one password everywhere, change it on each machine; nothing forces you to.

### Leave the federation, or move to another server

**Contacts** → **🚪 Leave**, then confirm. Chat: «leave the federation»
(`fed_leave`).

- Your account is deleted on the server, your children are revoked, and the
  identity file on this machine is cleared.
- The account is the identity, so this affects **all** your machines: their
  copies of the identity file stop working on that server.
- Your notes, projects and calendar stay local. They stop syncing.

If the server does not answer, the dialog offers to clear only the local
identity.

To move to another server, leave, then register again on the new one (step
2). Your contacts must add you again there.

### Your plan

A line over the chat, **☁**, is always there. Without an identity it says
**not federated**. With one it shows who you are and through which server,
your plan's name, and a meter for what the server allows your identity and
how much of it you use: your synced copy, your contacts and your children.
`∞` is no limit. Two more meters join it only when they near their limit: **sent, not collected** (what you sent your contacts,
messages, shares and session turns, that they have not picked up yet) and
**to collect** (what waits on the server for you). Hover over the line for the
whole breakdown. On a narrow window the meters far from their limit are left out
of the line; one near it stays.

A meter, and the line's edge, turn amber when a count reaches 80 % and red
when one is full; at that point the server refuses what does not fit. The
server's operator sets the plan. If the server does not answer, the line says
so. A click on it opens Contacts. From the chat: «what is my quota?»
(`fed_quota`).

## 3. Keep your own machines in sync

Your machines share one identity, and with it one sealed snapshot on the
server: notes, tasks, appointments, crons, credentials, facts, lessons,
experience, sessions, canvases, whiteboards, local children's packs, the
activity log, your **Tools** firewall settings, and the record of what was
deleted, so a deletion made on one machine wins over a stale copy on another.
The snapshot is sealed to your own key. The guide explains how
deletions and long absences are handled ([How it works](#9-how-it-works)).

What does **not** travel:

- note folders marked 🔒 local-only (section 5.7),
- chat tabs set to local-only or incognito logging,
- the identity file itself (you copy it by hand, as above).

When sync happens:

| Moment | What happens | Setting |
|---|---|---|
| MCP start | Pull | `[MCP] sync_on_boot` (`true` in `config.ini.example`; a `config.ini` without the key counts as `false`) |
| GUI start | Pull, about 3.5 seconds after launch | Always |
| While the GUI is open | Pull, then push, every N minutes | `[MCP] sync_every_min` (15; 0 = off) |
| GUI close | Push | Always |
| By hand | **More → Bring from the server** / **Send to the server**, on the line above the chat | — |

Chat or CLI equivalents: «pull my snapshot» (`fed_sync_pull`) and «push my
snapshot» (`fed_sync_push`). «What does my snapshot weigh?»
(`fed_sync_breakdown`) lists its size store by store.

The snapshot is sealed by you, to you. A copy on the server that this identity
did not seal (one left by a HOPLITA from before protocol 3, or one the server
made) is not merged, and the next upload replaces it.

When you press **Bring from the server** or **Send to the server**, the chat tells you what happened:
*⇊ Sync: N item(s) merged*, *⇊ Sync: nothing new on the server.* or
*⇈ Sync: uploaded (vN, M rows).* A push that finds a newer snapshot on the
server pulls and merges first, then pushes again.

**A machine that is not yours.** `sync_on_boot` writes your snapshot into the
local database of whatever machine runs the MCP. Set it to `false` in the
`config.ini` of any machine you do not own, including a headless child running
on somebody else's server.

## 4. Contacts

### Add a contact

1. **Contacts** tab → **+ Add**.
2. Type the contact's handle exactly as they registered it, for example `bob`.
   The handle alone, without `@server`: contacts are looked up on your server.
3. Pick a **Trust:** level:
   - `accept`: their requests to your agent ask you first,
   - `open`: free rein,
   - `analyze`: your agent pre-filters their requests.

   Then press **OK**. Chat: «add bob as a contact» (`fed_add_contact`).
4. The contact appears with *pending* until bob accepts.

### Accept a request

The other side sees your row with *Pending your approval*. To accept, they
right-click the row → **✓ Accept request**. Chat: «accept the contact request
from alice» (`fed_accept_contact`).

Accepting or adding signs the other side's keys with your own key. That
signature is what makes them your contact, on every machine that carries your
identity.

Everything that travels is sealed by its sender for its recipient: notes,
folders, projects, code, appointments, sessions, and your own sync copy,
which you seal for yourself. Inside the seal it says who wrote it, to whom,
what it is, which folder, project or session it is about, when, and a
one-time number. All of it comes in by one door, which takes it only when:

- it opens with the key you signed for its sender (your own key, for your
  own machines);
- what is inside matches what the server says on the outside, and it is
  addressed to you;
- it is not older than its kind allows (a session order, a quarter of an
  hour), and the same one has not been taken before, on this machine or on
  another of yours;
- its sender has the right to it: a member of that very folder or project
  (by its identity, not its name), the contact a session is with, your owner
  for a child's pack.

So the server, which holds every public key, can neither read what you send,
write in anybody's name, replay an old message nor hand you back an old copy
of your own data.

What signing cannot cover on its own is the first contact: the key you sign
is the one the server hands you then. To close that, compare safety codes.
Right-click the contact → **🔐 Verify safety code…** shows twelve groups of
digits made from your key and the one you signed for them. On their own
machine, they right-click YOU in their Contacts and do the same: both of you
get the same number when nobody stands between you. Compare the numbers in person or on a call where you
recognise each other. The same numbers mean nobody stands between you: press
**They match: mark as verified**, and the contact reads *✓ verified* on every
machine of yours (it is signed into your attestation, so the server cannot set
or undo it). Different numbers mean somebody may be in the middle: do not mark
it. A contact whose key changes starts *not verified* again. Marking is yours
alone: no tool lets the agent do it, though it can show you the code
(`fed_safety_code`). A folder or project is not accepted under a name you
already have: it would merge into yours. An older HOPLITA (federation
protocol 3 or earlier) cannot share with this one: both sides need to be
updated.

### Presence

The dot on a contact's avatar shows presence: green is online, grey is
offline. The list refreshes every 5 seconds while the tab is visible, or
press **↻ Refresh**. Presence is shared only between accepted contacts: a
request that has not been accepted shows nothing, either way.

If the tab shows *Your live socket is … — contacts see YOU offline…*, your
own connection is down: everything still works, but others see you offline
(section 8).

### Permissions per contact

Double-click a contact, or right-click it → **⚙ Edit permissions**. The dialog
has one row per resource. Each row is set to **auto-accept**, **review** or
**no**.

| Row | auto-accept | review | no |
|---|---|---|---|
| **Notes** and **Projects** (folder and project offers) | Accepted on their own, when the offer is signed by that contact | The offer waits under **Pending your approval** for you to accept or decline | Same as review: an offer is never declined in the background, so you still decide |
| **Appointments** | Go straight into your calendar | Wait under **Pending** in the TODO tab's calendar | Refused, and the sender is told *you don't have permission* |
| **Remote sessions** | Their agent requests run without asking | You get an approval prompt | Declined |

Appointments are refused until you set their row. When **Remote sessions** is
not set, the contact's trust level decides.

Below the rows, **Tools for their sessions** says what a turn of theirs may
use on your machine. Unticked, it may use everything your firewall allows,
except what reads your memory and the record of your conversations, and what
asks your other agents: that is for you and your own agents, and a contact has
it only if you pick it in the list.
Ticked, only the tools picked in the list under it: their agent is not offered
the rest, and one of the rest asked for by name does not run. Your firewall
still has the last word, and a list never lets their turn start a plan or a
council here, as a child's own list does not. The same list can be set by the model with
`fed_set_permissions` (`resource_type` `sesiones`, `perms` `{"tools": [...]}`,
or `{"tools": null}` to go back to the firewall's set).

The permissions and the trust level are signed by you together with the
contact's keys, and that signature is what HOPLITA reads. The server keeps a
copy for your other machines; a change made there does not change what your
HOPLITA allows, and a contact listed there that you never added or accepted
is treated as a stranger.

### Verify a contact

A contact's keys are learned from the server the first time, and signed by
you at that moment. From then on, a different key from the server is blocked
with *⚠ The public key for 'bob' does NOT match…*. The only moment the server
could lie is that first time.

To rule it out, before you share anything sensitive:

1. Chat: «list my contacts with their fingerprints» (`fed_list_contacts`).
2. Ask the contact for their fingerprint over another channel: in person, by
   phone, or in a message you already trust. Their own fingerprint is in the
   header of their **Contacts** tab.
3. Compare the two fingerprints. If they differ, remove the contact and do not
   share with it.

The `fed_verify` tool is something else: it only verifies your email at
registration.

### Remove a contact

Right-click → **🗑 Remove contact**. Chat: «remove bob from my contacts»
(`fed_remove_contact`).

Removal is bilateral: neither of you can share with or delegate to the other
until you add each other again. Copies already shared stay where they are.

## 5. Sharing

What has already been shared cannot be pulled back from the other side.
Unsharing stops future changes from travelling. It does not delete their copy.

### 5.1 A note folder

1. **NOTES** tab → right-click the folder in the category list → **🔗 Share
   with…** → pick a contact. Only accepted contacts are listed.
2. The chat says *✓ Folder "…" shared with bob*. Chat: «share the folder
   recipes with bob» (`fed_share_folder`).
3. Unless bob set **Notes** to auto-accept for you, bob gets a **Share
   invitation** dialog: *alice wants to share the folder “recipes” with you.
   Accept?* He presses **Accept**.

   If bob presses **Not now**, the dialog comes back at the next start. Bob can
   also accept from the chat: «accept the folder recipes from alice»
   (`fed_accept_folder`).
4. From then on, edits go out on their own a couple of seconds after each
   save.

To see who has the folder, right-click it:

- **The owner** sees **👥 Shared with N**, with each member (✓ accepted,
  ⏳ pending) and **— Remove** to drop one member. **🗑 Delete for everyone**
  deletes the folder for every member, after a confirmation. If the deletion
  cannot reach an accepted member (their key on the server does not match the
  one you signed, or the server cannot be reached), nothing is deleted: the
  chat names who and why, and the folder stays shared until you try again.
- **A member** sees **👤 Shared by alice**, then **🚪 Leave (keep my copy)** or
  **🚪🗑 Leave and delete my copy**.

What contacts did in shared folders appears in **Contacts → Activity**.

### 5.2 A task project

1. **TODO** tab → right-click the project → **🔗 Share with…** → pick a
   contact. Chat: «share the project launch with bob» (`fed_share_project`).
2. Bob accepts the **Share invitation** for the project, or from the chat
   (`fed_accept_project`).
3. Removing members, **Delete for everyone** and the two **Leave** entries work
   as for folders, from the project's right-click menu.

### 5.3 An appointment

There is no button for this. Chat: «send bob the appointment "Review" on
Friday at 18:00» (`fed_share_appointment`).

What happens on bob's side depends on bob's **Appointments** permission for you
(section 4):

- **auto-accept**: the appointment goes straight into bob's calendar.
- **review**: it waits under **TODO → Appointments → Pending** until bob accepts it.
- **no** or not set: it is refused. Your **Contacts** tab then shows
  *Appointment rejected — You don't have permission to send appointments to:
  bob.*

### 5.4 Skills

There are two ways to share skills:

- **One skill.** Chat: «share my skill "deploy checklist" with bob»
  (`fed_share_skill`). Bob reviews it with «list the shared skills waiting for
  me» (`fed_list_shared_skills`) and accepts with «accept shared skill 0»
  (`fed_accept_skill`). Accepted skills go into bob's `shared-skills` folder,
  which the skill search includes.
- **A folder of skills.** Mark the folder as skills first (**NOTES** →
  right-click → **🧠 Add to skills**), then share the folder (5.1). A child of
  yours uses the folder as skills at once. A contact receives the folder plus
  an offer: one click on the folder's **🧠 Add to skills** turns it on there.

### 5.5 Code (the Co-work page)

You need a git repository open in the CODE view.

1. Open the **Co-work** page (🤝 in the CODE view's rail). You can also
   right-click the chat tab of that project → **🤝 Share code with a
   contact…**.
2. Under **WHO I INVITE**, select a contact → **🤝 Invite the selected one**
   (`fed_share_code`). Only a small offer travels at this point.
3. The other side sees the invite under **INVITES FOR ME**, with its size. They
   select it → **✓ Accept into a folder…** → choose an **empty** or new
   folder (`fed_accept_code`).

   The inviting machine then builds the sealed bundle and sends it. It arrives within a
   couple of minutes while both machines are running. The project's memory
   folder and task project are accepted along with it.
4. **⇈ Send my commits** (`fed_code_push`) sends your new commits to every
   peer. This also happens on its own after a commit made by the agent.
5. **⇊ Bring in what arrived** (`fed_code_pull`) applies incoming commits
   under `refs/hoplita/incoming/<peer>/<branch>`. Your branch does not move.
   This also runs in the background every 90 seconds.
6. Under **Received, in quarantine**, select a branch:
   - **👁 Review** shows its commits and files.
   - **⇓ Integrate into my branch** (`fed_code_take`) brings it in: a
     fast-forward when possible, otherwise a merge commit. On a conflict
     nothing changes, and the files are named.
7. To leave, select a peer under **Already shared with** → **✕ Stop sharing
   with the selected one** (`fed_code_unshare`). Their clone stays theirs.
8. On the receiving side, if a transfer died half-way (*This transfer died
   half-way…*), select it under **INVITES FOR ME** →
   **🗑 Discard the stuck transfer** (`fed_code_discard`). This frees your
   mailbox quota. Then ask the sender to invite you again.

### 5.6 Public folders

**Publish:**

1. **NOTES** → right-click the folder → **🔗 Share with…** → **🌍 Make PUBLIC
   (anyone on the server can subscribe; you write, they read)**
   (`fed_publish_folder`).
2. Anyone on the server can now find the folder under your handle and
   subscribe. Only you can write to it.
3. To withdraw it, chat: «unpublish the folder recipes»
   (`fed_unpublish_folder`). Its subscribers are dropped.

**Subscribe:**

1. **Contacts** → right-click an accepted contact → **🌍 Public folders…** →
   select a folder → **Subscribe**.
2. For a handle that is not your contact, chat: «show the public folders of
   carol» (`fed_public_folders`), then «subscribe to carol's folder recipes»
   (`fed_subscribe_folder`).
3. Their changes reach you read-only.
4. To unsubscribe, chat: «unsubscribe from carol's folder recipes»
   (`fed_unsubscribe_folder`). Your local copy stays.

### 5.7 Keep a folder off the federation (🔒)

1. **NOTES** → right-click the folder → **🔒 This machine only (never
   federate)**.
2. From then on the folder cannot be shared or published, and its content
   leaves the device snapshot. Only its name and the lock travel to your own
   machines, so they keep it locked too.
3. A folder that is already shared or published must be unshared or
   unpublished first. Otherwise you get *🔒 "…" is already shared or
   published…*.
4. **🌐 Make federable again** lifts the lock.

A chat tab has the same choice: right-click the tab → **📓 This tab's
logging** → **🔒 Local only**. The tab is saved and learns on this machine,
and its session never rides the federation.

### 5.8 More from the chat

| Request | Tool |
|---|---|
| «send bob my note "Budget" from the folder work» | `fed_share_note` |
| «save the note bob sent me» (it lands in its own category, the sender in its title) | `fed_accept_note` |
| «stop sharing the folder recipes» / «remove bob from the project launch» (the owner can drop one member; your copy stays) | `fed_unshare_folder`, `fed_unshare_project` |
| «which appointments are waiting for me?» / «accept the appointment "Review" from bob» | `fed_list_incoming_appointments`, `fed_accept_appointment` |
| «what has bob done in what I share?» / «clear bob's activity» (only the log goes) | `fed_activity`, `fed_activity_clear` |
| «what is shared, and with whom?» | `fed_shared_overview` |
| «am I logged in to the federation?» | `fed_status` |
| «what has been shared with me?» | `fed_inbox` |
| «how is folder sync doing?» (also what it turned away lately, and why) | `fed_sync_status` |
| «any notices from the server?» / «the server's message of the day» | `fed_notices`, `fed_motd` |

### 5.9 A conversation: a copy, or shared live

Right-click a chat tab:

- **Send a copy to a contact…** sends the conversation as it stands: what was
  said, the transcript and the canvas. What the tools returned (files read,
  notes, searches) goes only when you tick it. The contact gets a notice over
  the conversation on screen, never in it, with **Open** and **Decline**; closed,
  it is asked again the next time HOPLITA starts; opened, the copy is a conversation of theirs and
  goes on with their own model.
- **Invite a contact to this conversation…** shares it live, to write in it or
  only to watch. It stays on your machine and runs with your model, memory,
  skills and firewall. The contact opens it in a tab of theirs, sees each turn
  as it runs and the whole conversation after it. With **Let them see what the
  tools do** ticked (it is, unless you untick it), a click on a turn's *tool
  usage* line opens on their side too: each call and the start of what it
  returned, with keys covered; what the model thought is not sent. A contact invited to write
  types in that tab, and what they type runs here as a turn of yours, signed
  with their name (the model reads it as `[name] text`). Nothing runs on their
  machine and none of their tools are used.
- **In this conversation (n)** lists who is in it; choosing one removes them.
  *Let them see what the tools do* is there too, to change it later.
  Closing the tab ends it for everyone; a guest closing theirs leaves it.
- With other models or your local children in the conversation (`/add`), a
  guest's message is answered by all of them in turn, as yours is, and the
  guest sees each answer as it lands. Commands stay yours: a guest's
  `/command` is not run.
- The conversation is kept by the host only: it is the host's own tab, saved
  after every turn, the guests' messages in it signed with their names. A
  guest's tab is a view of it and is not saved; right-click it (or the link
  shown when it ends) → **Save a copy** makes a conversation of the guest's
  own, with what was said and the transcript, to go on with their model.
  Reopened from History, a conversation that ended is shared with nobody.
- What leaves, in a copy or a shared conversation, is what was said: the
  blocks HOPLITA adds in front of your messages for the model (working memory,
  facts, fixed context) never go.

Who may send what is checked by the receiving side before anything is opened:
a guest's message is taken only from a contact you invited to write, and a
conversation's updates only from its host. Copies and invitations wait in the
mailbox until opened or declined, for up to 90 days.

### 5.10 Research cards

A research card is a project that many nodes improve together, each one measuring changes on its own machine and reproducing the others' before they count. Cards are published, explored and joined in the **Research** tab; the owner of a card lets nodes in and finishes it there. A card's visibility is `public` (everyone on the server), `contacts` (your contacts) or a list of handles. A card published as yours alone (`solo`) never reaches the server. A federated child of yours (7b) can run research for you: **Runs on**, at the top of the tab, switches it to the child, and its challenges, models, evaluator and hardware are the child's; the child serves its owner's `/ar/` requests and nothing else. [Distributed Research](RESEARCH.md) tells how it works and what leaves your machine.

## 6. Ask a contact's agent, and tie a tab to one of your machines

### A one-off task, or a whole session

**A one-off task.** Chat: «ask bob's agent to check whether the build server is
up» (`fed_ask_agent`).

- The task runs on bob's machine, with bob's model and tools.
- bob must be an accepted contact and online.
- The answer comes back into your turn.

**A session.** **Contacts** → right-click the contact → **💬 Open session**.

1. A chat tab opens, connected to their agent: *Session tab with bob: what
   you type here goes to their agent…*
2. Everything you type there runs on their machine. The conversation is
   yours: your HOPLITA keeps it as a saved chat (*🟢 bob* in your
   conversations, searchable like any other) with what you said, the tools
   their agent ran and what they returned, and its answers, and sends it with
   every message, so their agent starts from all of it, whether the session
   was reopened or their machine restarted. Closing the tab ends that
   conversation; the next message starts a new one, and the old one stays in
   your list. What travels is cut to fit: a tool result past 20,000
   characters keeps its start, pictures become a line, and past 1.5 MB the
   oldest turns are left out; on their side, what does not fit half of their
   model's window is left out the same way, and their agent is told so. A
   local child gets its tab's conversation the same way. Opened again from
   your conversations, it goes back to that contact's green tab and the next
   message continues it; if their HOPLITA is not on, the tab says so, and
   what you write waits for it as above. A message their agent never got to
   run (not sent, unanswered, stopped before it arrived) is not added.
3. Pictures travel with your message, up to eight, made smaller if they are
   large: paste one, attach it, or mark something on the canvas. Other files do
   not. In a session **they** opened with you, no attachment travels.
4. Press ✕ on the banner to end the session.

With **a child of yours on another machine** it is the child that keeps the
conversation, so it goes on with your HOPLITA closed: see *Its conversation
goes on without you*, in 7b.

**What the tab tells you.** A message is *sent*, then *confirmed*, then it
runs:

- *→ Sent to bob. Waiting for their HOPLITA to confirm it…*
- *⏳ bob's HOPLITA received it and is asking its person…* — when their
  permission for you is review (below).
- *● bob accepted the session: their agent is on it.*
- *⚠ bob's HOPLITA has not confirmed it after 20 s* — their machine is off
  or disconnected; it gets the message when it connects.

**Commands in a session tab.** They act on your own tabs and never travel as
a message. `/model` alone says which model answers you there (the one their
agent really called); `/model <name>` says the model is chosen on their
machine; any other command says it is not available in a session tab.

**What their agent knows of you, and of them.** Their agent works with their
model and tools, and **without their memory**: a session with a contact (or
with a child) never puts the executor's facts and lessons in its context,
because the answer goes back to the other side. What a contact or a child
needs to know is shared on purpose, as a skill (5.4) or a pack (7). Only a
session with **yourself** — your identity on another machine, see `/pin`
below — works with your memory.

**How fast it shows.** What their agent is doing appears on your tab as it
happens: each step goes from their machine to yours through the server without
being stored. The reply, a tool their agent asks your machine to run, and a
stop also go through the server's mailbox, so they arrive even if the
connection blinks. With a contact or a server on an older HOPLITA, everything
goes through the mailbox, as before, and the steps show a little later.

**On the receiving side**, their **Remote sessions** permission for you
decides:

- auto-accept: the request runs.
- review: they get *Incoming session request — "alice" wants your agent to run
  a task. Approve?* with **Approve** / **Reject**, once per session: the next
  messages of an accepted session run without asking. A new session, or one
  idle for 30 minutes, asks again. The prompt needs their GUI open; if nobody
  answers in 5 minutes the request runs out, and you are told nobody
  answered — not that it was refused.
- no: the request is declined. The agent treats a decline as final and does
  not retry.

Two more are turned away whatever the permission, and both sides are told: a
request that arrives more than 15 minutes after it was sent (their machine
was off or offline; send it again), and one whose time is ahead of their
machine's clock (check the date and time on both machines).

**Stopping it.** **Stop** on your side ends the turn within seconds, also while
it waits on their agent, and also when the work is a sub-agent of a plan that
you sent to a contact. The stop crosses to their machine. A request still
waiting for their approval is withdrawn: their *Incoming session request*
dialog closes by itself, and nothing runs.

### Tie a tab to one of your machines (`/pin`)

This works between machines that share your identity (step 2).

1. On the machine that has the files, services or disks the tab needs, type
   `/pin` in that tab, or right-click the tab → **📍 Tie to this machine**.
2. The tab travels to your other machines in the snapshot. From any of them
   it is that machine's tab, as if you sat at it: its turns run there, and so
   does everything else about the tab — Stop, plan and council approvals,
   compaction (`/compact` and the automatic one), the context map, the saved
   conversation, the project's files, git, checkpoints and diff, and the
   whiteboards. Only what is drawn on the screen (canvas, the sticky note,
   alerts) comes back to the window you are at.
3. Both windows see the same conversation as it happens. What you type on
   another machine runs on the tied one and its window shows it live; what
   you type at the tied machine itself shows live in the other windows that
   have the tab open, and each of them reloads the whole conversation from
   the tied machine when the turn ends. A window that is closed sees it the
   next time the tab opens. A tab tied elsewhere arrives in a **Bring from the server**
   too, not only when the window starts.
4. `/pin ?` says which machine the tab is tied to. `/pin off` unties it.

The tied machine must be running and logged in to the federation. If it is
not, the tab says the tied machine could not be reached, or that it did not
answer within 15 minutes.

### Use a contact's model, and lend yours

A contact's model can sit in your pool like any other: `/model` pins it, the
router may pick it, a council may seat it, the browser may drive on it. It
runs on their machine: your requests travel to their HOPLITA sealed, inside
the federation, and the answer comes back the same way. Neither of you opens
anything on the network, and their key never leaves their machine.

**Lending (their side).**

1. **Configuration** → **Models** → the model's details (✎) → tick **Lend to
   contacts?** (`lend = true` on its line).
2. **Contacts** → right-click the contact → **Edit permissions** → **Models
   (lent)**: *auto-accept* (they may add any lendable model), *review* (your
   HOPLITA asks you once per model they add, in the same dialog a session
   request uses), *no*.
3. You see every use: the federation line shows «lending qwen → alice» while
   a call is in flight, otherwise *lent: N call(s) today*, and on hover each
   contact and model since this window opened; a notice over
   the conversation says when a
   contact starts using a model (once, then again after ten minutes); the 📊
   meter has a row `qwen → alice`; **Contacts** → right-click the contact →
   **Models you lend them…** lists what you granted, what they used per day,
   and takes it all back in one click. What they send to your model, your
   server sees; what runs is the model, never a tool. Chat: «what do I lend,
   and to whom?» (`fed_lend_usage`), «stop lending qwen to alice»
   (`fed_revoke_lent_model`; without a model, everything).

**Using (your side).**

1. **Contacts** → right-click the contact → **🧠 Models they lend…** (they must
   be online). Pick one → **Add to my pool**. With *review* on their side the
   dialog waits for their yes, up to five minutes.
2. The model appears in **Configuration** → **Models** as «qwen · lent by
   bob», with no server and no key, and in `/model` as
   `qwen-bob (lent by bob)`. `/model qwen-bob` pins it.
3. While they are offline `/model` lists it with «offline» and refuses to pin
   it; the router leaves it out; a turn already pinned to it falls to a model
   of your own, said in the chat. A local-only conversation or project (🔒)
   never goes to a contact's model: the lock wins and the chat says so.
4. **Remove from my pool** in the same dialog takes it out.

Chat: «which models does bob lend me?» (`fed_lent_models`), «add bob's qwen to
my pool» (`fed_add_lent_model`), «take qwen-bob out of my pool»
(`fed_remove_lent_model`).

What travels: each call carries the conversation it needs (up to ~2.8 MB) to
their machine and the answer comes back whole, so the first token shows when
the answer is complete. A model lent to you is never lent on by you.

## 7. Children

There are two kinds of child. The guide explains the difference
([Local children](TEAM.md#children-local-packs-and-remote-nodes)):

- An **unemancipated child** is a pack that runs here as a sub-agent. It needs
  no server.
- An **emancipated child** is a headless node on another machine, with its own
  identity.

### 7a. A local child (a pack that runs here)

**Create it:**

1. **Contacts** → **+ Local child**.
2. Say **what it is for**: what it knows, what it does, what it delivers,
   which of your notes or projects it works with. The name is optional (no
   `@`); without one, the model picks it.
3. **Create**. The model writes its pack: the role, the capabilities it needs,
   and the folders, projects and pool model it works with, chosen only from
   the ones that exist.
4. The pack editor opens with what it wrote, to adjust.

Chat equivalent: «create a local child called MarketingManager» (`child_create`).

**Edit its pack.** Right-click the child (marked 🧒) → **✎ Edit its pack…**.
The editor has these fields:

| Field | What it sets |
|---|---|
| **Avatar** | An emoji or up to four characters |
| **Model** | A pool model, or *the same as the turn that calls it* |
| **Runs on** | *here, as a sub-agent*, or one of your federated children (7b) |
| **Role** | A paragraph: what it is and how it works. This field matters most |
| **What it can do** | Six capability presets: web, research, files, code, terminal, write. Ticking one fills in the tool list |
| **Its tools** | The tools it may call, by family. The general firewall still has the last word |
| **Where it may look (and write)** | The note folders it can search, read and write. Nothing ticked means no restriction |
| **Task projects it works in** | It sees, does and updates their pending tasks |
| **Its skills folder** | One of your note folders, or *the usual ones* |

**Save** writes the pack exactly as shown.

You can also teach the child in the chat, which adds to the pack: «give my
child MarketingManager the sales-notes folder and reinforce its role as an
expert» (`child_teach`). The agent answers with the diff.

**Talk to it.** Right-click → **💬 Open session**. *Talking to MarketingManager,
your local child: it runs on this machine…* Other ways to give it work:

- Chat: «ask MarketingManager to …» (`fed_ask_agent`),
- a multi-agent plan with `target: "child:MarketingManager"`,
- a CRON job with target `child:MarketingManager`.

**Delete it.** Right-click → **🗑 Delete this local child**. The pack goes.
What it wrote stays.

The pack travels to your other machines in the snapshot.

### 7b. A federated child (a headless node on another machine)

A child of yours that runs on another machine (a server, a VPS, a spare box)
with its own identity on the server. You drive it from here, through the
server. It boots from a token with nothing typed into it. In a container, see
7c. Without one, read on.

**On your machine: create the token.**

- **Contacts** → **+ Emancipated child** → **Token and commands**, or
- chat: «create a child called server-1 that thinks with my base model»
  (`fed_spawn_child`).

The token carries the child's **starter kit**: the model it thinks with (yours,
a pool model, or one of its own) and optionally your web search. The kit is
sealed to the token, so the server cannot read it (7c, *What travels*). The
answer gives a command for a container and one line for any other machine.
The token is single use and valid for 60 minutes, and it is not shown again.
The child's handle is your handle plus the name: `server-1` becomes
`alice-server-1`, the name you give it work under from then on.

**On the child machine: one line.** Paste the line from the answer, as the
user the child will run as. Nothing needs installing first (Linux or macOS):

```bash
curl -fsSL https://raw.githubusercontent.com/HoplitaAI/Hoplita/main/install.sh | \
  HOPLITA_SPAWN_SERVER=https://hoplita.net HOPLITA_SPAWN_HANDLE=alice-server-1 \
  HOPLITA_SPAWN_TOKEN=<TOKEN> sh -s -- --child
```

On Windows the answer gives the same in PowerShell.

- It installs a HOPLITA **with no window** (no Qt, no shortcuts) into its own
  folder, `~/hoplita-alice-server-1`. It is never your own install, which may
  already be someone. Without a Python 3.11+ on the machine, it fetches one into
  that folder (see INSTALL.md, *One line*). Add `--browser` at the end if the
  child must browse the web.
- It leaves the child **running as a service** of that user, starting again at
  every boot: a systemd user unit on Linux, with lingering turned on so it
  outlives your ssh session (if the system refuses, the installer prints the
  `sudo loginctl enable-linger` line to run); a LaunchAgent on macOS; a logon
  task on Windows. Where there is no service manager (a container), it runs as
  a detached process and the installer says it will not start again after a
  reboot.
- Nothing is asked. The vault opens by itself (*Its vault*, below), the first
  boot enrolls with the token, writes the kit into its `config.ini` and comes
  online.
- The token goes to `spawn.env` in the child's folder (readable only by that
  user), never into the service definition. The MCP reads it at start, takes it
  out of its environment and deletes the file once the token is spent. Once
  spent it is worthless, so it does no harm in the shell's history.
- Its log: `journalctl --user -u hoplita-alice-server-1 -f` on Linux. Running
  the same line again updates the child. The same line with `--uninstall
  --prefix ~/hoplita-alice-server-1` instead of `--child` removes the service
  and the program and keeps its data.
- What the child runs, it runs on that machine as that user. For anything you
  do not trust, use a container (7c).
- **Several children on one machine**, of one person or of several who share
  its administration, each from its owner's own line, do not get in each
  other's way: each lives in its own folder with its own vault, memory and
  model; each gets a port no other child holds (a stopped one included), and
  one that finds its port taken when it starts moves to the next free one,
  noted in its `.hoplita-child.json`, instead of failing; a file a child makes
  with no path given goes to its own `outputs/`, never to the shared home.
  Uninstalling one leaves the others running.

**Its vault.** By default it is **open**: its key is the file `vault.key`
beside it, and every start says so. It is open when a spawn token boots a
machine with no vault yet, when `vault.key` already exists, or with
`HOPLITA_VAULT=open`. Nobody types into such a machine, and a password kept in
a file next to it would protect nothing. A machine whose vault already exists
never gets an open one because a token shows up. To lock the vault, see
*With a password*, below.

**With a password (optional).** For whoever wants the vault locked at rest:
an MCP given `HOPLITA_VAULT_PASSWORD` uses it, keeps no key file, and takes the
variable out of its environment. It also clears it from the start-up copy that
`/proc/<pid>/environ` shows on Linux and `ps -E` shows on macOS. On Windows that
copy is not cleared. Decide this **before the first start**: a vault made
open does not take a password later, nor the other way round; a password,
though, can be changed at any time with the MCP running
(`python/hoplita_passwd.py` on that machine), and then the file below gets
the new one. Keep the password where the MCP's user cannot read it, or the
agent's commands can read it too:

1. The password, readable only by root:

   ```bash
   install -d -m 700 /etc/hoplita
   install -m 600 /dev/null /etc/hoplita/child.env
   IFS= read -rsp 'Child vault password: ' P && printf "HOPLITA_VAULT_PASSWORD='%s'\n" "$P" > /etc/hoplita/child.env; unset P
   ```

   `read -s` asks without echoing it, so the password never reaches the
   shell's history. The single quotes keep backslashes and leading or trailing
   spaces as typed: without them systemd drops them. A password for this file
   cannot contain a single quote (`'`).

2. A system unit instead of the user one the line makes, as root, in
   `/etc/systemd/system/hoplita-child.service` (replace `<user>`):

   ```ini
   [Unit]
   Description=HOPLITA child node
   After=network-online.target
   Wants=network-online.target

   [Service]
   User=<user>
   EnvironmentFile=/etc/hoplita/child.env
   Environment=HOPLITA_HOME=/home/<user>/hoplita-alice-server-1
   ExecStart=/home/<user>/hoplita-alice-server-1/venv/bin/python /home/<user>/hoplita-alice-server-1/hoplita-mcp.py --host 127.0.0.1 --port 9177
   Restart=on-failure

   [Install]
   WantedBy=multi-user.target
   ```

   systemd reads the file as root and passes it to the MCP, which runs as
   `<user>`; neither the MCP nor the agent's commands can read it. Install
   with the line but stop its user unit before the first start
   (`systemctl --user disable --now hoplita-alice-server-1`), then
   `systemctl enable --now hoplita-child`. The token waits in `spawn.env` for
   that first start.

**An older server, or an MCP already running.** A server that does not list
`spawn_kit` mints a plain token with no kit. Set `[API]` in the child's
`config.ini` by hand, start its MCP, and enroll it with the CLI
(`python install.py --cli` builds it):
`cli/dist/hoplita-cli --spawn --server https://hoplita.net --token <TOKEN> --handle alice-server-1`.

**Back on your machine.** The child appears in **Contacts** as an accepted
contact with presence. Its trust is `open` both ways, because it is yours. Chat:
«list my children» (`fed_list_children`).

**Give it work:**

- **💬 Open session** on it,
- Chat: «ask alice-server-1 to …» (`fed_ask_agent`),
- a plan target `child:alice-server-1`,
- a CRON job with target `child:alice-server-1`. Such a job fires only while the
  child is online.

**Give it folders, projects and code.** Sharing works as with any contact
(5.1). The child has nobody to press **Accept**, so what its owner shares with it
goes in by itself, once the owner's signature on it is checked. Code lands in
`projects/<name>` of the child's data folder. A permission set on the child for
its owner wins over this, and a folder or project whose name it already has waits.
What any other contact shares with a child waits too.

**Emancipate a pack to it.**

1. Open a local child's pack (7a).
2. Set **Runs on** to the node (🖥 alice-server-1), then **Save**.
3. The pack is sent sealed to the node. The node wears it on incoming turns:
   its role and its tool list. A node only accepts a pack from its owner.
4. Saving again re-sends the pack. Setting **Runs on** back to *here, as a
   sub-agent* brings it home.

**Say what it is for, and your children know each other.** Right-click it in
**Contacts** → **🪪 What it is for…** and write its card, in a sentence or two:
«The network is yours: routes, rules and traffic analysis». Or from the chat:
«my child alice-server-1 is for the network» (`fed_child_card`).

- Your children **with a card** know each other. Each looks up the cards of the
  others by words and, when something is what one of them is for, asks it and gets the
  answer, by itself and with nobody watching. It needs no plan. A child without
  a card knows only you, as before.
- They become contacts of each other with the keys you signed, nothing else is
  opened between them, and it is undone when you take a card away.
- The other does the work on its machine, with its own model and tools. It is
  told who asks, and that it is a colleague's request, not an order of yours.
  What an agent reads in a mail or a page is never your order either. That is
  judgement, and a model can be fooled: when a child reads what strangers write,
  tick **When another child asks, only these tools** on the ones that can do
  harm. That limit is not judgement: a tool left out does not run.
- Two children never wait for each other: whoever is waiting for an answer
  cannot be asked in the course of it.
- Your own agent looks the cards up too, in the chat, and reads them when it
  plans. Begin a card with the words you would use to ask for it: «VPN: …».
- What they ask each other is in **Tabs** → **Neural**, one case for everything
  that came of one request, however many machines it went through. A case opens
  as its route, and a step of it leaves only what led to it. Kept for 30 days,
  encrypted, on all your machines.
- Each child keeps its own record of what it was asked and what it did, and
  searches it when asked again days later. They do not read each other's: they
  ask. You have all of it: what your children say to each other reaches the
  machine of yours that hears it first, whole, and your own agent finds it as it
  finds anything said to you. **Forget** on a case takes it from your record and
  from theirs.
- Both children need a version that knows of cards: the card's window says
  whether the child has confirmed it. If it does not, update it.

**Change its model.** A child thinks with the model of its starter kit until
you give it another. Right-click it in **Contacts** → **🧩 Change its model…**,
and pick one of your pool, your base, or a model of its own (URL, model id,
key). Or from the chat: «give my child alice-server-1 the model fast»
(`fed_child_model`).

- It travels end-to-end encrypted, like the kit.
- The child takes it only from you, its owner. From anyone else it is dropped.
- It becomes the child's base model (its `[API]`, with no pool model elected
  over it), and its MCP reads its config again: no restart.
- It switches at its next sync: in seconds if it is online, when it comes back
  if not.
- With it goes your own rule for sending the screen to a model on the internet
  (`[HANDS] remote_model`), since nobody is at the child to be asked: allowed
  on your machine, allowed on the child. A child set to `deny` stays so.
- Its memory, tools and packs stay as they were.
- The child holds the key it gets and can spend it.

**Update it.** Right-click it in **Contacts** → **⬆ Update it**, or from the
chat: «update my child alice-server-1» (`fed_update_child`). The child runs,
on its own machine, the install line that updates it, with its own folder, and
its service starts again: it is offline for the minute or two that takes.

- The order travels end-to-end encrypted and the child takes it only from you.
- The install runs outside the child's own service (under systemd, a unit of
  its own), so restarting the service does not cut it.
- **How it goes** is on the child's row in Contacts: told, updating since when,
  updated, already on the current version, or failed. If it failed, right-click → **📄 What its update said…** has the
  last lines the install printed. A child told to update that gives no word in
  15 minutes says that too.
- Linux children only. A child on Windows or macOS, or one that runs from a
  container image, answers that it is updated on its own machine, and how.
- A child installed before this existed does not know the order yet: update
  it once with its install line; from then on, from the menu.

**Which version it runs.** Each child tells you, by itself, whenever it
changes: its row shows it, with *(older than this one)* when it is behind the
window you are looking at, and `fed_list_children` gives it to a model. A child
from before this existed shows *has not said its version*: updating it is what
makes it say it.

**Its own scheduled jobs.** The jobs your window schedules run while your
window is open; one aimed at a child hands the child a turn. A child also has
jobs of its own, run by its own clock with or without your window open.
Right-click it → **⏰ Its scheduled jobs…**:

- **New job…**: a name, what it does, and when (every N minutes, daily,
  weekly, once at a date and time, or when the child starts). Optionally the
  model it runs with.
- Each run is an unattended turn on the child, with the child's firewall and
  model. Its answer goes to the job's log, which stays on the child.
- Select a job and its log is asked of the child then, newest run first.
- **Run now**, **Stop** (a run in progress is killed at once: its command,
  its model call), **Pause** / **Resume**, **Delete**.
- Only you reach them: your server asks the child for `/cron/...` only for a
  child of yours, and the child checks it again.
- On a child, every job it holds for itself runs by its own clock, including
  ones made there before this existed.

**Its credentials.** A child has no window, so its vault's credentials are
kept from yours: right-click it → **🔑 Its credentials…**. The same kinds as
your own (website, API key, card, mailbox), saved straight into the child's
vault, sealed on the way and never through a model.

- Secrets are only written. The list shows each credential's name, kind and
  user, and a 🔒 when a secret is there; nobody reads a secret back from here.
- Saving over one with a secret field left empty keeps the secret it had.
- The child's tools use them as yours do: its mail tools read a mailbox from
  here, its browser fills a login.
- Telling a child a password in the chat does not save it as a credential (no
  tool saves one); it would only sit in the conversation, and the model's
  provider has seen it.

**Revoke it.** In the **Contacts** tab a federated child carries 👶; right-click
it → **🗑 Revoke child**. Or from the chat: «revoke my child alice-server-1»
(`fed_revoke_child`).

- Its session dies at once, and its identity and contact are deleted.
- Packs that ran on it come back home.
- What it already received stays on that machine.
- Revoking is irreversible. To bring it back, enroll it again with a new token.

#### Its conversation goes on without you

The conversation you have with a child on another machine is kept **on the
child**, and the tab in your window is a view of it.

- Ask it something and close HOPLITA: it goes on. When you open it again, the
  child's tab opens by itself with what was asked, the steps it took and its
  answer. If it is still working, you see it live, and you can talk to it or
  stop it.
- What finished while you were away has its row in *While you were away*.
- The same conversation is on every machine where you use your identity, with
  what the others asked as it happens.
- What it draws on its canvas is on yours, and waits for you: draw it with
  HOPLITA closed here, and it is in the child's tab when you come back. Pictures
  go with it (a screenshot it took, one it generated), made smaller if they are
  large.
- **✎ Mark**, on the canvas bar, is a pencil: round what you mean, write what
  you want there and send. The child gets a picture of the canvas with your
  marks, numbered, and what lies under each one in words, so a model that does
  not see pictures knows what you pointed at too. It works the same on the
  canvas of your own tabs.
- Closing the tab ends the conversation, and the next message starts another.
  Quitting HOPLITA does not end it. **Stop** stops what is running.

**Keep going until it's done…**, on the line under that tab, gives the child
an objective it works on by itself, for days if needed:

- You say what has to be done and how you will know it is, for how long at most
  (a day, a week, a month, no limit) and, if you want, how many tokens. Tokens
  answered from the cache do not count.
- It works in stretches of up to 200 steps, one after another, in that same
  conversation. When there is nothing to do for a while (a build, an answer
  that has to arrive), it waits as long as it says, up to a week, and goes on.
- When it says the objective is met, it is asked to check the result with its
  tools, and that check is reviewed, before the line says **Done**.
- If it needs a decision or something only you have, it stops and the line says
  **It needs you**. Answer in the tab and it goes on.
- What you write while it works is read by it before its next step.
- An error (its model is down, say) is tried again after a minute, then with
  longer waits, up to an hour. After a restart of its machine it goes on, told
  that its last stretch was cut.
- Closing its tab does not stop it. **Stop** does.

It works with the permissions the child has: nobody is there to approve
anything. Both HOPLITAs must be up to date; with a child on an older version
the session works as with a contact (section 6). Update it with **⬆** in its
menu, or by running its line again.

#### A child with hands

A child can see and use the screen of the machine it lives on, as your own
HOPLITA does with yours: tick **Let it see and use that machine's screen** when
you create it, and run its line on that machine **as the person whose desktop it
is**, not as root.

- On Linux the line adds the libraries and asks `sudo` for the distribution's
  packages; if nobody can type the password it prints the command. On Windows
  it adds the libraries. A Mac has them already and asks for its two
  permissions (see [INSTALL.md](INSTALL.md)).
- It reaches the desktop while that person is logged in, also when they log in
  after the child started. With nobody logged in, it says so.
- On Wayland, the pointer, the keyboard and the pictures of the screen need the
  desktop's own permission, given once at that screen. Reading windows and
  pressing their buttons do not.
- The box allows sending that screen to the child's model, wherever it runs,
  unless your own `[HANDS] remote_model` is `deny`.
- There is no window on the child: nobody at that screen sees the eyes or their
  Stop. Yours is in the session's tab.

For a child you already have, on its machine, as its user (on Windows, the same
two flags on its own line):

```
curl -fsSL https://raw.githubusercontent.com/HoplitaAI/Hoplita/main/install.sh | sh -s -- --child --prefix ~/hoplita-<its handle> --desktop
```

Then, from yours, **Change its model…** sends it your rule for the screen. Ask it
to call `hands_status`: it says what it can reach and what is missing.

### 7c. A child in a container (docker or podman, Linux)

A federated child (7b) that lives in a container on **this** machine. Use it for
jobs you would rather keep off your own system: an MCP server you do not trust,
media work with ffmpeg, «download that tool and figure it out». What it runs,
installs or breaks stays inside the container. It reaches nothing of yours
except what you send it.

**Create it.** **Contacts** → **+ Emancipated child**:

1. **Name**, for example `video`. Its handle on the server is your handle plus
   the name (`alice-video`).
2. **Model it thinks with**:
   - your base model,
   - one of your pool models, or
   - **A model of its own…**: URL, model id and key.
3. **Hand over my web search too**: optional. It needs a `[SEARCH]` provider
   with an `api_key` on this machine.
   **Give it this machine's GPU**: shown when this machine has an NVIDIA GPU.
   The container gets every one of them, for work that needs one (research on
   a GPU, see [RESEARCH.md](RESEARCH.md)), and the command of **Token and
   commands** carries it too. podman passes it in through NVIDIA's CDI spec
   (as root: install `nvidia-container-toolkit-base`, then
   `nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml`), docker through the
   NVIDIA Container Toolkit; until then the box cannot be ticked and the screen
   says what is missing.
   **Let it see and use that machine's screen**: for a child on another machine
   with a desktop, Linux, Windows or macOS, not for a container. See
   [its hands](#a-child-with-hands).
4. Pick one:
   - **Start here, in a container** builds the `hoplita-child`
     image if this machine lacks it, then starts the container. The first
     build takes a few minutes.
   - **Token and commands** gives you the commands to run yourself: one for a
     container, here or on another Linux machine with docker or podman, and
     the one line for any machine, with nothing installed first (7b).

From the chat: «create a container child called video and start it»
(`fed_spawn_child` with `launch`).

**What travels.** The enrollment token carries a **starter kit**:

- the model's URL, id, key and `extra_body`;
- your language;
- your rule for sending the screen to a model on the internet
  (`[HANDS] remote_model`);
- optionally, the web search provider and its key.

The kit is sealed with a key derived from the token. The server keeps only the
token's hash, so it stores the kit but cannot open it. It hands the kit over once,
on enrollment, and deletes it.

> **Every key in the kit is one the child holds.** Anything running inside the
> container can read it and spend it, including an untrusted MCP server. For a
> child that acts on its own, give it **a model of its own** with a key that has
> a spending cap.

**The command.** Run it as is on any machine that has the image:

```bash
docker run -d --name alice-video --restart unless-stopped -v alice-video:/data \
  -e HOPLITA_SPAWN_SERVER=https://hoplita.net -e HOPLITA_SPAWN_HANDLE=alice-video \
  -e HOPLITA_SPAWN_TOKEN=<TOKEN> hoplita-child
```

- On a machine without the image, build it first from a HOPLITA install:
  `python3 hoplita_child_image.py build`. The build copies only the code, its
  languages, `config.ini.example` and `requirements.txt` (the GUI's packages are
  left out). It never copies your data folder.
- The image has Python, ffmpeg, git, curl, Node (`npx`) and `uv` (`uvx`).
- `/data` is a named volume. It holds the child's vault, config and work, and it
  survives restarts and image rebuilds. Remove it with `docker volume rm
  alice-video`.
- The child's MCP enrolls itself at start and writes the kit into its
  `config.ini`. The token is taken out of its environment. A restart sees the
  identity and does not enroll again.

**Without a container.** Nothing in this boot needs the container: the answer
also gives the one line for any machine, with nothing installed first (7b).

**Its vault.** Open by default, as in 7b: its key is `/data/vault.key`, and
every start says so. To lock it instead, start the container with
`-e HOPLITA_VAULT_PASSWORD=…`. The MCP then keeps no key file and clears the
password from its environment.

**Use it** like any federated child (7b): **💬 Open session**, «ask
alice-video to …», a plan target or a CRON job. To give it a file, share a
folder or send it in a session. It can install an MCP server itself through its
own config tools.

**Server.** Only a server that lists `spawn_kit` in its protocol answer can carry
the kit. An older server still mints a plain token. **Start here, in a container**
refuses on such a server, because the container would have no model.

## 8. Troubleshooting

| You see | What it means | What to do |
|---|---|---|
| *No federated identity. Register from the chat…* (Contacts header) or *ℹ️ You're not part of a federation (local-only)…* (Pull/Push) | This machine has no identity | Register (step 2), or copy your identity file (step 2, second machine) |
| *Registration failed: You need an invitation code…* / *…not accepting new accounts.* | The server is invite-only, or closed | Get a code from the server's operator, or use another server |
| *Registration failed: That invitation code is used up / expired / withdrawn…* | The code exists but no longer admits anyone: its uses are spent, its date passed, or the operator withdrew it | Ask whoever gave it to you for a new one |
| *Registration failed: That handle already exists* | The handle is taken | Pick another handle |
| *Login failed: … verif…* with a `fed_verify` next step | The email was never verified | Verify with the PIN (step 2.4) |
| *This server has no account for this handle…* | The account was deleted on the server, or you are on the wrong server | Leave with the local-only option (step 2, *Leave the federation*), then register again |
| *Verification failed: Wrong PIN* | Typo | Check the PIN in the email and verify again. Do not register again |
| *Verification failed: the PIN expired.* | More than 15 minutes have passed | Trying the expired PIN mails a new one to the same address (at most one a minute: if the reply says none was sent, wait a minute and try the same PIN again). Ask the operator only if no mail arrives. Do not register again |
| *Could not add contact: Handle not found* | Wrong handle, or the contact is on another server | Type the bare handle, on the same server |
| *⚠ The public key for 'bob' does NOT match…* — BLOCKED | The key the server returns is not the one you signed | Compare fingerprints with bob over another channel (section 4). If bob really reset their identity, remove bob and add the contact again |
| *This server speaks protocol … and your HOPLITA speaks … Update HOPLITA (install.py --update)…* | The server no longer serves your version of HOPLITA | Update: `python3 install.py --update` ([INSTALL.md](INSTALL.md)) |
| *The federation server speaks protocol …, older than this HOPLITA's 4…* | The server is older than your HOPLITA: this HOPLITA does not talk to it | Ask the server's operator to update it, or use another server |
| *Your live socket is … — contacts see YOU offline…* | The live connection is down; everything else uses REST | Check that a proxy or firewall allows WebSocket to the server, and that `websocket-client` is installed in HOPLITA's venv |
| *📴 Sync: can't reach the server (offline)…* with the cause underneath | No network, the server is down, or it did not answer in time (the line says which, how long it took and the size) | Nothing is lost. Sync runs again later. The same line is in the MCP's log as `[SYNC] push failed after …` |
| *⚠️ Your last automatic upload didn't go through…* (at start) | An automatic upload (the periodic one, or the one made when the window closed) failed, for the reason that follows | Press **Send to the server** |
| *🔑 Sync: couldn't decrypt the server snapshot…* | This machine has a different identity from the one that pushed | Use the same identity file on both machines (step 2) |
| *⚠ Sync: the server refused the upload twice…* | Two machines pushed at the same moment | Press **Bring from the server**, then **Send to the server** |
| *🚫 Quota exceeded (…)* | Your plan's limit on the server: the **☁** line over the chat shows which one, in red | Prune heavy stores (`fed_sync_breakdown`), or ask the server's operator |
| *The folder '…' is marked LOCAL-ONLY…* | The folder is locked (5.7) | Lift the lock first, if you really want to share it |
| *Appointment rejected — You don't have permission…* | The recipient's **Appointments** permission for you is **no** or not set | Ask them to set it to auto-accept or review |
| *That invite has not fully arrived yet.* / *This transfer died half-way…* | A code transfer is incomplete | Wait, or discard it and ask for a new invite (5.5) |
| *'…' exists and is not empty.* | The destination for an accepted code project must be empty | Choose an empty or new folder |
| *❌ The MCP is not responding at …* (`--spawn`) | The child's MCP is not running | Start it (7b, *An older server*), then run `--spawn` again |
| *Enrollment failed: …* naming an invalid, used or expired token | Tokens are single use and live 60 minutes | Create a new token |
| *This instance already has a federated identity…* | A child must enroll into a clean vault | Use a fresh install or data folder for the child |
| *the tied machine could not be reached* or *… did not answer within 15 minutes* on a tied tab | The tied machine is off or not logged in | Start it and log it in, or `/pin off` |
| A federation request does nothing, and the agent says the tool is blocked | The **Tools** firewall blocks the *Federation: …* families | Unblock them in the **Tools** tab |

## 9. How it works

What happens behind the steps above.

A portable identity (`fed_identity.json.encrypted`), contacts, and sharing by
folder: notes, code projects, appointments, skills — with explicit acceptance on
the other side. What is public can be **clicked**: «🌍 Make PUBLIC» in the sharing
submenu and «🌍 Public folders…» in the contact's menu, with one-click
subscription. Presence 🟢 is a flag **and** a heartbeat (TTL 180 s): a contact
that is off stops showing green.

**A contact's model in your pool.** A model marked as lendable (`lend = true`
on its `[MODEL:…]` line) can be added by a contact you gave the «Models»
permission: a pool line of theirs with `via = your handle`, no URL and no key.
Their requests reach your machine sealed inside the federation, your HOPLITA
asks the model, the answer goes back the same way. Nobody opens a port,
nothing is handed to a VPN or over SSH, your key never leaves. You see every
use (the federation line, a notice over the conversation, a row on the meter) and take
it back in one click; their side leaves the model out while you are offline
and never sends a local-only conversation to it. On their side it is a model
like any other: `/model` pins it, the router may pick it, a council may seat
it ([Use a contact's model](#use-a-contacts-model-and-lend-yours)).

**A conversation, sent or shared.** Right-click a chat tab: *Send a copy to a
contact* hands them the conversation (what was said, the transcript, the
canvas; what the tools returned only if you tick it) to go on with their own
model. *Invite a contact* shares it live: it stays on your machine and runs
with your model, memory, skills and firewall, they watch each turn in a tab of
theirs, and when invited to write, what they type runs here as a turn signed
with their name ([5.9](#59-a-conversation-a-copy-or-shared-live)).

**How shared things stay in sync, and what it costs the server.** Your edits
to a shared note or task leave on their own two seconds after you make them,
and each member receives only what changed since the last time it received
anything. Arrivals come the other way by push: the server rings your client
through its WebSocket the moment something lands, and the client collects it
at once — typically two to three seconds end to end. A full sweep still runs,
as a safety net, every five minutes. When the socket is down the client falls
back to asking the server itself: one look at the mailbox's headers every few
seconds, each step only if its kind of mail is there, bodies downloaded once.
An idle client costs a server about one request a minute with the socket up
(about a dozen with it down).

**Your own machines.** Everything that is yours (notes, tasks, appointments, crons,
credentials, facts, lessons, experience, sessions, canvases, whiteboards) travels between your
machines as one encrypted snapshot of the whole state, sealed to your own key:
the server stores it and cannot read it. On a pull, each row keeps the newest
version, by its date of change. A deletion leaves a dated **tombstone** that
travels too, so the other machines delete their copy instead of sending it back.
Tombstones are dropped after 60 days, and a laptop can sleep in a drawer for
longer — so each machine also remembers which rows the server held at its last
sync, and how each looked. Back from the drawer, a row the server had and no
longer has, untouched here since, was deleted elsewhere: it goes, with no
tombstone needed. What the laptop wrote while away is kept and pushed, and an
edit made while away beats the deletion. Nothing is dropped on the word of a
snapshot from an older client that does not sync that kind of row, of a folder
locked on the other machine, or of a server restored to an older snapshot.

**What the server cannot do.** It holds everybody's public keys, so nothing it
says about a sender is taken on its word. Who your contacts are, their keys and
what each may do (trust level and permissions) are signed by you into each
contact's attestation; a contact planted in the server's database, or one
raised there to «auto», is a stranger. Everything that travels — folder and
project content, a folder's dissolution, code, notes, skills, a child's pack,
appointments, session turns, your own snapshot — is sealed by its sender,
says inside who wrote it, to whom, about what, when and with a one-time
number, and comes in by one door: opened only with the key you signed for
that sender (your own, for your machines), taken only if its sender has the
right to that very folder, project or session, and never twice. A snapshot
you did not seal, or an older one than you already have, is not merged. A
HOPLITA from before this scheme (federation protocol 4) cannot share with
this one, and a server set to require it tells such a client in words to
update.

### What your contacts DID to what you share

A per-contact timeline: «alice · spreadsheet · 4 commits», «added 4 notes».
Atomic events on write, grouped on read, painted in the contacts tab
(`fed_activity`, `fed_activity_clear`).

It costs the federation nothing new: every fact it needs already crosses the
wire, and the pulls record WHAT they applied as they apply it. No new envelope
type, no new privacy surface. It rides in
the device snapshot because an event is born on whichever machine collected the
envelope, so without that each machine would hold a different HALF of it.
