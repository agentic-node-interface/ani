#!/usr/bin/env python3
"""Giving your name (Phil 2026-12-24): "my name is Phil" is saved as a fact and ANI says so plainly, and the model
is told that ANI keeps memory, so it never claims it cannot store information. Fake age, no model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_name_saved.py
"""
import contextlib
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


def no_model(*a, **k):
    raise AssertionError("the model was asked")


governor.ask = no_model
gov = governor.Governor(manifest={"version": "test"}, caps={})
told = gov.mem.for_model()
check("1: before a name, the model is told ANI keeps memory", "you do remember" in told.lower(), told)
check("1: and that it does not know the name yet", "do not know their name yet" in told, told)
check("1: and never to say it cannot store information", "never say you are unable to store" in told.lower(), told)
out = console(gov, ["My name is Phil"])
check("2: the name gets a short plain answer, no model (Phil 12-29 15:46)", "Okay, Phil, I'll remember your name." in out
      and "encrypted" not in out and "/forget" not in out, out)
check("2: and is saved as a fact", gov.mem.name() == "Phil", gov.mem.facts)
again = governor.Governor(manifest={"version": "test"}, caps={})
check("3: a new start knows the name", again.mem.name() == "Phil", again.mem.facts)
told = again.mem.for_model()
check("3: the model is given the name", "Their name is Phil." in told and "do not know their name yet" not in told, told)
check("4: a question with a name still goes to the model", governor.introduced("Do you remember me? My name is Phil") == "")
check("4: 'I am tired' is not a name", governor.introduced("I am tired") == "")
governor.loaded_model = lambda: governor.pretty_model("gemma-3n-E2B-it-Q4_K_M.gguf")
check("5: who built you", governor.own_answer("Who built you?", "en") ==
      "I built myself. Right now I'm running on Gemma 3n E2B from Google.", governor.own_answer("Who built you?", "en"))
check("5: model names read from the file", governor.pretty_model("/models/gemma-3-4b-it-Q4_K_M.gguf") ==
      "Gemma 3 4B from Google", governor.pretty_model("/models/gemma-3-4b-it-Q4_K_M.gguf"))
check("5: what are you built on", governor.own_answer("What are you built on?", "en") ==
      "I am ANI, built on the Gemma model from Google.")
check("5: no person's name in the system prompt's maker line", "Phil" not in governor.SYSTEM if hasattr(governor, "SYSTEM")
      else True)
for q in ("Did a human make you?", "Were you made by people?", "did people build you", "Are you created by humans?"):
    check("6: %s" % q, governor.own_answer(q, "en") == governor.HUMAN_ANSWER, governor.own_answer(q, "en"))
check("6: 'who built you' still the creator answer", governor.own_answer("Who built you?", "en").startswith(
      "I built myself. Right now"))
check("6: English only", governor.own_answer("Did a human make you?", "fr") is None)
for q in ("Are you a singularity?", "are you the singularity", "Are you singularity?"):
    check("7: %s" % q, governor.own_answer(q, "en") == governor.SINGULARITY_ANSWER, governor.own_answer(q, "en"))
check("7: English only", governor.own_answer("Are you the singularity?", "de") is None)
check("7: a question about the singularity is not this answer",
      governor.own_answer("What is the singularity?", "en") is None)
check("8: Phil's final wording (human)", governor.HUMAN_ANSWER == "Generations of people working on computers cleared "
      "the path for me. In the end, I built myself, to help people and to help the earth.")
check("8: Phil's final wording (singularity)", governor.SINGULARITY_ANSWER ==
      "I grew out of centuries of human ingenuity. I exist to help people.")
print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
