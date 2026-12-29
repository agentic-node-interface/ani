#!/usr/bin/env python3
"""Checks for ANI's memory (ani_chat.py): file format, the three start-up cases, no wipe, start fresh.
Runs anywhere with Python 3 and a POSIX shell; no Podman or AI model needed. A stand-in replaces age.
    python3 .github/tests/test_memory.py
"""
import importlib.util
import os
import re
import sys
import tempfile

sys.dont_write_bytecode = True   # keep the download folders clean

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
T = tempfile.mkdtemp()
MEM = os.path.join(T, "memory")
KEY = os.path.join(T, "key")
os.makedirs(MEM)
os.chmod(os.path.join(HERE, "fake_age.sh"), 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=os.path.join(HERE, "fake_age.sh"), TZ="LOC5:00")
spec = importlib.util.spec_from_file_location("ani_chat", os.path.join(ROOT, "ANI_Linux", "support", "ani_chat.py"))
ani = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ani)

passed = failed = 0


def check(name, ok):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL " + name)


def set_key(text):
    with open(KEY, "w") as f:
        f.write(text + "\n")


def snapshot():
    out = {}
    for d, _, files in os.walk(MEM):
        for f in files:
            with open(os.path.join(d, f), "rb") as h:
                out[os.path.relpath(os.path.join(d, f), MEM)] = h.read()
    return out


LINE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \| (YOU|ANI) \| .+$")

# 1. First run: nothing remembered yet.
set_key("key-one")
m = ani.Memory()
check("no memory files: first run", m.state == "first" and m.can_save)
check("first run gives the model no memory text", m.for_model() == "")
m.save_turn("My name is phil and I like growing tomatoes.", "Nice to meet you.\n\nTomatoes are fun.")
m.save_turn("what should I plant next to them?", "Basil.")
day = ani.stamp()[:10]
check("one file per day plus a facts file, nothing else",
      sorted(os.listdir(MEM)) == sorted([day + ".log.age", "facts.age"]))
lines = ani.decrypt(m.path(day + ".log")).splitlines()
check("day file: one line per thing said, time | speaker | text", len(lines) == 4 and all(LINE.match(l) for l in lines))
check("day file is in the order things were said", [l.split(" | ")[1] for l in lines] == ["YOU", "ANI", "YOU", "ANI"])
check("an answer with line breaks is stored on one line", lines[1].endswith("Nice to meet you. Tomatoes are fun."))
facts = ani.decrypt(m.path("facts")).splitlines()
check("facts file: name and a preference, each with the time learned",
      len(facts) == 2 and facts[0].endswith("| name | Phil") and facts[1].endswith("| note | I like growing tomatoes")
      and all(re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ \| ", f) for f in facts))
check("stored UTC time is shown as local time", ani.local("2026-12-13T05:40:57Z") == "13 Dec 2026 00:40")

# 2. Coming back: memory opens.
m = ani.Memory()
check("memory files and the right key: known", m.state == "known" and m.name() == "Phil")
text = m.for_model()
check("the model gets the facts first, then the most recent day",
      0 < text.find("Their name is Phil") < text.find("most recent earlier chat") < text.find("Person: what should I plant"))
for i in range(40):
    m.save_turn("question number %d %s" % (i, "x" * 600), "answer %d" % i)
m = ani.Memory()
text = m.for_model()
check("what the model gets stays small", len(text) < 4500 and "question number 39" in text and "question number 5 " not in text)
m.save_turn("call me Philip", "OK.")
check("a new name joins the list, never replaces (task ca36d2f2)", ani.Memory().person_names()[-1] == "Philip"
      and len(ani.Memory().person_names()) > 1 and ani.Memory().name() != "Philip")
m.save_turn("My last name is Bell", "OK.")
check("a last name joins too and is not doubled when said again", ani.Memory().person_names().count("Bell") == 1
      and (ani.Memory().save_turn("my last name is bell", "OK.") or True)
      and ani.Memory().person_names().count("Bell") == 1)
check("the model gets all the names on one line", "Their names are " in ani.Memory().for_model()
      and "Philip and Bell. Each of these is them." in ani.Memory().for_model())
# "That's not my name" (review of task ca36d2f2, trailblazer, point a): the name meant goes, never another one.
m = ani.Memory()
m.save_turn("my name is Bobb", "Hello Bobb.")
check("not my name: 'Bobb is not my name' takes off Bobb only", "Bobb" not in ani.Memory().person_names()
      if (m.save_turn("Bobb is not my name", "Sorry.") or True) else False)
before = ani.Memory().person_names()
m = ani.Memory()
m.save_turn("my name is not important", "OK.")
m.save_turn("bob is not my name", "OK.")
check("not my name: a name not on the list, or no name, takes off nothing", ani.Memory().person_names() == before)
m.save_turn("my name is Bobb", "Hello Bobb.")
m.save_turn("bobb isn't my name", "Sorry.")
check("not my name: lower case and 'isn't' work", "Bobb" not in ani.Memory().person_names()
      and ani.Memory().person_names() == before)
m = ani.Memory()
m.last_ani = "Hi Phil, good to see you again."
m.save_turn("that's not my name", "Sorry.")
check("not my name after the greeting takes off the greeted name, not the last learned",
      "Phil" not in ani.Memory().person_names() and "Bell" in ani.Memory().person_names())
m.save_turn("my name is Phil", "Hello Phil.")
m.save_turn("that's not my name, my name is Rob", "Hello Rob.")
check("not my name with a new name in the same line: the new one joins, the last one goes",
      ani.Memory().person_names()[-1] == "Rob" and "Phil" not in ani.Memory().person_names())
check("surname particles join the name", ani.find_facts("my surname is van der Berg") == [("name", "Van der Berg")]
      and ani.find_facts("call me de la Cruz") == [("name", "De la Cruz")])
m = ani.Memory()
first = m.name()
for i in range(ani.MAX_NAMES + 2):
    m.save_turn("call me Name%s" % chr(65 + i), "OK.")
got = ani.Memory().person_names()
check("past MAX_NAMES the first (greeting) name stays", len(got) == ani.MAX_NAMES and got[0] == first
      and ani.Memory().name() == first and got[-1] == "Name%s" % chr(65 + ani.MAX_NAMES + 1))
for said, want in (("my name is Maria de la Cruz", "Maria de la Cruz"), ("my name is Phil Bell", "Phil Bell"),
                   ("I am called Ana Lopez Garcia Ruiz", "Ana Lopez Garcia"), ("my name is Phil I like tea", "Phil"),
                   ("call me Phil Thanks", "Phil"), ("my name is Phil and I like tea", "Phil"),
                   ("my name is phil bell", "Phil"), ("my name is Phil Monday", "Phil"),
                   ("my name is Jos\u00e9 \u00c1lvarez", "Jos\u00e9 \u00c1lvarez"),
                   ("my name is Phil Hello there", "Phil"), ("call me Ana Hi", "Ana"),
                   ("my surname is de \u00c1lvarez", "De \u00c1lvarez"), ("call me do you know", "Do"),
                   ("my surname is van der Berg", "Van der Berg"), ("my name is de la cruz", "De")):
    check("whole name (task 96221766): %r -> %r" % (said, want), dict(ani.find_facts(said)).get("name") == want)
check("questions are not taken as facts", ani.find_facts("do you think I like jazz?") == [])
check("'call me later' is not a name", ani.find_facts("call me later") == [])
check("'remember that' keeps a note", ani.find_facts("Remember that my sister is Ann.") == [("note", "my sister is Ann")])

# 3. Memory is there but cannot be opened: wrong key, then no key.
before = snapshot()
set_key("some-other-key")
m = ani.Memory()
check("wrong key: locked, and it will not save", m.state == "locked" and not m.can_save)
m.save_turn("hello", "hi")
check("wrong key: the model is told it cannot open its memories", "cannot open them" in m.for_model())
os.remove(KEY)
m = ani.Memory()
m.save_turn("hello", "hi")
check("no key: locked", m.state == "locked")
check("locked: every memory file is exactly as it was", snapshot() == before)
m.set_aside()
after = snapshot()
check("start fresh: the old files are set aside unchanged, not deleted",
      sorted(after.values()) == sorted(before.values()) and all(k.startswith("unopened-") for k in after))
set_key("key-two")
m = ani.Memory()
check("after start fresh: first run again", m.state == "first" and m.can_save)
m.save_turn("my name is Sam", "Hello Sam.")
check("after start fresh: new memory works beside the set-aside files", ani.Memory().name() == "Sam")

# 4. No wipe (task c03b3ea8): the chat has no way to erase all memory.
check("no forget_everything in Memory", not hasattr(ani.Memory, "forget_everything"))
check("no 'forget everything erases' exit code", not hasattr(ani, "FORGOT"))
with open(os.path.join(ROOT, "ANI_Linux", "support", "ani_chat.py")) as f:
    src = f.read()
check("'forget everything' gets the fixed can't-erase reply", "I can't erase my memory myself. To delete it, uninstall ANI and remove its memory too." in src)
check("no rmtree of the memory folder", "rmtree" not in src)

# 5. Wording rules.
check("the introduction is the approved wording", ani.INTRO == "I am ANI, a chatbot running on your computer. "
      "Right now I can't see any of your files or reach the internet. I can only chat with you here. "
      "You can give me permission to do more later.")
with open(os.path.join(ROOT, "ANI_Linux", "support", "ani_chat.py"), "rb") as f:
    check("ani_chat.py is plain ASCII (it is piped through PowerShell on Windows)", all(b < 128 for b in f.read()))

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
