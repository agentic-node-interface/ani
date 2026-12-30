#!/usr/bin/env python3
"""Prompt first in ANI Chat (task e4ad8a7c, Phil 2026-12-28 20:28): the banner and the prompt come at once and the
model loads behind them; a line typed early waits for the model; the launcher's banner is not drawn twice.
No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_prompt_first.py
"""
import contextlib
import io
import os
import sys
import tempfile
import time

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
T = tempfile.mkdtemp()
MEM = os.path.join(T, "memory")
os.makedirs(MEM)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=os.path.join(T, "nokey"), ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_USERS=os.path.join(MEM, "users.json"))
sys.path.insert(0, GOV)
import governor  # noqa: E402

passed = failed = 0


def check(name, ok):
    global passed, failed
    print(("ok   " if ok else "FAIL ") + name)
    if ok:
        passed += 1
    else:
        failed += 1


def slow_model(ok, delay):
    def w(tries=1200):
        time.sleep(delay)
        return ok
    return w


# 1. The wait runs behind the prompt: starting it returns at once, model_up then waits for the answer.
governor.wait_for_model = slow_model(True, 0.6)
t0 = time.time()
governor.start_model_wait()
check("starting the model wait returns at once", time.time() - t0 < 0.2)
check("a line typed early waits for the model, then goes on", governor.model_up() and time.time() - t0 >= 0.5)
check("once up, later lines do not wait again", (lambda s: governor.model_up() and time.time() - s < 0.05)(time.time()))

# 2. A model that never comes up: the held line gets the chat-engine line, not a hang.
governor.wait_for_model = slow_model(False, 0.1)
governor.start_model_wait()
check("a model that never comes up is reported, not waited on forever", governor.model_up() is False)

# 2b. The wait is capped: a model still loading after the limit gets the chat-engine line, not a longer wait.
governor.wait_for_model = slow_model(True, 1.0)
governor.start_model_wait()
t0 = time.time()
check("a held line waits no longer than the limit", governor.model_up(limit=0.2) is False and time.time() - t0 < 0.5)
governor.model_up()

# 2c. Only the slash commands the chat answers itself skip the wait; a mistyped /word waits like any line.
check("known slash commands are local", all([w] in governor.LOCAL_SLASH for w in
                                            ("pair", "paired", "unpair", "nodes", "user", "transcript", "memory")))
check("an unknown /word is not local", governor.plain("/foo bar").split()[:1] not in governor.LOCAL_SLASH)

# 3. main(): no model wait before the prompt; the banner is skipped when the launcher drew it.
seen = {}


def fake_chat(gov):
    seen["waiting"] = governor.MODEL_UP["thread"] is not None and governor.MODEL_UP["thread"].is_alive()
    return 0


governor.chat = fake_chat
for banner, want in (("1", False), ("", True)):
    governor.wait_for_model = slow_model(True, 0.5)
    governor.MODEL_UP.update(thread=None, ok=None)
    os.environ["ANI_BANNER_SHOWN"] = banner
    os.environ.pop("ANI_PROMPT_FIRST", None)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        t0 = time.time()
        governor.main()
    shown = "Agentic Node Interface" in out.getvalue()
    check("main reaches the chat before the model is up (banner flag %r)" % banner,
          seen.get("waiting") is True and time.time() - t0 < 0.4)
    check("banner drawn by the governor only when the launcher did not (flag %r)" % banner, shown is want)
    governor.model_up()

# 4. ANI_PROMPT_FIRST=0 brings back the wait before the prompt.
governor.wait_for_model = slow_model(True, 0.3)
governor.MODEL_UP.update(thread=None, ok=None)
os.environ["ANI_PROMPT_FIRST"] = "0"
with contextlib.redirect_stdout(io.StringIO()):
    t0 = time.time()
    governor.main()
check("ANI_PROMPT_FIRST=0 waits for the model before the chat", time.time() - t0 >= 0.3 and not seen.get("waiting"))

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
