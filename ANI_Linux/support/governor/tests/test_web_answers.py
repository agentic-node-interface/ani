#!/usr/bin/env python3
"""Web answers found by the acceptance replay of 2026-12-27 (task 41a5f0a6). No Podman, no model, no network.
    python3 ANI_Linux/support/governor/tests/test_web_answers.py
1. A site named with no page, and a subject ("the weather.com page for Thorold"): searched inside the site, and the
   page found there is opened, never the site's front page.
2. "sure" after ANI offered to search, and a price question: the search runs.
3. An answer that says it searched when nothing ran: the search runs then, or the governor says nothing was searched.
4. A $ price with no currency gets the governor's note; the governor never writes a currency in.
"""
import contextlib
import io
import os
import sys

sys.dont_write_bytecode = True
import tempfile
os.environ.setdefault("ANI_MEMORY_DIR", tempfile.mkdtemp(prefix="ani-web-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import governor as g  # noqa: E402
import situation  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("ok   " + name) if ok else "FAIL %s   got: %r" % (name, got))


# --- 1. the words ------------------------------------------------------------------------------------------------
W = "Read the weather.com web page for Thorold, Ontario and tell me the forecast"
check("site and subject: the subject words", g.site_subject(W, "https://weather.com") == "Thorold Ontario forecast",
      g.site_subject(W, "https://weather.com"))
for line, url in (("open example.com", "https://example.com"), ("visit weather.com please", "https://weather.com"),
                  ("go to www.bbc.com", "https://www.bbc.com"),
                  ("read github.com/someone/thing about cats", "https://github.com/someone/thing")):
    check("no subject, or a page was named: opened as before (%s)" % line, g.site_subject(line, url) == "",
          g.site_subject(line, url))
R = [{"url": "https://weather.com/"}, {"url": "https://evil.example/weather.com/thorold"},
     {"url": "javascript:alert(1)"}, {"url": "https://www.weather.com/en-CA/weather/today/l/thorold"}]
check("the page opened is on the named site, and not its front page",
      g.site_page(R, "weather.com") == "https://www.weather.com/en-CA/weather/today/l/thorold", g.site_page(R, "weather.com"))
check("no page of the site among the results: none", g.site_page(R[:3], "weather.com") == "")
check("another site whose name ends the same is not this site", g.site_page([{"url": "https://notweather.com/x"}], "weather.com") == "")

for line in ("sure", "Sure.", "yes please", "ok", "go ahead"):
    check("a plain yes: %s" % line, g.YES_Q.match(line))
for line in ("sure, but first tell me a joke", "yes I live in Thorold", "no"):
    check("not a plain yes: %s" % line, not g.YES_Q.match(line))
check("ANI offered to search", g.OFFER_Q.search("Would you like me to search for budgeting apps?")
      and g.OFFER_Q.search("Would you like me to find some resources for you?"))
check("ANI offered nothing to search", not g.OFFER_Q.search("Is there anything else I can help you with today?"))
for line in ("How much do they cost?", "what is the price of YNAB", "what does it cost"):
    check("a price question: %s" % line, g.PRICE_Q.search(line))
for line in ("how much do you like me", "how much time is left", "that came at a cost"):
    check("not a price question: %s" % line, not g.PRICE_Q.search(line))
for a in ("I'll search for budgeting apps.", "I searched the web.", "Let me search for that.", "I am searching now"):
    check("says it searched: %s" % a, g.CLAIMS_SEARCH.search(a))
for a in ("We searched high and low as kids.", "I can research that topic.", "Search engines index pages."):
    check("does not say ANI searched: %s" % a, not g.CLAIMS_SEARCH.search(a))

check("a bare $ price gets the note", g.currency_note("YNAB: $119 per year") == g.CURRENCY_NOTE)
check("a named currency gets none", g.currency_note("YNAB is US$109 a year, about C$150, or 99 USD") == "")
check("no price gets none", g.currency_note("It costs five dollars. Use $HOME for that.") == "")
check("the note itself names no price", g.currency_note(g.CURRENCY_NOTE) == "")
check("a currency named once for the whole answer gets none (live 12-28, API)",
      g.currency_note("YNAB costs $14.99 per month or $109 per year. There is no free version. The price is in USD.") == "")
check("prices are in Canadian dollars gets none", g.currency_note("Plans start at $7.99. All prices are in Canadian dollars.") == "")
check("'in dollars' alone still gets the note", g.currency_note("It is $14.99. The price is in dollars.") == g.CURRENCY_NOTE)
for _why, _text in (("denied", "It is $9.99. The price is not in USD."),
                    ("not all", "Plans are $9.99 and $13.99. Not all prices are in US dollars."),
                    ("could not confirm", "It is $9.99. I could not confirm whether the price is in USD."),
                    ("a hedge", "It is $9.99. The price is likely in USD, but check."),
                    ("one price named, a bare one after it", "The US plan is $9.99 and that price is in USD. The Canadian plan is $13.99."),
                    ("the currency does not end the sentence", "It is $9.99. It is in USD territory."),
                    ("a doubt before a decimal price", "I am not sure the $14.99 price is in USD."),
                    ("may, before a decimal price", "Netflix may charge $14.99, and it is in USD.")):
    check("gonk review of 01cab49: %s still gets the note" % _why, g.currency_note(_text) == g.CURRENCY_NOTE, _text)
check("'they are in CAD' before more prices covers all", g.currency_note("They are in CAD. Basic is $7.99, Premium $23.99.") == "")
check("a currency named for something else still gets the note",
      g.currency_note("It is $14.99 a month. I am in USD territory, I think.") == g.CURRENCY_NOTE)


# --- 2. the gate and the tool step, with stand-ins for the search, the page and the model --------------------------
class Mem:
    on, state = False, "off"
    def fact(self, _k): return ""
    def for_model(self): return ""
    def name(self): return ""


def governor(net=True, tools=("*",)):
    gov = g.Governor.__new__(g.Governor)
    gov.caps = {"internet": (net, "test")}
    gov.mem = Mem()
    gov.live = lambda: gov.caps
    gov.may = lambda tool: net and ("*" in tools or tool in tools)
    gov.has_tool = lambda tool: "*" in tools or tool in tools
    gov.may_grant = lambda: True
    gov.formats = ("typed",)
    gov.user = type("U", (), {"id": "owner", "tools": list(tools)})()
    return gov


SEARCHED, OPENED = [], []
FOUND = [{"title": "Thorold weather", "content": "Snow, high -2", "url": "https://weather.com/weather/today/l/thorold"},
         {"title": "Other", "content": "x", "url": "https://example.org/a"}]


def fake_run_tool(name, caps, mem, line=""):
    if name == "web_search":
        SEARCHED.append(line)
        situation._SEARCH.results = list(FOUND)
        return "[1] found"
    if name == "web_fetch":
        OPENED.append(line)
        situation._SEARCH.page = {"url": line, "host": "weather.com", "title": "Thorold", "text": "Snow, high -2 C", "cut": False}
        return "Opened %s." % line
    return ""


situation.run_tool = fake_run_tool
situation.search_ready = lambda url=None: True
g.registry.user = lambda uid: g.registry.User(uid, tools=["*"])
g.registry.allowed = lambda *a, **k: (True, "")
REAL_CLASSIFY = g.gate.classify
g.gate.classify = lambda line: "internet" if "weather.com" in line else "chat"
ASKED = []
g.search_query = lambda line, prev: (ASKED.append((line, prev)) or "YNAB Mint price")

gov = governor()
reply, lang = gov.gate(W, classify_unclear=lambda t: "chat")
check("site and subject: no fixed reply, a search inside the site is set", reply is None and gov.forced == "web_search"
      and gov.search_for == "site:weather.com Thorold Ontario forecast", (reply, gov.forced, getattr(gov, "search_for", None)))
rule = gov.tool_result(W)
check("the search ran inside the site", SEARCHED[-1:] == ["site:weather.com Thorold Ontario forecast"], SEARCHED)
check("the page found on the site was opened, not the front page", OPENED[-1:] == ["https://weather.com/weather/today/l/thorold"], OPENED)
check("the answer is made from that page, and it is the one source",
      rule == g.PAGE_RULE and gov.sources == ["https://weather.com/weather/today/l/thorold"] and "Snow, high -2 C" in gov.web_block,
      (rule[:40], gov.sources))

FOUND_KEEP = list(FOUND)
FOUND[:] = [{"title": "Other", "content": "Thorold snow", "url": "https://example.org/a"}]
gov = governor()
gov.gate(W, classify_unclear=lambda t: "chat")
n = len(OPENED)
rule = gov.tool_result(W)
check("no page of the site found: answered from the search results, nothing opened",
      rule == g.WEB_RULE and len(OPENED) == n and gov.sources == ["https://example.org/a"], (rule[:40], gov.sources))
FOUND[:] = FOUND_KEEP

gov = governor()
reply, _ = gov.gate("open weather.com", classify_unclear=lambda t: "chat")
check("a site with no subject is opened as before", reply is None and gov.forced == "web_fetch"
      and gov.fetch_url == "https://weather.com" and gov.search_for == "", (gov.forced, gov.fetch_url))

gov = governor()
gov.prev = "Would you like me to search for budgeting apps, financial planning websites, or resources on debt?"
reply, _ = gov.gate("sure", classify_unclear=lambda t: "chat")
check("sure after an offer to search: the search runs, on words from the offer",
      reply is None and gov.forced == "web_search" and gov.search_for == "YNAB Mint price" and ASKED[-1][0] == "sure",
      (reply, gov.forced, gov.search_for))
gov = governor()
gov.prev = "Okay, Bob is ready. Is there anything else I can help you with today?"
reply, _ = gov.gate("sure", classify_unclear=lambda t: "chat")
check("sure after no offer: no search", gov.forced is None, gov.forced)

gov = governor()
gov.prev = "Mint, YNAB and Personal Capital are budgeting apps."
reply, _ = gov.gate("How much do they cost?", classify_unclear=lambda t: "chat")
check("a price question with 'they': searched, on names from ANI's last answer",
      reply is None and gov.forced == "web_search" and gov.search_for == "YNAB Mint price", (gov.forced, gov.search_for))
gov = governor()
gov.prev = "x"
n = len(ASKED)
reply, _ = gov.gate("How much does YNAB cost?", classify_unclear=lambda t: "chat")
check("a price question that names the thing: searched in the person's own words",
      gov.forced == "web_search" and gov.search_for == "" and len(ASKED) == n, (gov.forced, gov.search_for))

gov = governor(net=False)
gov.prev = "Would you like me to search for budgeting apps?"
reply, _ = gov.gate("How much does YNAB cost?", classify_unclear=lambda t: "chat")
check("internet off: a price question starts no search", getattr(gov, "forced", None) != "web_search", gov.forced)

# UAT 0.3.10 row 16: "sure" to ANI's offer with no internet got "Okay, I will search for budgeting apps" and a list
# from memory. The governor answers it, the model is not asked.
gov = governor(net=False)
gov.caps = {"internet": (False, "network: no answer within 2 seconds")}
gov.prev = "Would you like me to search for something specific, like budgeting apps?"
reply, _ = gov.gate("sure", classify_unclear=lambda t: "chat")
check("sure to an offer, no link: the governor says it cannot search now, and why",
      reply == g.OFFER_NO_NET + " My internet is off right now: network: no answer within 2 seconds."
      and getattr(gov, "forced", None) != "web_search", reply)
gov = governor(net=False)
gov.caps = {"internet": (False, "turned off")}
gov.prev = "Would you like me to search for budgeting apps?"
n = len(ASKED)
reply, _ = gov.gate("sure", classify_unclear=lambda t: "chat")
check("sure to an offer, internet turned off: ANI asks to turn it on, the search waiting",
      reply == g.gate.fixed("ask_query", "en") and gov.asking[0] == "YNAB Mint price" and len(ASKED) == n + 1,
      (reply, getattr(gov, "asking", None)))
gov = governor(net=False)
gov.prev = "Okay, Bob is ready. Is there anything else I can help you with today?"
reply, _ = gov.gate("sure", classify_unclear=lambda t: "chat")
check("sure after no offer, no internet: not the offer line", reply is None or g.OFFER_NO_NET not in reply, reply)


# --- 3. an answer that says it searched ----------------------------------------------------------------------------
def said(gov, answer, line="sure"):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        got = g.said_it_searched(gov, line, answer, "en", [])
    return got, out.getvalue()


REAL_ASK = g.ask
g.ask = lambda sent, show=True, sources=(), **k: "YNAB costs $109 a year."
g.Governor.system = lambda self, lang, line="", history=None: {"role": "system", "content": "s"}
CLAIM = "Okay. I'll search for budgeting apps and financial planning websites.\n\nMint is one."
gov = governor()
gov.last_tool = ("none", "")
got, shown = said(gov, CLAIM)
check("said it would search, none ran: the search runs on what it said it would search for",
      SEARCHED[-1] == "budgeting apps and financial planning websites", SEARCHED[-1])
check("what was found is shown after the answer, with its sources",
      g.SEARCHED_NOW in shown and "Sources:" in shown and "https://example.org/a" in shown and got.startswith(CLAIM)
      and got.endswith(shown.strip()), shown)
check("a $ price in what was found gets the currency note", g.CURRENCY_NOTE in shown, shown)

gov = governor(net=False)
gov.last_tool = ("none", "")
n = len(SEARCHED)
got, shown = said(gov, CLAIM)
check("internet off: the governor says nothing was searched, and no search runs",
      shown.strip() == g.NOT_SEARCHED and got.endswith(g.NOT_SEARCHED) and len(SEARCHED) == n, shown)

gov = governor()
gov.last_tool = ("web_search", "[1] found")
got, shown = said(gov, "I searched and found YNAB.")
check("a search did run this turn: nothing is added", got == "I searched and found YNAB." and shown == "", shown)
gov = governor()
gov.last_tool = ("none", "")
got, shown = said(gov, "Mint is a budgeting app.")
check("an answer that claims no search: nothing is added", shown == "" and got == "Mint is a budgeting app.", shown)

check("the web rule asks for the currency of each price", "which currency" in g.WEB_RULE)
check("an offer to search is not a claim that a search ran (acceptance row 27)",
      not g.CLAIMS_SEARCH.search("I can search the web for information on common desires. Would you like me to do that?")
      and g.CLAIMS_SEARCH.search("I'll search for budgeting apps.") and g.CLAIMS_SEARCH.search("I searched the web just now."))
# --- 5. the governor's search heading, copied by the model (task 940e3c65, acceptance row 15) ----------------------
def streamed(text, n):
    f, out = g.HeadingFilter(), ""
    for i in range(0, len(text), n):
        out += f.feed(text[i:i + n])
    return out + f.close()


ROW15 = ("Yes, I can help. I can't give financial advice.\n\nI searched the web just now for resources on personal "
         "finance. Here's what I found:\n\n*   **Budgeting Apps:** Mint.\n\nI searched the web just now. This is what "
         "I found:\nMore.")
CLEAN = "Yes, I can help. I can't give financial advice.\n\n*   **Budgeting Apps:** Mint.\n\nMore."
got = {streamed(ROW15, n) for n in range(1, len(ROW15) + 1)}
check("a copied heading never reaches the screen, however the answer is cut into pieces", got == {CLEAN}, got)
check("with the copy gone the answer claims no search, so the net stays quiet and the can't line stays",
      not g.CLAIMS_SEARCH.search(CLEAN) and "can't give financial advice" in CLEAN)
for own in ("I searched the web just now and found that YNAB costs US$109.", "I searched the web yesterday for it.",
            "In Iceland I saw it. I", "I search", "I searched the web just now formally."):
    got = {streamed(own, n) for n in (1, 2, 5, 999)}
    check("the model's own sentence stays: %s" % own, got == {own}, got)
check("an answer that ends inside the heading: dropped", streamed("Sure. I searched the web just now for", 3) == "Sure. ")
H = [{"role": "user", "content": "sure"},
     {"role": "assistant", "content": CLAIM + "\n\n" + g.SEARCHED_NOW + "\nYNAB costs $109 a year.\nSources:\n  1. https://example.org/a"},
     {"role": "user", "content": "thanks"}, {"role": "assistant", "content": "You are welcome."}]
sent = g.trimmed(H + [{"role": "user", "content": "Can you help me manage my money?"}])
check("the model is not sent the governor's heading from an earlier answer",
      not any("searched the web just now" in m["content"] for m in sent) and "YNAB costs $109 a year." in sent[1]["content"]
      and sent[3] is H[3] and g.SEARCHED_NOW in H[1]["content"], sent)

RAN = []


def fake_post(want):
    class R:
        def __enter__(self):
            return iter([b'data: {"choices":[{"delta":{"content":"I searched the web just now. "}}]}\n',
                         b'data: {"choices":[{"delta":{"content":"Here\'s what I found:\\nYNAB costs US$109."}}]}\n',
                         b"data: [DONE]\n"])

        def __exit__(self, *a):
            return False
    RAN.append(want)
    return R()


g.ask, g.post = REAL_ASK, fake_post
out = io.StringIO()
with contextlib.redirect_stdout(out):
    found = g.ask([{"role": "user", "content": "x"}], show=True)
check("ask: the copy is neither shown nor returned", found == "YNAB costs US$109." and out.getvalue() == found,
      (found, out.getvalue()))
g.ask = lambda sent, show=True, sources=(), **k: REAL_ASK(sent, show=show, sources=sources)
gov = governor()
gov.last_tool = ("none", "")
got, shown = said(gov, CLAIM)
check("the heading shows once in a late search, when the model copied it into what it found",
      got.count("searched the web just now") == 1 and shown.count(g.SEARCHED_NOW) == 1, got)
# --- 6. internet off: a live fact, an invented search, an offer ANI cannot keep (task 22c5f738) ------------------------
classify = REAL_CLASSIFY
for line in ("Is bitcoin up or down today?", "Is bitcoin up or down?", "What is the price of gold today?",
             "How is the stock market doing today?", "What's the exchange rate right now?", "What was the score last night?",
             "Who won the game last night?", "Are gas prices up this week?", "What are mortgage rates currently?",
             "How's traffic on the 403 right now?", "What is ethereum worth at the moment?", "Did the Dow go up today?",
             "How much is bitcoin?", "What's the bitcoin price?", "Can you tell me the bitcoin price today?", "What is bitcoin worth?"):
    check("a live fact asked for now goes to the internet gate: %s" % line, classify(line) == "internet", classify(line))
for line in ("What is bitcoin?", "How do stocks work?", "What is the airspeed velocity of a swallow?",
             "What should I cook tonight?", "What is an exchange rate?", "How is a credit score calculated?",
             "What game should I play tonight?", "I feel tired today.", "What day is it today?", "Explain interest rates simply.",
             "Is the elevator up or down?", "Tell me a joke right now.", "How did the Romans set prices?",
             "My heart rate was high yesterday.",
             # statements about the person's own day (trailblazer review 12-29)
             "I got a great score on my exam today!", "My credit score dropped yesterday.", "Traffic was terrible today.",
             "Prices are so high this week.", "I sold my stocks yesterday, was that dumb?", "He shares his lunch with me today.",
             "Today I learned how interest rates work.", "I bought bitcoin yesterday.",
             "The market was busy this morning, I got fresh bread.", "My test scores so far are 80 and 90, what is the average?",
             "Is bitcoin worth it?", "Are stocks worth buying for a beginner?"):
    check("not a live fact: %s" % line, classify(line) != "internet", classify(line))
for a in ("According to a web search, Bitcoin is currently up.", "Top results for \"bitcoin price today\":",
          "A web search shows the price is up.", "According to the search, it rained."):
    check("an invented search is a claim: %s" % a, g.CLAIMS_SEARCH.search(a))
for a in ("I can search the web for current information.", "I can also search the web for it.",
          "Would you like me to search for that?", "I could look it up online for you."):
    check("an offer to search: %s" % a, g.OFFERS_SEARCH.search(a) and not g.CLAIMS_SEARCH.search(a))
for a in ("I can research that topic.", "You can search the web for it.", "Search engines index pages.",
          "I can check your spelling."):
    check("not ANI offering a search: %s" % a, not g.OFFERS_SEARCH.search(a))
gov = governor(net=False)
gov.caps = {"internet": (False, "turned off")}
gov.net = lambda: (False, "turned off")
gov.last_tool = ("none", "")
OFFER = "I do not have real-time prices. However, I can search the web for current information."
got, shown = said(gov, OFFER)
check("internet off, an offer to search: the governor's internet line follows it",
      got == OFFER + "\n\n" + g.NET_WHY["off"] and g.NET_WHY["off"] in shown, got)
got, shown = said(gov, "According to a web search, Bitcoin is currently up. The latest price is around $42,500.")
check("internet off, an invented search result: 'I did not search' follows it", got.endswith(g.NOT_SEARCHED), got)
gov2 = governor(net=True)
gov2.net = lambda: (True, "checked")
gov2.last_tool = ("none", "")
got, shown = said(gov2, "Paris is lovely. I can search the web for hotels if you like.")
check("internet on, an offer to search: left alone (the person's yes runs it)", got.endswith("if you like.") and shown == "", got)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
