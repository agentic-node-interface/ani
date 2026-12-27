#!/usr/bin/env python3
"""The Mac chat program (ani_chat.py) and the opt-in transcript (task 65eee17d; the same feature, files and replies as
the Linux governor, 7b8341b, task 66d69bc8): off unless the person types /transcript on; then every line they type and
what ANI showed for it is kept, one encrypted file per chat, in the memory folder. Fake age, no model.
    python3 .github/tests/test_chat_transcript.py
"""
import builtins
import contextlib
import glob
import io
import json
import os
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(HERE, "fake_age.sh")
if os.name == "nt":  # fake_age.sh cannot run on Windows (WinError 193); CI skips this file there too
    print("skipped on Windows: needs sh for fake_age.sh")
    sys.exit(0)
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE)
sys.path.insert(0, os.path.join(ROOT, "ANI_Mac", "support"))
import ani_chat as c  # noqa: E402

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
    c.print(text, end="")                   # the real ask() shows the answer as it arrives (and keeps it when on)
    return text


c.ask = fake_ask
c.restated = lambda line, prev="": "none()"


def console(lines):
    feed = list(lines)

    def fake_input(prompt=""):
        if not feed:
            raise EOFError
        return feed.pop(0)

    mem = c.Memory()
    out, real = io.StringIO(), builtins.input
    builtins.input = fake_input
    try:
        with contextlib.redirect_stdout(out):
            rc = c.chat(mem)
    finally:
        builtins.input = real
    return out.getvalue(), mem, rc


def kept():
    return sorted(glob.glob(os.path.join(MEM, "**", "transcript-*.chat.age"), recursive=True))


def rows(path):
    return [json.loads(l) for l in c.decrypt(path).splitlines() if l.strip()]


# 1. Off by default: nothing is written, nothing is held.
out, mem, rc = console(["hello", "tell me about tomatoes"])
check("off by default: a chat leaves no transcript and no switch file",
      kept() == [] and not os.path.exists(os.path.join(MEM, c.TRANSCRIPT_FLAG)), kept())
check("off: nothing of the chat is held for it either", c.SHOWN == [] and c.KEEPING == [False], (c.SHOWN, c.KEEPING))
check("off: the chat itself is still saved to memory as before", len(mem.day_names()) == 1, mem.day_names())
out, mem, rc = console(["/transcript"])
check("/transcript says it is off", "The transcript is off. 0 chats are kept." in out, out)
check("/transcript is not sent to the model or saved as a turn",
      not any("/transcript" in l for d in mem.day_names() for l in mem.read_day(d)), out)

# 2. On: every line typed and what was shown, in order, answers whole.
out, mem, rc = console(["/transcript on", "hello", "tell me about tomatoes", "who are you", "/transcript"])
files = kept()
check("on: one file for the chat, named transcript-YYYYMMDDTHHMMSSZ.chat.age",
      len(files) == 1 and c.TRANSCRIPT_RE.fullmatch(os.path.basename(files[0])), files)
got = rows(files[0]) if files else []
check("on: every line the person typed, in order",
      [r["question"] for r in got] == ["/transcript on", "hello", "tell me about tomatoes", "who are you", "/transcript"],
      [r["question"] for r in got])
check("on: the model's answer is kept whole, with its line breaks",
      len(got) > 2 and got[2]["answer"] == "Line one.\n\nLine two.", got[2:3])
check("on: a fixed answer (who are you) is kept too", len(got) > 3 and got[3]["answer"] == c.intro(mem.ani_name()),
      got[3:4])
check("on: the reply to /transcript on is the first row", got and got[0]["answer"] == c.TRANSCRIPT_ON, got[:1])
check("on: the reply to /transcript counts the chat being written",
      len(got) > 4 and "The transcript is on. 1 chat is kept." in got[4]["answer"], got[4:5])
check("on: each row has its time", got and all(r.get("t", "").endswith("Z") for r in got), got[:1])
with open(files[0], "rb") as f:
    raw = f.read()
check("on: the file on disk went through the memory's lock (age), like the day files", raw.startswith(b"FAKE-AGE "),
      raw[:40])
check("the transcript is not counted as memory files or days", all("transcript" not in f for f in mem.files()),
      mem.files())
check("after the chat nothing of it is held in RAM", c.SHOWN == [] and c.KEEPING == [False], (c.SHOWN, c.KEEPING))

# 3. The next chat: a note at the start, and its own file.
time.sleep(1.1)                             # file names carry the second the chat's first row was written
out, mem, rc = console(["what is your name?"])
check("next chat: the person is told at the start that it is being written", c.TRANSCRIPT_NOTE in out, out)
check("next chat: a second file with its one row", len(kept()) == 2 and len(rows(kept()[1])) == 1, kept())
check("the start note is not part of the first answer", c.TRANSCRIPT_NOTE not in rows(kept()[1])[0]["answer"],
      rows(kept()[1])[0])

# 4. A failed write never reaches the chat: the chat goes on and ends normally.
real_age = c.AGE
c.AGE = "/usr/bin/false"
out, mem, rc = console(["hello", "/exit"])
c.AGE = real_age
check("a write that fails does not stop the chat and adds no file", rc == 0 and "Line one." in out and len(kept()) == 2,
      (rc, kept()))

# 5. Off again: nothing more is written; what was kept stays until deleted.
out, mem, rc = console(["/transcript off", "hello again"])
check("off: says so, and no row for the later line", c.TRANSCRIPT_OFF in out and len(kept()) == 2
      and all(r["question"] != "hello again" for f in kept() for r in rows(f)), kept())
out, mem, rc = console(["hello"])
check("off: the next chat has no note and no file", c.TRANSCRIPT_NOTE not in out and len(kept()) == 2, out)
out, mem, rc = console(["/transcript delete", "/transcript"])
check("delete: both removed", "Removed 2 kept transcripts. The transcript is off." in out and kept() == []
      and "0 chats are kept" in out, out)
check("delete leaves the memory itself alone", any(f.endswith(".log.age") for f in mem.files()), mem.files())

# 6. A memory that cannot be written: the transcript cannot be turned on.
os.rename(KEY, KEY + ".away")
out, mem, rc = console(["/transcript on", "hello"])
check("no key: /transcript on says it cannot, and nothing is written",
      c.TRANSCRIPT_CANNOT in out and kept() == [] and not os.path.exists(os.path.join(MEM, c.TRANSCRIPT_FLAG)), out)
os.rename(KEY + ".away", KEY)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
