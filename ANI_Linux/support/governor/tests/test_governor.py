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
check("internet off: 'Right now I can't use the internet.'", gate.decide("internet", off, "en") ==
      "Right now I can't use the internet.")
check("internet on but no web tool in this version: item 11 upgrade reply", gate.decide("internet", on, "en") ==
      "To use the internet, I need to upgrade to the newer version of ANI.")
check("files off: 'Right now I can't see your files.'", gate.decide("files", on, "en") ==
      "Right now I can't see your files.")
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

# permission requests: ANI never changes its own permissions; it names the command the person can run --------------
def perm(text):
    return gate.decide(gate.classify(text), {}, "en", text=text)


check("'allow you to use the internet' names the command", gate.classify("Can I allow you to use the internet?") ==
      "permission" and perm("Can I allow you to use the internet?").endswith("ani-permissions allow internet"))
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
check("permission replies never claim ANI changed anything", "can't change my own permissions" in
      perm("allow you to use the internet"))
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
os.remove(UF)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
