#!/usr/bin/env python3
"""Internet permission asked in the chat (Phil 2026-12-18 and 2026-12-24): once / standing / no, applied at once,
no terminal and no restart. Fake age, no model, no Podman, no network.
    python3 ANI_Linux/support/governor/tests/test_internet_ask.py
"""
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
                  ANI_PERMISSIONS="internet=off")
os.environ.pop("ANI_GRANTS", None)
sys.path.insert(0, GOV)
import capabilities  # noqa: E402
import gate  # noqa: E402
import governor  # noqa: E402
import grants  # noqa: E402
import registry  # noqa: E402
import situation  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print("%s %s%s" % ("ok  " if ok else "FAIL", name, "" if ok else "   got: %r" % (got,)))


LINK = [True]                                   # the link check: no real network in this test
capabilities.VERIFY["internet"] = lambda quick=True: (True, "reached test") if LINK[0] else (False, "network: down")
situation.search_ready = lambda *a, **k: True
governor.model_intent = lambda line: "chat"
QUIET = dict(say=lambda *a: None, classify_unclear=lambda l: "chat")
ASK_Q, ASK_P = gate.fixed("ask_query", "en"), gate.fixed("ask_plain", "en")


def new(user=None):
    return governor.Governor(manifest=capabilities.load_manifest(), user=user)


def net(g):
    return g.caps["internet"][0]


def clear():
    if os.path.exists(grants.path()):
        os.remove(grants.path())


# 1. A query that needs the internet, internet off: Phil's sentence, then "once" answers THAT query and turns off
g = new()
check("1: starts off", not net(g) and g.caps["internet"][1] == "turned off", g.caps)
r, _ = g.gate("what's the weather in Toronto", **QUIET)
check("1: asks with Phil's sentence", r == "Can I have your permission to check this one query, or do you want to "
      "give me standing permission for internet access?", r)
check("1: nothing is on until the person answers", not net(g) and not os.path.exists(grants.path()))
r, _ = g.gate("just this once", **QUIET)
check("1: once -> the waiting query goes to the model with a web search", r is None and g.forced == "web_search"
      and g.replay == "what's the weather in Toronto" and net(g), (r, g.forced, g.replay))
check("1: once writes nothing", not os.path.exists(grants.path()))
ok, why = registry.allowed("web_search", g.caps, g.user, registry.State.TESTED)
check("1: the web_search tool is allowed during that one question", ok, why)
r, _ = g.gate("thanks", **QUIET)
check("1: after that question the internet is off again", r is None and not net(g) and g.forced is None, g.caps)
r, _ = g.gate("what's the news today", **QUIET)
check("1: the next internet query asks again", r == ASK_Q, r)

# 2. A bare yes is the smaller choice; no keeps it off; something else is an ordinary message
r, _ = g.gate("yes", **QUIET)
check("2: 'yes' = this one query", r is None and g.replay == "what's the news today" and g.once == "turn", r)
g.gate("ok thanks", **QUIET)
g.gate("search the web for llamas", **QUIET)
r, _ = g.gate("no", **QUIET)
check("2: no -> stays off, said plainly", r == "OK. My internet stays off." and not net(g), r)
r, _ = g.gate("yes", **QUIET)
check("2: a later 'yes' grants nothing (the question is asked once)", r is None and not net(g) and not g.replay, r)
g.gate("search the web for llamas", **QUIET)
r, _ = g.gate("tell me a joke instead", **QUIET)
check("2: not an answer -> ordinary message, nothing granted", r is None and not net(g) and g.asking is None, r)

# 3. Standing: saved for that person, on at once, still on in a new governor (a restart), no terminal words
for q in ("Please turn the internet on", "turn on the internet", "enable the internet",
          "Can I allow you to use the internet?"):
    g = new()
    r, _ = g.gate(q, **QUIET)
    check("3: %r asks (no query waiting)" % q, r == ASK_P and g.asking == ("", "internet", ""), r)
r, _ = g.gate("standing permission", **QUIET)
check("3: standing -> on now, says how to turn it off", r == gate.fixed("grant_standing", "en") and net(g), r)
check("3: saved under the person's id", json.load(open(grants.path()))["owner"]["internet"] == "standing")
check("3: the file is private", oct(os.stat(grants.path()).st_mode & 0o777) == "0o600")
check("3: a new start has it on, with no question", net(new()))
r, _ = new().gate("what's the weather in Toronto", **QUIET)
check("3: a query now just searches", r is None, r)
r, _ = g.gate("turn on the internet", **QUIET)
check("3: asked again while on: already on", r == "My internet is already on.", r)
for text in (ASK_Q, ASK_P, gate.fixed("grant_standing", "en"), gate.fixed("grant_once_next", "en")):
    check("3: no terminal, command or restart in %r" % text[:30], not any(
        w in text.lower() for w in ("terminal", "ani-permissions", "restart")), text)

# 4. Standing with a query waiting: the query is answered, with one line saying what was saved
clear()
g = new()
g.gate("search the web for llamas", **QUIET)
r, _ = g.gate("always", **QUIET)
check("4: standing + waiting query -> model answers it, note shown first", r is None and g.forced == "web_search" and
      g.replay == "search the web for llamas" and g.notice == gate.fixed("grant_standing_note", "en"), (r, g.notice))
g.gate("thanks", **QUIET)
check("4: standing stays on after the question", net(g) and g.notice == "")

# 5. "Turn the internet off" in the chat: off at once, saved, and ANI asks again next time
r, _ = g.gate("turn the internet off", **QUIET)
check("5: off at once", r == "OK. My internet is off." and not net(g), r)
check("5: saved as off", grants.get("owner") == "off")
r, _ = g.gate("turn the internet off", **QUIET)
check("5: already off", r == "My internet is already off.", r)
check("5: a new start is off", not net(new()))
os.environ["ANI_PERMISSIONS"] = "internet=on"
check("5: the person's own off holds even where the computer's setting is on", not net(new()))
r, _ = new().gate("what's the weather", **QUIET)
check("5: and ANI asks rather than refusing", r == ASK_Q, r)
clear()
check("5: the computer's setting alone: on, no question", net(new()))
os.environ["ANI_PERMISSIONS"] = "internet=off"

# 6. "Can you use the internet?" / "are you online?" / "turn that on": the question, never a flat no
g = new()
for q in ("Can you use the internet?", "Are you online?", "How can you check the internet?",
          "Is there any way for you to see the internet?"):
    r, _ = g.gate(q, **QUIET)
    check("6: %r asks" % q, r == ASK_P, r)
    check("6: %r has no 'I checked just now'" % q, "checked just now" not in r and "can't" not in r, r)
g.gate("no", **QUIET)
g.gate("Can you search the web?", **QUIET)
g.gate("hmm", **QUIET)                              # not an answer; an ordinary message in between
g.gate("Are you online?", **QUIET)
g.asking = None                                     # the question went unanswered
r, _ = g.gate("Turn that on", **QUIET)
check("6: 'Turn that on' after an internet answer asks", r == ASK_P, r)
r, _ = g.gate("turn it on", **QUIET)
check("6: 'turn it on' as the answer = one query", r == gate.fixed("grant_once_next", "en") and net(g), r)
r, _ = g.gate("what permissions do you have", **QUIET)
check("6: a fixed reply in between does not use up the one question", r is not None and g.once == "next", g.once)
r, _ = g.gate("who won the game last night", **QUIET)
check("6: the next question is searched", r is None and g.forced == "web_search" and net(g), (r, g.forced))
g.gate("thanks", **QUIET)
check("6: then off again", not net(g))
r, _ = new().gate("Can you see my phone?", **QUIET)
check("6: 'Can you see my phone?' is a plain no from the governor", r == "No. I can't see your phone: I have no connection to it.", r)
check("6: 'my phone is broken' is ordinary chat", new().gate("my phone screen is cracked", **QUIET)[0] is None)
r, _ = new().gate("what permissions do you have", **QUIET)
check("6: 'what permissions do you have' is answered in words", r.startswith("Right now my internet is off") and
      "terminal" not in r, r)

# 7. The model picks a tool that needs the internet (Phil 12-24 14:47): the governor asks before it runs
g = new()
out = g.tool_result("who is the mayor of Toronto", pick=lambda line: "web_search")
check("7: tool_result asks instead of running", out == "" and g.ask_reply == ASK_Q and g.last_tool == (None, ""),
      (out, g.ask_reply))
r, _ = g.gate("once", **QUIET)
check("7: once -> that tool runs for the waiting query", r is None and g.forced == "web_search" and
      g.replay == "who is the mayor of Toronto" and net(g), (r, g.forced))

# 8. Only the owner turns this computer's internet on; anyone may turn their own off
registry.ensure_users()
users = json.load(open(os.environ["ANI_USERS"]))
users.append({"id": "sam", "name": "Sam", "tools": ["*"], "memory_dir": "users/sam"})
json.dump(users, open(os.environ["ANI_USERS"], "w"))
os.makedirs(os.path.join(MEM, "users", "sam"), exist_ok=True)
g = new(user=registry.user("sam"))
r, _ = g.gate("what's the weather in Toronto", **QUIET)
check("8: someone else is told the owner decides", r == gate.fixed("ask_owner", "en") and g.asking is None, r)
r, _ = g.gate("standing", **QUIET)
check("8: and their 'standing' grants nothing", not net(g) and grants.get("sam") == "", r)
g = new()
g.gate("turn on the internet", **QUIET)
g.gate("standing", **QUIET)
check("8: the owner's standing permission is the owner's only", net(g) and not net(new(user=registry.user("sam"))))
before = g.user
g.switch_user("sam")
check("8: /user sam in the open chat: off for sam", g.user is not before and not net(g), g.caps)
g.switch_user("owner")
check("8: back to the owner: on again", net(g))
clear()

# 9. Allowed but no link: said plainly; a standing permission is still kept
LINK[0] = False
g = new()
g.gate("turn on the internet", **QUIET)
r, _ = g.gate("standing", **QUIET)
check("9: no link: says so", r == gate.fixed("grant_no_link", "en") and not net(g), r)
check("9: the standing permission is kept", grants.get("owner") == "standing")
r, _ = g.gate("turn on the internet", **QUIET)
check("9: allowed, no link: not asked again", r == gate.fixed("net_allowed_no_link", "en"), r)
r, _ = g.gate("Can you use the internet?", **QUIET)
check("9: ability question: allowed but can't reach it", r == "No, not right now. My internet is allowed, but I can't "
      "reach it: my connection check just failed. Try again in a minute.", r)
LINK[0] = True
clear()

# 10. A standing permission that cannot be saved (the API's read-only memory): one question only, and it says so
real_put = grants.put
grants.put = lambda *a: (_ for _ in ()).throw(OSError("read-only"))
g = new()
g.gate("search the web for llamas", **QUIET)
r, _ = g.gate("standing", **QUIET)
check("10: falls back to one question, with a note", r is None and g.once == "turn" and
      g.notice == gate.fixed("grant_not_saved", "en"), (r, g.notice))
grants.put = real_put

# 11. A broken grants file is "ask again", never "on"; the prompt forbids the 'designed' boilerplate
with open(grants.path(), "w") as f:
    f.write("{not json")
check("11: broken file -> off", not net(new()))
r, _ = new().gate("what's the weather", **QUIET)
check("11: broken file -> asks", r == ASK_Q, r)
clear()
check("11: prompt rule against 'I am designed not to'", '"designed"' in governor.SYS and
      "never say you cannot store information" in governor.SYS)
check("11: ability_answer no longer says 'I checked just now: turned off'",
      "checked just now" not in (governor.ability_answer("internet", {"internet": (False, "turned off")},
                                                         "Can you use the internet?", "en") or ""))
check("11: grants.py is in the image", "grants.py" in open(os.path.join(GOV, "Containerfile")).read())
ev = [json.loads(l) for l in open(os.environ["ANI_EVENTS_FILE"])]
kinds = sorted({e.get("grant") for e in ev if e["type"] == "internet_grant"})
check("11: each grant and each off is in the event log, as a record", kinds == ["off", "once", "standing"], kinds)
check("11: asking is not counted as a refusal", not any(e["type"] == "gate_refusal" and e.get("intent") == "internet"
                                                        for e in ev), ev[:3])

# 13. A bare "standing" or "just once" with no question waiting (task 779008a7, seen live 12-24): the model said "I
# can now access the internet" while nothing was given. Now a fixed reply, and the question is asked.
clear()
g = new()
r, _ = g.gate("standing", **QUIET)
check("13: bare 'standing', nothing asked -> fixed reply, then the question", r is not None and
      r.startswith(gate.fixed("grant_nothing_asked", "en")) and r.endswith(ASK_P) and not net(g), r)
r, _ = g.gate("standing", **QUIET)
check("13: and the next 'standing' answers that question", r == gate.fixed("grant_standing", "en") and net(g), r)
r, _ = g.gate("just once", **QUIET)
check("13: bare 'just once' while internet is on -> already on, not the model", r == gate.fixed("net_already_on", "en"), r)
clear()
for line in ("yes", "once upon a time there was a dragon", "can you do it once?"):
    check("13: %r is not a bare grant" % line, not gate.bare_grant(line))
for line in ("standing", "Always.", "just this once", "one time"):
    check("13: %r is a bare grant" % line, gate.bare_grant(line))

# 12. On the computer, `ani-permissions revoke internet` also removes what was given in the chat; show names it
import subprocess  # noqa: E402
BIN, VOL = os.path.join(T, "bin"), os.path.join(T, "vol")
os.makedirs(BIN)
os.makedirs(VOL)
with open(os.path.join(BIN, "podman"), "w") as f:      # a stand-in: the volume's folder, and "unshare CMD" runs CMD
    f.write('#!/bin/sh\ncase "$1 $2" in "volume inspect") echo "%s" ;; "unshare "*) shift; exec "$@" ;; *) exit 1 ;; esac\n'
            % VOL)
os.chmod(os.path.join(BIN, "podman"), 0o755)
ENV = dict(os.environ, PATH=BIN + os.pathsep + os.environ["PATH"], ANI_PERMISSIONS_FILE=os.path.join(T, "perms"),
           ANI_PERMISSIONS_LOG=os.path.join(T, "perms.log"))
TOOL = os.path.join(GOV, "permissions.sh")
os.environ["ANI_GRANTS"] = os.path.join(VOL, "internet-grants.json")
grants.put("owner", "standing")
out = subprocess.run(["sh", TOOL, "show"], env=ENV, capture_output=True, text=True).stdout
check("12: show says a standing permission was given in the chat", "standing permission in the chat" in out, out)
check("12: and its first line says the internet is on, never off above the standing line (task fbc976ad)",
      out.splitlines()[0].startswith("[permissions: internet=on ") and "internet=off" not in out, out)
out = subprocess.run(["sh", TOOL, "revoke", "internet"], env=ENV, capture_output=True, text=True).stdout
check("12: revoke internet removes it", not os.path.exists(grants.path()) and "standing permission" not in out, out)
out = subprocess.run(["sh", TOOL, "show"], env=ENV, capture_output=True, text=True).stdout
check("12: after the revoke, show says off again", out.splitlines()[0].startswith("[permissions: internet=off "), out)
check("12: and ANI is off again at its next question", not net(new()))
os.environ.pop("ANI_GRANTS")
print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
