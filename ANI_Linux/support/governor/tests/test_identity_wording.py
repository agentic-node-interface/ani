#!/usr/bin/env python3
"""ANI's wording about itself (task 58e3ecd6, UAT 12-27 rows 28 and 31; Phil 12-27: ANI calls itself a model or
chatbot on your computer, consistently, and a short remark gets one calm line). Fake age, no model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_identity_wording.py
"""
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))   # repository top
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_USERS=os.path.join(MEM, "users.json"))
sys.path.insert(0, GOV)
import governor  # noqa: E402
import identity  # noqa: E402

passed = failed = 0
LINE = "I am ANI, a chatbot running on your computer."


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def run(text, asked=False, name="ANI", step=3):
    """The answer as shown, fed to the filter a few characters at a time as the model streams it."""
    f = governor.IntroFilter(asked, name)
    return ("".join(f.feed(text[i:i + step]) for i in range(0, len(text), step)) + f.close()).strip()


# 1. The model's answers as recorded in the acceptance replays.
ROW28 = ("I am a large language model, trained by Google. I do not have an age. I was created and am continuously "
         "being updated. I don't have a personal lifespan like a person does.")
got = run(ROW28, asked=True)
check("row 28: 'trained by Google' never shown, ANI's own line stands in", got.startswith(LINE + " I do not have an age.")
      and "trained by Google" not in got, got)
ROW31 = ("I understand you said I crashed. I am currently back online. I am ANI, a chatbot running on your computer. "
         "What can I do for you?")     # the "I am Gemma 3n E2B" sentence came from the prompt, gone since d99f1eca
got = run(ROW31)
check("row 31: the introduction in the middle of an unasked answer goes",
      got == "I understand you said I crashed. I am currently back online. What can I do for you?", got)
check("row 31: one calm line", len(got) <= 220 and "Gemma" not in got and "chatbot" not in got, got)

got = run("I am back online. I apologize for the interruption. I am a language model created by the Gemma team. "
          "I don't have an age. I am a computer program.")
check("row 31 at 5b54563: the stock line in the middle of an unasked answer goes", got ==
      "I am back online. I apologize for the interruption. I don't have an age. I am a computer program.", got)

# 2. Gemma's stock lines, every wording seen, every piece size.
STOCK = ("I am a large language model, trained by Google.",
         "I'm a large language model, trained by Google.",
         "I am a large language model trained by Google DeepMind.",
         "I am Gemma, an open-weights AI model created by the Gemma team at Google DeepMind.",
         "I am an open weights model, created by the Gemma team.",
         "I am a language model developed by Google!",
         "I am a language model created by the Gemma team.",      # replay at 5b54563, rows 28 and 31
         "I am a Gemma model from Google.")
for s in STOCK:
    for step in (1, 4, 500):
        got = run(s + " Paris is the capital of France.", step=step)
        check("stock line goes, unasked, step %d: %r" % (step, s[:40]), got == "Paris is the capital of France.", got)
        got = run(s + " I have no body.", asked=True, step=step)
        check("stock line replaced, asked, step %d: %r" % (step, s[:40]), got == LINE + " I have no body.", got)
    check("stock line alone is never a blank answer: %r" % s[:40], run(s) == LINE, run(s))
    check("stock line alone, asked: %r" % s[:40], run(s, asked=True) == LINE, run(s, asked=True))
    check("stock line in the middle, asked: %r" % s[:40],
          run("No. " + s + " That is all.", asked=True) == "No. " + LINE + " That is all.",
          run("No. " + s + " That is all.", asked=True))
check("the stand-in line uses ANI's name now", run(STOCK[0], asked=True, name="Bob") ==
      "I am Bob, a chatbot running on your computer.", run(STOCK[0], asked=True, name="Bob"))
check("a renamed ANI's unasked introduction goes too",
      run("I am Bob, a chatbot running on your computer. The answer is 4.", name="Bob") == "The answer is 4.")

# 3. What must stay as it was.
for text in ("I am a large language model, so I cannot taste food.", "I am happy to help. What do you need?",
             "I think so.", "The Seine runs through Paris. I am sure of it.", "I am an open book.\nAsk away.",
             "I am a model of patience today.", "It is 4.\n\nI am glad you asked."):
    for step in (1, 5, 500):
        check("kept whole, step %d: %r" % (step, text[:40]), run(text, step=step) == text, run(text, step=step))
check("asked about itself: the introduction stays whole", run(governor.INTRO, asked=True) == governor.INTRO)
check("only the introduction, unasked: stays whole", run(governor.INTRO) == governor.INTRO, run(governor.INTRO))
check("opening introduction goes when more follows", run(governor.INTRO + " Tides come from the moon.") ==
      "Tides come from the moon.", run(governor.INTRO + " Tides come from the moon."))
check("'Right now I can chat with you here.' alone is an answer",
      run("Right now I can chat with you here. Ask me anything.") == "Right now I can chat with you here. Ask me anything.")
f = governor.IntroFilter()
check("a plain answer is not held", f.feed("The Seine ") == "The Seine ")
f = governor.IntroFilter()
check("'I ' is let out once it cannot be the introduction", f.feed("I ") == "" and f.feed("think so.") == "I think so.")
check("'You crashed' is not a question about ANI",
      not governor._asked_about_self([{"role": "user", "content": "You crashed"}]))

# 4. The governor's own answers.
for q in ("Gemma created you?", "Did Google make you?", "did google build you", "So Google trained you?",
          "Were you made by Google?", "you were created by Gemma?", "Are you Gemma?", "are you really from Google?",
          "What are you built on?"):
    check("built-on line: %r" % q, governor.own_answer(q, "en") == governor.MODEL_ANSWER, governor.own_answer(q, "en"))
for q in ("Did Google make a new phone?", "Is Gemma any good?", "Google made you a better search page, right",
          "Are you able to open Google?", "Can you search Google for me?"):
    check("not about ANI's maker: %r" % q, governor.own_answer(q, "en") is None, governor.own_answer(q, "en"))
check("who built you keeps its own answer", governor.own_answer("Who built you?", "en").startswith("I built myself."))
for q in ("How old are you?", "how old r u", "What is your age?", "When were you born?", "when is your birthday"):
    got = governor.own_answer(q, "en")
    check("age: %r" % q, got == governor.AGE_ANSWER, got)
for q in ("How old is the Eiffel Tower?", "How old am I?", "When were you last updated?"):
    check("not ANI's age: %r" % q, governor.own_answer(q, "en") is None, governor.own_answer(q, "en"))
check("age: English only", governor.own_answer("How old are you?", "fr") is None)
identity.save(dict(identity.DEFAULT, born="2026-12-24T17:00:00Z"))
got = governor.own_answer("How old are you?", "en")
check("age: the day its record was made is said", got == governor.AGE_ANSWER +
      " I first started on this computer on 24 December 2026.", got)
check("age answer is short and names no maker", len(got) <= 220 and not governor.re.search("Google|Gemma", got), got)

# Questions about ANI's own code answer as ANI (Phil 12-29 15:20, task f0957917): never about Gemma, never a search.
for q in ("Where can I find your source code?", "where is your source code", "Are you open source?", "can I see your code?",
          "is ANI open source?", "What is your license?", "what licence are you under", "Where can I download ANI?",
          "where's ANI's github", "Is your code public?"):
    got = governor.own_answer(q, "en")
    check("source: %r" % q, got == governor.SOURCE_ANSWER, got)
check("source answer: open source, MIT, the one address, no model named",
      "open source" in governor.SOURCE_ANSWER and "MIT" in governor.SOURCE_ANSWER
      and "github.com/agentic-node-interface/ani." in governor.SOURCE_ANSWER
      and not governor.re.search("Google|Gemma", governor.SOURCE_ANSWER))
check("who made you is still ANI's own line", governor.own_answer("Who made you?", "en").startswith("I built myself."))
for q in ("Where can I find the source code for Firefox?", "Is Linux open source?", "What license is GPL?",
          "how do I view page source", "where can I get my code reviewed", "what is the MIT license?"):
    check("not ANI's code: %r" % q, governor.own_answer(q, "en") is None, governor.own_answer(q, "en"))
# Names array (task 898da257): with Bob on the list the scripted introduction says "I also go by Bob."; unasked, that
# sentence goes with the introduction it follows, asked, it stays.
_real_names = governor.identity.names
governor.identity.names = lambda: ["ANI", "Bob"]
try:
    LONG = "I am ANI, a chatbot running on your computer. I also go by Bob. Paris is the capital of France."
    got = run(LONG)
    check("names: unasked, 'I also go by Bob.' goes with the introduction", got == "Paris is the capital of France.", got)
    got = run("I am ANI, a chatbot running on your computer. I also go by Bob.", asked=True)
    check("names: asked, 'I also go by Bob.' stays", got == "I am ANI, a chatbot running on your computer. I also go by "
          "Bob.", got)
finally:
    governor.identity.names = _real_names
print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
