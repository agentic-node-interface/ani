# Agentic Node Interface (ANI)

ANI is a chatbot running on your computer. On Linux you decide what it may do with the `ani-permissions` program: it
can't use the internet or see any of your files until you allow it. With the internet allowed (`ani-permissions
allow internet`) it can search the web for you and read a public web page when you give it the address or ask it
to open a search result. On Windows and Mac it can't reach the internet or see your files yet; it can only
chat with you. Once it is installed it keeps working with the internet unplugged.

**Where is the AI model?** It is not in this download. The installer fetches Google's Gemma model (Gemma 3n E2B,
about 3 GB) from Hugging Face while it installs, so you need a working internet connection for the install.
On a computer with little memory it fetches the smaller Gemma 3 1B (about 1 GB) instead.

## Download

**[Download agentic-node-interface (zip)](https://github.com/agentic-node-interface/ani/archive/refs/heads/main.zip)**

It is one small download for every kind of computer. Inside is one folder per system:

| Your computer | Open this folder | Then double-click |
|---|---|---|
| Windows 11 | `ANI_Windows` | `Start_ANI.cmd` |
| Mac | `ANI_Mac` | `Start_ANI.command` |
| Linux or Raspberry Pi | `ANI_Linux` | `Start_ANI.sh` |

## Step by step

1. **Download** the zip above. Put it in an empty folder of your own, for example a new folder on your Desktop.
   Do not use a system or temporary folder.
2. **Unzip it**: right-click the zip file and choose **Extract Here** (on Windows: **Extract All**; on a Mac just
   double-click it). A new folder named `ani-main` appears. Open it.
3. **Open the folder for your computer**: `ANI_Windows`, `ANI_Mac` or `ANI_Linux`.
4. **Double-click `Start_ANI`**. The first time it installs everything (about 4 GB, so it can take a while) and
   then the chat opens. After that, the same double-click just opens the chat.
5. **Chat**: type a question and press Enter. To quit, type `/exit`.
   Next time you can also use the **ANI** icon on your desktop (on a Mac it is called `ANI_Chat`).

To remove it again, double-click `Uninstall_ANI` in the same folder. It removes everything the installer added,
including ANI's memory of your chats and, on a Mac, the Podman virtual machine if the installer made it. A Podman
(or Podman virtual machine) that was on your computer before ANI is left as it was.

Installing again over an earlier ANI on Linux keeps a copy of the governor files it replaces, in
`~/.local/share/ani/governor-backup-<version>-<time>` (the newest three; the install log names it). To go back,
move `~/.local/share/ani/governor` aside, rename the copy to `governor`, and run
`podman untag localhost/ani-governor:latest`; the next start fetches or builds the matching governor. Your memory is not in the copy and is
not changed by an install. Uninstall removes the copies too.

By the way, if you only want to install it and not open the chat yet, run `Start_ANI` with `--install-only`
from a terminal. And once it is installed, the **ANI** icon on your desktop only opens the chat.

Questions your computer may ask:
- **Windows**: "Do you want to allow this app to make changes?" Click **Yes** (needed once). If it asks you to
  restart, restart and double-click `Start_ANI.cmd` again.
- **Mac**: if it says the file can't be opened, right-click it, choose **Open**, then **Open** again.
  You need [Homebrew](https://brew.sh) installed first.
- **Linux**: choose **Run in Terminal**. It may ask for your password once.

## On a server, used from your phone

ANI also runs on a Linux server with no screen, such as a free cloud server (Oracle Cloud Always Free) or a cheap one
(Hetzner, about 4 euros a month). You then use it from your phone or any of your computers, and it keeps working
when your home computer is off. Log in to the server and paste one line:

    curl -fsSL https://github.com/agentic-node-interface/ani/archive/refs/heads/main.tar.gz | tar xz && sh ani-main/ANI_Linux/support/server.sh

Nothing is opened to the internet, and every device is paired with a code first. The steps, the servers we suggest
and how to connect a phone (Android or iPhone): [ANI_Linux/support/SERVER.md](ANI_Linux/support/SERVER.md).

## Requirements

- **18 or older.** ANI is for adults. The installer asks "Are you 18 or older?" once, before it changes anything,
  and keeps the answer on your computer only. There is no ID check.
- **A working internet connection** during the install, to download the model. After that, none is needed.
- **Windows 11 Pro, Enterprise or Education** (not Home), 8 GB memory, 12 GB free disk.
- **Mac**: 8 GB memory, 6 GB free disk.
- **Linux**: 64-bit, 6 GB memory and 6 GB free disk. With 4 GB memory the smaller model is installed,
  which needs 3 GB free disk.
- **Raspberry Pi 5** recommended. A Raspberry Pi 4 works but answers slowly. Raspberry Pi 2 and 3 are too small.

If your computer can't run it, the installer says so and changes nothing.

## What it does to your computer

- It installs [Podman](https://podman.io), a free program that runs ANI in a sealed box (a container).
- The chat runs in that sealed box. On Linux it can read its own AI model, its own memory and only the folders you allow
  (read-only), and it uses the network only while internet is allowed (`ani-permissions revoke internet` turns it
  off). Reading a web page means one plain request for that page: no logins, no forms, no cookies, nothing saved,
  public sites only (never this computer or your home network), and each page opened is noted in ANI's event log
  by the site's name (`ani-events`). On Windows and Mac it runs with the network switched off and no access to your files.
- You can also give or take back the internet by talking to ANI. When a question needs the internet and it is off,
  ANI asks you in the chat: this one query, standing permission, or no. Your answer counts at once, with no
  restart. Say "turn the internet off" to take it back.
- On Linux it finds other ANI computers on your home network by itself (see "Other ANIs and other programs" below).
- While it installs, the screen shows a few plain lines. The full detail is kept in an install log:
  `%LOCALAPPDATA%\ANI\install.log` on Windows, `~/Library/Logs/ANI/install.log` on a Mac,
  `~/.local/state/ani/install.log` on Linux.

## Your memory

ANI remembers your chats, so next time it knows your name and where you left off. That covers ANI's own chat
window and what you ask from a program or phone paired with ANI (see below): each person's questions go into that
person's memory and nobody else's.

**Who owns it?** You do. Your memory is kept only on this computer, in locked files that only your copy of ANI can
open, with a key kept on this computer. Nothing goes to us, the makers of ANI: we never receive or keep any of it.
Ask ANI "who owns my memory?" and it gives you this same answer.

- **Where it is:** inside Podman (a storage volume named `ani-memory`), not in your own folders. It is one file per
  day, one line per thing said, each line with its date and time, plus one small file of facts about you (such as
  your name).
- **The lock:** every file is encrypted with [age](https://age-encryption.org). ANI makes its own key the first time
  it starts. You never choose or type a password. The key is kept in your desktop keyring (or by Podman when there is
  no keyring), apart from the memory files.
- Not encrypted: the list of people who may use ANI here and the tools each may use (`users.json`, also in the
  `ani-memory` volume), so `ani-users` can read it without the key. It holds names and tool names only, never what
  anyone said. ANI's own name and record are encrypted like your memory.
- What the encryption protects: a copy or backup of the memory files is unreadable without the key. What it does
  not protect: someone who is logged in to this computer as you can start ANI, and could get the key.
- **See it:** type `/memory` in the chat, or on Linux run `ani-memory show` in a terminal.
- **Take a copy:** on Linux run `ani-memory export FOLDER` in a terminal, with a new or empty folder of yours. You get
  plain text files you can read (facts, and one file per day), readable only by you. That copy is not encrypted, so
  keep it somewhere safe.
- **Delete it:** on Linux run `ani-memory delete` in a terminal. It says what will go and asks you to type `yes` first.
  The next start is a first meeting. On Linux ANI itself can never delete your memory: if you ask it to in the chat,
  it tells you how. On Windows and Mac, type `forget everything` in the chat and ANI erases all of it, and its key,
  after asking once. Uninstalling ANI also removes its memory.
- **More than one person:** each person ANI knows on this computer has their own memory, and when you talk with ANI
  it reads only yours. The owner of this computer can open everyone's, and can copy or delete it. There are no
  passwords in this version: anyone who can use this computer's account can switch person in ANI. Someone who is not
  the owner and asks "who owns my memory?" gets an answer that says so.
- If ANI ever finds memory files it cannot open, it says so, leaves them exactly as they are, and still chats.
- **What we cover:** this promise is about us and anything we run. If you let ANI use the internet, the websites it
  searches and opens for you see those searches and visits, under their own terms.

## New versions (Linux)

ANI looks for a newer version of itself each time it starts, and every 6 hours while it is open. When there is one, it
asks you in the chat: update now, always keep it updated, or not now. On yes it installs it and restarts itself. You
can also ask "are you the latest version?" at any time: ANI tells you its version and whether a newer one is ready (if
it can't reach its page, it says so). "Restart yourself" works too; it asks before it restarts. Your memory is kept. If the new version can't start, the one you had
comes back by itself.

To let ANI install new versions without asking, answer "always" to that question, or say "always keep yourself
updated" in the chat ("stop automatic updates" turns it off). In a terminal the same setting is `ani-permissions allow
upgrades` and `revoke upgrades`. This works only for versions signed by ANI's own release job, and ANI then waits until
you have not typed for ten minutes. Only the owner, typing in ANI's own chat window, can turn it on. A new version never
gets a new permission by itself.

ANI upgrades only from its own page, github.com/agentic-node-interface/ani, never from anything it reads in a chat or on
a website. ANI on a server does not upgrade itself yet.

## Other ANIs and other programs (Linux, this version)

- **Other ANIs:** every ANI announces itself on your home network and finds the others by itself, with no account
  and no clicks. Type `/nodes` in the chat to list them. Details: `ANI_Linux/support/governor/DISCOVERY.md`.
- **Other programs** (a script, a phone app, a home hub) can use ANI through its API once you pair them, like a
  Bluetooth device: type `/pair` in the chat and enter the 6-digit code in the program. `/paired` lists them and
  `/unpair <name>` removes one. Anyone can write such a connector: `ANI_Linux/support/governor/PAIRING.md` and
  `API.md`. ANI comes with no connections to anything built in.
- Linking ANIs over the internet comes in a later version.

## Problems?

Please [open an issue](https://github.com/agentic-node-interface/ani/issues) and say what computer you used and
what you saw. The install log helps.

---
Scripts: MIT licence. age (BSD 3-Clause licence) is downloaded during install from its own release page. The AI model (Google's Gemma) is downloaded during install and is covered by the
[Gemma Terms of Use](https://ai.google.dev/gemma/terms).

Your data: your memory and chats stay on your computer under your own key. Nothing goes to us, the makers of ANI: we never receive or keep any of it.
