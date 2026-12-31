# ANI on a server

You can run ANI on a computer with no screen: a free or cheap cloud server, or an old computer at home. ANI then
runs all day, and you talk to it from your phone or your other computers through its own page. It keeps working
when your home computer is off or your power is out.

It is the same ANI as on a desktop: the model runs in its sealed box with no network, and nothing goes to us, the
makers of ANI. One thing differs: the key to your memory stays with you, on your own device. The server keeps
only the encrypted memory, which nobody can read without that key (see "Your key" below).

## What you need

A 64-bit Linux server (Intel/AMD or Arm) with **6 GB of memory and 6 GB of free disk**, running Ubuntu, Debian or
Fedora. With 4 GB of memory the smaller model is installed by itself.

Two servers we suggest:

| Server | Cost | Notes |
|---|---|---|
| Oracle Cloud "Always Free" Arm (VM.Standard.A1.Flex, 1 core or more, 6 GB or more, Ubuntu 24.04) | Free | Oracle is often out of free Arm servers in a region; you may have to try again over several days. |
| Hetzner CAX11 (2 Arm cores, 4 GB, Ubuntu 24.04) | About 4 euros a month | Ready in a minute. Gets the smaller model (4 GB). The CAX21 (8 GB) runs the standard one. |

An old computer or a Raspberry Pi 5 at home works the same way (it does not help in a power cut, of course).

## Install: one line

Log in to the server (`ssh USER@SERVER`) and paste this:

    curl -fsSL https://github.com/agentic-node-interface/ani/archive/refs/heads/main.tar.gz | tar xz && sh ani-main/ANI_Linux/support/server.sh

It installs Podman if needed, downloads the model (about 3 GB), and starts ANI as a service of your user. From then
on ANI starts by itself whenever the server restarts. It takes 5 to 15 minutes. When it ends it tells you where
ANI's page is.

**Logged in as root?** (Hetzner logs you in as root.) ANI runs as an ordinary user, never as root. Make one, give
it your login key, then log in as that user and paste the line above:

    adduser --disabled-password --gecos '' ani
    echo 'ani ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/ani
    rsync --archive --chown=ani:ani ~/.ssh /home/ani

Then `ssh ani@SERVER`. The second line lets the installer install Podman; when ANI is running you can take it away
again with `sudo rm /etc/sudoers.d/ani`.

## Nothing is open to the internet

ANI does not open a port to the internet, and you should not open one for it in your cloud provider's firewall.
Its page listens on the server itself only (`127.0.0.1:8790`), or on the server's Tailscale address when you use
Tailscale (below). On top of that, every device must be paired with a 6-digit code before it can ask anything.

## From a computer: an ssh tunnel

Nothing more to install. On your own computer:

    ssh -L 8790:127.0.0.1:8790 USER@SERVER

Leave that window open, and open **http://localhost:8790/** in your browser.

## From your phone: Tailscale

[Tailscale](https://tailscale.com) is a free private network between your own devices. It works on Android and on
iPhone. Your phone runs nothing but the Tailscale app and its browser; ANI itself runs on the server.

1. On the server:

       curl -fsSL https://tailscale.com/install.sh | sh
       sudo tailscale up

   Open the link it shows and sign in (this makes your Tailscale account if you have none).
2. On the phone: install the Tailscale app and sign in with the same account.
3. On the server: `systemctl --user restart ani`. ANI's page now listens on the server's Tailscale address. See it
   with `tailscale ip -4`.
4. On the phone, open `http://THAT-ADDRESS:8790/` in the browser.

Only devices signed in to your own Tailscale can reach that address. If you already use Tailscale with access
rules of your own, the phone also needs a rule that lets it reach the server on port 8790 (a new Tailscale account
needs nothing).

## Pair a device

The first time a device opens the page it asks for a code. On the server run:

    ~/.local/bin/ani-pair

Type the 6-digit code into the page within 5 minutes. The device stays paired. `ani-pair list` shows the paired
devices and `ani-pair remove NAME` takes one away.

## Your key

ANI keeps your memory encrypted. On a server, the key to it is **never kept on the server**: whoever runs the
server or breaks into it finds only encrypted files.

- **The first time** your own device (the first one you pair, the owner's) opens the page, ANI makes the key and
  the page keeps it in that browser. The page shows it once: save a copy where only you can get at it, such as a
  password manager. Without the key the memory cannot be read by anyone, you and us included.
- **After every start of the server** (a restart, an update, a power cut at home) memory is locked. Open the page
  on that device and it sends the key by itself; on a new phone, paste the key into the page. Until then ANI still
  answers, without memory, and keeps what you ask in mind until memory is open.
- While ANI runs, the key is held in the server's RAM only (a tmpfs folder), never written to its disk, and it is
  removed when ANI stops. Someone who controls the running server could still read RAM; a server with swap could
  in rare cases page it out to disk. A server with no swap (most cloud server images have none) avoids that.
- Only the owner's paired devices can open memory. Other people you pair can ask, but not unlock.
- **Chatting in a terminal on the server** (`ani-chat`) asks you to paste the key; it is not shown and not kept.
- **From an earlier ANI?** It kept the key in Podman's store on the server. ANI still opens memory with it, and
  warns at every start. To move it to your device: run `~/.local/bin/ani-server key move` in your own ssh window.
  It shows the key once, and takes it off the server only after you type `saved`.
  `~/.local/bin/ani-server key` tells you where the key is now.

## Good to know

- **Speed.** The first answer after a start can take a minute or two. After that, a server with one Arm core
  answers a short question in about 10 to 15 seconds. More cores are faster.
- **Memory of your chats.** ANI remembers what you ask through the page: your name, what you told it to remember
  and where you left off, for each paired person separately. An answer made from a web search or a web page is not kept, only
  your question. To look at your memory or remove a fact, chat in a terminal on the server:
  `systemctl --user stop ani`, then `~/.local/bin/ani-chat` (`/memory`, `/forget WORDS`; it asks for your key),
  and afterwards `systemctl --user start ani`.
- **What ANI may do.** `~/.local/bin/ani-permissions` shows it and changes it (for example
  `ani-permissions revoke internet`). The service starts again by itself with the new settings.
- **Is it running?** `systemctl --user status ani`. Its messages: `journalctl --user -u ani`.
- **Stop it:** `systemctl --user stop ani`. **Start it:** `systemctl --user start ani`.
- **A newer ANI:** paste the install line again. The model is not downloaded twice and ANI's memory is kept.
- **Or let ANI keep itself current:** `~/.local/bin/ani-permissions allow upgrades`. ANI then looks for a newer
  version every 6 hours and at every start, and installs it by itself. Only versions signed by ANI's release job
  are taken, and your memory is kept. A start locks memory until your device opens it again, so ANI never
  restarts for a new version while your memory is open or a question is waiting to be saved: the version then
  installs at the next start, and `journalctl --user -u ani` says it is ready (`systemctl --user restart ani`
  installs it at once). One exception, a fraction of a second wide: ANI looks once more just before it stops for
  the new version, and a question that arrives in that moment is cut off unanswered (ask it again), and your device
  opening memory in that moment has to open it again after the start. A new version that cannot answer is taken
  out again by itself after two starts.
  Switch it off with `ani-permissions revoke upgrades`. A server installed before this was added gets it by
  pasting the install line once more.
- **Remove it:** `sh ani-main/ANI_Linux/Uninstall_ANI.sh`. It removes the service, the model and ANI's memory.
  The key is on your device; with the memory gone it opens nothing, and you can delete it there.
