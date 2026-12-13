# Agentic Node Interface (ANI)

Talk with an AI that runs entirely on your own computer. Once it is installed it keeps working with the internet unplugged.

**Where is the AI model?** It is not in this download. The installer fetches Google's Gemma model (Gemma 3n E2B,
about 3 GB) from Hugging Face while it installs, so you need a working internet connection for the install.
On a computer with little memory it fetches the smaller Gemma 3 1B instead.

## Download

| Your computer | Download | Then double-click |
|---|---|---|
| Windows 11 | [agentic-node-interface.zip](https://github.com/phillipabell/agentic-node-interface/archive/refs/heads/main.zip) | `ANI_Chat_Windows.cmd` |
| Mac | [agentic-node-interface.zip](https://github.com/phillipabell/agentic-node-interface/archive/refs/heads/main.zip) | `ANI_Chat_Mac.command` |
| Linux or Raspberry Pi | [agentic-node-interface.zip](https://github.com/phillipabell/agentic-node-interface/archive/refs/heads/main.zip) | `ANI_Chat_Linux.sh` |

## Four steps

1. **Download** the zip above and unzip it.
2. **Install and open**: double-click the file for your computer. The first time it installs everything (about 4 GB,
   so it can take a while), then the chat opens. After that, the same double-click just opens the chat.
3. **Chat**: type a message and press Enter. To quit, press Ctrl+C. Next time you can also use the **ANI Chat** icon
   on your desktop.
4. **Delete**: double-click `Uninstall_Windows.cmd`, `Uninstall_Mac.command` or `Uninstall_Linux.sh`.
   It removes everything the installer added.

Questions your computer may ask:
- **Windows**: "Do you want to allow this app to make changes?" Click **Yes** (needed once). If it asks you to
  restart, restart and double-click again.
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

## Problems?

Please [open an issue](https://github.com/phillipabell/agentic-node-interface/issues) and say what computer you used and
what you saw.

---
Scripts: MIT licence. The AI model (Google's Gemma) is downloaded during install and is covered by the
[Gemma Terms of Use](https://ai.google.dev/gemma/terms).
