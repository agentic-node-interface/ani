#!/usr/bin/env python3
"""A search the engines refused (task 5db7ccf2). After 13 acceptance replays in one night (2026-12-27) DuckDuckGo
answered "access denied" and Google "too many requests" to ANI's SearXNG; every search came back empty and the model
then said "I cannot access the internet" with the internet on. Now the search tool keeps the engines' reasons, the
governor's own sentence is the whole answer, and governor.log records how many results came back. A search that
simply finds nothing is unchanged. A local fake SearXNG, a fake model, no Podman, no internet.
    python3 ANI_Linux/support/governor/tests/test_search_refused.py
"""
import http.server
import json
import os
import sys
import tempfile
import threading

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
T = tempfile.mkdtemp()
LOG = os.path.join(T, "gov.log")
os.environ.update(ANI_MEMORY_DIR=os.path.join(T, "memory"), ANI_LOG=LOG, ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"))
sys.path.insert(0, GOV)
import governor  # noqa: E402
import registry  # noqa: E402
import situation  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
    else:
        failed += 1
        print("FAIL: %s%s" % (name, "" if got is None else " (got %r)" % (got,)))


REPLY = {}


class Fake(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps(REPLY["json"]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = "http://127.0.0.1:%d" % srv.server_port
REFUSED = {"results": [], "unresponsive_engines": [["duckduckgo", "access denied"], ["google cse", "too many requests"]]}
EMPTY = {"results": [], "unresponsive_engines": []}
ONE_DOWN = {"results": [{"title": "Thorold forecast", "content": "Snow, -3C", "url": "https://example.org/thorold"}],
            "unresponsive_engines": [["duckduckgo", "access denied"]]}

# --- the search tool ------------------------------------------------------------------------------------------------
REPLY["json"] = REFUSED
check("refused: the tool says so", situation.web_search("weather Thorold", URL) == situation.SEARCH_REFUSED)
check("refused: reasons kept, engine names only",
      situation.last_refused() == ["duckduckgo: access denied", "google cse: too many requests"])
check("refused: handed over once", situation.last_refused() == [])
check("refused: no results kept", situation.last_search() == [])
REPLY["json"] = EMPTY
check("nothing found, no engine complained: as before", situation.web_search("zzqx", URL) == "The search found nothing.")
check("... and not called refused", situation.last_refused() == [])
REPLY["json"] = ONE_DOWN
out = situation.web_search("weather Thorold", URL)
check("one engine down but results came back: results", "Thorold forecast" in out and situation.last_refused() == [], out)
check("... kept for the governor", len(situation.last_search()) == 1)
REPLY["json"] = {"results": [], "unresponsive_engines": "broken"}
check("odd reply shape: plain nothing", situation.web_search("x", URL) == "The search found nothing.")

# --- the governor ---------------------------------------------------------------------------------------------------
registry.allowed = lambda *a, **k: (True, "")
real_tool = situation.run_tool


def gov_for(reply):
    REPLY["json"] = reply
    g = governor.Governor(manifest={"version": "test"}, caps={n: (True, "on") for n in ("internet", "files", "computer")})
    g.forced = "web_search"
    g.search_for = ""
    situation.run_tool = lambda name, caps, m, asked="": situation.web_search(asked, URL)
    g.extra = g.tool_result("budgeting apps")
    return g


g = gov_for(REFUSED)
check("governor: its own sentence is the whole answer", g.say_instead == governor.SEARCH_REFUSED, g.say_instead)
check("governor: nothing handed to the model", g.extra == "" and not g.web_block, (g.extra, g.web_block))
check("the sentence says the internet is on and does not say it cannot be used",
      "My internet is on" in governor.SEARCH_REFUSED and "cannot" not in governor.SEARCH_REFUSED
      and "can't" not in governor.SEARCH_REFUSED)
text = open(LOG).read()
check("log: count and the engines' reasons",
      "search results=0 refused by duckduckgo: access denied; google cse: too many requests" in text, text[-300:])
check("log: never the question", "budgeting" not in text)

g = gov_for(EMPTY)
check("plain nothing: left as before (model told it found nothing)",
      not g.say_instead and "found nothing" in g.extra, (g.say_instead, g.extra))
check("log: plain count", "search results=0\n" in open(LOG).read())
g = gov_for(ONE_DOWN)
check("results: the usual web rule", not g.say_instead and bool(g.web_block) and len(g.sources) == 1, g.say_instead)
check("log: results=1", "search results=1\n" in open(LOG).read())

# --- an answer that claimed a search, and the late search is refused -------------------------------------------------
REPLY["json"] = REFUSED
g = governor.Governor(manifest={"version": "test"}, caps={n: (True, "on") for n in ("internet", "files", "computer")})
g.last_tool = ("none", "")
situation.search_ready = lambda url=None: True
g.may = lambda name: True
got = governor.said_it_searched(g, "find budgeting apps", "Okay, I will search the web for budgeting apps.", "en", [], away=True)
check("late search refused: says the engines refused, not 'I did not search'",
      got.endswith(governor.SEARCH_REFUSED) and governor.NOT_SEARCHED not in got, got)
check("... and the sentence does not carry into the next turn", not g.say_instead, g.say_instead)

situation.run_tool = real_tool
srv.shutdown()
print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
