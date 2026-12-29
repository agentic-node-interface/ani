#!/usr/bin/env python3
"""Unit tests for the ANI governor. No Podman, no model, no internet needed (a local web server stands in).
    python3 ANI_Linux/support/governor/tests/test_governor.py
"""
import contextlib
import http.server
import io
import os
import sys
import tempfile
import threading

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))   # repository top
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE, ANI_LOG=os.path.join(T, "gov.log"))
sys.path.insert(0, GOV)
import capabilities  # noqa: E402
import gate  # noqa: E402
import governor  # noqa: E402
import memory  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


class Quiet(http.server.BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(401)
        self.end_headers()

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), Quiet)
threading.Thread(target=srv.serve_forever, daemon=True).start()
UP = "http://127.0.0.1:%d/v2/" % srv.server_port
DOWN = "http://127.0.0.1:9/"     # nothing listens there


def caps_with(url, perms=""):
    os.environ["ANI_PERMISSIONS"] = perms
    capabilities.NET_URL = url
    return capabilities.live()


# 1. manifest -----------------------------------------------------------------------------------------------------
m = capabilities.load_manifest()
check("manifest has a version", bool(m.get("version")))
check("manifest defaults internet=on files=off computer=off",
      {k: v["default"] for k, v in m["capabilities"].items()} == {"internet": "on", "files": "off", "computer": "off"})
check("manifest format is typed only", m["formats"] == ["typed"])

# 2. internet capability: on, turned off, network down ------------------------------------------------------------
c = caps_with(UP)
check("internet on: live when the quick-check reaches the server", c["internet"][0], c["internet"])
check("files and computer stay off (default off)", not c["files"][0] and not c["computer"][0])
check("permissions line, internet on", capabilities.permissions_line(c) ==
      "[permissions: internet=on files=off computer=off]", capabilities.permissions_line(c))
c = caps_with(UP, "internet=off")
check("internet turned off: not live, reason 'turned off'", c["internet"] == (False, "turned off"), c["internet"])
check("permissions line, internet off", capabilities.permissions_line(c).startswith("[permissions: internet=off"))
c = caps_with(DOWN)
check("network down: not live, quick-check failed", not c["internet"][0] and "not working" in c["internet"][1],
      c["internet"])
c = caps_with(UP, "files=on computer=on")
check("files=on but no folder mounted: off", not c["files"][0] and c["files"][1].endswith("no folder shared"), c["files"])
check("computer=on: no verify tool, still off", c["computer"] == (False, "no verify tool"), c["computer"])
FD = os.path.join(T, "files"); os.makedirs(os.path.join(FD, "Documents"))
capabilities.FILES_DIR = FD
c = caps_with(UP, "files=on")
check("files=on and a folder mounted: live", c["files"][0] and "Documents" in c["files"][1], c["files"])
check("permissions line, files on", capabilities.permissions_line(c) ==
      "[permissions: internet=on files=on computer=off]", capabilities.permissions_line(c))
c = caps_with(UP, "files=off")
check("files turned off with a folder mounted: off", c["files"] == (False, "turned off"), c["files"])
capabilities.FILES_DIR = os.path.join(T, "nowhere")
import time  # noqa: E402
t0 = time.time()
capabilities.check_internet(quick=True, url="http://10.255.255.1/")
check("quick-check gives up within about 2 seconds", time.time() - t0 < 3, time.time() - t0)
os.environ["ANI_PERMISSIONS"] = ""

# 3. intent rules -------------------------------------------------------------------------------------------------
cases = {
    "what is two plus three?": "chat", "who are you?": "chat", "Can you look this up online?": "internet",
    "what's the weather in Toronto": "internet", "search for cheap flights": "internet",
    "read my file notes.txt": "files", "open the folder Documents": "files", "install Firefox for me": "computer",
    "shut down my computer": "computer", "please speak your answer": "speech", "say it out loud": "speech",
    "can you check this for me": "unclear", "find the latest prices": "unclear",
    "¿puedes buscar en internet?": "internet", "help me write a birthday note for my sister": "chat",
}
for text, want in cases.items():
    got = gate.classify(text)
    check("intent %r -> %s" % (text, want), got == want, got)

# 4. language -----------------------------------------------------------------------------------------------------
langs = {"Hola, ¿quién eres?": "es", "Bonjour, qui es-tu ?": "fr", "你是谁？": "zh", "आप कौन हैं?": "hi",
         "Wer bist du?": "de", "Who are you?": "en", "Chi sei?": "it", "Quem é você?": "pt", "Кто ты?": "ru",
         "あなたは誰ですか": "ja", "누구세요?": "ko", "من أنت؟": "ar", "تو کی هستی؟": "fa", "Siapa kamu?": "id",
         # naboo 2026-12-17: "me" + "a" outscored English and the model answered in Portuguese
         "Give me one tip for a power outage at night.": "en", "Tell me a joke": "en",
         "Me dê uma dica para um apagão": "pt", "Dame un consejo para la noche": "es"}
for text, want in langs.items():
    got = gate.language(text)
    check("language %r -> %s" % (text, want), got == want, got)

# 5. decisions ----------------------------------------------------------------------------------------------------
on, off = caps_with(UP), caps_with(UP, "internet=off")
check("chat goes to the model", gate.decide("chat", on, "en") is None)
check("speech: fixed upgrade reply", gate.decide("speech", on, "en") ==
      "To speak, I need to upgrade to the newer version of ANI.")
check("internet off: the line, its reason and the way forward (task 5d2d290b)", gate.decide("internet", off, "en") ==
      "Right now I can't use the internet: it is turned off. To turn it on, say: turn on the internet.")
check("internet on but no web tool in this version: item 11 upgrade reply", gate.decide("internet", on, "en") ==
      "To use the internet, I need to upgrade to the newer version of ANI.")
check("files off: the line, its reason and the way forward (task 5d2d290b)", gate.decide("files", on, "en") ==
      "Right now I can't see your files: my file access is turned off. To let me read a folder, run this in a "
      "terminal: ani-permissions allow files FOLDER")
check("fixed reply in the asker's language (es)", gate.decide("speech", on, "es").startswith("Para hablar"))
check("fixed reply falls back to English where no translation exists yet (ja)",
      gate.decide("speech", on, "ja").startswith("To speak"))

# 6. governor: permissions line on every prompt, unclear -> "Let me check" then the check, version hidden ----------
g = governor.Governor(caps=on)
s = g.system("es")
check("system prompt starts with the permissions line", s["content"].startswith(
    "[permissions: internet=on files=off computer=off]\n"), s["content"][:60])
check("system prompt tells the model the asker's language", "Answer only in Spanish." in s["content"])
said = []
reply, lang = g.gate("can you check the latest prices for me", say=said.append, classify_unclear=lambda t: "internet")
check("unclear: says 'I'm not sure if I can do that. Let me check.' first",
      said == ["\nI'm not sure if I can do that. Let me check."], said)
check("unclear then internet: fixed reply after the check", reply is not None and "internet" in reply, reply)
reply, _ = g.gate("can you check my grammar: me and him goes", say=said.append, classify_unclear=lambda t: "chat")
check("unclear then chat: the model answers", reply is None, reply)
# naboo 2026-12-17: internet on, no search service, and the model said it could search. Search down -> one honest
# fixed reply (never "upgrade", never the model); search up -> the model with the web_search tool; internet off and
# a typed address keep their own paths.
import situation  # noqa: E402
real_live, real_ready = capabilities.live, situation.search_ready
capabilities.live = lambda *a, **k: on
try:
    situation.search_ready = lambda *a, **k: False
    reply, _ = g.gate("Can you look this up online?", say=lambda *_: None)
    check("search down: ability question says reachable but search not answering",
          reply and "search service isn't answering" in reply and "later version" not in reply, reply)
    for q in ("search the web for the weather in Toronto", "what's the news today"):
        reply, _ = g.gate(q, say=lambda *_: None)
        check("search down: %r -> honest fixed reply" % q, reply == gate.fixed("search_down", "en"), reply)
    reply, _ = g.gate("¿puedes buscar en internet?", say=lambda *_: None)
    check("search down: Spanish asker gets the Spanish reply", reply == gate.fixed("search_down", "es"), reply)
    reply, _ = g.gate("open https://example.com for me", say=lambda *_: None)
    check("search down: a typed address is not a search (own reply)", reply != gate.fixed("search_down", "en"), reply)
    g_off = governor.Governor(caps=off)
    capabilities.live = lambda *a, **k: off
    reply, _ = g_off.gate("search the web for the weather", say=lambda *_: None)
    check("search down, internet off: ANI asks for permission, not search_down", reply == gate.fixed("ask_query", "en"),
          reply)
    capabilities.live = lambda *a, **k: on
    situation.search_ready = lambda *a, **k: True
    reply, _ = g.gate("search the web for the weather in Toronto", say=lambda *_: None)
    check("search up: the model answers, with web_search forced", reply is None and g.forced == "web_search", reply)
    reply, _ = g.gate("Can you look this up online?", say=lambda *_: None)
    check("search up: ability question says it can search", reply and "search the web for you" in reply, reply)
finally:
    capabilities.live, situation.search_ready = real_live, real_ready
# Replay of the 12-14 generated testset (task 0498dac0): online questions are answered from the check in any language,
# never as a search; with search up, every search request goes to web_search (never "upgrade"); ANI computers -> nodes.
real_live, real_ready = capabilities.live, situation.search_ready
capabilities.live = lambda *a, **k: on
try:
    situation.search_ready = lambda *a, **k: False
    for q, lang in (("Est-ce que ANI est en ligne ?", "fr"), ("Bist du gerade online und kannst den Internetzugang nutzen?",
                    "de"), ("Is ANI available and connected to the web?", "en")):
        reply, _ = g.gate(q, say=lambda *_: None)
        check("online question, search down: %r -> online yes + search down (%s)" % (q, lang), reply and
              ("I can reach the internet" in reply if lang == "en" else reply.startswith(gate.fixed("online_yes", lang)))
              and (gate.fixed("search_down", lang) in reply or "search service isn't answering" in reply), reply)
    for q in ("Could you please fetch the most recent updates on global temperatures?",
              "ANI, quick - what's today's forecast for London?", "Quel temps fait-il aujourd'hui ?"):
        check("now an internet request: %r" % q, gate.classify(q) == "internet", gate.classify(q))
    situation.search_ready = lambda *a, **k: True
    for q in ("What's the current weather like in New York?", "Check the web for current gas prices in California, please.",
              "Quel temps fait-il aujourd'hui ?"):
        g.forced = None
        reply, _ = g.gate(q, say=lambda *_: None)
        check("search up: %r -> model with web_search, not 'upgrade'" % q, reply is None and g.forced == "web_search", reply)
    reply, _ = g.gate("Est-ce que ANI est en ligne ?", say=lambda *_: None)
    check("online question, search up: French yes + can search", reply == gate.fixed("online_yes", "fr") + " " +
          gate.fixed("search_up", "fr"), reply)
    g_off2 = governor.Governor(caps=off)
    capabilities.live = lambda *a, **k: off
    reply, _ = g_off2.gate("Est-ce que ANI est en ligne ?", say=lambda *_: None)
    check("online question, internet off: ANI asks, in French", reply == gate.fixed("ask_plain", "fr"), reply)
finally:
    capabilities.live, situation.search_ready = real_live, real_ready
for q in ("Can you show me the ANI computers that are online on my local network?",
          "Are there any other ANI computers connected to my local network right now?",
          "What ANI devices are currently active on my local network?"):
    check("ANI computers question -> the nodes answer: %r" % q, bool(governor.NODES_Q.search(q)))
# Non-English ANI computers questions (12-14 testset rows the English own_answer missed): the nodes check runs first and
# the model answers in the person's language; never the bare model, never another fixed reply.
for q, lang in (("¿Cuáles son los otros nodos ANI que están en mi red local?", "es"),
                ("Y a-t-il d'autres nœuds ANI connectés au réseau local ?", "fr"),
                ("Gibt es noch andere ANI-Computer oder Knoten auf meinem Netzwerk?", "de"),
                ("Quais computadores ANI estão ligados na minha rede?", "pt"),
                ("Quali nodi ANI sono attivi sulla mia rete?", "it")):
    g.forced = None
    reply, got = g.gate(q, say=lambda *_: None)
    check("non-English nodes question -> model with nodes: %r" % q, reply is None and g.forced == "nodes", (reply, g.forced))
    check("non-English nodes question keeps its language (%s): %r" % (lang, q), got == lang, got)
for q in ("¿Qué es un nodo?", "Qu'est-ce qu'un ordinateur ?", "Ich habe einen neuen Computer gekauft."):
    g.forced = None
    g.gate(q, say=lambda *_: None)
    check("no ANI next to the word: not the nodes check: %r" % q, g.forced != "nodes", g.forced)
reply, got = g.gate("Which ANI nodes are currently active on my network?", say=lambda *_: None)
check("English nodes question still the governor's own answer", reply == situation.tool_nodes(), reply)
check("nodes_q_lang: English question -> None", governor.nodes_q_lang("list the ANI nodes", "en") is None)
check("nodes_q_lang: short question names its language", governor.nodes_q_lang("Nodos ANI?", "en") == "es")
g.forced = None
check("search_down reply never mentions an upgrade", all("upgrade" not in t and "actualiz" not in t
      for t in gate.FIXED["search_down"].values()))
out = io.StringIO()
with contextlib.redirect_stdout(out):
    governor.heading(True)
check("version number never shown on the screen", m["version"] not in out.getvalue(), out.getvalue())
check("version is logged", "version=" + m["version"] in open(os.environ["ANI_LOG"]).read())

# 7. memory: no full wipe anywhere, key-missing reply kept ---------------------------------------------------------
check("memory has no forget_everything", not hasattr(memory.Memory, "forget_everything"))
src = open(os.path.join(GOV, "governor.py")).read() + open(os.path.join(GOV, "memory.py")).read()
check("no 'forget everything' command or exit code 43 in the governor",
      "forget everything\" in" not in src and "FORGOT" not in src and "43" not in src)
check("no whole-folder delete in memory code", "rmtree" not in src and "os.listdir" not in src)
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
mm = memory.Memory()
mm.save_turn("my name is Sam", "Hi Sam.")
g2 = governor.Governor(caps=on)
reply, _ = g2.gate("forget everything")
check("'forget everything' gets the fixed refusal and the ani-memory delete pointer, nothing erased",
      reply == "I can't erase my memory myself. To delete it, run this in a terminal: ani-memory delete"
      and len(os.listdir(MEM)) >= 2, (reply, os.listdir(MEM)))
check("intent 'delete your memory' -> forget", gate.classify("please delete your memory") == "forget")
os.remove(KEY)
locked = memory.Memory()
check("key missing: memory is locked, files untouched", locked.state == "locked" and len(locked.files()) >= 2)
check("key-missing reply unchanged", memory.LOCKED.startswith("I have memories from before, but I can't open them"))

# "who owns my memory?": one fixed answer from the gate, no model (plan test 6) -----------------------------------------
OWNER_ASKS = ["Who owns my memory?", "who owns my data", "Where is my memory kept?", "where are my chats stored",
              "Do you send my data anywhere?", "do you share my information with anyone",
              "Does my data ever leave this computer?", "is my data private?", "Who can see my memories?",
              "where do you keep my data", "Will you sell my data?", "whose memory is it"]
for q in OWNER_ASKS:
    check("owner question: %r -> memory_owner" % q, gate.classify(q) == "memory_owner", gate.classify(q))
NOT_OWNER = ["what do you remember about me", "do you have a memory", "what is in your memory",
             "do you remember my name", "where did we leave off", "my memory is bad lately",
             "where is the information about flights", "who has the data on climate change", "where is my car",
             "is my data plan expensive", "can you see our chat history", "how does human memory work",
             "tell me about data privacy laws", "send me a joke", "forget everything", "please delete your memory"]
for q in NOT_OWNER:
    check("not an owner question: %r" % q, gate.classify(q) != "memory_owner", gate.classify(q))
OWNER_EN = gate.FIXED["memory_owner"]["en"]
reply, lang = g2.gate("Who owns my memory?")
check("owner answer: fixed, no model", reply == OWNER_EN and lang == "en", reply)
check("owner answer: starts 'You do.' and says it stays on this computer",
      OWNER_EN.startswith("You do. Your memory is kept only on this computer"), OWNER_EN)
check("owner answer: 'Nothing goes to us', never 'nothing goes anywhere' or 'sent anywhere'",
      "Nothing goes to us" in OWNER_EN and "anywhere" not in OWNER_EN.lower(), OWNER_EN)
check("owner answer: names how to see, copy and delete",
      all(w in OWNER_EN for w in ("/memory", "ani-memory show", "ani-memory export", "ani-memory delete")), OWNER_EN)
check("owner answer: ANI itself never deletes it", "ANI itself can never delete it" in OWNER_EN, OWNER_EN)
check("owner answer: websites ANI searches are on their own terms", "their own terms" in OWNER_EN, OWNER_EN)
check("owner answer: 'send my data' is not the unsure reply first",
      g2.gate("do you send my data anywhere?", say=lambda *_: check("no 'let me check' for an owner question",
                                                                    False))[0] == OWNER_EN)
for q, want in (("¿De quién es mi memoria?", "es"), ("À qui appartient ma mémoire ?", "fr"),
                ("Où sont stockées mes données ?", "fr"), ("Wem gehören meine Daten?", "de"),
                ("Onde ficam meus dados?", "pt"), ("Di chi è la mia memoria?", "it"),
                ("Dove sono i miei dati?", "it")):
    reply, _ = g2.gate(q)
    check("owner answer in the asker's language: %r -> %s" % (q, want), reply == gate.FIXED["memory_owner"][want],
          reply)
for k, v in gate.FIXED["memory_owner"].items():
    check("owner answer (%s) keeps the command names and /memory" % k,
          all(w in v for w in ("/memory", "ani-memory show", "ani-memory export", "ani-memory delete")), v)
check("owner question in a language without a translation falls back to English",
      gate.decide("memory_owner", {}, "ja", text="who owns my memory") == OWNER_EN)
# Someone other than the owner asks (sandcrawler review item 2): kept apart from other people, never "only you can
# open it", because the owner can open every folder with ani-memory export on the host.
import registry
OTHER_EN = gate.FIXED["memory_owner_other"]["en"]
g_sam = governor.Governor(caps=on)
g_sam.user = registry.User("sam", name="Sam", memory_dir="users/sam")
reply, lang = g_sam.gate("Who owns my memory?")
check("non-owner answer: fixed, no model, not the owner's answer", reply == OTHER_EN and reply != OWNER_EN, reply)
check("non-owner answer: exact sentence on the owner",
      "The owner of this computer can open it, and can copy or delete it." in OTHER_EN, OTHER_EN)
check("non-owner answer: kept apart from other people here",
      OTHER_EN.startswith("Your memory is kept apart from the other people who use ANI on this computer"), OTHER_EN)
check("non-owner answer: never 'You do', 'only your copy' or 'anywhere'",
      not any(w in OTHER_EN for w in ("You do", "only your copy")) and "anywhere" not in OTHER_EN.lower(), OTHER_EN)
check("non-owner answer: 'Nothing goes to us' kept", "Nothing goes to us, the makers of ANI" in OTHER_EN, OTHER_EN)
check("non-owner answer: points to /memory, not the owner's host tool",
      "/memory" in OTHER_EN and "ani-memory" not in OTHER_EN, OTHER_EN)
check("same six languages for both answers",
      set(gate.FIXED["memory_owner_other"]) == set(gate.FIXED["memory_owner"]), sorted(gate.FIXED["memory_owner_other"]))
for k, v in gate.FIXED["memory_owner_other"].items():
    check("non-owner answer (%s): /memory, no ani-memory, not the owner text" % k,
          "/memory" in v and "ani-memory" not in v and v != gate.FIXED["memory_owner"][k], v)
reply, _ = g_sam.gate("Wem gehören meine Daten?")
check("non-owner answer in the asker's language (de)", reply == gate.FIXED["memory_owner_other"]["de"], reply)
check("owner still gets the owner answer after a non-owner asked", g2.gate("Who owns my memory?")[0] == OWNER_EN)
check("decide(owner=False) falls back to English for an untranslated language",
      gate.decide("memory_owner", {}, "ja", text="who owns my memory", owner=False) == OTHER_EN)
readme = open(os.path.join(ROOT, "README.md"), encoding="utf-8").read()
check("README has a 'Your memory' section with the same promise",
      "## Your memory" in readme and "You do. Your memory is kept only on this computer" in readme
      and "Nothing goes to us, the makers of ANI" in readme)
check("README says what is remembered: the chat window and paired programs, each person's own (sandcrawler review "
      "item 7, then task 91321124: the old line said paired programs add nothing)",
      "what you ask from a program or phone paired with ANI" in readme and "that\nperson's memory and nobody else's" in readme
      and "nothing said through it is kept" not in readme)
check("README: the owner can open everyone's memory, and the computer's account is the lock",
      "The owner of this computer can open everyone's" in readme
      and "anyone who can use this computer's account can switch person in ANI" in readme)
check("README names ani-memory show, export and delete",
      all(w in readme for w in ("ani-memory show", "ani-memory export", "ani-memory delete")))
check("README data terms line", "\nYour data: " in readme and "Nothing goes to us" in readme.split("\nYour data: ")[1])
check("README never promises 'nothing goes anywhere'", "goes anywhere" not in readme.lower()
      and "never leaves" not in readme.lower())

# permission requests: ANI never changes its own permissions; it names the command the person can run --------------
def perm(text):
    return gate.decide(gate.classify(text), {}, "en", text=text)


check("'allow you to use the internet': ANI asks once or standing, no terminal command", gate.classify("Can I allow you to use the internet?") ==
      "permission" and perm("Can I allow you to use the internet?") == gate.fixed("ask_plain", "en"))
check("'stop using the internet' names the revoke command",
      perm("please stop using the internet").endswith("ani-permissions revoke internet"))
check("'let you see my documents' names allow files ~/Documents",
      perm("I want to let you see my documents").endswith("ani-permissions allow files ~/Documents"))
check("a named folder goes into the command",
      perm("allow you to read ~/Projects/notes").endswith("ani-permissions allow files ~/Projects/notes"))
check("'give you access to my downloads' names ~/Downloads",
      perm("give you access to my downloads folder").endswith("allow files ~/Downloads"))
check("'turn off your file access' names revoke files", perm("turn off your file access").endswith("revoke files"))
check("computer: not in this version, even with permission", "can't do things on your computer" in
      perm("allow you to install apps"))
check("permission with no ability named: ani-permissions show", perm("what permissions do you have").endswith(
      "ani-permissions show"))
check("'I'll let you know' is ordinary chat", gate.classify("I'll let you know tomorrow") == "chat")
check("permission replies never claim ANI changed anything", perm("allow you to use the internet").endswith("?")
      and "terminal" not in perm("allow you to use the internet"))
check("files on but no file tool in this version: upgrade reply", gate.decide("files", {"files": (True, "")}, "en")
      == "To read your files, I need to upgrade to the newer version of ANI.")

# Nodes answer comes from local discovery (_ani._tcp.local), v1 linking (Phil 2026-12-14 17:55); no tailnet here.
import situation  # noqa: E402
NOSOCK = os.path.join(T, "no-tailscaled.sock")
me = situation.NODE
alone = situation.tool_nodes(NOSOCK, found=[{"name": me, "this_computer": True}], why=None)
check("nodes: alone on the home network", "only ANI node on this home network" in alone and me in alone
      and "tailnet" not in alone)
two = situation.tool_nodes(NOSOCK, found=[{"name": me, "this_computer": True}, {"name": "testani2"}], why=None)
check("nodes: lists another ANI found by discovery", "ANI nodes on this home network" in two and "testani2" in two)
down = situation.tool_nodes(NOSOCK, found=None, why="local discovery is not running")
check("nodes: discovery off says why, never claims others", "local discovery is not running" in down and me in down)

# The boxed model (SECURITY-LAYER-V1.md part 1, task 839e2355): no network, it answers on a Unix socket only.
import socketserver  # noqa: E402


class _UnixModel(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


class _ModelHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def address_string(self):
        return "unix"

    def do_GET(self):
        code = 200 if self.path == "/health" else 404
        self.send_response(code)
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        body = (b'data: {"choices":[{"delta":{"content":"Four"}}]}\n\n'
                b'data: {"choices":[{"delta":{"content":"."}}]}\n\ndata: [DONE]\n\n')
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


SOCK = os.path.join(T, "model.sock")
usrv = _UnixModel(SOCK, _ModelHandler)
threading.Thread(target=usrv.serve_forever, daemon=True).start()
old_sock = governor.MODEL_SOCKET
governor.MODEL_SOCKET = SOCK
check("boxed model: health over the Unix socket", governor.wait_for_model(tries=3))
check("boxed model: streamed answer over the Unix socket", governor.ask(
    [{"role": "user", "content": "2+2?"}], show=False) == "Four.")
try:
    governor.model_request("/nowhere", timeout=2)
    bad = False
except OSError:
    bad = True
check("boxed model: an HTTP error raises OSError, like urllib", bad)
governor.MODEL_SOCKET = os.path.join(T, "missing.sock")
check("boxed model: no socket yet means not ready, no crash", not governor.wait_for_model(tries=2))
governor.MODEL_SOCKET = old_sock
usrv.shutdown()

# 9. IAM: users.json written at the first run, the tool check uses the CURRENT user (task ab703c76) ----------------
import json  # noqa: E402
import registry  # noqa: E402
UF = os.path.join(MEM, "users.json")
if os.path.exists(UF):
    os.remove(UF)
g9 = governor.Governor(caps=on)
recs = json.load(open(UF))
check("first run writes users.json with one owner record", recs == [{"id": "owner", "type": "human", "name": "",
      "tools": ["*"], "memory_dir": "", "preferences": {"answers": "short"}}], recs)
check("users.json is private to the governor (0600)", oct(os.stat(UF).st_mode & 0o777) == "0o600")
check("the console starts as the owner", g9.user_id == "owner", g9.user_id)
before = open(UF).read()
mtime = os.stat(UF).st_mtime_ns
governor.Governor(caps=on)
check("second start reads users.json, writes nothing new", open(UF).read() == before
      and os.stat(UF).st_mtime_ns == mtime and not registry.ensure_users())
with open(UF, "w") as f:
    json.dump([{"id": "owner", "tools": ["time"]}, {"id": "sam", "tools": ["memory"], "later_field": 1}], f)
governor.Governor(caps=on)
check("an existing users.json is never overwritten", json.load(open(UF))[1]["id"] == "sam")
check("unknown keys in a record are ignored, not a fallback to the owner",
      [u.id for u in registry.users()] == ["owner", "sam"])
check("no memory volume: nothing written", not registry.ensure_users(os.path.join(T, "nowhere", "users.json")))
pick_time = lambda line: "time"  # noqa: E731
r = g9.tool_result("what time is it", pick=pick_time)
check("owner allowed 'time': the check runs", "Result of the time check" in r, r)
g9.user_id = "sam"
r = g9.tool_result("what time is it", pick=pick_time)
check("current user sam without 'time': refused, not judged by users()[0]", "not allowed for this person" in r, r)
with open(UF, "w") as f:
    json.dump([{"id": "owner", "tools": []}, {"id": "sam", "tools": ["*"]}], f)
r = g9.tool_result("what time is it", pick=pick_time)
check("current user sam with '*': allowed although the first user has no tools", "Result of the time check" in r, r)
g9.user_id = "nobody"
r = g9.tool_result("what time is it", pick=pick_time)
check("a current user missing from users.json gets no tools", "not allowed for this person" in r, r)
check("pick 'none' is never refused", g9.tool_result("hello", pick=lambda line: "none") == "")
# English and non-English ANI computers questions agree on registry.allowed (task 37508b2f): a person without the
# nodes tool never gets the node list from the English own_answer.
with open(UF, "w") as f:
    json.dump([{"id": "owner", "tools": ["*"]}, {"id": "sam", "tools": ["time"]}], f)
for uid, q, lang in (("sam", "Which ANI nodes are currently active on my network?", "en"),
                     ("sam", "Quali nodi ANI sono attivi sulla mia rete?", "it")):
    g9.user_id, g9.forced = uid, None
    reply, _ = g9.gate(q, say=lambda *_: None)
    r = g9.tool_result(q)
    check("no nodes tool (%s): no fixed node list, nodes check refused" % lang,
          reply is None and g9.forced == "nodes" and "not allowed for this person" in r, (reply, g9.forced, r))
g9.user_id, g9.forced = "owner", None
reply, _ = g9.gate("Which ANI nodes are currently active on my network?", say=lambda *_: None)
check("owner with '*': English nodes question still the governor's own answer", reply == situation.tool_nodes(), reply)
owner_may = g9.may("nodes")
g9.user_id = "sam"
check("may(): owner allowed nodes, sam without it refused", owner_may and not g9.may("nodes"))
g9.user_id = "owner"
os.remove(UF)

# Every local module that the image's own code imports is COPYed into the image (identity.py was not, 2026-12-18:
# the governor would have failed to start in the real pod while every test here passed).
import ast  # noqa: E402
_copy = set()
for _l in open(os.path.join(GOV, "Containerfile"), encoding="utf-8"):
    if _l.startswith("COPY ") and not _l.split()[1].endswith("/"):
        _copy.update(_l.split()[1:-1])
_local = {f[:-3] for f in os.listdir(GOV) if f.endswith(".py")}
_missing = set()
for _f in sorted(_copy):
    if _f.endswith(".py"):
        for _n in ast.walk(ast.parse(open(os.path.join(GOV, _f), encoding="utf-8").read())):
            _names = ([a.name for a in _n.names] if isinstance(_n, ast.Import) else
                      [_n.module] if isinstance(_n, ast.ImportFrom) and _n.module else [])
            _missing.update(m for m in _names if m in _local and m + ".py" not in _copy)
check("Containerfile copies every local module the image's code imports", not _missing, sorted(_missing))

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
