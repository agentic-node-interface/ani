#!/usr/bin/env python3
"""A crash costs at most the turn in flight (task b580251c; Phil 12-27: "ANI stopped or crashed; after restart it
remembered only one thing"). The real governor runs in a terminal against a stand-in model; after a few turns it is
killed with SIGKILL (no clean exit, no atexit, no finally), then memory is opened again the way the next start opens
it. Every completed question and answer must be on disk and in the restart's context; a rename of ANI and "what is
your name?" are kept as turns (never as facts about the person); when the chat engine stops mid-question the
question is kept. Also: each memory write is fsynced before and after its rename, and the Mac/Windows chat program
does the same. Fake age, fake model, no Podman, no network.
    python3 ANI_Linux/support/governor/tests/test_crash_keeps_turns.py
"""
import http.server
import json
import os
import pty
import select
import shutil
import signal
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
T = tempfile.mkdtemp()

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


class Model(http.server.BaseHTTPRequestHandler):
    """Stands in for the chat engine: a short streamed answer; "BREAK" makes it fail like an engine that stopped."""
    def log_message(self, *a):
        pass

    def _send(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, json.dumps({"data": [{"id": "stand-in"}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        q = body["messages"][-1]["content"]
        if not body.get("stream"):                      # the intent step: no command here
            return self._send(200, json.dumps({"choices": [{"message": {"content": "none()"}}]}).encode())
        if "BREAK" in q:
            return self._send(500, b"{}")
        chunk = json.dumps({"choices": [{"delta": {"content": "Stand-in answer to: " + q[:40]}}]})
        self._send(200, ("data: %s\n\ndata: [DONE]\n\n" % chunk).encode(), "text/event-stream")


SRV = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
threading.Thread(target=SRV.serve_forever, daemon=True).start()


def session(lines, kill=True, last_wait=30):
    """One chat in a real terminal: type each line, wait for its answer, then SIGKILL (or wait for it to end)."""
    d = tempfile.mkdtemp(dir=T)
    mem, key = os.path.join(d, "memory"), os.path.join(d, "key")
    os.makedirs(mem)
    with open(key, "w") as f:
        f.write("AGE-SECRET-KEY-TEST\n")
    env = dict(os.environ, ANI_MEMORY_DIR=mem, ANI_KEY_FILE=key, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(d, "gov.log"),
               ANI_USERS=os.path.join(mem, "users.json"), ANI_EVENTS_FILE=os.path.join(d, "events.jsonl"),
               ANI_MODEL_URL="http://127.0.0.1:%d" % SRV.server_port, HOME=d, XDG_CONFIG_HOME=os.path.join(d, "cfg"),
               ANI_CAPTURE_DIR=os.path.join(d, "capture"), PYTHONDONTWRITEBYTECODE="1")
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(sys.executable, [sys.executable, os.path.join(GOV, "governor.py")], env)
    out = [b""]

    def read(until_prompts, secs=30):
        end = time.time() + secs
        while time.time() < end and out[0].count(b"\n> ") < until_prompts:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                try:
                    out[0] += os.read(fd, 65536)
                except OSError:
                    return False
        return out[0].count(b"\n> ") >= until_prompts

    ok = read(1)
    for i, line in enumerate(lines):
        os.write(fd, (line + "\r").encode())
        ok = read(i + 2, 30 if kill or i < len(lines) - 1 else last_wait) and ok
    if kill:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    else:
        for _ in range(100):
            if os.waitpid(pid, os.WNOHANG)[0]:
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
    os.close(fd)
    return mem, key, out[0].decode("utf-8", "replace"), ok


def reopen(mem, key):
    """Memory as the next start opens it (a fresh process, the same way the governor reads it)."""
    import subprocess
    code = ("import json,sys; sys.path.insert(0,%r); import memory; m=memory.Memory(); "
            "print(json.dumps({'state':m.state,'lines':[l for d in m.day_names() for l in m.read_day(d)],"
            "'facts':m.facts,'ctx':m.for_model(),'tmp':[f for f in __import__('os').listdir(%r) if f.endswith('.tmp')]}))"
            % (GOV, mem))
    env = dict(os.environ, ANI_MEMORY_DIR=mem, ANI_KEY_FILE=key, ANI_AGE=FAKE_AGE, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60)
    return json.loads(p.stdout)


def said(r):
    return [l.split(" | ", 2)[2] for l in r["lines"]]


# 1. Killed after five turns: all five questions and answers are on disk, and the restart has them.
TURNS = ["my name is Robin", "I live in Thorold, ON", "my sister Ana lives in Lima and visits in March",
         "I like growing tomatoes", "I have a job interview with a bakery on Tuesday"]
mem, key, out, ok = session(TURNS)
check("crash: the chat answered every line before it was killed", ok, out[-400:])
r = reopen(mem, key)
check("crash: memory opens after a SIGKILL", r["state"] == "known", r["state"])
check("crash: every question is on disk, in order", [s for s in said(r) if s in TURNS] == TURNS, said(r))
check("crash: every answer is on disk (10 lines for 5 turns)", len(r["lines"]) == 10, len(r["lines"]))
check("crash: no half-written file left behind", r["tmp"] == [], r["tmp"])
check("crash: facts kept (name, place, like)",
      [f.split(" | ")[1] for f in r["facts"]] == ["name", "place", "note"], r["facts"])
for t in TURNS:
    check("restart context recalls: %s" % t, t in r["ctx"] or t.split()[-1] in r["ctx"], r["ctx"][-600:])

# 2. Turns about ANI's name used to skip the day file (the governor answered them itself); now the model does.
TURNS2 = ["my name is Robin", "I'll call you Sol", "what is your name?", "tell me about rivers"]
mem, key, out, ok = session(TURNS2)
r = reopen(mem, key)
check("own answers: the chat answered every line", ok, out[-400:])
check("own answers: the rename turn is kept", "I'll call you Sol" in said(r) and any("Sol" in s for s in said(r)[2:4]),
      said(r))
check("own answers: 'what is your name?' and its answer are kept",
      "what is your name?" in said(r) and "Stand-in answer to: what is your name?" in said(r), said(r))
check("own answers: all four turns on disk", len(r["lines"]) == 8, said(r))
check("own answers: naming ANI is not a fact about the person",
      [f.split(" | ")[1] for f in r["facts"]] == ["name"] and r["facts"][0].endswith("Robin"), r["facts"])

# 3. The chat engine stops in the middle of a question: the turns before it and the question itself are kept.
mem, key, out, ok = session(["I like long walks by the lake", "BREAK tell me about clouds"], kill=False, last_wait=5)
r = reopen(mem, key)
check("engine stops: the person is told", "chat engine stopped" in out, out[-300:])
check("engine stops: the earlier turn is kept", "I like long walks by the lake" in said(r), said(r))
check("engine stops: the question in flight is kept, marked unanswered",
      said(r)[-2:] == ["BREAK tell me about clouds", "(ANI's chat engine stopped before this was answered.)"], said(r))

# 4. Every memory write reaches the disk: the file before the rename, the folder after it (governor and Mac/Windows).
os.environ.update(ANI_MEMORY_DIR=os.path.join(T, "m4"), ANI_KEY_FILE=os.path.join(T, "k4"), ANI_AGE=FAKE_AGE,
                  ANI_LOG=os.path.join(T, "g4.log"))
os.makedirs(os.environ["ANI_MEMORY_DIR"])
with open(os.environ["ANI_KEY_FILE"], "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
sys.path.insert(0, GOV)
sys.path.insert(0, os.path.join(ROOT, "ANI_Mac", "support"))
import memory  # noqa: E402
import ani_chat  # noqa: E402

real_fsync, real_replace = os.fsync, os.replace


def fd_path(fd):
    """The file behind fd: /proc on Linux, F_GETPATH on macOS, else the bare number."""
    if os.path.exists("/proc/self/fd/%d" % fd):
        return os.readlink("/proc/self/fd/%d" % fd)
    try:
        import fcntl
        return fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).rstrip(b"\0").decode()
    except (ImportError, AttributeError, OSError):
        return fd


for name, mod in (("governor", memory), ("Mac/Windows chat", ani_chat)):
    calls = []
    os.fsync = lambda fd: (calls.append(("fsync", fd_path(fd))), real_fsync(fd))[1]
    os.replace = lambda a, b: (calls.append(("replace", b)), real_replace(a, b))[1]
    try:
        m = mod.Memory()
        saved = m.save_turn("I like plums", "Noted.")
    finally:
        os.fsync, os.replace = real_fsync, real_replace
    day = [c for c in calls if c[0] == "replace" and c[1].endswith(".log.age")]
    i = calls.index(day[0]) if day else -1
    check("%s: turn saved" % name, saved is True, saved)
    check("%s: the day file is fsynced before its rename and the folder after" % name,
          i > 0 and calls[i - 1][0] == "fsync" and str(calls[i - 1][1]).endswith(".tmp")
          and len(calls) > i + 1 and calls[i + 1][0] == "fsync", calls)
    check("%s: learn=False keeps the turn but reads no fact" % name,
          m.save_turn("my name is Zed", "ok", learn=False) is True and m.name() == "", m.facts)
    shutil.rmtree(os.environ["ANI_MEMORY_DIR"])
    os.makedirs(os.environ["ANI_MEMORY_DIR"])
    mod.MEM = os.environ["ANI_MEMORY_DIR"]

SRV.shutdown()
shutil.rmtree(T, ignore_errors=True)
print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
