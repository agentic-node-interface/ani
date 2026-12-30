#!/usr/bin/env python3
"""A command to ANI in the person's own wording, sent from a phone or another program (task 1ecb819d): the same
function-call step as the chat window (test_intent.py, task 15bfb51d), with the answers for someone who is not at
ANI's window. The model is a stand-in giving back what ANI's real model answered on 2026-12-27
(tests/fixtures/intent_recorded.jsonl). No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_api_intent.py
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
LOG = os.path.join(T, "gov.log")
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=LOG,
                  ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_REGISTRY=os.path.join(T, "registry.json"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_WANTED_FILE=os.path.join(T, "wanted.jsonl"),
                  ANI_PERMISSIONS="internet=off")
os.environ.pop("ANI_RESTART_OUT", None)
sys.path.insert(0, GOV)
import gate  # noqa: E402
import governor  # noqa: E402
import identity  # noqa: E402
import intent  # noqa: E402
import selfrestart  # noqa: E402
import api  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


with open(os.path.join(HERE, "fixtures", "intent_recorded.jsonl"), encoding="utf-8") as f:
    ROWS = [json.loads(l) for l in f if l.strip() and not json.loads(l)["prev"]]   # the API has no line before
RECORDED = {r["line"]: r["raw"] for r in ROWS}
EXTRA = {}
governor.restated = lambda line, prev="", asked="": EXTRA.get(line, RECORDED.get(line, "none()"))
SENT = []
governor.ask = lambda messages, **kw: SENT.append(messages) or "MODEL"
governor.pick_tool = lambda text: "none"
governor.model_intent = lambda text: "chat"
governor.capture.row = lambda *a, **kw: None
with open(os.environ["ANI_USERS"], "w") as f:
    json.dump([{"id": "owner", "name": "", "tools": ["*"]}], f)


def fixed_count():
    try:
        with open(LOG, encoding="utf-8") as f:
            return sum("intent:" in l and "-> fixed" in l for l in f)
    except OSError:
        return 0


def ask(line):
    """(answer, True when the intent step gave the governor's fixed answer)."""
    before = fixed_count()
    return api.ask(line)[0], fixed_count() > before


VERSION = api._Gov.fresh(None).manifest.get("version")
got = {r["line"]: ask(r["line"]) for r in ROWS}
cmd = [r for r in ROWS if r["kind"] == "command"]
other = [r for r in ROWS if r["kind"] != "command"]

fired = [r["line"] for r in other if got[r["line"]][1]]
check("ordinary questions: the intent step answers none of them (%d asked)" % len(other), not fired, fired)

named = [r for r in cmd if r["want"].startswith("rename:agent") and r["line"] != "go by Bob"]
check("naming ANI from a phone: the governor's fixed answer, never the model (Phil 2026-12-29 15:55)",
      named and all(got[r["line"]][0].startswith("Okay, you can call me ") for r in named),
      [got[r["line"]] for r in named][:3])
check("naming ANI from a phone adds the name to the list (Phil 2026-12-28 20:55, v1)",
      identity.names()[0] == "ANI" and "Bob" in identity.names(), identity.load())
before = len(SENT)
real = identity.save
identity.save = lambda rec: (_ for _ in ()).throw(OSError("read-only"))
EXTRA["you are Zed now"] = 'rename(target="agent", name="Zed")'
check("a name that cannot be written: the model answers, told why", ask("you are Zed now") == ("MODEL", False)
      and len(SENT) == before + 1 and governor.NAME_NOT_ADDED % "Zed" in SENT[-1][0]["content"]
      and "Zed" not in identity.names(), SENT[-1][0]["content"][-300:])
identity.save = real

stops = [r for r in cmd if r["want"] in ("quit", "stop")]
check("how to quit or stop, in their own words: the answer for someone not at the window",
      stops and all(got[r["line"]][0] == gate.STOP_ME_API for r in stops), [(r["line"], got[r["line"]]) for r in stops])

ver = [r for r in cmd if r["want"] == "version"]
# The number only when the person's words ask for it (Phil 12-29 15:18, task 9ef29dbb).
want_ver = {r["line"]: selfrestart.away_answer(
    "what version are you?" if selfrestart.asks_version(r["line"]) else "are you the latest version?", VERSION) for r in ver}
check("the version, in their own words: checking only from the chat window, the number only when asked for",
      ver and all(got[r["line"]][0] == want_ver[r["line"]] for r in ver)
      and all(selfrestart.CHAT_ONLY in w for w in want_ver.values())
      and all((VERSION in want_ver[r["line"]]) == selfrestart.asks_version(r["line"]) for r in ver)
      and any(VERSION in w for w in want_ver.values()) and not all(VERSION in w for w in want_ver.values()),
      [(r["line"], got[r["line"]]) for r in ver])

net = [r for r in cmd if r["want"].startswith("internet")]
check("internet on or off, in their own words: the governor's own answer, never the model's",
      net and all(got[r["line"]][0] != "MODEL" for r in net), [(r["line"], got[r["line"]]) for r in net])

me = [r for r in cmd if r["want"].startswith("rename:user")]
check("the person's own name from a phone: left to the usual answer (memory is read-only here)",
      all(not got[r["line"]][1] for r in me), [(r["line"], got[r["line"]]) for r in me])

handled = [r["line"] for r in cmd if got[r["line"]][0] != "MODEL"]
check("commands with no line before them: %d of %d get a fixed answer" % (len(handled), len(cmd)),
      len(handled) >= len(cmd) - len(me) - len(named) - 3, [r["line"] for r in cmd if got[r["line"]][0] == "MODEL"])

EXTRA["can you call my mother for me"] = 'phone_call(target="mother")'
a, fixed = ask("can you call my mother for me")
with open(os.environ["ANI_WANTED_FILE"], encoding="utf-8") as f:
    wanted = [json.loads(l) for l in f]
check("a function the governor lacks: the model answers, and only the function's name is listed",
      a == "MODEL" and not fixed and [w["function"] for w in wanted] == ["phone_call"]
      and "mother" not in json.dumps(wanted), (a, wanted))
EXTRA["please stop your music"] = "import os; os.system('rm -rf /')"
check("code from the model is only text: the model answers", ask("please stop your music") == ("MODEL", False))
with open(LOG, encoding="utf-8") as f:
    logged = f.read()
check("log: intent lines name the function only", "intent: rename agent -> names" in logged and "Bob" not in logged
      and "mother" not in logged, [l for l in logged.splitlines() if "intent" in l][:5])

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
