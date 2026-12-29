"""ANI's own situation, read live by the governor (Phil, 2026-12-14 14:11: Gemma must be context aware, and
"within the context of ANI, it needs to query tools").

Two parts:
  facts()   a short block of live facts added to every model prompt: what ANI is, where it runs (the date and time come from clock(), put LAST in the prompt),
            what it can reach, its memory, and which ANI nodes are up on this home
            network (local discovery, _ani._tcp.local; the v1 way ANIs find each other) and, if Tailscale is on, the tailnet.
  TOOLS     what the model may ASK the governor for. The model never runs anything: a short grammar-limited
            pass (pick_tool, same shape as governor.model_intent) lets it name ONE tool or "none"; the governor
            runs that tool, checks the result is usable, and puts the result in the prompt for the real answer.
            Nothing is parsed out of the model's free text.
Every tool here is read-only. A tool that fails says so in plain words; it never guesses.
"""
import datetime
import http.client
import json
import os
import re
import socket
import threading

NODE = os.environ.get("ANI_NODE", "") or socket.gethostname()
TS_SOCKET = os.environ.get("ANI_TS_SOCKET", "/tsrun/tailscaled.sock")
NODE_PREFIX = "ani-"          # ANI pods join the tailnet as ani-<computer>


class _UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout=3):
        super().__init__("local-tailscaled.sock", timeout=timeout)
        self.path = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self.path)
        self.sock = s


def tailnet_status(sock=TS_SOCKET):
    """Tailscale's own status, from its LocalAPI in the pod's Tailscale container. None when there is none."""
    if not os.path.exists(sock):
        return None
    try:
        c = _UnixHTTP(sock)
        c.request("GET", "/localapi/v0/status", headers={"Host": "local-tailscaled.sock"})
        r = c.getresponse()
        return json.loads(r.read()) if r.status == 200 else None
    except (OSError, ValueError, http.client.HTTPException):
        return None


def request_login(sock=TS_SOCKET):
    """Ask Tailscale for a fresh login link (no key needed). True when the request was taken."""
    try:
        c = _UnixHTTP(sock, timeout=10)
        c.request("POST", "/localapi/v0/login-interactive",
                  headers={"Host": "local-tailscaled.sock", "Sec-Tailscale": "localapi", "Content-Length": "0"})
        return c.getresponse().status in (200, 204)
    except (OSError, http.client.HTTPException):
        return False


def login_url(status=None, sock=TS_SOCKET, ask=True):
    """Tailscale's login link when this ANI is not signed in yet ('' when signed in, or no Tailscale).
    ANI joins the person's own tailnet by itself (Phil, 2026-12-14): no hand-made key, the person opens this
    link once and signs in to their own Tailscale account; the login is kept, so it is asked only once.
    With no link yet, ANI asks Tailscale for one and reads the status again."""
    st = status if status is not None else tailnet_status(sock)
    if not st or st.get("BackendState") == "Running":
        return ""
    url = st.get("AuthURL") or ""
    if not url and ask and st.get("BackendState") in ("NeedsLogin", "NoState", "Stopped") and request_login(sock):
        import time
        for _ in range(10):
            time.sleep(0.5)
            url = (tailnet_status(sock) or {}).get("AuthURL") or ""
            if url:
                break
    return url


def login_line(url):
    return "To link this ANI to your other ANI computers, open: %s" % url if url else ""


def link(sock=TS_SOCKET):
    """The one tailscale-link action, shared by the model's `tailscale` tool, the API (POST /v1/tailscale/link) and
    the installer (`python3 situation.py link`). Signs this ANI in to Tailscale with no key: returns a dict with
    signed_in, login_url and one plain sentence for the person."""
    st = tailnet_status(sock)
    if st is None:
        return {"present": False, "signed_in": False, "login_url": None,
                "message": "Tailscale is not part of this ANI right now, so I can't link to other computers."}
    if st.get("BackendState") == "Running":
        state, nodes = ani_nodes(status=st)
        others = [n for n, _ in nodes or [] if n.lower() != (NODE_PREFIX + NODE).lower()]
        up = sum(1 for n, u in nodes or [] if u and n in others)
        return {"present": True, "signed_in": True, "login_url": None,
                "message": "Already linked: I'm signed in to Tailscale. %d other ANI computer%s, %d up right now."
                           % (len(others), "" if len(others) == 1 else "s", up)}
    url = login_url(status=st, sock=sock)
    return {"present": True, "signed_in": False, "login_url": url or None,
            "message": login_line(url) + " Sign in there with your own Tailscale account; I only ask once." if url
            else "I asked Tailscale for a login link but it has not given one yet. Try again in a minute."}


LAST_LINK = {}


def tool_tailscale():
    """The model's tailscale tool: already linked, or a login link (the console also shows it as a QR code)."""
    r = link()
    LAST_LINK.clear()
    LAST_LINK.update(r)
    return r["message"]


def qr_text(url):
    """The link as a terminal QR code (qrencode in the governor image), or '' when it cannot be drawn."""
    import subprocess
    try:
        return subprocess.run(["qrencode", "-t", "UTF8", "-m", "1", url], capture_output=True, text=True,
                              timeout=5).stdout.rstrip()
    except (OSError, subprocess.SubprocessError):
        return ""


def ani_nodes(status=None, sock=TS_SOCKET):
    """(this node's tailnet state, [(name, online), ...] of ANI nodes on the tailnet), or (state, None)."""
    st = status if status is not None else tailnet_status(sock)
    if st is None:
        return "not connected (no Tailscale in this pod)", None
    state = st.get("BackendState") or "unknown"
    if state != "Running":
        url = st.get("AuthURL") or ""
        if state == "NeedsLogin" or url:
            return ("needs login: %s" % url) if url else "needs login (no link yet)", None
        return "not logged in yet (%s)" % state, None
    nodes = []
    me = st.get("Self") or {}
    if (me.get("HostName") or "").lower().startswith(NODE_PREFIX):
        nodes.append((me.get("HostName"), True))
    for p in (st.get("Peer") or {}).values():
        name = p.get("HostName") or ""
        if name.lower().startswith(NODE_PREFIX):
            nodes.append((name, bool(p.get("Online"))))
    return "connected", sorted(nodes)


def tool_time():
    now = datetime.datetime.now().astimezone()
    return now.strftime("It is %A %d %B %Y, %H:%M (%Z).")


def local_nodes(found=None, why=None):
    """ANI computers on this home network, from local discovery (_ani._tcp.local, discovery.py): the v1 way ANIs
    find each other (Phil 2026-12-14 17:55). Returns ([(name, this_computer)], None) or (None, reason)."""
    if found is None and why is None:
        import discovery
        found, why = discovery.read()
    if found is None:
        return None, why
    out = [(n.get("name") or "?", bool(n.get("this_computer"))) for n in found]
    if not any(me for _, me in out):
        out.append((NODE, True))
    return sorted(out, key=lambda x: (not x[1], x[0].lower())), None


def _tailnet_extra(sock):
    """One short sentence about ANI nodes on the tailnet, only when Tailscale is on and linked; else ''."""
    state, nodes = ani_nodes(sock=sock)
    if not nodes:
        return ""
    return " Over Tailscale: " + ", ".join("%s (%s)" % (n, "reachable" if up else "offline") for n, up in nodes) + "."


def tool_nodes(sock=TS_SOCKET, found=None, why=None):
    """Which ANI nodes are up: local discovery on this home network first (v1), Tailscale only as an extra."""
    local, why = local_nodes(found, why)
    extra = _tailnet_extra(sock)
    if local is None:
        return ("I can only vouch for myself right now: %s. I can't see other ANI computers on this home network "
                "because %s.%s" % (NODE, why, extra))
    others = [n for n, me in local if not me]
    if not others:
        return "I'm the only ANI node on this home network right now: %s.%s" % (NODE, extra)
    return ("ANI nodes on this home network: %s (this computer), %s.%s"
            % (NODE, ", ".join(others), extra))


def tool_reach(caps):
    on = [n for n, (ok, _) in caps.items() if ok]
    off = [n for n, (ok, _) in caps.items() if not ok]
    return "Allowed and working now: %s. Off or not working: %s." % (", ".join(on) or "chat only", ", ".join(off) or "none")


def tool_memory(mem):
    if mem.state == "locked":
        return "Memory exists but cannot be opened right now."
    facts = len(mem.facts)
    return "Permanent memory is on, encrypted on this computer, kept across restarts: %d saved fact%s about the person." % (
        facts, "" if facts == 1 else "s")


TOOLS = ("none", "time", "nodes", "reach", "memory", "registry", "config", "web_search", "tailscale", "web_fetch")
# What the model may name in the tool-pick pass. web_fetch is never the model's to pick: the governor opens a page
# only for an address the person typed or one of its own search results (governor.Governor.gate).
PICKABLE = tuple(t for t in TOOLS if t != "web_fetch")
SEARCH_URL = os.environ.get("ANI_SEARCH_URL", "http://127.0.0.1:8888")


def search_ready(url=None):
    """web_search's verify tool: SearXNG answers its health check in the pod."""
    import urllib.request
    try:
        return urllib.request.urlopen((url or SEARCH_URL) + "/healthz", timeout=2).status == 200
    except OSError:
        return False


_SEARCH = threading.local()        # this thread's last search, as records: the API answers several people at once


SEARCH_REFUSED = "The search engines refused the search."


def last_refused():
    """Why this thread's last search found nothing, when the search engines themselves refused it (["engine:
    reason"]), handed over once; [] for a search that worked or simply found nothing."""
    got, _SEARCH.refused = getattr(_SEARCH, "refused", []), []
    return got


def last_search():
    """The records of the search this thread just ran ([{"title", "content", "url"}]), handed over once: the
    governor builds the model's block and the source list from these, never from the model's text."""
    got, _SEARCH.results = getattr(_SEARCH, "results", []), []
    return got


def _needs(**what):
    """Tells the question's clock that it is out on the web now, so a slow answer's cause checks look at the
    internet and the search service too (task 6e92c5f1, slice 4). Never a reason for a search to fail."""
    try:
        import status
        status.needs(**what)
    except Exception:
        pass


def web_search(query, url=None):
    """Top results from SearXNG in the pod, with sources. Reads its limits from its own tool file."""
    import urllib.parse
    import urllib.request
    import registry
    _needs(internet=True, search=True)
    cfg = registry.config_for("web_search")
    n = int(cfg.get("max_results", 5))
    _SEARCH.results, _SEARCH.refused = [], []
    with urllib.request.urlopen("%s/search?%s" % (url or SEARCH_URL, urllib.parse.urlencode(
            {"q": query, "format": "json"})), timeout=int(cfg.get("timeout_s", 15))) as r:
        got = json.loads(r.read())
    results = got.get("results", []) if isinstance(got, dict) else []
    results = [x for x in results if isinstance(x, dict)][:n] if isinstance(results, list) else []
    if not results:
        # Nothing came back AND the search engines say why ("access denied", "too many requests"): they refused this
        # computer's address, which happens after many searches in a short time (task 5db7ccf2). Kept for
        # last_refused(), so the governor can say so itself; engine names and reasons only, never the question.
        engines = got.get("unresponsive_engines", []) if isinstance(got, dict) else []
        _SEARCH.refused = ["%s: %s" % (str(e[0])[:40], str(e[1])[:60]) for e in engines
                           if isinstance(e, (list, tuple)) and len(e) > 1][:6] if isinstance(engines, list) else []
        if _SEARCH.refused:
            return SEARCH_REFUSED
        return "The search found nothing."
    _SEARCH.results = [{"title": str(x.get("title") or "").strip(), "content": str(x.get("content") or "").strip()[:200],
                        "url": str(x.get("url") or "")} for x in results]
    return " ".join("[%d] %s: %s (%s)" % (i + 1, x.get("title", "").strip(), (x.get("content") or "").strip()[:200],
                                          x.get("url", "")) for i, x in enumerate(results))


PAGE_FAILED = "I did not open that page."


def last_page():
    """The page this thread just opened ({"url", "host", "title", "text", "cut"}), handed over once, or None."""
    got, _SEARCH.page = getattr(_SEARCH, "page", None), None
    return got


def web_fetch(url, caps=None):
    """Opens one public web page through webpage.py and keeps it for last_page(). Returns one plain sentence. Every
    try is one line in the event log: the site's name, how much came back, opened or refused. Refused outright
    when internet is off, whoever calls it."""
    import events
    import registry
    import webpage
    _needs(internet=True)
    _SEARCH.page = None
    if caps is not None and not (caps.get("internet") or (False,))[0]:
        events.record("web_fetch", ok=False, why="internet_off")
        return PAGE_FAILED + " Internet is off on this computer."
    host = ""
    try:
        host = webpage.parse(url)[0]
        page = webpage.fetch(url, registry.config_for("web_fetch"))
    except webpage.Refused as e:
        events.record("web_fetch", host=host, ok=False, why=e.why)
        return "%s %s" % (PAGE_FAILED, e)
    events.record("web_fetch", host=page["host"], ok=True, kb=(page["bytes"] + 1023) // 1024)
    _SEARCH.page = page
    return "Opened %s." % page["url"]


REGISTRY = os.environ.get("ANI_REGISTRY", "/memory/registry.json")


def tool_registry(caps, mem, path=None):
    """Rebuild the registry from live checks, save it, and say it in plain words."""
    path = path or REGISTRY
    import registry
    state, nodes = ani_nodes()
    try:
        previous = registry.load(path)[0]
    except (OSError, ValueError, TypeError):
        previous = None
    c, n = registry.build(caps, mem, state, nodes, NODE, previous)
    try:
        registry.save(path, c, n)
    except OSError:
        pass
    return registry.describe(c, n)


def tool_config(line):
    """Level 2, on demand: get_tool_config(name) for the tool named in the question."""
    import registry
    names = [n for n, _, _ in registry.KNOWN if n in line.lower()] or ["internet"]
    cfg = registry.config_for(names[0])
    return "Configuration of the %s tool: %s." % (names[0], "; ".join("%s = %s" % kv for kv in cfg.items()))


USE_OF = {"tailscale": "tailscale", "web_search": "web_search", "web_fetch": "web_fetch", "time": "situation", "reach": "situation", "registry": "situation", "nodes": "nodes", "memory": "memory"}


# A search about the weather and the like with no place in it is about where the person lives (task 38aa2e8f: after
# a restart "What is the weather forecast?" came back for Florida). Only when memory knows the place and the person
# named none: "weather in Paris" stays Paris.
LOCAL_RE = re.compile(r"\b(weather|forecast|temperature|snow(ing|fall)?|rain(ing)?|storms?|sunrise|sunset|"
                      r"near me|nearby|local)\b", re.I)
WEATHER_RE = re.compile(r"\b(weather|forecast|temperature|snow(ing|fall)?|rain(ing)?|storms?)\b", re.I)
NAMED_PLACE_RE = re.compile(r"\b(in|at|for|near|around|of)\s+[A-Z]")


def local_query(line, mem):
    # Where they said they live, else the place they keep asking about, else the last one they asked about (task
    # 23e86a55): "What is the weather forecast?" after two asks about Thorold, Ontario is about Thorold.
    place = (mem.home_guess()[0] if hasattr(mem, "home_guess") else mem.fact("place") if hasattr(mem, "fact") else
             "") if mem is not None else ""
    if not place or not LOCAL_RE.search(line or "") or NAMED_PLACE_RE.search(line):
        return line
    if place.split(",")[0].strip().lower() in line.lower():
        return line
    return line.rstrip(" ?.!") + " in " + place


def run_tool(name, caps, mem, line=""):
    """The governor runs the one tool the model asked for. Returns a plain sentence, or '' for none."""
    if name in USE_OF:
        import registry
        if not os.path.exists(REGISTRY):
            tool_registry(caps, mem, REGISTRY)
        registry.record_use(REGISTRY, USE_OF[name])
    try:
        if name == "time":
            return tool_time()
        if name == "nodes":
            return tool_nodes()
        if name == "reach":
            return tool_reach(caps)
        if name == "memory":
            return tool_memory(mem)
        if name == "registry":
            return tool_registry(caps, mem)
        if name == "config":
            return tool_config(line)
        if name == "web_search":
            return web_search(local_query(line, mem)) if search_ready() else "Web search is not working right now."
        if name == "tailscale":
            return tool_tailscale()
        if name == "web_fetch":
            return web_fetch(line, caps)        # line is the address the governor chose, never the model's text
    except Exception as exc:      # a broken tool must say so, never stop the chat
        return "The %s check did not work just now (%s)." % (name, type(exc).__name__)
    return ""


def tool_list_now(caps, mem, state, nodes):
    import registry
    try:
        previous = registry.load(REGISTRY)[0]
    except (OSError, ValueError, TypeError):
        previous = None
    return registry.tool_list(registry.build(caps, mem, state, nodes, NODE, previous)[0])


def facts(caps, mem):
    """The live situation block for every prompt. Short: the model is small."""
    state, nodes = ani_nodes()
    local, _ = local_nodes()
    others = [n for n, me in local or [] if not me]
    node_line = ("only this one on this home network" if not others else
                 "this one and %s on this home network" % ", ".join(others))
    return ("\n\nYour situation right now (live, from the governor): You run on the computer %s. "
            "Only the governor uses the network, never you. You only have the abilities in this list; use one only "
            "when it is ready. Your tools: %s. ANI nodes: %s. %s"
            % (NODE, tool_list_now(caps, mem, state, nodes), node_line, tool_memory(mem)))


def clock():
    """The time line, kept apart from facts() so the governor can put it LAST in the prompt: it changes every
    minute, and llama.cpp re-reads everything after the first changed token (on 1 Arm core that was ~250 tokens,
    about 28 s, per message; naboo 2026-12-17, task 690a2855)."""
    return "\n\n" + tool_time()


if __name__ == "__main__":
    # For the installer: `python3 situation.py link` prints the login link (or "Already linked") and exits 0 when
    # signed in, 2 while a sign-in is still needed, 1 when there is no Tailscale. Same code path as the tool.
    import sys
    if sys.argv[1:2] == ["link"]:
        r = link()
        print(r["message"])
        sys.exit(0 if r["signed_in"] else (2 if r["present"] else 1))
    print("usage: situation.py link")
    sys.exit(64)
