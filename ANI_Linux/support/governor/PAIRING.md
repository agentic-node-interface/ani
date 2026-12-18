# Pairing a program with ANI

Any program can talk to ANI through its API (see API.md): a phone app, a script, a home-automation hub. Before it
can, its owner pairs it, the way you pair a Bluetooth device. A fresh ANI trusts no program at all.

## For the person

1. In the ANI console, type `/pair`. ANI shows a 6-digit code. It works once, for 5 minutes.
2. Type that code into the program you are connecting.
3. Done. The program keeps its own key from now on.

Each program talks to ANI as one person. `/pair` pairs it for whoever is at the console (the owner, unless someone
typed `/user NAME`); `/pair NAME` pairs it for NAME, and only the owner may do that. The program then gets answers
from that person's memory and may use only that person's tools. A program never chooses its person: anything it sends
about who is asking is ignored. If the person is later removed with `ani-users remove`, the program is refused until it
is paired again. Programs paired before this rule are the owner's.

`/paired` lists the paired programs and whom each talks as. `/unpair <name>` takes a program's access away at once.

## For people writing a connector

1. **Find ANI.** Browse mDNS / DNS-SD for `_ani._tcp.local` (DISCOVERY.md). Each answer gives the computer's address,
   the API port (SRV) and TXT `name`, `version`, `api`. Or let the person type the address in.
2. **Check it.** `GET /v1/version` needs no key: `{"api": "1", "ani": "<version>", "node": "<computer>"}`.
3. **Pair once.** Ask the person for the code from `/pair`, then:

       POST /v1/pair
       {"code": "123456", "client": "my phone"}

   Answer `200 {"token": "...", "client": "my phone", "node": "..."}`. Store the token safely; ANI shows it only
   this once and keeps only its SHA-256 hash. Client names are 1-40 letters, digits, spaces, `.`, `-` or `_`.
   Pairing again under the same name replaces the old token.
   Errors: `403 {"error": "no pairing code is active..."}`, `403 {"error": "wrong code"}` (5 wrong tries throw the
   code away), `400` for a bad body.
4. **Use the API.** Send the token on every other call:

       Authorization: Bearer <token>

   Without a valid token every path except `/v1/version` and `/v1/pair` answers `401`. If the person unpairs the
   program, its token stops working at once; pair again to get a new one.

Example with curl:

    curl -s localhost:8790/v1/version
    curl -s -X POST localhost:8790/v1/pair -d '{"code":"123456","client":"my script"}'
    curl -s -H "Authorization: Bearer $TOKEN" -X POST localhost:8790/v1/ask -d '{"text":"What time is it?"}'

## Where it listens

On the computer's own loopback (`127.0.0.1:8790`) by default. Starting ANI with `ANI_API_LAN=1` opens the port to
the home network, so programs on other devices can reach it; pairing still guards every call. Plain HTTP in
version 1: the code and the token cross the home network unencrypted, so open it only on a network you trust.
