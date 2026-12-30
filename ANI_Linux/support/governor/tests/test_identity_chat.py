#!/usr/bin/env python3
"""ANI's own names, end to end through the console (V1-MEMORY-IAM-PLAN-2026-12-18 test 9, plan items 6-7; Phil's
v1 names list, 2026-12-28 20:55, task 5d2d290b): a rename only adds a name to the list, and the model, told the list
in its system message, does all the wording. Fake age, fake model.
    python3 ANI_Linux/support/governor/tests/test_identity_chat.py
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))   # repository top
os.umask(0o022)    # the usual umask, so the 0600 check below tests the code, not the shell
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
USERS = os.path.join(MEM, "users.json")
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_USERS=USERS, ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"))
sys.path.insert(0, GOV)
import governor  # noqa: E402
import identity  # noqa: E402
import registry  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


SENT = []          # every message list sent to the (fake) model
ANSWERS = []       # what the fake model answers next, in order; then "Okay."


def fake_ask(messages, **kw):
    SENT.append(messages)
    return ANSWERS.pop(0) if ANSWERS else "Okay."


governor.ask = fake_ask


def console(gov, lines):
    feed = iter(lines)

    def fake_input(prompt=""):
        try:
            return next(feed)
        except StopIteration:
            raise EOFError
    governor.input = fake_input
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        governor.chat(gov)
    return buf.getvalue()


def new_gov(user=None):
    g = governor.Governor(manifest={"version": "test"}, caps={n: (False, "off") for n in ("internet", "files", "computer")}, user=user)
    g.gate = lambda line, **kw: (None, "en")
    g.tool_result = lambda line, pick=None: ""
    return g


def digest():
    with open(identity.path(), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def sysmsg(i=-1):
    return SENT[i][0]["content"] if SENT else ""


def user_line(i=-1):
    return SENT[i][-1]["content"] if SENT else ""


NOTE = "OK, %s is on your list of names."

gov = new_gov()
check("constructing a governor (the API does this) writes no record", not os.path.exists(identity.path()))
out = console(gov, ["Sorry, I forgot your name?"])
check("9: first run writes self.json.age", os.path.exists(identity.path()))
check("9: 'Sorry, I forgot your name?' goes to the model, no fixed reply", len(SENT) == 1
      and user_line() == "Sorry, I forgot your name?" and "My name is" not in out, (out, SENT))
check("9: the model is told its list of names", "This is your list of names: ANI. Any of them is acceptable."
      in sysmsg() and "Never agree to a new" not in sysmsg() and "I'll call you NAME" not in sysmsg(), sysmsg()[:400])
check("9: record is encrypted", open(identity.path(), "rb").read().startswith(b"FAKE-AGE "))
check("9: record is owner-only (0600), like users.json", os.stat(identity.path()).st_mode & 0o777 == 0o600,
      oct(os.stat(identity.path()).st_mode & 0o777))
first = identity.load()
check("8: record has version and an empty pod key fingerprint (plan item 6)",
      first["version"] == "test" and first["pod_key_fingerprint"] == "" and first["born"]
      and first["names"] == [["ANI", 0]], first)

SENT.clear()
out = console(gov, ["I'll call you Bob", "what is your name?", "Hey Bob, what's 2+2?"])
check("names: 'I'll call you Bob' adds Bob at the end", identity.names() == ["ANI", "Bob"], identity.load())
check("names: the rename line gets the governor's fixed reply, never the model (Phil 12-29 15:55)", len(SENT) == 2
      and user_line(0) == "what is your name?" and "Okay, you can call me Bob. I also go by ANI." in out,
      ([m[-1] for m in SENT], out))
check("names: no 'From now on' / 'My name is' muddle", "From now on" not in out and "My name is" not in out, out)
check("names: no leftover one-turn note on the next turns", NOTE % "Bob" not in sysmsg(0) and NOTE % "Bob" not in sysmsg(1))
check("names: the list is in array order, every turn after", all(
      "This is your list of names: ANI, Bob. Any of them is acceptable." in sysmsg(i) for i in (0, 1)), sysmsg(1)[:300])
# Phil 12-28 20:46: asked its name, "I'm ANI, but I also go by Bob" (replay 12-30 row 24, task 898da257)
check("names: the scripted introduction says the other names too", "I am ANI, a chatbot running on your computer. I also "
      "go by Bob. What I can do" in sysmsg(1) and sysmsg(1).count("I also go by") == 1, sysmsg(1)[:900])
check("names: one name, no 'also go by' line", governor.also_line(["ANI"]) == ""
      and governor.also_line(["ANI", "Bob", "Sol"]) == "I also go by Bob and Sol.")
check("names: 'I'll call you Bob' is not saved as a fact about the person",
      not any("Bob" in json.dumps(f) for f in gov.mem.facts), gov.mem.facts)

before = digest()
SENT.clear()
out = console(new_gov(), ["Your name is Bob.", "I'll call you the", "your name is Sol?", "I will call you later"])
check("names: a name already listed is not added twice, the fixed reply still answers",
      identity.names() == ["ANI", "Bob"] and "Okay, you can call me Bob." in out and digest() == before, out)
check("names: not a name, or a question: nothing added, no note, answered as usual", len(SENT) == 3
      and digest() == before and not any("on your list of names." in sysmsg(i) for i in (0, 1, 2)))

# Anyone may add a name (no owner check in v1), and 30 renames are 30 names.
with open(USERS, "w") as f:
    json.dump([{"id": "owner", "name": "Robin", "tools": ["*"], "memory_dir": ""},
               {"id": "sam", "name": "Sam", "tools": ["time"], "memory_dir": "users/sam"}], f)
SENT.clear()
console(new_gov(user=registry.user("sam")), ["I'll call you Pip"])
check("names: someone other than the owner adds a name too", identity.names()[-1] == "Pip", identity.names())
console(gov, ["I'll call you N%sx" % "abcdefghijklmnopqrstuvwxyz"[i] for i in range(26)] + ["I'll call you Nay", "hello"])
check("names: 30 names, no limit", len(identity.names()) == 30 and identity.names()[-1] == "Nay"
      and sysmsg().count(", ") >= 29, identity.names())

# Model text alone never adds a name.
before = digest()
ANSWERS[:] = ["From now on my name is Zed."]
console(gov, ["tell me something"])
check("names: model output alone changes nothing", digest() == before and "Zed" not in identity.names())

# A list that cannot be written: the model is told why, so its answer says why.
real = identity.save
identity.save = lambda rec: (_ for _ in ()).throw(OSError("read-only"))
SENT.clear()
console(gov, ["I'll call you Max"])
identity.save = real
check("names: save fails -> the note gives the reason", "could not be added to your list of names right now, "
      "because your memory cannot be written here" in sysmsg() and "Max" in sysmsg()
      and "Max" not in identity.names(), sysmsg()[-300:])

# The API (a paired phone) gets the same list and the same path; its memory cannot be written.
import api  # noqa: E402
api._Gov.govs.clear()
SENT.clear()
ans, tool = api.ask("what's your name?")
check("api: 'what's your name?' goes to the model with the list", len(SENT) == 1
      and "This is your list of names: ANI, Bob, Pip" in sysmsg() and tool is None, (ans, SENT))
before = digest()
identity.save = lambda rec: (_ for _ in ()).throw(OSError("read-only"))
SENT.clear()
ans, _ = api.ask("I'll call you Orion")
identity.save = real
check("api: a rename that cannot be saved goes to the model with the reason",
      len(SENT) == 1 and "could not be added" in sysmsg() and digest() == before and "Orion" not in identity.names(),
      (ans, sysmsg()[-300:]))

# An old record (before the list) is read into it.
shutil.rmtree(MEM)
os.makedirs(MEM)
import memory  # noqa: E402
memory.encrypt_to(identity.path(), json.dumps({"type": "machine", "given_name": "Sol", "name": "Sol", "pending": False}))
SENT.clear()
console(new_gov(), ["hi"])
check("old record: the name it had is its list", "This is your list of names: Sol. Any of them" in sysmsg(), sysmsg()[:400])

# Phil 12-27 typed "I want your name to be Bob"; nothing was saved (12-29). These phrasings name ANI.
import identity as _id
for _q in ("I want your name to be Bob", "I would like your name to be Bob", "your name should be Bob"):
    check("names ANI: %r" % _q, _id.given_word(_q) == "Bob", _id.given_word(_q))
check("asking is not naming", _id.given_word("I want your name to be?") == "", _id.given_word("I want your name to be?"))

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
