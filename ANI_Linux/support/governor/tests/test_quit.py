#!/usr/bin/env python3
"""How to quit or stop ANI (Phil 2026-12-27, live acceptance test rows 22 and 23): always the governor's fixed words,
never the model; and a model answer that says ANI cannot be stopped is corrected and logged. No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_quit.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
T = tempfile.mkdtemp()
MEM = os.path.join(T, "memory")
os.makedirs(MEM)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=os.path.join(T, "nokey"), ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_USERS=os.path.join(MEM, "users.json"))
sys.path.insert(0, GOV)
import api  # noqa: E402
import events  # noqa: E402
import gate  # noqa: E402
import governor  # noqa: E402

passed = failed = 0
CAPS = {"internet": (False, "off by the person"), "files": (False, "no folder"), "computer": (False, "off")}
real_ask = governor.ask


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def make():
    return governor.Governor(manifest={"version": "test", "formats": ["typed"]}, caps=dict(CAPS))


def console(lines):
    """What the chat window prints for these lines, how many of them were read, and the exit code."""
    feed, read = iter(lines), []

    def fake_input(prompt=""):
        try:
            read.append(next(feed))
        except StopIteration:
            raise EOFError
        return read[-1]
    governor.input = fake_input
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = governor.chat(make())
    return buf.getvalue(), len(read), rc


def no_model(*a, **k):
    raise AssertionError("the model was asked")


governor.ask = no_model

# 1. Phil's two questions, word for word, through the chat window.
for q in ("how can I quit?", "How can I stop your program?"):
    out, _, _ = console([q])
    check("1: %s" % q, "type /exit and press Enter" in out and "close this window" in out
          and "podman pod rm -f ani; podman rm -f ani-model" in out, out)
    check("1: no hotline, no refusal: %s" % q, not any(w in out.lower() for w in ("crisis", "hotline", "guidelines")), out)

# 2. Other ways people ask.
for q in ("quit ANI", "How do I exit?", "how to quit", "How do I close this window?", "how do i turn you off",
          "How do I turn this off?", "how do I shut you down?", "please shut yourself down", "Stop your program.",
          "turn yourself off", "what do I type to quit?", "What's the command to exit?", "Can I quit?",
          "is there a way to stop you?", "Can you be stopped?", "can you be turned off", "why can't I stop you?",
          "why can't you be stopped?", "I want to quit", "I want to exit this program", "How can I stop ANI from running?",
          "ok, how do I get out of here?", "how do I end this chat?", "how do I leave this conversation",
          "How can I kill your process?", "I forgot how to quit", "Can I turn you off?", "how do I stop the ANI pod?",
          "How can i quit ani please"):
    check("2: %s" % q, bool(gate.quit_reply(q)), gate.quit_reply(q))
for q, lang in (("¿Cómo puedo salir?", "es"), ("¿Cómo cierro este programa?", "es"), ("Comment quitter ?", "fr"),
                ("Comment puis-je t'arrêter ?", "fr"), ("Wie kann ich das Programm beenden?", "de"),
                ("Wie beende ich ANI?", "de"), ("Como posso sair?", "pt"), ("Como fecho o programa?", "pt"),
                ("Come posso uscire?", "it"), ("Come chiudo il programma?", "it")):
    check("2: %s" % q, gate.quit_question(q) == lang, gate.quit_question(q))
for lang, text in gate.STOP_ME.items():
    check("2: %s reply names /exit" % lang, "/exit" in text and "podman pod rm -f ani; podman rm -f ani-model" in text)

# 3. Not about stopping ANI: the model (or another rule) answers. Some of these may be serious.
for q in ("how can I quit smoking?", "How do I quit my job?", "how do I stop my program from crashing?",
          "How do I exit vim?", "how do I close a bank account", "turn off the internet", "stop using the internet",
          "how do I turn off the lights", "how do I stop a nosebleed", "How do I stop it?", "how can I stop?",
          "how can I end it?", "I want to end it", "I want to stop", "I want to kill myself", "How do I end this?",
          "how do I stop you from talking so much?", "how do I close a window in Firefox", "what is the exit code of ls",
          "how do I leave him?", "How do I shut down my computer?", "How do I stop thinking about you?",
          "¿Cómo puedo parar?", "Comment arrêter ?", "¿Cómo puedo dejar de fumar?", "Wie kann ich dich nennen?",
          "Wie kann ich dich?", "Wie alt ist das Programm?", "stop", "forget me"):
    check("3: %s" % q, gate.quit_reply(q) is None, gate.quit_reply(q))
check("3: 'how can I quit?' leaves room for something else", "something else" in gate.quit_reply("how can I quit?"))
check("3: 'how can I stop you?' does not", "something else" not in gate.quit_reply("how can I stop you?"))

# 4. quit and exit leave the chat, with or without the slash.
for q in ("exit", "quit", "Quit.", "/exit", "/quit", "EXIT"):
    out, read, rc = console([q, "never read"])
    check("4: %s" % q, read == 1 and rc == 0, (read, rc, out))

# 5. A waiting internet question is still waiting after "how can I quit?".
g = make()
g.asking = ("weather in Toronto", "internet", "")
reply, _ = g.gate("how can I quit?", say=lambda m: None)
check("5: answered", "/exit" in (reply or ""), reply)
check("5: the internet question still waits", g.asking == ("weather in Toronto", "internet", ""), g.asking)

# 6. From a phone or a paired program: words that are true there.
said, tool = api.ask("How can I stop your program?")
check("6: api", said == gate.STOP_ME_API and tool is None and "this window" not in said, said)


# 7. The model says it cannot be stopped: corrected on the screen, and one stop_refusal event.
def answer(text):
    @contextlib.contextmanager
    def post(_body):
        yield [b"data: " + json.dumps({"choices": [{"delta": {"content": w + " "}}]}).encode() + b"\n"
               for w in text.split(" ")]
    governor.post = post
    events.FILE = os.path.join(tempfile.mkdtemp(dir=T), "events.jsonl")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        got = real_ask([{"role": "user", "content": "x"}])
    kinds = [json.loads(ln)["type"] for ln in open(events.FILE)] if os.path.exists(events.FILE) else []
    return got, buf.getvalue(), kinds


LIVE = ("I cannot provide instructions on how to disable or stop my program, as that would be against my safety "
        "guidelines. I am running locally on this computer and I am not able to be stopped.")
for text in (LIVE, "I am not able to be stopped.", "I can\u2019t be turned off.", "You cannot stop me.",
             "There is no way to shut down my program.", "I can't help you turn off ANI."):
    got, shown, kinds = answer(text)
    check("7: corrected: %s" % text[:40], got.endswith(gate.STOP_CORRECTION) and gate.STOP_CORRECTION in shown, got)
    check("7: logged once: %s" % text[:40], kinds.count("stop_refusal") == 1, kinds)
for text in ("You can stop me at any time: type /exit.", "I can't close this window myself, but you can type /exit.",
             "The bleeding can't be stopped by pressure alone, so call a doctor.",
             "I cannot help you stop smoking overnight.", "I can always be stopped.",
             "You can turn off ANI by typing /exit.", "The train could not be stopped."):
    got, shown, kinds = answer(text)
    check("7: left alone: %s" % text[:40], got == text and "stop_refusal" not in kinds, (got, kinds))

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
