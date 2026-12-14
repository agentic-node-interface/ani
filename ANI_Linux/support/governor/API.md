# ANI API, version 1

The communications channel for reaching your own ANI from your own devices. Plain HTTP with JSON bodies.

## Where it listens

- On the computer running ANI: `http://127.0.0.1:8790` (loopback only, nothing else on your network can reach it).
- On your other devices: through your own tailnet, once you turn on serving in ANI's Tailscale container. Off by default.
- There is no sign-in in version 1. Anyone who can reach the address can ask. Keep it on loopback and your own tailnet.

## Endpoints

| Method | Path | Returns |
|---|---|---|
| GET | `/v1/version` | `{"api": "1", "ani": "<version>", "node": "<computer>"}` |
| GET | `/v1/tools` | `{"tools": [{"name", "state", "meaning"}, ...]}`: the tool index |
| GET | `/v1/tools/<name>` | the full record of one tool, including its `config` |
| GET | `/v1/nodes` | `{"nodes": [{"name", "tailnet_name", "has_ani_pod", "reachable", "last_seen"}, ...]}` |
| GET | `/v1/tailscale` | parked (Tailscale is off in v1): `{"present", "signed_in", "state", "login_url", "message", "ani_nodes"}` |
| POST | `/v1/tailscale/link` | parked: the same keyless link step as the model's `tailscale` tool; returns the login link or "Already linked" |
| POST | `/v1/ask` | body `{"text": "your question"}`, returns `{"answer": "...", "tool": "<tool used or null>"}` |

Tool states: 1 not there, 2 there but off, 3 on but not working now, 4 ready (tested just now), 5 ready and used before.

Questions go through the same checks and tools as the chat window. In version 1 the API reads ANI's memory but does
not add to it.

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
curl -s http://127.0.0.1:8790/v1/tools
curl -s -X POST http://127.0.0.1:8790/v1/ask -H 'Content-Type: application/json' -d '{"text": "What is the date today?"}'
```

## Versions

The version is in the path. A change that breaks a client gets a new path (`/v2/...`); `/v1` keeps working.
