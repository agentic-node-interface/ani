#!/usr/bin/env python3
"""ANI's own name, end to end through the console (V1-MEMORY-IAM-PLAN-2026-12-18 test 9, plan items 6-7; threepio
review item 1). Fake age, fake model.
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


def naming_calls():
    return [m for m in SENT if m and "being named" in m[0]["content"]]


# --- default setting: ANI is "ANI" until the owner names it ---------------------------------------------------------
check("setting: default first-run name is ANI", identity.FIRST_NAME == "ANI")
gov = new_gov()
check("constructing a governor (the API does this) writes no record", not os.path.exists(identity.path()))
out = console(gov, ["What's your name?"])
check("9: first run writes self.json.age", os.path.exists(identity.path()))
check("9: first run asks the model nothing", naming_calls() == [] and SENT == [], SENT)
check("9: 'what's your name?' -> My name is ANI.", "My name is ANI." in out, out)
check("9: record is encrypted", open(identity.path(), "rb").read().startswith(b"FAKE-AGE "))
check("9: record is owner-only (0600), like users.json", os.stat(identity.path()).st_mode & 0o777 == 0o600,
      oct(os.stat(identity.path()).st_mode & 0o777))
first = identity.load()
check("8: record has version and an empty pod key fingerprint (plan item 6)",
      first["version"] == "test" and first["pod_key_fingerprint"] == "" and first["born"] and first["name"] == "ANI",
      first)

SENT.clear()
ANSWERS[:] = ["keep"]
out = console(gov, ["I'll call you Sol", "what is your name?", "hello"])
check("9: 'I'll call you Sol' + keep -> named Sol", "From now on my name is Sol." in out, out)
check("9: one naming pass, offering Sol", len(naming_calls()) == 1 and "call you Sol" in naming_calls()[0][1]["content"],
      naming_calls())
check("9: 'what is your name?' -> Sol", "My name is Sol." in out, out)
chat_sent = [m for m in SENT if m not in naming_calls()]
check("9: the model's own prompt now says Your name is Sol.", chat_sent and
      "Your name is Sol." in chat_sent[-1][0]["content"] and "Your name is ANI." not in chat_sent[-1][0]["content"],
      chat_sent[-1][0]["content"][:300] if chat_sent else None)
rec = identity.load()
check("9: record: given_name Sol, name Sol, choice closed", (rec["given_name"], rec["name"], rec["pending"])
      == ("Sol", "Sol", False), rec)
facts = gov.mem.facts
check("9: 'I'll call you Sol' is not saved as a fact about the person",
      not any("Sol" in json.dumps(f) for f in facts), facts)

before = digest()
SENT.clear()
gov2 = new_gov()
out = console(gov2, ["What's your name?"])
check("9: restart keeps the name", "My name is Sol." in out, out)
check("9: restart writes nothing and runs no naming pass", digest() == before and naming_calls() == [], naming_calls())

# The model prefers another name: one valid word is accepted, once.
ANSWERS[:] = ["Vega."]
out = console(gov2, ["I will call you Wren"])
check("naming: model may pick one other name", "I would rather be called Vega" in out
      and identity.load()["name"] == "Vega", out)
# Anything but keep or one valid name: the offered name is kept; the model cannot slip text into the record.
ANSWERS[:] = ["Sure! I'd love to be called Orion, it sounds great"]
out = console(gov2, ["Can I call you Lyra?"])
check("naming: a chatty answer keeps the offered name", "From now on my name is Lyra." in out
      and identity.load()["name"] == "Lyra", out)
ANSWERS[:] = ["the"]
out = console(gov2, ["Your name is Atlas."])
check("naming: a common word from the model keeps the offered name", identity.load()["name"] == "Atlas", out)

before = digest()
SENT.clear()
out = console(gov2, ["I'll call you the", "your name is Sol?", "I will call you later"])
check("naming: not a name -> refused, record unchanged", "does not work as a name" in out and digest() == before, out)
check("naming: 'your name is Sol?' is a question, not a name", identity.load()["name"] == "Atlas"
      and naming_calls() == [])

# Only the owner names ANI.
with open(USERS, "w") as f:
    json.dump([{"id": "owner", "name": "Robin", "tools": ["*"], "memory_dir": ""},
               {"id": "sam", "name": "Sam", "tools": ["time"], "memory_dir": "users/sam"}], f)
before = digest()
SENT.clear()
out = console(new_gov(user=registry.user("sam")), ["I'll call you Pip", "what's your name"])
check("naming: someone other than the owner cannot rename ANI", "Only the owner of this computer can give me a name"
      in out and digest() == before and naming_calls() == [], out)
check("naming: they still hear ANI's name", "My name is Atlas." in out, out)

# Model text alone never renames: an answer that says a name changes nothing without an open choice.
before = digest()
ANSWERS[:] = ["From now on my name is Zed."]
console(gov2, ["tell me something"])
check("naming: model output alone changes nothing", digest() == before and identity.load()["name"] == "Atlas")

# --- "choose" setting: ANI picks its own name once, at the first run ------------------------------------------------
shutil.rmtree(MEM)
os.makedirs(MEM)
identity.FIRST_NAME = "choose"
SENT.clear()
ANSWERS[:] = ["Juniper"]
out = console(new_gov(), ["what's your name?"])
check("choose: one naming pass at the first run", len(naming_calls()) == 1
      and "Choose a name for yourself" in naming_calls()[0][1]["content"], naming_calls())
check("choose: ANI took the name it chose", "My name is Juniper." in out and identity.load()["pending"] is False, out)
before = digest()
SENT.clear()
console(new_gov(), ["hi"])
check("choose: second start asks nothing and writes nothing", naming_calls() == [] and digest() == before)
shutil.rmtree(MEM)
os.makedirs(MEM)
ANSWERS[:] = ["I think I would like a lovely name"]
out = console(new_gov(), ["what's your name?"])
check("choose: an answer that is not one name -> stays ANI, choice closed",
      "My name is ANI." in out and identity.load()["pending"] is False, out)

# The API (a paired phone) gets the same name, fixed, and cannot rename ANI: its memory is read-only.
import api  # noqa: E402
api._Gov.govs.clear()
SENT.clear()
ans, tool = api.ask("what's your name?")
check("api: 'what's your name?' -> the record's name, no model", ans == "My name is %s." % identity.current()["name"]
      and SENT == [] and tool is None, (ans, SENT))
before = digest()
ans, _ = api.ask("I'll call you Orion")
check("api: naming over the API is refused, record unchanged, no model",
      "chat window" in ans and digest() == before and SENT == [] and identity.load()["name"] != "Orion", ans)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
