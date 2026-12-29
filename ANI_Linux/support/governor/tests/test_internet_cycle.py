#!/usr/bin/env python3
"""Internet turned on and off, again and again, in the chat (Phil 2026-12-29 15:56: "multiple test cases about
turning internet on and trying things, turning it off, trying things, making sure it's asking for permission").
Every web search is counted at the one place it is sent (situation.run_tool), so "nothing is sent before yes" is
checked, not assumed. Fake age, no model, no Podman, no network.
    python3 ANI_Linux/support/governor/tests/test_internet_cycle.py
1. Standing on: a live question searches.
2. Off, in many wordings: "OK. My internet is off.", saved as off.
3. After off: live questions ask first, and nothing is searched before the answer.
4. "no": nothing searched, the question is answered without the internet.
5. "once": one search, and the next live question asks again.
6. A restart (a new governor) keeps standing on, and keeps off.
7. An upgrade-style restart (a new version, same memory volume) keeps off.
8. The API (a phone or another program) cannot turn the internet on; only the owner at ANI's own window can.
9. "off" sentences that are not about ANI's internet change nothing.
"""
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))
T = tempfile.mkdtemp(prefix="ani-net-cycle-")
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"),
                  ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
                  ANI_REGISTRY=os.path.join(T, "registry.json"), ANI_WANTED_FILE=os.path.join(T, "wanted.jsonl"),
                  ANI_PERMISSIONS="internet=off")
os.environ.pop("ANI_GRANTS", None)
os.environ.pop("ANI_RESTART_OUT", None)
sys.path.insert(0, GOV)
import capabilities  # noqa: E402
import gate  # noqa: E402
import governor  # noqa: E402
import grants  # noqa: E402
import situation  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   got: %r" % (got,)))


SEARCHED = []                                   # every search that was sent, at the one place a search is sent


def fake_run_tool(name, caps, mem, line=""):
    if name in ("web_search", "web_fetch"):
        SEARCHED.append((name, line))
        return "[1] found"
    return ""


capabilities.VERIFY["internet"] = lambda quick=True: (True, "reached test")
situation.run_tool = fake_run_tool
situation.search_ready = lambda *a, **k: True
governor.model_intent = lambda line: "chat"
governor.pick_tool = lambda line: "web_search"  # the model always wants a search: the governor must still ask
QUIET = dict(say=lambda *a: None, classify_unclear=lambda l: "chat")
ASK_Q, ASK_P = gate.fixed("ask_query", "en"), gate.fixed("ask_plain", "en")
OFF_NOW, OFF_ALREADY = gate.fixed("net_now_off", "en"), gate.fixed("net_already_off", "en")
LIVE = ["what's the weather in Toronto", "what's the news today", "who won the Leafs game last night",
        "what are the hockey scores tonight", "look up the population of Thorold", "search the web for llamas"]
OFF = ["turn the internet off", "stop using the internet", "don't let you go online", "switch off your internet",
       "revoke internet", "no more internet", "disable web access", "turn off your internet", "stop going online",
       "please turn off the internet", "I don't want you using the internet", "take away your internet access",
       "go offline", "you should go offline now", "don't use the internet anymore", "cut off your internet", "internet off"]


def new(manifest=None, user=None):
    return governor.Governor(manifest=manifest or capabilities.load_manifest(), user=user)


def net(g):
    return g.caps["internet"][0]


def clear():
    if os.path.exists(grants.path()):
        os.remove(grants.path())


def turn(g, line, pick="web_search"):
    """One message as the chat window runs it: the gate, then (no fixed reply) the tool the model picked.
    Returns what the person sees from the governor: its fixed reply, its question, or None (the model answers)."""
    r, _ = g.gate(line, **QUIET)
    if r is not None:
        return r
    g.ask_reply = ""
    g.tool_result(g.replay or line, pick=lambda _l: pick)
    return g.ask_reply or None


def standing(g):
    turn(g, "turn on the internet")
    return turn(g, "standing permission")


# 1. Standing on -> a live question searches, with no question asked
clear()
g = new()
check("1: starts off", not net(g), g.caps)
check("1: standing permission given", standing(g) == gate.fixed("grant_standing", "en") and net(g))
for q in LIVE[:4]:
    del SEARCHED[:]
    r = turn(g, q)
    check("1: %r searches, no question" % q, r is None and len(SEARCHED) == 1, (r, SEARCHED))

# 2. Off in many wordings, each from standing on: off at once, the same sentence, saved as off
for phrase in OFF:
    clear()
    g = new()
    standing(g)
    r = turn(g, phrase)
    check("2: %r -> 'OK. My internet is off.'" % phrase, r == OFF_NOW and not net(g), r)
    check("2: %r saved as off" % phrase, grants.get("owner") == "off", grants.load())
r = turn(g, "turn the internet off")
check("2: off again -> already off", r == OFF_ALREADY, r)

# 3. After off: every live question asks, and nothing is searched before the answer
clear()
g = new()
standing(g)
turn(g, "turn the internet off")
for q in LIVE:
    del SEARCHED[:]
    r = turn(g, q)
    check("3: %r asks" % q, r == ASK_Q, r)
    check("3: %r sent nothing" % q, SEARCHED == [] and not net(g), SEARCHED)
    turn(g, "no")
# a direct tool pick while off (the model's own choice) also asks, and runs nothing
del SEARCHED[:]
g.ask_reply = ""
out = g.tool_result("who is the mayor of Toronto", pick=lambda line: "web_search")
check("3: a tool picked by the model while off asks", out == "" and g.ask_reply == ASK_Q and SEARCHED == [],
      (out, g.ask_reply, SEARCHED))
turn(g, "no")

# 4. "no" -> nothing searched; the question goes to the model with the internet still off
del SEARCHED[:]
turn(g, "what's the weather in Toronto")
r, _ = g.gate("no", **QUIET)
check("4: no -> stays off, said plainly", r == gate.fixed("grant_no", "en") and not net(g), r)
check("4: no -> nothing searched", SEARCHED == [], SEARCHED)
r = turn(g, "tell me a joke", pick="none")
check("4: the next ordinary message goes to the model, nothing searched", r is None and not net(g) and
      g.forced is None, (r, g.forced))
check("4: still nothing searched", SEARCHED == [], SEARCHED)
del SEARCHED[:]
r = turn(g, "what's the news today")
check("4: the next live question asks again", r == ASK_Q and SEARCHED == [], (r, SEARCHED))
turn(g, "no")

# 5. "once" -> one search; the next live question asks again; repeated cycles
for cycle in range(3):
    del SEARCHED[:]
    r = turn(g, LIVE[cycle])
    check("5.%d: %r asks" % (cycle, LIVE[cycle]), r == ASK_Q and SEARCHED == [], (r, SEARCHED))
    r = turn(g, "just this once")
    check("5.%d: once -> exactly one search, for the waiting question" % cycle, r is None and len(SEARCHED) == 1
          and SEARCHED[0][1] in (LIVE[cycle], situation.local_query(LIVE[cycle], g.mem)
                                 if hasattr(situation, "local_query") else LIVE[cycle]), (r, SEARCHED))
    del SEARCHED[:]
    r = turn(g, LIVE[cycle + 3])
    check("5.%d: the next live question asks again" % cycle, r == ASK_Q and SEARCHED == [] and not net(g),
          (r, SEARCHED))
    turn(g, "no")
check("5: once wrote nothing (still saved as off)", grants.get("owner") == "off", grants.load())

# 6. Restarts: standing survives, off survives
clear()
g = new()
standing(g)
g2 = new()
check("6: standing -> restart: still on", net(g2))
del SEARCHED[:]
check("6: and a live question searches with no question", turn(g2, "what's the news today") is None and
      len(SEARCHED) == 1, SEARCHED)
turn(g2, "turn the internet off")
g3 = new()
check("6: off -> restart: still off", not net(g3))
del SEARCHED[:]
check("6: and a live question asks, nothing sent", turn(g3, "what's the news today") == ASK_Q and SEARCHED == [],
      SEARCHED)
turn(g3, "no")
standing(g3)
check("6: on -> off -> on -> restart: on", net(new()))
turn(g3, "stop using the internet")
check("6: on -> off -> on -> off -> restart: off", not net(new()))

# 7. An upgrade-style restart: a new version, the same memory volume. Off stays off.
before = open(grants.path()).read()
m = capabilities.load_manifest()
m = dict(m, version="99.0.0")
g = new(manifest=m)
check("7: new version, grants file kept as it was", open(grants.path()).read() == before)
check("7: new version starts off", not net(g))
del SEARCHED[:]
check("7: and asks before a live question, nothing sent", turn(g, "what's the weather in Toronto") == ASK_Q and
      SEARCHED == [], SEARCHED)
turn(g, "no")
check("7: upgrade.sh never touches the memory volume", "memory volume and its key are never touched" in
      open(os.path.join(GOV, "upgrade.sh")).read())
os.environ["ANI_PERMISSIONS"] = "internet=on"
check("7: an upgrade that ships internet=on as the computer's setting does not override the person's off",
      not net(new(manifest=m)))
os.environ["ANI_PERMISSIONS"] = "internet=off"

# 8. The API (away from ANI's window) cannot turn the internet on, even for the owner
import api  # noqa: E402
SAYS = []
governor.ask = lambda messages, **kw: SAYS.append(messages) or "MODEL"
clear()
api._Gov.govs.clear()
for first, answer in (("turn on the internet", "standing"), ("turn on the internet", "just this once"),
                      ("what's the weather in Toronto", "standing"), ("what's the weather in Toronto", "yes"),
                      ("standing", "standing")):
    api._Gov.govs.clear()
    del SEARCHED[:]
    api._ask(first)
    out, _ = api._ask(answer)
    check("8: API %r then %r: nothing saved" % (first, answer), grants.get("owner") == "", grants.load())
    check("8: API %r then %r: nothing searched" % (first, answer), SEARCHED == [], SEARCHED)
    check("8: API %r then %r: still off" % (first, answer), not net(api._Gov.get("owner")),
          api._Gov.get("owner").caps)
api._Gov.govs.clear()
out, _ = api._ask("turn on the internet")
check("8: the API says it is turned on at ANI's own window", out == gate.fixed("ask_at_window", "en"), out)
g = new()
standing(g)
api._Gov.govs.clear()
del SEARCHED[:]
out, _ = api._ask("turn the internet off")
check("8: the API may turn it off", out == OFF_NOW and not net(api._Gov.get("owner")), out)
check("8: owner at the window after an API off: off", not net(new()))
check("8: owner at the window can turn it on again", standing(new()) == gate.fixed("grant_standing", "en"))
clear()
api._Gov.govs.clear()

# 9. "off" sentences that are not about ANI's internet change nothing
g = new()
standing(g)
for line in ("turn off the lights", "the internet is off at my house", "my internet was off all morning",
             "switch off the TV", "my router turned off the internet last night", "turn the oven off",
             "how do I turn off the internet on my kid's tablet", "I stopped using Facebook", "I had to go offline for a bit",
             "are you offline?"):
    r, _ = g.gate(line, **QUIET)
    check("9: %r is not an off" % line, r != OFF_NOW and net(g) and grants.get("owner") == "standing", r)
clear()

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
