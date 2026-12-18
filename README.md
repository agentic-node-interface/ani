# Agentic Node Interface (ANI)

ANI is a chatbot running on your computer. On Linux you decide what it may do with the `ani-permissions` program: by
default it may use the internet (to check it is online and to search the web for you), and it can't see any of your
files until you allow a folder. On Windows and Mac it can't reach the internet or see your files yet; it can only
chat with you. Once it is installed it keeps working with the internet unplugged.

**Where is the AI model?** It is not in this download. The installer fetches Google's Gemma model (Gemma 3n E2B,
about 3 GB) from Hugging Face while it installs, so you need a working internet connection for the install.
On a computer with little memory it fetches the smaller Gemma 3 1B (about 1 GB) instead.

## Download

**[Download agentic-node-interface (zip)](https://github.com/phillipabell/agentic-node-interface/archive/refs/heads/main.zip)**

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
   double-click it). A new folder named `agentic-node-interface-main` appears. Open it.
3. **Open the folder for your computer**: `ANI_Windows`, `ANI_Mac` or `ANI_Linux`.
4. **Double-click `Start_ANI`**. The first time it installs everything (about 4 GB, so it can take a while) and
   then the chat opens. After that, the same double-click just opens the chat.
5. **Chat**: type a question and press Enter. To quit, type `/exit`.
   Next time you can also use the **ANI** icon on your desktop.

To remove it again, double-click `Uninstall_ANI` in the same folder. It removes everything the installer added,
including ANI's memory of your chats.

By the way, if you only want to install it and not open the chat yet, run `Start_ANI` with `--install-only`
from a terminal. And once it is installed, the **ANI** icon on your desktop only opens the chat.

Questions your computer may ask:
- **Windows**: "Do you want to allow this app to make changes?" Click **Yes** (needed once). If it asks you to
  restart, restart and double-click `Start_ANI.cmd` again.
- **Mac**: if it says the file can't be opened, right-click it, choose **Open**, then **Open** again.
  You need [Homebrew](https://brew.sh) installed first.
- **Linux**: choose **Run in Terminal**. It may ask for your password once.

## Requirements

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
  off). On Windows and Mac it runs with the network switched off and no access to your files.
- On Linux it finds other ANI computers on your home network by itself (see "Other ANIs and other programs" below).
- While it installs, the screen shows a few plain lines. The full detail is kept in an install log:
  `%LOCALAPPDATA%\ANI\install.log` on Windows, `~/Library/Logs/ANI/install.log` on a Mac,
  `~/.local/state/ani/install.log` on Linux.

## ANI's memory

ANI remembers your chats, so next time it knows your name and where you left off.

- The memory is kept on this computer only, inside Podman (a storage volume named `ani-memory`), not in your
  own folders. The memory never leaves this computer.
- It is one file per day, one line per thing said, each line with its date and time, plus one small file of
  facts about you (such as your name).
- Every file is encrypted with [age](https://age-encryption.org). ANI makes its own key the first time it starts.
  You never choose or type a password. The key is kept in your desktop keyring (or by Podman when there is no
  keyring), apart from the memory files.
- What the encryption protects: a copy or backup of the memory files is unreadable without the key. What it does
  not protect: someone who is logged in to this computer as you can start ANI, and could get the key.
- ANI never erases its memory itself. To delete all of it and its key, run `ani-memory delete` in a terminal
  (Linux): it says what will go, and deletes only after you type `yes`. The next start is a first meeting.
- Type `/memory` to see what ANI remembers. In a terminal (Linux), `ani-memory show` prints it too, and
  `ani-memory export FOLDER` saves a copy as plain text files (facts, and one file per day) in a new or empty
  folder, readable only by you. That copy is not encrypted, so keep it somewhere safe.
- If ANI ever finds memory files it cannot open, it says so, leaves them exactly as they are, and still chats.

## Other ANIs and other programs (Linux, this version)

- **Other ANIs:** every ANI announces itself on your home network and finds the others by itself, with no account
  and no clicks. Type `/nodes` in the chat to list them. Details: `ANI_Linux/support/governor/DISCOVERY.md`.
- **Other programs** (a script, a phone app, a home hub) can use ANI through its API once you pair them, like a
  Bluetooth device: type `/pair` in the chat and enter the 6-digit code in the program. `/paired` lists them and
  `/unpair <name>` removes one. Anyone can write such a connector: `ANI_Linux/support/governor/PAIRING.md` and
  `API.md`. ANI comes with no connections to anything built in.
- Linking ANIs over the internet comes in a later version.

## Problems?

Please [open an issue](https://github.com/phillipabell/agentic-node-interface/issues) and say what computer you used and
what you saw. The install log helps.

---
Scripts: MIT licence. age (BSD 3-Clause licence) is downloaded during install from its own release page. The AI model (Google's Gemma) is downloaded during install and is covered by the
[Gemma Terms of Use](https://ai.google.dev/gemma/terms).
