#!/usr/bin/env python3
"""The cause checks at the alarm (task 6e92c5f1, slice 5; GOVERNOR-DESIGN.md test cases 6 and 7): every check runs at
once with one shared limit, cause_check_s from sla.json; the causes come back in the order model, internet, search,
hardware; a check that does not finish in time counts as its cause; internet and search are checked only when the
question needs them. Every probe is a fake except the model's /health, which is a small local server. No model, no
network, no Podman.
    python3 ANI_Linux/support/governor/tests/test_causes.py
"""
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
T = tempfile.mkdtemp()
CONF = os.path.join(T, "sla.json")
LIMIT = 0.4                     # every wait below is worked out from this; no test holds a number of its own
with open(CONF, "w") as f:
    json.dump({"cause_check_s": LIMIT}, f)
MEM = os.path.join(T, "memory")
os.makedirs(MEM)
os.environ.update(ANI_SLA=CONF, ANI_SLA_LOG=os.path.join(T, "sla.jsonl"), ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_MEMORY_DIR=MEM)
os.environ.pop("ANI_MODEL_SOCKET", None)
sys.path.insert(0, GOV)
import causes  # noqa: E402
import sla  # noqa: E402

passed = failed = 0


def check(name, ok, got=""):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL: %s %s" % (name, ("-> %r" % (got,)) if got != "" else ""))


called = []


def ok(name, delay=0.0):
    def probe(timeout):
        called.append(name)
        time.sleep(delay)
        return None
    return probe


def bad(name, detail, delay=0.0):
    def probe(timeout):
        called.append(name)
        time.sleep(delay)
        return detail
    return probe


ALL_OK = {n: ok(n) for n in causes.ORDER}

# --- the limit comes from sla.json -------------------------------------------------------------------------------------
check("the limit is read from the file ANI_SLA names", causes.limit() == LIMIT, causes.limit())

# --- nothing wrong -----------------------------------------------------------------------------------------------------
called.clear()
got = causes.check(probes=ALL_OK)
check("all well: no causes", got == [], got)
check("a question that needs neither: only the model and the hardware are checked",
      sorted(called) == ["hardware", "model"], called)
called.clear()
causes.check(need_internet=True, need_search=True, probes=ALL_OK)
check("a search question: all four are checked", sorted(called) == sorted(causes.ORDER), called)

# --- design test case 6: the internet fails during a search turn --------------------------------------------------------
got = causes.check(need_internet=True, need_search=True, probes=dict(ALL_OK, internet=bad("internet", "network: x")))
check("internet down on a search turn: the cause is the internet", got == [{"cause": "internet", "detail": "network: x"}],
      got)
line = sla.stall_line(cause=got[0]["cause"])
check("... and the stall line names it, not a joke", line == sla.STILL + "... " + sla.CAUSE_LINES["internet"], line)
got = causes.check(probes=dict(ALL_OK, internet=bad("internet", "network: x")))
check("internet down on a turn that does not need it: not checked, not a cause", got == [], got)

# --- design test case 7: the model server fails --------------------------------------------------------------------------
got = causes.check(probes=dict(ALL_OK, model=bad("model", "model server: HTTP 503")))
check("model server fails: the cause is the model", [c["cause"] for c in got] == ["model"], got)
check("... and the stall line is the unplug line", sla.stall_line(cause=got[0]["cause"]).endswith(sla.CAUSE_LINES["model"]))

# --- the order is fixed ----------------------------------------------------------------------------------------------
fails = {n: bad(n, n + " is wrong", delay=(3 - i) * LIMIT / 10) for i, n in enumerate(causes.ORDER)}
got = causes.check(need_internet=True, need_search=True, probes=fails)
check("every cause found, in the order model, internet, search, hardware, whichever finished first",
      [c["cause"] for c in got] == list(causes.ORDER) and all(c["detail"] == c["cause"] + " is wrong" for c in got), got)
check("each cause is a short dict of cause and detail", all(sorted(c) == ["cause", "detail"] for c in got), got)

# --- in parallel, under one limit ----------------------------------------------------------------------------------------
slow = {n: ok(n, delay=LIMIT * 0.6) for n in causes.ORDER}
t0 = time.monotonic()
got = causes.check(need_internet=True, need_search=True, probes=slow)
took = time.monotonic() - t0
check("four checks of 0.6 x the limit each all finish: they run at once, not one after another",
      got == [] and took < LIMIT, (got, took))

stuck = dict(ALL_OK, search=ok("search", delay=LIMIT * 3))
t0 = time.monotonic()
got = causes.check(need_search=True, probes=stuck)
took = time.monotonic() - t0
check("a check that does not finish in time counts as its cause",
      got == [{"cause": "search", "detail": "search check gave no answer within %g s" % LIMIT}], got)
check("... and check() returns at the limit, without waiting for it", took < LIMIT * 2, took)


def boom(timeout):
    raise RuntimeError("broken probe")


got = causes.check(probes=dict(ALL_OK, hardware=boom))
check("a check that raises counts as its cause, with no traceback text",
      got == [{"cause": "hardware", "detail": "hardware check failed: RuntimeError"}], got)
got = causes.check(probes=dict(ALL_OK, model=ok("model", delay=LIMIT * 0.5)), timeout=LIMIT * 0.2)
check("a timeout passed in wins over sla.json", [c["cause"] for c in got] == ["model"], got)

# --- the hardware readings -------------------------------------------------------------------------------------------
GB = 2 ** 30
fine = dict(load=lambda: (1.0, 8), mem=lambda: (8 * GB, 16 * GB), disk=lambda: (50 * GB, 100 * GB))
check("a computer with room to spare: no hardware cause", causes.hardware(**fine) is None)
got = causes.hardware(**dict(fine, load=lambda: (40.0, 8)))
check("load far above the cores: named", got == "load 40.0 on 8 cores", got)
got = causes.hardware(**dict(fine, mem=lambda: (100 * 2 ** 20, 16 * GB)))
check("almost no memory left: named", got == "memory 100 MB free of 16384 MB", got)
got = causes.hardware(**dict(fine, disk=lambda: (50 * 2 ** 20, 2000 * GB)))
check("under 100 MB free on a big memory disk: named", got == "memory disk 50 MB free of 2048000 MB", got)
got = causes.hardware(**dict(fine, disk=lambda: (1 * GB, 100 * GB)))
check("under 2 % free on the memory disk: named", got == "memory disk 1024 MB free of 102400 MB", got)
got = causes.hardware(load=lambda: (40.0, 8), mem=lambda: (0, 16 * GB), disk=lambda: (0, 100 * GB))
check("everything short: one line, all of it", got.count("; ") == 2 and got.startswith("load "), got)
check("a reading the system does not give is left out, never guessed",
      causes.hardware(load=lambda: None, mem=lambda: None, disk=lambda: None) is None)
check("the real readings run on this computer without error", causes.hardware() is None or isinstance(causes.hardware(), str))
check("the memory disk is memory.MEM", causes._disk() is not None)

# --- the model's /health, against a small local server -----------------------------------------------------------------
reply = {"code": 200, "delay": 0.0, "paths": []}


class Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        reply["paths"].append(self.path)
        time.sleep(reply["delay"])
        self.send_response(reply["code"])
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Health)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ["ANI_MODEL_URL"] = "http://127.0.0.1:%d" % srv.server_address[1]
got = causes.check(probes={k: v for k, v in ALL_OK.items() if k != "model"})
check("model server healthy: no cause, and it asked /health", got == [] and reply["paths"] == ["/health"],
      (got, reply["paths"]))
reply["code"] = 503
got = causes.check(probes={k: v for k, v in ALL_OK.items() if k != "model"})
check("model server answers 503 (still loading): the model is the cause",
      got == [{"cause": "model", "detail": "model server: HTTP 503"}], got)
reply.update(code=200, delay=LIMIT * 3)
got = causes.check(probes={k: v for k, v in ALL_OK.items() if k != "model"})
check("model server hangs past the limit: the model is the cause", [c["cause"] for c in got] == ["model"], got)
reply["delay"] = 0.0
srv.shutdown()
srv.server_close()
got = causes.check(probes={k: v for k, v in ALL_OK.items() if k != "model"})
check("nothing listening at the model's address: the model is the cause", [c["cause"] for c in got] == ["model"], got)

if hasattr(socketserver, "UnixStreamServer"):
    class UnixHealth(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True

    class UnixHandler(Health):
        def address_string(self):
            return "unix"

    sock = os.path.join(T, "model.sock")
    usrv = UnixHealth(sock, UnixHandler)
    threading.Thread(target=usrv.serve_forever, daemon=True).start()
    os.environ["ANI_MODEL_SOCKET"] = sock
    reply.update(code=200, paths=[])
    got = causes.check(probes={k: v for k, v in ALL_OK.items() if k != "model"})
    check("over the model's Unix socket when ANI_MODEL_SOCKET is set, as the governor's calls go",
          got == [] and reply["paths"] == ["/health"], (got, reply["paths"]))
    reply["code"] = 500
    got = causes.check(probes={k: v for k, v in ALL_OK.items() if k != "model"})
    check("... and a 500 over the socket is the model's cause", got == [{"cause": "model", "detail": "model server: HTTP 500"}],
          got)
    usrv.shutdown()
    usrv.server_close()
    os.environ.pop("ANI_MODEL_SOCKET")

# --- the internet and search probes reuse what already exists --------------------------------------------------------
import capabilities  # noqa: E402
import situation  # noqa: E402
was_net, was_search = capabilities.check_internet, situation.search_ready
capabilities.check_internet = lambda quick=True, url=None: (False, "network: no answer within 2 seconds")
situation.search_ready = lambda url=None: False
got = causes.check(need_internet=True, need_search=True, probes={"model": ok("model"), "hardware": ok("hardware")})
check("internet and search use capabilities.check_internet and situation.search_ready",
      got == [{"cause": "internet", "detail": "network: no answer within 2 seconds"},
              {"cause": "search", "detail": "search service: no answer to its health check"}], got)
capabilities.check_internet = lambda quick=True, url=None: (True, "reached x")
situation.search_ready = lambda url=None: True
got = causes.check(need_internet=True, need_search=True, probes={"model": ok("model"), "hardware": ok("hardware")})
check("... and both well: no cause", got == [], got)
capabilities.check_internet, situation.search_ready = was_net, was_search

# --- not wired in yet, and in the image ------------------------------------------------------------------------------
for name in ("governor.py", "status.py"):
    with open(os.path.join(GOV, name), encoding="utf-8") as f:
        src = f.read()
    check("%s does not import causes yet (the hand-off is slices 3b and 4)" % name,
          "import causes" not in src and "from causes" not in src)
with open(os.path.join(GOV, "Containerfile"), encoding="utf-8") as f:
    check("causes.py is in the image", " causes.py " in f.read())

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
