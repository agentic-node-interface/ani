# ANI local discovery

ANI computers on the same home network find each other by themselves, with no account, no server and no clicks.
This is how ANI version 1 links its computers. Linking over the internet comes in a later version.

## The service name: `_ani._tcp.local` (LOCKED)

Every ANI advertises itself, and looks for other ANIs, under the mDNS / DNS-SD service type **`_ani._tcp.local`**.

- **This name never changes.** Every ANI release, old and new, must use exactly this name, or ANIs of different
  versions would stop seeing each other. Locked by Phil, 2026-12-14.
- It is a service label, not a file. Any mDNS tool can see it, for example `avahi-browse -rt _ani._tcp` on Linux or
  `dns-sd -B _ani._tcp` on a Mac.
- No one has to approve a name on a home network. A later step may register it with IANA's service-name list so no
  other program claims it.

## What each ANI announces

| Field | Where | Meaning |
|---|---|---|
| instance name | DNS-SD name | the computer's short name, e.g. `trailblazer._ani._tcp.local` (a clash gets ` (2)` added) |
| address | A record | the computer's home-network IPv4 address (no VPN, tunnel, tailnet or container addresses) |
| port | SRV record | the ANI API port, 8790 by default |
| `name` | TXT | the computer's short name |
| `version` | TXT | the ANI version, from manifest.json |
| `api` | TXT | the ANI API version, `1` |

TXT keys may be added in later versions; these three are never removed or renamed.

## How it runs

`run_pod.sh` starts one small extra container, `<pod>-discovery`, on the computer's own network (mDNS is multicast,
which cannot leave the pod's private network). It only speaks mDNS on UDP port 5353 and serves nothing else. It
writes the ANIs it sees to a shared volume (`ani-discovery`), read by the console.

- In the console, type **`/nodes`** to list the ANI computers on this network (name, address, port, version).
- `ANI_DISCOVERY=0` turns discovery off. `ANI_NETWORK=none` (no network at all) turns it off too.
- Test from any computer: `python3 discovery.py --list` (needs `pip install zeroconf`).

Built on python-zeroconf (LGPL-2.1, github.com/python-zeroconf/python-zeroconf).

Note for version 1: the API listens on the computer's loopback only by default, so other ANIs and devices can see
this one but cannot ask it anything. The API is never opened on the home network (it is plain HTTP in version 1);
your own devices reach it over Tailscale or an ssh tunnel, guarded by pairing (PAIRING.md).
