# ANI API, version 1

The communications channel for reaching your own ANI from your own devices. Plain HTTP with JSON bodies.

## Where it listens

- On the computer running ANI: `http://127.0.0.1:8790` (loopback only, nothing else on your network can reach it).
- On your other devices: over your own Tailscale (start ANI with `ANI_API_BIND=auto`, or name this computer's own
  Tailscale address), or through an ssh tunnel (SERVER.md has both). Never on the home network itself: the API is
  plain HTTP in v1, so another computer on that network could read your questions, ANI's answers from memory and
  the program's token. `ANI_API_LAN=1` from earlier versions is gone; any other address in `ANI_API_BIND` is
  refused and ANI says so.
- Every call except `GET /v1/version` and `POST /v1/pair` needs a paired program's token
  (`Authorization: Bearer <token>`), otherwise `401`. How to pair: PAIRING.md.
- A token whose person was removed (`ani-users remove`), or removed and added again under the same name, gets `403`
  on every call: pair the program again.
- `POST /v1/pair` answers `429` after 10 tries in a minute.
- Only a person's own paired devices get answers from that person's memory. No one else's computer does.

## Endpoints

| Method | Path | Returns |
|---|---|---|
| GET | `/v1/version` | `{"api": "1", "ani": "<version>", "node": "<computer>"}` (no token needed) |
| POST | `/v1/pair` | body `{"code": "123456", "client": "<name>"}`, returns `{"token", "client", "node"}` (no token needed, see PAIRING.md) |
| GET | `/v1/tools` | `{"tools": [{"name", "state", "meaning"}, ...]}`: the tools in the paired person's own list |
| GET | `/v1/tools/<name>` | `{"name", "kind", "state", "meaning"}` for a tool in the paired person's list (403 otherwise). Never its `config` or `reason`: those hold the Tailscale login address, shared folder names and the host's link name |
| GET | `/v1/nodes` | needs the `nodes` tool for the paired person (403 otherwise); `{"nodes": [{"name", "tailnet_name", "has_ani_pod", "reachable", "last_seen"}, ...], "local": [{"name", "ip", "port", "version", "api", "this_computer", "last_seen"}, ...], "local_note"}`: `local` = ANIs found on the home network (DISCOVERY.md) |
| GET | `/v1/tailscale` | needs the `tailscale` tool (403 otherwise); parked (Tailscale is off in v1): `{"present", "signed_in", "state", "login_url", "message", "ani_nodes"}` |
| POST | `/v1/tailscale/link` | needs the `tailscale` tool (403 otherwise); parked: the same keyless link step as the model's `tailscale` tool; returns the login link or "Already linked" |
| POST | `/v1/ask` | body `{"text": "your question"}`, returns `{"answer": "...", "tool": "<tool used or null>", "sources": ["https://...", ...], "remembered": true}`; `sources` is the governor's own list for a web search, or the one page it opened (`tool` is `web_fetch`: the question named a web address, or asked to open a search result); empty otherwise, never taken from the model's text; `remembered`: `true` = this turn is in ANI's memory, `false` = memory cannot be written right now and the turn is only held until it can be (lost if ANI stops first), `null` = a turn that is never kept (asking or giving ANI's name). In server mode it also has `"memory"`: the state from `/v1/memory`, so a page sees at once that memory is locked |
| GET | `/v1/memory` | `{"key": "person" or "computer", "state": "open", "locked" or "new", "can_unlock": true or false}`. `key: "person"` = server mode: the memory key is kept by the person, not on the server (SERVER.md, "Your key"). Never the key itself, never memory text |
| POST | `/v1/unlock` | server mode, the owner's device only (403 for anyone else, 409 on a desktop). `{"key": "AGE-SECRET-KEY-1..."}` opens memory after a start: the key is checked against the memory, then kept in the server's RAM only until ANI stops; a key that does not open it is refused (403) and not kept; `429` after 10 tries in a minute. `{"new": true}` on a server with no memory yet: ANI makes a key, keeps it in RAM and answers it ONCE as `"key"`, for the device to keep (409 when memory or a key exists). Returns `{"state": "open", "held_saved"}`: `held_saved` = the turns asked while locked are written now |

Tool states: 1 not there, 2 there but off, 3 on but not working now, 4 ready (tested just now), 5 ready and used before.

Questions go through the same checks and tools as the chat window, and they are remembered for the paired person,
by the same save rule as the chat window (an answer made from a web search or a web page is not kept, only the question). The API
itself never writes a person's memory files; the memory is read-only for it. It saves each turn at once, encrypted,
in one folder of its own (`/memory/unresolved`), tagged with the person it belongs to, and answers the next
question with it in mind. The one writer then moves it into that person's memory: the chat window (when it opens,
when you switch person, and after each turn typed in it) and every start of ANI (on a server, which has no chat
window, that start is the writer). Until it is moved, a turn asked over the API does not show in `/memory` or
`ani-memory show`. One person's turns are never moved into, or read for, another person's memory. The API reads the
memory as it is now: a fact removed with `/forget` in the chat is gone from the API's
answers at the next question. The chat window's web-answer rules hold here too: a site named with a subject is searched and its page opened; "sure" after ANI offered to search, and a price question, run the search (ANI's last answer over the API counts as the line before for 30 minutes, for that person only); an answer that says it searched when nothing ran is followed by the search, or by the plain statement that nothing was searched; a $ price with no currency gets ANI's note. With the internet off, a question that needs it (a search or a web page) gets ANI's question back, as
in the chat ("this one query, or standing permission?"); the next message is read as the answer (once / standing /
no). Only the owner's answer turns it on. Over the API a standing permission cannot be saved (memory is read-only
here), so it counts for one question and ANI says so; give standing permission in the chat window. Warning signs seen over the API are counted by `ani-events` too.

## Opening the console

On trailblazer: `sh ~/ani-governor-v1/ANI_Linux/support/governor/ani_console.sh` starts the pod and opens the chat;
`/exit` closes it and stops the pod.

## Linking ANI computers

v1 (Phil, 2026-12-14 17:55): ANI computers find each other by local discovery on the same home network (mDNS),
no Tailscale, no server, no clicks. The service name is `_ani._tcp.local`, LOCKED: see DISCOVERY.md. Console: `/nodes`. Linking over the internet comes in a later version. The keyless
Tailscale login link (with a QR code in the console) is parked behind `ANI_TAILSCALE=1`, off by default.
Installer hook for linking: TODO, later.

## Example

```
# once: run ani-pair on this computer (it shows the code), then
TOKEN=$(curl -s -X POST http://127.0.0.1:8790/v1/pair -d '{"code": "123456", "client": "my script"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')
curl -s -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8790/v1/tools
curl -s -H "Authorization: Bearer $TOKEN" -X POST http://127.0.0.1:8790/v1/ask -H 'Content-Type: application/json' -d '{"text": "What is the date today?"}'
```

## Versions

The version is in the path. A change that breaks a client gets a new path (`/v2/...`); `/v1` keeps working.
