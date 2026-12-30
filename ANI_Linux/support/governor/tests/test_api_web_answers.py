#!/usr/bin/env python3
"""The web-answer rules of the chat window (test_web_answers.py, governor-v1 fbdb1ec), for a question that comes
from a phone or another program (api.py; task fc77f6b9). No Podman, no model, no network.
    python3 ANI_Linux/support/governor/tests/test_api_web_answers.py
1. A site named with a subject is searched inside the site and the page found there is opened.
2. "sure" after ANI offered to search, and a price question, run the search; ANI's last answer over the API is the
   line before, for this person only, for a limited time.
3. An answer that says it searched when nothing ran: the search runs then, or the governor says nothing was searched.
4. A $ price with no currency gets the governor's note, once.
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
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))
T = tempfile.mkdtemp(prefix="ani-api-web-test-")
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_PAIRING_DIR=os.path.join(T, "pairing"), ANI_DISCOVERY_FILE=os.path.join(T, "nodes.json"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_REGISTRY=os.path.join(T, "registry.json"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_WANTED_FILE=os.path.join(T, "wanted.jsonl"))
os.environ.pop("ANI_PERMISSIONS", None)
os.environ.pop("ANI_RESTART_OUT", None)
sys.path.insert(0, GOV)
import governor  # noqa: E402
import situation  # noqa: E402
import api  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("ok   " + name) if ok else "FAIL %s   got: %r" % (name, got))


NET = [True]
governor.capabilities.live = lambda *a, **k: {"internet": (NET[0], "reached test" if NET[0] else "turned off"),
                                              "files": (False, "turned off"),
                                              "computer": (False, "not in this version")}
SEARCHED, OPENED, SENT, ASKED = [], [], [], []
FOUND = [{"title": "Thorold weather", "content": "Snow, high -2", "url": "https://weather.com/weather/today/l/thorold"},
         {"title": "Other", "content": "x", "url": "https://example.org/a"}]


def fake_run_tool(name, caps, mem, line=""):
    if name == "web_search":
        SEARCHED.append(line)
        situation._SEARCH.results = list(FOUND)
        return "[1] found"
    if name == "web_fetch":
        OPENED.append(line)
        situation._SEARCH.page = {"url": line, "host": "weather.com", "title": "Thorold", "text": "Snow, high -2 C",
                                  "cut": False}
        return "Opened %s." % line
    return ""


SAYS = ["MODEL"]


def fake_ask(messages, **kw):
    SENT.append(messages)
    return SAYS.pop(0) if len(SAYS) > 1 else SAYS[0]


situation.run_tool = fake_run_tool
situation.search_ready = lambda *a, **k: True
governor.ask = fake_ask
governor.pick_tool = lambda text: "none"
governor.model_intent = lambda text: "chat"
governor.restated = lambda line, prev="", asked="": "none()"
governor.capture.row = lambda *a, **kw: None
governor.gate.classify = lambda line: "internet" if "weather.com" in line else "chat"
governor.search_query = lambda line, prev: (ASKED.append((line, prev)) or "YNAB Mint price")
with open(os.environ["ANI_USERS"], "w") as f:
    json.dump([{"id": "owner", "name": "", "tools": ["*"]}, {"id": "sam", "name": "Sam", "tools": ["*"]}], f)


def ask(line, uid="owner"):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        answer, tool = api.ask(line, uid)
    return answer, tool, out.getvalue()


# --- 1. a site named with a subject --------------------------------------------------------------------------------
W = "Read the weather.com web page for Thorold, Ontario and tell me the forecast"
SAYS[:] = ["Snow today, high -2 C."]
answer, tool, printed = ask(W)
check("site and subject: the search ran inside the site", SEARCHED[-1:] == ["site:weather.com Thorold Ontario forecast"], SEARCHED)
check("the page found on the site was opened, and it is the one source",
      OPENED[-1:] == ["https://weather.com/weather/today/l/thorold"]
      and api._REQ.sources == ["https://weather.com/weather/today/l/thorold"], (OPENED, api._REQ.sources))
check("the answer is the model's, made from that page, and it is not kept in memory",
      answer == "Snow today, high -2 C." and "Snow, high -2 C" in SENT[-1][-1]["content"]
      and api._REQ.keep != answer, (answer, api._REQ.keep))

# --- 2. "sure" after an offer, and prices --------------------------------------------------------------------------
api._Gov.govs.clear()
OFFER = "Budgeting takes practice. Would you like me to search for budgeting apps?"
SAYS[:] = [OFFER]
answer, tool, _ = ask("I can't keep to a budget")
n = len(SEARCHED)
check("an offer to search is only an offer: nothing searched, nothing added", answer == OFFER and tool is None, (answer, tool))
SAYS[:] = ["YNAB is US$109 a year."]
answer, tool, _ = ask("sure")
check("sure after ANI's offer over the API: the search runs, on words from the offer",
      tool == "web_search" and len(SEARCHED) == n + 1 and SEARCHED[-1] == "YNAB Mint price" and ASKED[-1] == ("sure", OFFER),
      (tool, SEARCHED[-1:], ASKED[-1:]))
check("its sources go in the sources field, and a named currency gets no note",
      api._REQ.sources == [u["url"] for u in FOUND] and answer == "YNAB is US$109 a year.", (answer, api._REQ.sources))
SAYS[:] = ["MODEL"]
n = len(SEARCHED)
answer, tool, _ = ask("sure")
check("sure after an answer that offered nothing: no search", tool is None and len(SEARCHED) == n, (answer, tool))

SAYS[:] = [OFFER]
ask("I can't keep to a budget")
SAYS[:] = ["MODEL"]
n = len(SEARCHED)
answer, tool, _ = ask("sure", "sam")
check("another person's sure does not accept the offer made to this one", tool is None and len(SEARCHED) == n, (answer, tool))
gov = api._Gov.get("owner")
gov.api_prev = (gov.api_prev[0], gov.api_prev[1] - api.PREV_FOR - 1)
answer, tool, _ = ask("sure")
check("an offer older than the limit is not accepted by a later sure", tool is None and len(SEARCHED) == n, (answer, tool))

SAYS[:] = ["Mint, YNAB and Personal Capital are budgeting apps."]
ask("name some budgeting apps")
SAYS[:] = ["YNAB costs $109 a year."]
n = len(ASKED)
answer, tool, _ = ask("How much do they cost?")
check("a price question with 'they': searched, on names from ANI's last answer over the API",
      tool == "web_search" and SEARCHED[-1] == "YNAB Mint price" and len(ASKED) == n + 1
      and ASKED[-1][1].startswith("Mint, YNAB"), (tool, SEARCHED[-1:], ASKED[-1:]))
check("a bare $ price in a web answer gets the governor's note, once",
      answer == "YNAB costs $109 a year.\n\n" + governor.CURRENCY_NOTE, answer)
SAYS[:] = ["YNAB costs $109 a year."]
n = len(ASKED)
answer, tool, _ = ask("How much does YNAB cost?")
check("a price question that names the thing: searched in the person's own words",
      tool == "web_search" and SEARCHED[-1] == "How much does YNAB cost?" and len(ASKED) == n, (tool, SEARCHED[-1:]))

# --- 3. an answer that says it searched ----------------------------------------------------------------------------
api._Gov.govs.clear()
CLAIM = "Okay. I'll search for budgeting apps and financial planning websites.\n\nMint is one."
SAYS[:] = [CLAIM, "YNAB costs $109 a year."]
answer, tool, printed = ask("help me with money")
check("said it would search, none ran: the search runs on what it said it would search for",
      SEARCHED[-1] == "budgeting apps and financial planning websites" and tool == "web_search", (SEARCHED[-1:], tool))
check("what was found follows the answer, with the currency note once",
      answer == "\n\n".join((CLAIM, governor.SEARCHED_NOW + "\nYNAB costs $109 a year.", governor.CURRENCY_NOTE)), answer)
check("the sources are in the sources field, not written into the answer",
      api._REQ.sources == [u["url"] for u in FOUND] and "Sources:" not in answer and "example.org" not in answer,
      (api._REQ.sources, answer))
check("an answer made from website text is not kept in memory", api._REQ.keep != answer and api._REQ.keep, api._REQ.keep)
check("nothing of the answer is printed in the API's own output (podman logs)", printed == "", printed)

NET[0] = False
api._Gov.govs.clear()
SAYS[:] = [CLAIM]
n = len(SEARCHED)
answer, tool, printed = ask("help me with money")
check("internet off: the governor says nothing was searched, and no search runs",
      answer == CLAIM + "\n\n" + governor.NOT_SEARCHED and len(SEARCHED) == n and tool is None and api._REQ.sources == []
      and printed == "", (answer, tool, printed))
check("that answer is kept as said", api._REQ.keep == answer, api._REQ.keep)
SAYS[:] = ["A coffee is about $4 there."]
answer, tool, _ = ask("tell me about cafes")
check("internet off, no search: a bare $ price from the model still gets the note",
      answer == "A coffee is about $4 there.\n\n" + governor.CURRENCY_NOTE and tool is None, answer)
SAYS[:] = ["Mint is a budgeting app."]
answer, tool, _ = ask("what is Mint")
check("an answer with no claim and no price: nothing is added", answer == "Mint is a budgeting app.", answer)
NET[0] = True

# --- 4. the chat window: the note is said once ---------------------------------------------------------------------
check("an answer that already carries the note gets no second one",
      governor.currency_note("YNAB costs $109.\n\n" + governor.CURRENCY_NOTE) == "")

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
