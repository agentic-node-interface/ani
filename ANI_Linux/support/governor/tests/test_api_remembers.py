#!/usr/bin/env python3
"""Phone and API questions are remembered (task 91321124, DECISIONS 2026-12-24). The API never writes a person's
memory files: it hands each turn to the one writer through the "speaker unresolved" store, tagged for the person,
and the chat window or the start-up pass moves it into that person's day file. Fake age, stub model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_api_remembers.py
"""
import builtins
import contextlib
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
USERS = os.path.join(MEM, "users.json")
ENV = dict(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
           ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
           ANI_USERS=USERS, ANI_REGISTRY=os.path.join(T, "registry.json"),
           ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_PERMISSIONS="internet=off")
os.environ.update(ENV)
sys.path.insert(0, GOV)
import capabilities  # noqa: E402
import governor  # noqa: E402
import memory  # noqa: E402
import pairing  # noqa: E402
import registry  # noqa: E402
import api  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def at(day, hms):
    return datetime.datetime.strptime("%s %s" % (day, hms), "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=datetime.timezone.utc)


def tree(folder):
    """Every memory file outside the unresolved store, with its bytes: what the API must never change."""
    out = {}
    for d, dirs, files in os.walk(folder):
        dirs[:] = [x for x in dirs if x != memory.UNRESOLVED_DIR]
        for f in files:
            if f.endswith(".age"):
                out[os.path.join(d, f)] = open(os.path.join(d, f), "rb").read()
    return out


SAM, SAM2 = "2026-12-18T10:00:00Z-aaaa1111", "2026-12-20T09:00:00Z-bbbb2222"
PEOPLE = [{"id": "owner", "name": "", "tools": ["*"]},
          {"id": "sam", "name": "Sam", "tools": ["time"], "memory_dir": "users/sam", "created": SAM}]
with open(USERS, "w") as f:
    json.dump(PEOPLE, f)
P = memory.Pending()

# --- 1. the store: a turn tagged for one person ---------------------------------------------------------------
q, a = P.add_turn("sam", SAM, "my name is Samira and I like figs", "Hello Samira.", t=at("2026-12-23", "10:00:00"))
check("the question and its answer are saved at once, tagged with the person and their stamp",
      memory.parse(q)[1] == "person sam " + SAM and memory.parse(a)[1] == "ANI to sam " + SAM and P.lines() == [q, a],
      P.lines())
check("in /memory/unresolved, through age, owner-only, in no person's folder",
      os.stat(os.path.join(MEM, "unresolved", "2026-12-23.log.age")).st_mode & 0o777 == 0o600
      and not os.path.exists(os.path.join(MEM, "users", "sam")) and memory.Memory().files() == [])
check("for_person gives exactly that person's lines", P.for_person("sam", SAM) == [q, a])
check("nobody else gets them: the owner, a later person with the same id, the same id with no stamp",
      P.for_person("owner") == [] and P.for_person("sam", SAM2) == [] and P.for_person("sam") == [])
try:
    P.add_turn("../owner", "", "x", "y")
    bad = False
except ValueError:
    bad = True
check("a person id that is not a plain id is refused", bad)
owner = memory.Memory()
check("attach refuses another person's tagged lines even when they are named",
      owner.attach([q, a]) == 0 and owner.attach([q, a], person="sam " + SAM2) == 0 and P.lines() == [q, a]
      and owner.files() == [], (P.lines(), owner.files()))
u1, = [P.add("someone at the door", t=at("2026-12-23", "10:05:00"))]
check("attach_own takes only the person's own lines, not speaker-unresolved ones",
      owner.attach_own("owner") == 0 and P.lines() == [q, a, u1])

# --- 2. overlay: the API's view, in RAM only ------------------------------------------------------------------
view = memory.Memory(memory.folder(registry.user("sam")))
before = tree(MEM)
n = view.overlay(P.for_person("sam", SAM))
check("overlay: the turn joins what the model is given, and its facts are known",
      n == 2 and view.name() == "Samira" and "I like figs" in view.for_model()
      and "Person: my name is Samira and I like figs" in view.for_model(), view.for_model())
# row 31 (task 741cdc04): with turns of its own, a chat is not given the end of the earlier chat again; it was copied
check("in a chat with turns: no earlier-chat lines for a remark, the facts stay",
      "Hello Samira" not in view.for_model(True, "You crashed") and "Person: my name" not in view.for_model(True, "You crashed")
      and "I like figs" in view.for_model(True, "You crashed"), view.for_model(True, "You crashed"))
for asked in ("what did we talk about earlier?", "Where did we leave off?", "What did you say last time?",
              "do you remember me?",
              # gonk on 0.3.12 (task bbc31e67): lines that point back without "earlier" or "you said"
              "remember what I told you?", "where were we?", "I told you about it, remember?"):
    check("in a chat with turns, a question about earlier gets the earlier chat: %s" % asked,
          "Hello Samira" in view.for_model(True, asked), view.for_model(True, asked))
for plain in ("What is the capital of France?", "I told my boss no"):
    check("in a chat with turns, a line that does not point back gets no earlier chat: %s" % plain,
          "Hello Samira" not in view.for_model(True, plain), view.for_model(True, plain))
# task bbc31e67: the part that stays the same all chat is split from the lines that come and go
s1, e1 = view.for_model(False, "hi", split=True)
s2, e2 = view.for_model(True, "You crashed", split=True)
check("split: the stable part is the same on turn 1 and turn 2; only the earlier-chat part changes",
      s1 == s2 and "Hello Samira" in e1 and e2 == "" and "Hello Samira" not in s1 and "I like figs" in s1, (s1, e1, e2))
check("split joined holds the same lines as the one text", sorted(x for x in (s1 + e1).splitlines() if x) ==
      sorted(x for x in view.for_model(False, "hi").splitlines() if x))
# trailblazer review of bbc31e67: with no facts, "Use what you remember" rides with the earlier-chat lines
import copy  # noqa: E402
bare = copy.copy(view)
bare.facts, _tail = [], view.digest()[1]
bare.digest = lambda: ([], _tail)
bs1, be1 = bare.for_model(False, "hi", split=True)
bs2, be2 = bare.for_model(True, "You crashed", split=True)
check("split, no facts: the stable part does not change between turns and has no 'Use what you remember'",
      bs1 == bs2 and "Use what you remember" not in bs1 and "Use what you remember" in be1 and be2 == "",
      (bs1, be1, be2))
check("first turn: the end of the earlier chat is given as before", "Hello Samira" in view.for_model(False, "You crashed"))
check("overlay writes nothing: no file made or changed, the store unchanged",
      tree(MEM) == before and not os.path.exists(os.path.join(MEM, "users", "sam")) and P.lines() == [q, a, u1])
check("overlay twice does not double a line", view.overlay(P.for_person("sam", SAM)) == 0
      and len(view.days["2026-12-23"]) == 2)

# --- 3. the one writer moves them: attach_own ------------------------------------------------------------------
sam_mem = memory.Memory(memory.folder(registry.user("sam")))
check("attach_own moves the person's turn into their day file, as YOU and ANI, with its own time",
      sam_mem.attach_own("sam", SAM) == 2
      and sam_mem.read_day("2026-12-23") == ["2026-12-23T10:00:00Z | YOU | my name is Samira and I like figs",
                                             "2026-12-23T10:00:00Z | ANI | Hello Samira."],
      sam_mem.read_day("2026-12-23"))
again = memory.Memory(memory.folder(registry.user("sam")))
check("on disk: a later chat knows the name and the fact", again.name() == "Samira" and "I like figs" in again.for_model())
check("gone from the store; the unresolved line of someone else stays", P.lines() == [u1])
check("ANI's answer is never learned as a fact", not [l for l in again.facts if "Hello" in l], again.facts)
# a move that stopped after the person's file was written: the line is in both places, and is not doubled after
P.add_turn("sam", SAM, "my name is Samira and I like figs", "Hello Samira.", t=at("2026-12-23", "10:00:00"))
again.attach_own("sam", SAM)
check("a move that stopped half way does not double the line on the next try",
      len(memory.Memory(memory.folder(registry.user("sam"))).read_day("2026-12-23")) == 2 and P.lines() == [u1])

# --- 4. two processes at once: the API adds while the writer removes; no line is lost ---------------------------
ADD = ("import sys, datetime; sys.dont_write_bytecode = True; sys.path.insert(0, %r); import memory\n"
       "P = memory.Pending()\n"
       "for i in range(25):\n"
       "    P.add_turn('owner', '', 'q %%s %%d' %% (sys.argv[1], i), 'a', "
       "t=datetime.datetime(2026, 12, 22, 8, 0, i, tzinfo=datetime.timezone.utc))\n" % GOV)
procs = [subprocess.Popen([sys.executable, "-c", ADD, str(k)], env=dict(os.environ, **ENV)) for k in range(3)]
moved = 0
w = memory.Memory()
while any(p.poll() is None for p in procs):
    moved += w.attach_own("owner")
for p in procs:
    p.wait()
moved += w.attach_own("owner")
got = [memory.parse(l)[2] for l in memory.Memory().read_day("2026-12-22") if memory.parse(l)[1] == "YOU"]
check("75 questions added by three processes while the writer was moving them: all 75 in the day file, none left",
      sorted(got) == sorted("q %d %d" % (k, i) for k in range(3) for i in range(25)) and P.lines() == [u1],
      (len(got), len(P.lines())))

# --- 5. the start-up pass (server mode has no chat window) ------------------------------------------------------
os.rename(os.path.join(MEM, "unresolved"), os.path.join(T, "unresolved-kept"))
check("the pass makes the store's folder", memory.attach_waiting() == 0 and os.path.isdir(os.path.join(MEM, "unresolved"))
      and os.stat(os.path.join(MEM, "unresolved")).st_mode & 0o777 == 0o700)
P.add_turn("owner", "", "remember that the bins go out on Tuesday", "I will.", t=at("2026-12-24", "09:00:00"))
P.add_turn("sam", SAM, "I like plums", "Noted.", t=at("2026-12-24", "09:01:00"))
gone = P.add_turn("sam", SAM2, "I am the new Sam", "Hello.", t=at("2026-12-24", "09:02:00"))
check("the pass moves every waiting turn to its own person", memory.attach_waiting() == 4
      and "the bins go out on Tuesday" in memory.Memory().for_model()
      and "plums" not in memory.Memory().for_model()
      and "I like plums" in memory.Memory(memory.folder(registry.user("sam"))).for_model()
      and "bins" not in memory.Memory(memory.folder(registry.user("sam"))).for_model())
check("a turn for someone not on this ANI (another stamp) stays in the store, in nobody's memory",
      P.lines() == gone and "new Sam" not in memory.Memory(memory.folder(registry.user("sam"))).for_model(), P.lines())
P.remove(gone)
os.rename(KEY, KEY + ".gone")
try:
    memory.attach_waiting()
    raised = False
except OSError:
    raised = True
os.rename(KEY + ".gone", KEY)
check("the pass with no key fails loudly (the launcher then gives the API no writable folder)", raised)

# --- 6. over HTTP: /v1/ask ---------------------------------------------------------------------------------------
SENT, ANSWER = [], ["stub answer"]
governor.ask = lambda sent, **kw: SENT.append(sent) or ANSWER[0]
governor.pick_tool = lambda line: "none"
srv = ThreadingHTTPServer(("127.0.0.1", 0), api.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = "http://127.0.0.1:%d" % srv.server_address[1]


def call(path, body, token):
    req = urllib.request.Request(BASE + path, method="POST", data=json.dumps(body).encode())
    req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


OWNER_TOK = pairing.pair(pairing.new_code(), "owner phone")[0]
SAM_TOK = pairing.pair(pairing.new_code(user_id="sam", generation=SAM), "sam phone")[0]
before = tree(MEM)
ANSWER[0] = "Nice to hear."
code, got = call("/v1/ask", {"text": "remember that my dentist is Dr Okafor"}, OWNER_TOK)
mine = P.for_person("owner")
check("a question over the API is remembered: saved at once in the store, tagged for the asker",
      code == 200 and got.get("remembered") is True and [memory.parse(l)[2] for l in mine]
      == ["remember that my dentist is Dr Okafor", "Nice to hear."], (code, got, mine))
check("the API changed no file of anyone's memory", tree(MEM) == before)
del SENT[:]
call("/v1/ask", {"text": "who is my dentist"}, OWNER_TOK)
check("the next question over the API is answered with that turn in mind, before any attach",
      SENT and "my dentist is Dr Okafor" in SENT[-1][0]["content"], SENT[-1][0]["content"][-300:] if SENT else None)
del SENT[:]
call("/v1/ask", {"text": "what do you know"}, SAM_TOK)
check("another person's question never sees it",
      SENT and "Okafor" not in json.dumps(SENT[-1]) and "bins" not in json.dumps(SENT[-1])
      and "I like plums" in SENT[-1][0]["content"], SENT[-1][0]["content"][-300:] if SENT else None)
del SENT[:]
code, got = call("/v1/ask", {"text": "what is your name?"}, OWNER_TOK)
check("asking ANI's name is an ordinary question, as in the chat window: the model answers from the names line",
      code == 200 and SENT and "This is your list of names: ANI." in SENT[-1][0]["content"], got)
n_before = len(P.lines())
api.ask("Hello, are you there?")
check("the server's own warm-up question is never saved", len(P.lines()) == n_before)

# memory stops working (the key is gone): held in the API process, said, never dropped; written when it works again
HELD = os.path.join(T, "held")
open(HELD, "w").close()
api._Held.path = HELD                   # ANI_HELD_FILE, as run_pod.sh sets it in server mode (task 2eb573d9)
api._Held.mark()
check("a held file left by an API that stopped is taken away at the start (nothing is held)", not os.path.exists(HELD))
os.rename(KEY, KEY + ".gone")
real_err, sys.stderr = sys.stderr, io.StringIO()
c1, g1 = call("/v1/ask", {"text": "remember that the spare key is under the blue pot"}, OWNER_TOK)
c2, g2 = call("/v1/ask", {"text": "I like rhubarb"}, OWNER_TOK)
said, sys.stderr = sys.stderr.getvalue(), real_err
check("memory cannot be written: the answer still comes, remembered is false, said once in the log, no text in it",
      (c1, c2) == (200, 200) and g1["remembered"] is False and g2["remembered"] is False
      and said.count("cannot be saved to memory right now") == 1 and "blue pot" not in said, (g1, g2, said))
check("while turns are held the held file is there, with none of their text",
      os.path.isfile(HELD) and os.path.getsize(HELD) == 0)
os.rename(KEY + ".gone", KEY)
del SENT[:]
c3, g3 = call("/v1/ask", {"text": "where is the spare key"}, OWNER_TOK)
check("once every held turn is written the held file is gone", not os.path.exists(HELD))
check("held turns are known to the next question", SENT and "under the blue pot" in SENT[-1][0]["content"])
texts = [memory.parse(l)[2] for l in P.for_person("owner") if memory.parse(l)[1].startswith("person ")]
check("when memory works again every held turn is written, in order, none doubled; remembered is true",
      g3["remembered"] is True and texts[-3:] == ["remember that the spare key is under the blue pot", "I like rhubarb",
                                                  "where is the spare key"] and api._Held.turns == []
      and len(texts) == len(set(texts)), (g3, texts))

# --- 7. the chat window is the one writer: it takes the phone's turns at the start --------------------------------
typed = iter(["what did I ask from my phone"])


def fake_input(prompt=""):
    try:
        return next(typed)
    except StopIteration:
        raise EOFError


del SENT[:]
gov = governor.Governor(caps=capabilities.live())
real_input, builtins.input = builtins.input, fake_input
try:
    with contextlib.redirect_stdout(io.StringIO()):
        governor.chat(gov)
finally:
    builtins.input = real_input
check("the chat window's first answer already knows what was asked from the phone",
      SENT and "under the blue pot" in SENT[-1][0]["content"] and "Dr Okafor" in SENT[-1][0]["content"],
      SENT[-1][0]["content"][-400:] if SENT else None)
disk = memory.Memory()
today = [memory.parse(l)[2] for l in disk.read_day(disk.recent_day)]
check("the phone's turns are in the owner's day file now, in the order asked, with the chat's own turn after",
      [t for t in today if t in ("remember that my dentist is Dr Okafor", "I like rhubarb",
                                 "what did I ask from my phone")]
      == ["remember that my dentist is Dr Okafor", "I like rhubarb", "what did I ask from my phone"]
      and "I like rhubarb" in [memory.parse(l)[2] for l in disk.facts], today)
check("the owner's lines have left the store; sam's wait for sam",
      P.for_person("owner") == [] and len(P.for_person("sam", SAM)) == 2, P.lines())
check("sam's memory was not touched by the owner's chat",
      "what do you know" not in memory.Memory(memory.folder(registry.user("sam"))).for_model())

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
