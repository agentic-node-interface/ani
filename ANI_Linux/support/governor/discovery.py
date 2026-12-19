"""ANI local discovery (v1 node linking, Phil 2026-12-14 17:55): ANI computers on the same home network find each
other by mDNS / DNS-SD, with no account, server or clicks.

The service type is LOCKED: _ani._tcp.local. Every ANI release advertises and browses exactly this name, so it never
changes (see DISCOVERY.md). Built on python-zeroconf (LGPL, github.com/python-zeroconf/python-zeroconf).

Runs as its own container on the HOST network (multicast cannot leave the pod's private network): run_pod.sh starts
it as <pod>-discovery. It advertises this ANI and writes the ANIs it sees to /discovery/nodes.json, which the
governor reads for the /nodes console command.

    python3 discovery.py            advertise + browse, keep nodes.json fresh (the container's job)
    python3 discovery.py --list     browse for a few seconds and print what was found (a test from any computer)
"""
import json
import os
import re
import signal
import socket
import sys
import time

import safetext

SERVICE = "_ani._tcp.local."          # LOCKED, never change: every ANI looks for exactly this name
OUT = os.environ.get("ANI_DISCOVERY_FILE", "/discovery/nodes.json")
NAME = os.environ.get("ANI_NODE") or socket.gethostname().split(".")[0]
PORT = int(os.environ.get("ANI_API_PORT", "8790"))


def version():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "manifest.json")) as f:
            return json.load(f).get("version", "")
    except (OSError, ValueError):
        return ""


def lan_addresses():
    """This computer's IPv4 home-network addresses: no loopback, container bridges, VPN tunnels or tailnet (100.64/10)."""
    import ifaddr
    out = []
    for a in ifaddr.get_adapters():
        if a.nice_name.startswith(("lo", "podman", "docker", "veth", "cni", "tailscale", "virbr", "br-",
                                   "wg", "tun", "tap", "nordlynx", "nordtun", "ppp", "proton")):
            continue
        for ip in a.ips:
            if isinstance(ip.ip, str) and ip.network_prefix >= 31:     # point-to-point tunnels (/32) are not a LAN
                continue
            if isinstance(ip.ip, str) and not ip.ip.startswith(("127.", "169.254.")):
                first, second = (int(x) for x in ip.ip.split(".")[:2])
                if first == 100 and 64 <= second <= 127:
                    continue
                out.append(ip.ip)
    return out


def text(props, key):
    v = (props or {}).get(key.encode())
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else ""


class Seen:
    def __init__(self, zc, me=None):
        self.zc, self.me, self.found = zc, me, {}

    def add_service(self, zc, type_, name):
        self.update_service(zc, type_, name)

    def update_service(self, zc, type_, name):
        info = zc.get_service_info(type_, name, timeout=3000)
        if info is None:
            return
        self.found[name] = {"name": text(info.properties, "name") or name.split(".")[0],
                            "ip": [a for a in info.parsed_addresses() if ":" not in a],
                            "port": info.port, "version": text(info.properties, "version"),
                            "api": text(info.properties, "api"), "this_computer": name == self.me,
                            "last_seen": time.strftime("%Y-%m-%d %H:%M:%S")}

    def remove_service(self, zc, type_, name):
        self.found.pop(name, None)


def write(found):
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".new"
    with open(tmp, "w") as f:
        json.dump({"updated": time.strftime("%Y-%m-%d %H:%M:%S"), "service": SERVICE,
                   "nodes": sorted(found.values(), key=lambda n: (not n["this_computer"], n["name"]))}, f, indent=1)
    os.replace(tmp, OUT)


def serve():
    from zeroconf import IPVersion, ServiceBrowser, ServiceInfo, Zeroconf
    addrs = lan_addresses()
    zc = Zeroconf(ip_version=IPVersion.V4Only)
    me = "%s.%s" % (NAME, SERVICE)
    info = ServiceInfo(SERVICE, me, port=PORT, addresses=[socket.inet_aton(a) for a in addrs],
                       properties={"name": NAME, "version": version(), "api": "1"}, server=NAME + ".local.")
    zc.register_service(info, allow_name_change=True)
    me = info.name                      # a clash with another ANI of the same name gets " (2)" added by zeroconf
    seen = Seen(zc, me)
    ServiceBrowser(zc, SERVICE, seen)
    signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))  # podman stop: say goodbye
    print("ANI discovery: advertising %s on %s port %d" % (me, ", ".join(addrs) or "no address", PORT), flush=True)
    try:
        while True:
            write(seen.found)
            time.sleep(5)
    except KeyboardInterrupt:
        pass
    finally:
        zc.unregister_service(info)
        zc.close()


def browse(seconds=6):
    from zeroconf import IPVersion, ServiceBrowser, Zeroconf
    zc = Zeroconf(ip_version=IPVersion.V4Only)
    seen = Seen(zc)
    ServiceBrowser(zc, SERVICE, seen)
    time.sleep(seconds)
    zc.close()
    return list(seen.found.values())


def read(path=OUT, stale=60):
    """The nodes file as the governor sees it: (list of nodes, None) or (None, reason)."""
    try:
        with open(path) as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, "local discovery is not running"
    except (OSError, ValueError):
        return None, "the discovery list could not be read"
    if time.time() - os.path.getmtime(path) > stale:
        return None, "local discovery stopped updating"
    nodes = data.get("nodes") if isinstance(data, dict) else None
    return [n for n in (_node(x) for x in (nodes if isinstance(nodes, list) else [])) if n], None


_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}\Z")
_ADDR = re.compile(r"[0-9A-Fa-f:.]{2,45}\Z")
_VER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,19}\Z")


def _node(n):
    """One nodes.json record, checked, or None. Every field here was sent by ANOTHER device on the network (mDNS
    names and TXT records), and /nodes prints it on the person's terminal: a name carrying an escape sequence could
    clear the screen or write the clipboard (task 4513f46d). Names are host names, addresses are address characters,
    the port is a number, the version is a short version word; a record that does not fit is dropped, not repaired."""
    if not isinstance(n, dict):
        return None
    name, port, ver = n.get("name"), n.get("port"), n.get("version") or ""
    if not isinstance(name, str) or not _HOST.match(name):
        return None
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
        return None
    ips = n.get("ip") if isinstance(n.get("ip"), list) else []
    out = {"name": name, "ip": [a for a in ips if isinstance(a, str) and _ADDR.match(a)][:8], "port": port,
           "version": ver if isinstance(ver, str) and _VER.match(ver) else ""}
    if n.get("this_computer") is True:
        out["this_computer"] = True
    return out


def lines(nodes):
    if not nodes:
        return ["No ANI computers found on this network yet."]
    out = ["ANI computers on this network:"]
    for n in nodes:
        out.append("  %s  %s  port %s%s%s" % (n["name"], ", ".join(n["ip"]) or "no address", n["port"],
                                             ("  (version %s)" % n["version"]) if n.get("version") else "",
                                             "  (this computer)" if n.get("this_computer") else ""))
    return [safetext.clean(l) for l in out]     # second wall: nothing with control bytes reaches the terminal


if __name__ == "__main__":
    if "--list" in sys.argv:
        print("\n".join(lines(browse())))
    else:
        serve()
