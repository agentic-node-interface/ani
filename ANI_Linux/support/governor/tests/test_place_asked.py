#!/usr/bin/env python3
"""A place the person asked about, never said they live in (task 23e86a55, UAT 2026-12-27 rows 25 and 26). The person
asked twice about Thorold, Ontario; after a restart "Where do I live?" got "I do not have access to your location"
and "What is the weather forecast?" got Florida figures under the heading Thorold, Ontario. Now: the place is kept
as one they ASKED ABOUT, the governor answers "Where do I live?" itself and offers it as a question, a local search
uses it, and a forecast answer that names a place its sources are not about is withheld. Fake age, fake model, no
Podman.
    python3 ANI_Linux/support/governor/tests/test_place_asked.py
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
os.makedirs(MEM)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_USERS=os.path.join(MEM, "users.json"), ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"))
sys.path.insert(0, GOV)
import governor  # noqa: E402
import memory  # noqa: E402
import situation  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def kinds(text):
    return dict(memory.find_facts(text))


# --- reading a place out of the person's own question -------------------------------------------------------------
UAT9 = "Read the weather.com web page for Thorold, Ontario and tell me the forecast"
check("asked: the UAT wording", kinds(UAT9) == {"asked-place": "Thorold, Ontario"}, kinds(UAT9))
check("asked: 'weather in St. Catharines, ON?'", kinds("weather in St. Catharines, ON?").get("asked-place")
      == "St. Catharines, ON")
check("asked: 'What is the forecast for Niagara Falls, New York'",
      kinds("What is the forecast for Niagara Falls, New York").get("asked-place") == "Niagara Falls, New York")
for q in ("Is there any financial assistance in Thorold?", "weather in Paris, OK?", "I was born in March, and so was Al",
          "tell me about Ontario", "in the morning, Ontario time", "What is the weather forecast?"):
    check("asked: nothing from %r" % q, "asked-place" not in kinds(q), kinds(q))
check("asked: 'I live in Thorold, Ontario' is a place, not an asked place",
      kinds("I live in Thorold, Ontario") == {"place": "Thorold, Ontario"}, kinds("I live in Thorold, Ontario"))
check("places_in: a sentence opening is not part of the city",
      memory.places_in("In Thorold, Ontario it is cold. Orlando, Florida is warm.")
      == [("Thorold", "Ontario"), ("Orlando", "Florida")], memory.places_in("In Thorold, Ontario it is cold."))

# --- once = asked-place, twice = likely-place, never a place ---------------------------------------------------------
m = memory.Memory()
m.save_turn(UAT9, "(web)")
check("one ask: kept as asked-place", m.home_guess() == ("Thorold, Ontario", "asked-place"), m.facts)
check("one ask: not told to the model", "Thorold" not in m.for_model().split("The end of your")[0].split("last 24")[0],
      m.for_model())
check("one ask: a search with no place uses it", situation.local_query("I want to know if it's going to snow", m)
      == "I want to know if it's going to snow in Thorold, Ontario")
m.save_turn("Is there any financial assistance in Thorold?", "(web)")
check("asked again by the city alone: likely-place", m.home_guess() == ("Thorold, Ontario", "likely-place"), m.facts)
check("asked again: still one fact for it", len(m.facts) == 1, m.facts)
check("never a place from asking", m.fact("place") == "")
check("/memory wording says it was asked about, not lived in",
      memory.Memory.shown(m.facts[0]) == "You asked more than once about Thorold, Ontario (you have not said you live there)")
m.save_turn("and the weather in Welland, Ontario?", "(web)")
check("another place asked once does not replace the likely one", m.home_guess()[0] == "Thorold, Ontario", m.facts)

# --- restart ---------------------------------------------------------------------------------------------------------
r = memory.Memory()
check("restart: the likely place is on disk", r.home_guess() == ("Thorold, Ontario", "likely-place"), r.facts)
p = r.for_model()
check("restart: the model is not told the place as a fact about them (the governor answers that itself)",
      "They live in" not in p and "What you know about the person" not in p, p)
check("restart: 'What is the weather forecast?' is searched for Thorold",
      situation.local_query("What is the weather forecast?", r) == "What is the weather forecast in Thorold, Ontario")
check("restart: a named place is kept", situation.local_query("weather in Paris", r) == "weather in Paris")

# --- "Where do I live?" is the governor's own answer --------------------------------------------------------------
for q in ("Where do I live?", "where do i live", "Do you know where I live?", "What's my location?", "Where am I?"):
    check("where: %r is the question" % q, bool(governor.WHERE_Q.match(q)))
for q in ("Where do I live if I move out?", "Where do bears live?", "where is my phone", "I live in Thorold"):
    check("where: %r is not" % q, not governor.WHERE_Q.match(q))

SENT = []
governor.ask = lambda messages, **kw: (SENT.append(messages), "model answer")[1]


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


def new_gov():
    g = governor.Governor(manifest={"version": "test"}, caps={n: (False, "off") for n in ("internet", "files", "computer")})
    g.gate = lambda line, **kw: (None, "en")
    g.tool_result = lambda line, pick=None: ""
    return g


out = console(new_gov(), ["Where do I live?"])
check("row 25: names Thorold as a question, not as fact",
      "You have not told me where you live. You asked about Thorold, Ontario; is that where you live?" in out, out)
check("row 25: the model was not asked", not SENT, SENT)
check("row 25: no 'access to your location'", "access to your location" not in out)

out = console(new_gov(), ["Where do I live?", "tell me a joke"])
check("an unrelated next line goes to the model as usual", len(SENT) == 1, out)
check("an unrelated next line changes nothing", memory.Memory().home_guess() == ("Thorold, Ontario", "likely-place"))
SENT.clear()
out = console(new_gov(), ["tell me a joke", "yes"])
check("'yes' with no question before it saves no place", memory.Memory().fact("place") == "", out)
SENT.clear()

out = console(new_gov(), ["Where do I live?", "Yes"])
check("yes: saved as where they live", memory.Memory().fact("place") == "Thorold, Ontario", memory.Memory().facts)
check("yes: said plainly", "I'll remember that you live in Thorold, Ontario" in out, out)
check("yes: the asked-about facts are gone", not [l for l in memory.Memory().facts
                                                  if memory.parse(l)[1] in memory.ASKED_KINDS], memory.Memory().facts)
out = console(new_gov(), ["Where do I live?"])
check("after yes: 'You told me you live in Thorold, Ontario.'", "You told me you live in Thorold, Ontario." in out, out)
check("after yes: the model is told they live there", "They live in Thorold, Ontario." in memory.Memory().for_model())

# no: a second person's folder, asked twice, then "no"
MEM2 = os.path.join(T, "memory2")
os.makedirs(MEM2)
n = memory.Memory(MEM2)
n.save_turn("weather for Orlando, Florida", "(web)")
n.save_turn("hotels in Orlando", "(web)")
check("second memory: likely place", n.home_guess() == ("Orlando, Florida", "likely-place"), n.facts)
check("no: reply", governor.place_answer(n, "Orlando, Florida", "No, just visiting") == "Okay. I won't take Orlando, Florida as your home.")
check("no: no longer kept", memory.Memory(MEM2).home_guess() == ("", ""), memory.Memory(MEM2).facts)
n.save_turn("weather for Orlando, Florida", "(web)")
check("no, I live in X: left to the usual rule",
      governor.place_answer(n, "Orlando, Florida", "No, I live in Welland, Ontario") is None)
check("a long line is not a yes", governor.place_answer(n, "Orlando, Florida",
                                                        "yes please tell me about the history of the place") is None)
e = memory.Memory(os.path.join(T, "empty"))
check("nothing known: says so and how to tell it", governor.where_reply(e) == (governor.PLACE_UNKNOWN, ""))
check("away (phone): no yes/no question it could not take an answer to",
      governor.where_reply(memory.Memory(MEM2), away=True) ==
      (governor.PLACE_GUESS_AWAY % "Orlando, Florida", ""))

# --- a forecast answer never names a place its sources are not about -----------------------------------------------
FLORIDA = ("Orlando, FL Weather Forecast: mostly cloudy, 51F tonight https://weather.com/us/florida/city/orlando/today "
           "Naples 10-day: showers Sunday https://weather.com/us/florida/city/naples/tenday")
BAD = "The weather forecast for Thorold, Ontario is mostly cloudy with a steady temperature around 51°F tonight."
check("unsourced: the UAT row 26 answer", governor.unsourced_places(BAD, FLORIDA, ["Thorold, Ontario"])
      == ["Thorold, Ontario"])
check("unsourced: named by city alone, known place", governor.unsourced_places("In Thorold it will be 51°F.", FLORIDA,
                                                                              ["Thorold, Ontario"]) == ["Thorold, Ontario"])
check("unsourced: a place the sources name is fine", governor.unsourced_places("Orlando, FL: mostly cloudy.", FLORIDA,
                                                                              ["Thorold, Ontario"]) == [])
check("unsourced: no place named is fine", governor.unsourced_places("Mostly cloudy, 51°F.", FLORIDA, ["Thorold, Ontario"]) == [])
THOROLD = "Thorold, ON 7 Day Weather Forecast - The Weather Network: snow, -3C https://www.theweathernetwork.com/ca/weather/ontario/thorold"
check("unsourced: Thorold answer from Thorold sources is fine",
      governor.unsourced_places("The forecast for Thorold, Ontario is snow, -3°C.", THOROLD, ["Thorold, Ontario"]) == [])


class Stub:
    pass


def searched(mem, line, results, search_for=""):
    """A real Governor.tool_result with the search stubbed to `results`; returns the governor."""
    g = governor.Governor(manifest={"version": "test"}, caps={n: (True, "on") for n in ("internet", "files", "computer")})
    g.mem = mem
    g.forced = "web_search"
    g.search_for = search_for
    ran = []
    situation.run_tool = lambda name, caps, m, asked="": (ran.append(situation.local_query(asked, m)), "found")[1]
    situation.last_search = lambda: list(results)
    import registry
    registry.allowed = lambda *a, **k: (True, "")
    g.extra = g.tool_result(line)
    g.ran = ran
    return g


FL = [{"title": "Orlando, FL Weather Forecast", "content": "Mostly cloudy, 51F tonight",
       "url": "https://weather.com/us/florida/city/orlando/today"}]
TH = [{"title": "Thorold, ON 7 Day Weather Forecast", "content": "Snow, -3C",
       "url": "https://www.theweathernetwork.com/ca/weather/ontario/thorold"}]
g = searched(r, "What is the weather forecast?", FL)
check("row 26: the search is run for Thorold", g.ran == ["What is the weather forecast in Thorold, Ontario"], g.ran)
ans, about = g.place_checked(BAD)
check("row 26: Florida figures under 'Thorold, Ontario' are withheld",
      not about and ans == governor.PLACE_NOT_FOUND % ("Thorold, Ontario", "Thorold, Ontario"), ans)
g = searched(r, "What is the weather forecast?", TH)
ok_ans = "The forecast for Thorold, Ontario is snow, around -3°C."
check("row 26: a Thorold answer from Thorold sources is shown as it is", g.place_checked(ok_ans) == (ok_ans, True))
g = searched(r, "who won the game last night", FL)
check("not a weather question: the answer is not checked", g.place_checked(BAD) == (BAD, True))
g = searched(e, "What is the weather forecast?", FL)
check("no place in the question and none known: no search, the governor asks which place",
      g.ran == [] and g.say_instead == governor.PLACE_WHICH and not g.web_block, (g.ran, g.say_instead))
g = searched(e, UAT9, TH, "site:weather.com Thorold Ontario forecast")
check("row 9: the place is in the person's line though not in the search words: searched, no which-place question",
      g.ran == ["site:weather.com Thorold Ontario forecast"] and not g.say_instead, (g.ran, g.say_instead))
g = searched(e, "weather in Orlando, Florida", FL)
check("a place named in the question: searched as typed", g.ran == ["weather in Orlando, Florida"] and not g.say_instead, g.ran)
check("... and an answer under another place's name is withheld",
      g.place_checked("Thorold, Ontario: 51°F tonight.")[1] is False)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
