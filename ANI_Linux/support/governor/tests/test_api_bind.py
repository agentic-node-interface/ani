#!/usr/bin/env python3
"""Where the API is published (task 9735f868, Phil 2026-12-24: a person on another computer must never get at ANI's
memory; the person's own paired devices may). The API is plain HTTP, so run_pod.sh publishes it only on this
computer's loopback or on its own Tailscale address, never on the home network or a public address. This runs the
real api_bind function cut out of run_pod.sh, with a stand-in `tailscale`. No Podman, no model.
    python3 ANI_Linux/support/governor/tests/test_api_bind.py
"""
import os
import re
import subprocess
import sys
import tempfile

GOV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(GOV, "run_pod.sh")).read()
T = tempfile.mkdtemp()
BIN, NOTS = os.path.join(T, "bin"), os.path.join(T, "nots")
os.makedirs(BIN)
os.makedirs(NOTS)
TS4, TS6 = "100.101.102.103", "fd7a:115c:a1e0::1234"
with open(os.path.join(BIN, "tailscale"), "w") as f:      # signed in: `tailscale ip` gives both addresses
    f.write('#!/bin/sh\n[ "$1" = ip ] || exit 1\n[ "$2" = -4 ] && { echo %s; exit 0; }\necho %s\necho %s\n' % (TS4, TS4, TS6))
with open(os.path.join(BIN, "ip"), "w") as f:             # the interface holds the Tailscale address
    f.write('#!/bin/sh\necho "    inet %s/32 scope global tailscale0"\n' % TS4)
for n in ("tailscale", "ip"):
    os.chmod(os.path.join(BIN, n), 0o755)
for tool in ("sh", "grep", "head", "sleep"):              # a PATH with no tailscale at all
    for d in os.environ["PATH"].split(os.pathsep):
        if os.access(os.path.join(d, tool), os.X_OK):
            os.symlink(os.path.join(d, tool), os.path.join(NOTS, tool))
            break
m = re.search(r"^ts_own\(\) \{.*?\n(?=api_bind\(\))", SRC, re.S | re.M)
f = re.search(r"^api_bind\(\) \{\n.*?^\}\n", SRC, re.S | re.M)
passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


check("run_pod.sh has api_bind and ts_own", bool(m and f))
if not (m and f):
    sys.exit(1)
SCRIPT = m.group(0) + f.group(0) + "api_bind\n"


def bind(tailscale=True, **env):
    e = {"PATH": (BIN + os.pathsep + NOTS) if tailscale else NOTS}
    e.update(env)
    p = subprocess.run(["sh", "-c", SCRIPT], env=e, capture_output=True, text=True, timeout=120)
    return p.stdout, p.stderr


out, err = bind()
check("default: loopback, nothing said", out == "127.0.0.1" and err == "", (out, err))
for lan in ("192.168.1.20", "10.0.0.5", "172.16.3.4", "0.0.0.0", "::", "203.0.113.9", "100.64.0.1"):
    out, err = bind(ANI_API_BIND=lan)
    check("ANI_API_BIND=%s (not loopback, not this computer's Tailscale): refused, loopback, said so" % lan,
          out == "127.0.0.1" and lan in err and "Using 127.0.0.1" in err, (out, err))
out, err = bind(ANI_API_LAN="1")
check("ANI_API_LAN=1 no longer opens the home network: loopback, and the person is told why",
      out == "127.0.0.1" and "ANI_API_LAN is no longer used" in err and "Tailscale or an ssh tunnel" in err, (out, err))
out, err = bind(ANI_API_LAN="1", ANI_API_BIND="192.168.1.20")
check("ANI_API_LAN=1 with a home address named: still loopback", out == "127.0.0.1", (out, err))
out, err = bind(ANI_API_BIND=TS4)
check("this computer's own Tailscale address is accepted", out == TS4 and err == "", (out, err))
out, err = bind(ANI_API_BIND=TS6)
check("its Tailscale IPv6 address too", out == TS6 and err == "", (out, err))
out, err = bind(ANI_API_BIND="auto")
check("auto: the Tailscale address when an interface holds it", out == TS4 and err == "", (out, err))
out, err = bind(tailscale=False, ANI_API_BIND=TS4)
check("a Tailscale-looking address with no Tailscale on this computer: refused", out == "127.0.0.1" and TS4 in err,
      (out, err))
out, err = bind(tailscale=False, ANI_API_BIND="auto")
check("auto with no Tailscale: loopback", out == "127.0.0.1" and err == "", (out, err))
for lo in ("127.0.0.1", "127.0.0.2", "::1"):
    out, err = bind(ANI_API_BIND=lo)
    check("loopback %s is accepted" % lo, out == lo and err == "", (out, err))
out, err = bind(ANI_API_BIND="evil; rm -rf")
check("not an address: loopback", out == "127.0.0.1" and "not an address" in err, (out, err))
check("the pod publishes only what api_bind gives: no bare '-p 8790' (every interface) is possible",
      'API_PORT="-p ${API_BIND}${ANI_API_PORT:-8790}:8790"' in SRC and 'API_BIND=$(api_bind); [ -n "$API_BIND" ]' in SRC
      and 'b=""' not in f.group(0))
for doc in ("API.md", "PAIRING.md", "DISCOVERY.md"):
    text = open(os.path.join(GOV, doc)).read()
    check("%s no longer tells anyone to open the API on the home network" % doc,
          "opens the port" not in text and "start ANI with `ANI_API_LAN=1`" not in text
          and "opens the API to the home network" not in text)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
