#!/usr/bin/env python3
"""A liking is saved only when the person states it outright (task 9da6060f). No Podman, no model needed.
    python3 ANI_Linux/support/governor/tests/test_negated_facts.py

Seen 2026-12-29: ANI said "you like cold weather" to a person who hates it. The save rule took the first "I like ..."
anywhere in a line, so a sentence that turned the liking round ("I don't think I like cold weather") or reported
someone else's view ("my wife says I like cold weather") was saved as the plain liking. Both copies of the rule are
checked: governor/memory.py and the older ani_chat.py.
"""
import importlib.util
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
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE)
sys.path.insert(0, GOV)
import memory  # noqa: E402

spec = importlib.util.spec_from_file_location("ani_chat", os.path.join(ROOT, "ANI_Linux", "support", "ani_chat.py"))
ani_chat = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ani_chat)

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def notes(mod, text):
    return [t for kind, t in mod.find_facts(text) if kind == "note"]


# Said outright: saved word for word, the dislike with its "hate" or "don't".
SAVED = [
    ("I hate cold weather", "I hate cold weather"),
    ("I hate cold weather.", "I hate cold weather"),
    ("I don't like cold weather", "I don't like cold weather"),
    ("I don’t like cold weather", "I don't like cold weather"),
    ("I do not like cold weather at all", "I do not like cold weather at all"),
    ("I dislike cold weather", "I dislike cold weather"),
    ("i really like growing tomatoes", "I really like growing tomatoes"),
    ("Honestly, I love jazz!", "I love jazz"),
    ("No, I like jazz", "I like jazz"),
    ("My sister is Ann and I like jazz", "I like jazz"),
    ("It rained. I hate cold weather", "I hate cold weather"),
    ("I never said that. I prefer tea", "I prefer tea"),
    ("I don't like cold weather, I like warm weather", "I don't like cold weather, I like warm weather"),
    # a "but" starts a new clause: what stood before it no longer turns the liking round (gonk's review)
    ("Nobody believes me, but I hate cold weather", "I hate cold weather"),
    ("I'm not a morning person, but I love coffee", "I love coffee"),
    ("I’m not a morning person but honestly I love coffee", "I love coffee"),
    ("My wife says I am odd; I like winter", "I like winter"),
    ("My sister is Ann, I like jazz", "I like jazz"),
    ("Well, to be fair. Yes, I enjoy long walks", "I enjoy long walks"),
]
# Turned round, reported, asked or about a bare "it": nothing is saved, and never the opposite.
NOT_SAVED = [
    "I don't think I like cold weather",
    "I do not think I like cold weather",
    "I wouldn't say I like cold weather",
    "It's not that I like cold weather",
    "Nobody thinks I like cold weather",
    "No one believes I like cold weather",
    "My wife says I like cold weather but I hate it",
    "They told me I like cold weather",
    "I doubt I enjoy cold weather",
    "If I like the cold I will say so",
    "I never said I like cold weather",
    "I used to like cold weather but now I hate it",
    "It isn't true that I like cold weather",
    "It isn’t that I like cold weather",          # curly apostrophe, as phones type it (gonk's review)
    "It's false that I like cold weather",
    "People assume I love snow",
    "Everyone knows I love snow",                       # no turning word at all: it does not open its clause
    "She said that, honestly, I like winter",
    "My wife says, well, I like winter",
    "She thinks, well, I like winter",
    "They think, honestly, I like winter",
    "She doesn’t agree that, honestly, I like winter",
    "I don't think so, and I like to say I love snow",
    "We used to joke that I like the cold",
    "I hate it",
    "I love that!",
    "I like cold weather? No. I hate it.",
    "do you think I like jazz?",
]
for mod in (memory, ani_chat):
    who = mod.__name__
    for text, want in SAVED:
        got = notes(mod, text)
        check("%s saves %r as said" % (who, text), got == [want], got)
    for text in NOT_SAVED:
        got = notes(mod, text)
        check("%s saves nothing from %r" % (who, text), got == [], got)
    # the second liking in a line is taken when the first one is ruled out
    got = notes(mod, "She says I like winter. I hate cold weather")
    check("%s skips a reported liking and takes the one stated after it" % who, got == ["I hate cold weather"], got)
    # "remember that" is the person's own wording and is kept whole
    got = notes(mod, "Remember that I don't think I like cold weather")
    check("%s keeps a 'remember that' line whole" % who, got == ["I don't think I like cold weather"], got)

# What the model is shown is the saved line word for word.
with open(KEY, "w") as f:
    f.write("k\n")
if os.name != "nt":
    os.chmod(FAKE_AGE, 0o755)
    m = memory.Memory()
    m.save_turn("I hate cold weather", "Noted.")
    shown = memory.Memory().for_model()
    check("the model is shown the dislike as said", "They told you: I hate cold weather" in shown, shown[:200])
    m.save_turn("I don't think I like cold weather", "OK.")
    shown = memory.Memory().for_model()
    # the last chat's own words are shown too ("Person: I don't think I like ..."), so look at the fact lines only
    check("no opposite fact joins it later", "They told you: I like cold weather" not in shown
          and "They told you: I hate cold weather" in shown, shown[:300])

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
