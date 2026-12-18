#!/usr/bin/env python3
"""/forget WORDS (V1-MEMORY-IAM-PLAN-2026-12-18, section 4 test 3; threepio review 8, sandcrawler review 9).
Fake age, no model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_forget.py
"""
import contextlib
import hashlib
import io
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))   # repository top
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
LOG = os.path.join(T, "gov.log")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=LOG,
                  ANI_USERS=os.path.join(MEM, "users.json"))
sys.path.insert(0, GOV)
import governor  # noqa: E402
import memory  # noqa: E402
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


def hashes(top):
    """Every file under top -> sha256 of its bytes."""
    out = {}
    for d, _, fs in os.walk(top):
        for f in fs:
            p = os.path.join(d, f)
            with open(p, "rb") as h:
                out[os.path.relpath(p, top)] = hashlib.sha256(h.read()).hexdigest()
    return out


def raw(path):
    with open(path, "rb") as h:
        return h.read()


def console(gov, lines):
    """Run the console with these typed lines (then end of input); return what it printed and the prompts asked."""
    feed, asked = iter(lines), []

    def fake_input(prompt=""):
        asked.append(prompt)
        try:
            return next(feed)
        except StopIteration:
            raise EOFError
    governor.input = fake_input
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        governor.chat(gov)
    return buf.getvalue(), [a for a in asked if a.strip() != ">"]


def forget(mem, words, answer):
    """forget_facts with its input replaced: (printed, prompts asked)."""
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return answer
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        governor.forget_facts(mem, words, ask=ask)
    return buf.getvalue(), asked


OWNER_FACTS = ("2026-12-10T10:00:00Z | name | Robin\n"
               "2026-12-10T10:01:00Z | note | I like pizza\n"
               "2026-12-10T10:02:00Z | note | I love Pizza with olives\n"
               "2026-12-10T10:03:00Z | note | I like chess\n"
               "2026-12-10T10:04:00Z | note | I like parties\n")
FACTS = os.path.join(MEM, "facts.age")
DAY = os.path.join(MEM, "2026-12-10.log.age")


def reset_owner():
    memory.encrypt_to(FACTS, OWNER_FACTS)
    memory.encrypt_to(DAY, "2026-12-10T10:00:00Z | YOU | I like pizza\n2026-12-10T10:00:01Z | ANI | Nice.\n")
    return memory.Memory(memory.folder(None))


def texts(mem):
    return [memory.parse(l)[2] for l in mem.facts]


# --- matching, no prompt involved ----------------------------------------------------------------------------------
m = reset_owner()
check("match: every word, any order, case ignored", texts(m)[1:3] == [memory.parse(l)[2] for l in m.matching_facts("PIZZA")]
      and len(m.matching_facts("olives pizza")) == 1, m.matching_facts("PIZZA"))
check("match: all words must be there", m.matching_facts("pizza chess") == [])
check("match: a word matches the start of a word, not the middle", m.matching_facts("art") == []
      and len(m.matching_facts("part")) == 1)
check("match: punctuation around a word is ignored", len(m.matching_facts("pizza.")) == 2)
check("match: the name is found by name or by the word name", m.matching_facts("robin") == m.matching_facts("name")
      and len(m.matching_facts("robin")) == 1)
check("match: no words, no match", m.matching_facts("") == [] and m.matching_facts("  ") == [])

# --- test 3: two matches, listed, both gone after yes; unrelated kept; day logs unchanged ---------------------------
m = reset_owner()
day_before = raw(DAY)
out, asked = forget(m, "pizza", "yes")
check("3: both matches are listed", "I like pizza" in out and "I love Pizza with olives" in out, out)
check("3: asks 'Delete these 2?'", len(asked) == 1 and asked[0].startswith("Delete these 2?"), asked)
check("3: says it is done", "Forgotten." in out, out)
again = memory.Memory(memory.folder(None))
check("3: both gone after yes, also after reopening", "pizza" not in " ".join(texts(again)).lower(), texts(again))
check("3: unrelated facts kept, in order", texts(again) == ["Robin", "I like chess", "I like parties"], texts(again))
check("3: the day log is byte-identical", raw(DAY) == day_before)
check("3: the day log still has what was said", again.read_day("2026-12-10")[0].endswith("I like pizza"))
check("3: the log says how many, never which", "forget 2 facts" in open(LOG).read()
      and "pizza" not in open(LOG).read().lower())

# --- anything but exactly yes leaves facts.age byte-identical -------------------------------------------------------
for answer in ("", "no", " yes", "yes ", "Yes", "YES", "yes please", "y", "yes.", "\tyes"):
    m = reset_owner()
    before = hashes(MEM)
    out, asked = forget(m, "pizza", answer)
    check("not yes (%r): nothing forgotten" % answer, hashes(MEM) == before and "Nothing was forgotten." in out
          and len(m.facts) == 5, out)
m = reset_owner()
out, _ = forget(m, "pizza", "yes\n")
check("yes with only a trailing newline counts as yes", "Forgotten." in out and len(m.facts) == 3, out)


def ends_input(prompt):
    raise EOFError


m = reset_owner()
before = hashes(MEM)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    governor.forget_facts(m, "pizza", ask=ends_input)
check("end of input at the question: nothing forgotten", hashes(MEM) == before
      and "Nothing was forgotten." in buf.getvalue(), buf.getvalue())

# --- zero matches: say so, no prompt, nothing changed --------------------------------------------------------------
m = reset_owner()
before = hashes(MEM)
out, asked = forget(m, "sushi", "yes")
check("zero matches: no question asked", asked == [], asked)
check("zero matches: says so", "Nothing I remember matches sushi." in out, out)
check("zero matches: nothing changed", hashes(MEM) == before)

# --- no words: the usage line --------------------------------------------------------------------------------------
out, asked = forget(m, "  ", "yes")
check("no words: usage line, no question", "Type /forget and the words to look for" in out and asked == [], out)

# --- one match: singular question --------------------------------------------------------------------------------
m = reset_owner()
out, asked = forget(m, "chess", "yes")
check("one match: 'Delete this one?'", asked and asked[0].startswith("Delete this one?"), asked)

# --- the name can be forgotten -----------------------------------------------------------------------------------
m = reset_owner()
out, asked = forget(m, "name", "yes")
check("name: listed as /memory shows it", "Your name is Robin" in out, out)
again = memory.Memory(memory.folder(None))
check("name: gone, name() is empty", m.name() == "" and again.name() == "", again.facts)
check("name: the notes are kept", len(again.facts) == 4, texts(again))

# --- locked memory or no key: cannot change it now ---------------------------------------------------------------
m = reset_owner()
before = hashes(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-OTHER\n")
locked = memory.Memory(memory.folder(None))
out, asked = forget(locked, "pizza", "yes")
check("locked: memory really is locked", locked.state == "locked", locked.state)
check("locked: says it cannot be changed, no question", "can't be changed right now" in out and asked == [], out)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
check("locked: nothing changed", hashes(MEM) == before)
try:
    locked.forget(locked.facts)
    ok = False
except OSError:
    ok = True
check("locked: Memory.forget refuses too", ok and hashes(MEM) == before)
m = reset_owner()
m.can_save = False
before = hashes(MEM)
out, asked = forget(m, "pizza", "yes")
check("cannot save: says it cannot be changed, nothing changed", "can't be changed right now" in out
      and asked == [] and hashes(MEM) == before, out)

# --- in the console: /forget is the slash command, not the gate's "forget" refusal ---------------------------------
reset_owner()
gov = governor.Governor(manifest={"version": "test"}, caps={})
gated = []
gov.gate = lambda line: (gated.append(line), ("Fine.", "en"))[1]
out, asked = console(gov, ["/forget me pizza"])
check("console: '/forget me pizza' never reaches the gate", gated == [], gated)
check("console: '/forget me pizza' is a search, zero matches", "Nothing I remember matches me pizza." in out, out)
day_before = raw(DAY)
out, asked = console(gov, ["/forget pizza", "yes"])
check("console: /forget pizza lists, asks, forgets", "I like pizza" in out and asked
      and asked[0].startswith("Delete these 2?") and "Forgotten." in out, (out, asked))
check("console: the turn is not saved to the day log", raw(DAY) == day_before and gated == [])
check("console: the next prompt has no pizza fact", "they told you: i like pizza" not in gov.mem.for_model().lower()
      and "they told you: i like chess" in gov.mem.for_model().lower(), gov.mem.for_model())
out, asked = console(gov, ["/Forget"])
check("console: /forget alone gives the usage line", "Type /forget and the words" in out and not asked, out)

# --- sam's /forget never touches the owner's facts -----------------------------------------------------------------
reset_owner()
SAM = registry.User("sam", "Sam", tools=["time", "memory"])
sam = memory.Memory(memory.folder(SAM))
sam.save_turn("my name is Sam. I like pizza", "Hi Sam.")
owner_before = {k: v for k, v in hashes(MEM).items() if not k.startswith("users/")}
sam = memory.Memory(memory.folder(SAM))
out, asked = forget(sam, "pizza", "yes")
check("sam: only sam's fact is listed", out.count("pizza") == 1 and "olives" not in out, out)
after = hashes(MEM)
check("sam: owner's files byte-identical", all(after[k] == v for k, v in owner_before.items()))
check("sam: sam's pizza is gone, sam's name kept", texts(memory.Memory(memory.folder(SAM))) == ["Sam"],
      texts(memory.Memory(memory.folder(SAM))))
check("sam: owner still has both pizza facts", len(memory.Memory(memory.folder(None)).matching_facts("pizza")) == 2)
sam.save_turn("I like pizza", "Nice.")              # sam has a pizza fact again for the console run
# Through the console: /user sam, then /forget, as the person at the console does it.
with open(os.environ["ANI_USERS"], "w") as f:
    f.write('[{"id": "owner"}, {"id": "sam", "name": "Sam", "tools": ["time", "memory"]}]')
gov = governor.Governor(manifest={"version": "test"}, caps={})
gov.gate = lambda line: ("Fine.", "en")
owner_before = {k: v for k, v in hashes(MEM).items() if not k.startswith("users/")}
out, asked = console(gov, ["/user sam", "/forget pizza", "yes"])
after = hashes(MEM)
check("console sam: lists only sam's fact", "Delete this one?" in "".join(asked) and "olives" not in out, out)
check("console sam: owner's files byte-identical", all(after[k] == v for k, v in owner_before.items()))
check("console sam: sam's pizza gone", memory.Memory(memory.folder(SAM)).matching_facts("pizza") == [])

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
