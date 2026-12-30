#!/usr/bin/env python3
"""The opt-in transcript (task 66d69bc8): off unless the person types /transcript on; then every line they type and
what ANI showed for it is kept, one encrypted file per chat, in their own memory folder; `ani-memory export` writes
it out. Fake age, no model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_transcript.py
"""
import contextlib
import glob
import io
import json
import os
import sys
import tempfile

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
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"),
                  ANI_WANTED_FILE=os.path.join(T, "wanted.jsonl"))
sys.path.insert(0, GOV)
import governor  # noqa: E402
import memory  # noqa: E402
import memory_export  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def fake_ask(messages, **kw):
    text = "Line one.\n\nLine two."
    governor.print(text, end="")            # the real ask() shows the answer as it arrives
    return text


governor.ask = fake_ask
governor.restated = lambda line, prev="", asked="": "none()"
governor.pick_tool = lambda text: "none"
governor.model_intent = lambda text: "chat"
CAPS = {n: (False, "off") for n in ("internet", "files", "computer")}


def console(lines):
    g = governor.Governor(manifest={"version": "0.3.0"}, caps=dict(CAPS))
    g.live = lambda: dict(CAPS)
    feed = iter(lines)

    def fake_input(prompt=""):
        try:
            return next(feed)
        except StopIteration:
            raise EOFError
    governor.input = fake_input
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        governor.chat(g)
    return buf.getvalue(), g


def kept():
    return sorted(glob.glob(os.path.join(MEM, "**", "transcript-*.chat.age"), recursive=True))


def rows(path):
    return [json.loads(l) for l in memory.decrypt(path).splitlines() if l.strip()]


# 1. Off by default: nothing is written.
out, g = console(["hello", "tell me about tomatoes"])
check("off by default: a chat leaves no transcript and no switch file", kept() == []
      and not glob.glob(os.path.join(MEM, "**", memory.TRANSCRIPT_FLAG), recursive=True), kept())
check("off: nothing of the chat is held for it either", governor.SHOWN == [] and governor.KEEPING == [False])
out, g = console(["/transcript"])
check("/transcript says it is off", "The transcript is off. 0 chats are kept." in out, out)

# 2. On: every line typed and what was shown, in order, answers whole.
out, g = console(["/transcript on", "hello", "tell me about tomatoes", "how can I quit?", "/transcript"])
files = kept()
check("on: one file for the chat", len(files) == 1, files)
got = rows(files[0]) if files else []
check("on: every line the person typed, in order",
      [r["question"] for r in got] == ["/transcript on", "hello", "tell me about tomatoes", "how can I quit?", "/transcript"],
      [r["question"] for r in got])
check("on: the model's answer is kept whole, with its line breaks", len(got) > 2 and got[2]["answer"] == "Line one.\n\nLine two.",
      got[2] if len(got) > 2 else got)
check("on: a fixed governor answer is kept too", len(got) > 3 and "/exit" in got[3]["answer"], got[3] if len(got) > 3 else got)
check("on: the reply to /transcript on is the first row", got and got[0]["answer"] == governor.TRANSCRIPT_ON, got[:1])
check("on: each row has its time", all(r.get("t", "").endswith("Z") for r in got), got[:1])
with open(files[0], "rb") as f:
    raw = f.read()
check("on: the file on disk went through the memory's lock (age), like the day files", b"tomatoes" not in raw
      or FAKE_AGE.endswith("fake_age.sh"), raw[:40])
check("the transcript is not counted as memory files or days", all("transcript" not in f for f in g.mem.files()), g.mem.files())

# 3. The next chat: a note at the start, and its own file.
import time  # noqa: E402
time.sleep(1.1)                             # file names carry the second the chat's first row was written
out, g = console(["what is your name?"])
check("next chat: the person is told at the start that it is being written", governor.TRANSCRIPT_NOTE in out, out)
check("next chat: a second file with its one row", len(kept()) == 2 and len(rows(kept()[1])) == 1, kept())
check("the start note is not part of the first answer", governor.TRANSCRIPT_NOTE not in rows(kept()[1])[0]["answer"],
      rows(kept()[1])[0])

# 4. Export writes them as plain .jsonl next to the memory.
dest = os.path.join(T, "export")
os.makedirs(dest)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = memory_export.export(dest)
names = sorted(os.listdir(dest))
check("export: both transcripts written as .jsonl", rc == 0 and len([n for n in names if n.startswith("transcript-")
                                                                    and n.endswith(".jsonl")]) == 2, (rc, names, buf.getvalue()))
check("export: says so", "2 transcripts" in buf.getvalue(), buf.getvalue())
first = [n for n in names if n.startswith("transcript-")][0]
with open(os.path.join(dest, first), encoding="utf-8") as f:
    exported = [json.loads(l) for l in f if l.strip()]
check("export: the rows as kept", [r["question"] for r in exported][:2] == ["/transcript on", "hello"], exported[:2])

# 5. Off again: nothing more is written; what was kept stays until deleted.
out, g = console(["/transcript off", "hello again"])
check("off: says so, and no row for the later line", governor.TRANSCRIPT_OFF in out and len(kept()) == 2
      and all(r["question"] != "hello again" for f in kept() for r in rows(f)), kept())
out, g = console(["hello"])
check("off: the next chat has no note and no file", governor.TRANSCRIPT_NOTE not in out and len(kept()) == 2, out)
out, g = console(["/transcript delete", "/transcript"])
check("delete: both removed, by name", "Removed 2 kept transcripts." in out and kept() == []
      and "0 chats are kept" in out, out)
check("delete leaves the memory itself alone", any(f.endswith("facts.age") or f.endswith(".log.age") for f in g.mem.files()),
      g.mem.files())

# 6. A memory that cannot be written: the transcript cannot be turned on.
os.rename(KEY, KEY + ".away")
out, g = console(["/transcript on", "hello"])
check("no key: /transcript on says it cannot, and nothing is written", governor.TRANSCRIPT_CANNOT in out and kept() == [], out)
os.rename(KEY + ".away", KEY)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
