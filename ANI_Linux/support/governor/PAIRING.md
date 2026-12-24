# Pairing a program with ANI

Any program can talk to ANI through its API (see API.md): a phone app, a script, a home-automation hub. Before it
can, its owner pairs it, the way you pair a Bluetooth device. A fresh ANI trusts no program at all.

## For the person

1. On the computer that runs ANI, open a terminal and run `ani-pair`. It shows a 6-digit code. The code works once,
   for 5 minutes.
2. Type that code into the program you are connecting.
3. Done. The program keeps its own key from now on.

Each program talks to ANI as one person. `ani-pair` pairs it for the owner; `ani-pair NAME` pairs it for NAME (from
`ani-users list`). In the chat, `/pair` pairs a program for whoever is talking, and the owner may type `/pair NAME`
for someone else, but the chat never gives a code for the owner: `/user NAME` has no proof in version 1, so an owner
code is made only by a program run on this computer's own account, like `ani-permissions`.

The program gets answers from that person's memory and may use and see only that person's tools. A program never
chooses its person: anything it sends about who is asking is ignored. If the person is removed with
`ani-users remove`, their programs are removed with them; a new person given the same name later does not inherit
them. Programs paired before this rule are the owner's.

`ani-pair list` (or `/paired` in the chat) lists the paired programs and whom each talks as; in the chat, anyone but
the owner sees only their own. `ani-pair remove <name>` (or `/unpair <name>`) takes a program's access away at
once; in the chat, anyone but the owner can remove only their own.

Every code, pairing, removal and `/user` switch is written to ANI's event log (the person's id and the time, never
the program's name or the code). `ani-events show` lists them apart from the warning signs.

## For people writing a connector

1. **Find ANI.** Browse mDNS / DNS-SD for `_ani._tcp.local` (DISCOVERY.md). Each answer gives the computer's address,
   the API port (SRV) and TXT `name`, `version`, `api`. Or let the person type the address in.
2. **Check it.** `GET /v1/version` needs no key: `{"api": "1", "ani": "<version>", "node": "<computer>"}`.
3. **Pair once.** Ask the person for the code from `ani-pair`, then:

       POST /v1/pair
       {"code": "123456", "client": "my phone"}

   Answer `200 {"token": "...", "client": "my phone", "node": "..."}`. Store the token safely; ANI shows it only
   this once and keeps only its SHA-256 hash. Client names are 1-40 letters, digits, spaces, `.`, `-` or `_`.
   A name that is already paired is refused (`403`, the code stays good): pick another name, or have the person
   remove the old one first. Two programs never share a name.
   Errors: `403 {"error": "no pairing code is active..."}`, `403 {"error": "wrong code"}` (5 wrong tries throw the
   code away), `429` after 10 tries in a minute, `400` for a bad body.
4. **Use the API.** Send the token on every other call:

       Authorization: Bearer <token>

   Without a valid token every path except `/v1/version` and `/v1/pair` answers `401`. If the person unpairs the
   program, its token stops working at once; pair again to get a new one.

Example with curl:

    curl -s localhost:8790/v1/version
    curl -s -X POST localhost:8790/v1/pair -d '{"code":"123456","client":"my script"}'
    curl -s -H "Authorization: Bearer $TOKEN" -X POST localhost:8790/v1/ask -d '{"text":"What time is it?"}'

## Where it listens

On the computer's own loopback (`127.0.0.1:8790`) by default. Your other devices reach it over your own Tailscale
(`ANI_API_BIND=auto`) or an ssh tunnel (SERVER.md); pairing still guards every call. It is never opened on the
home network itself: the API is plain HTTP in version 1, so the code, the token and your chats would be readable
by other computers there. `ANI_API_LAN=1` from earlier versions is gone.
