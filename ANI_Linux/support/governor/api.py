#!/usr/bin/env python3
"""ANI API, version 1: the communications channel any person can use to reach their own ANI from their own devices.
Plain HTTP and JSON. Documented in API.md. Standard library only.

Runs as its own container in the ANI pod (same image as the governor). It listens on port 8790 inside the pod; the
launcher publishes that port on this computer's loopback only (127.0.0.1), and the pod's Tailscale container can
serve it to the person's own tailnet once they turn that on. Memory is mounted read-only here: the API never
writes a person's memory files (the chat window is the one writer). What a paired person asks is still remembered
(task 91321124): the API saves each turn at once in the "speaker unresolved" store (/memory/unresolved, the one
folder it may write), tagged with the person it belongs to, and the chat window or the start-up pass moves it into
that person's day file. Until then the API answers with those turns in mind. Its events and its log
go to a small folder of its own (ANI_EVENTS_FILE, ANI_LOG; run_pod.sh), which ani-events reads too.

Every token belongs to one person (pairing.py, plan item 8): a question asked with it is answered from that person's
memory folder and checked against that person's tools list. The person comes only from the token, never from the
request body, so a program paired for sam cannot ask as the owner.
"""
import json
import os
import re
import signal
import urllib.parse
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capabilities  # noqa: E402
import discovery  # noqa: E402
import governor  # noqa: E402
import pairing  # noqa: E402
import registry  # noqa: E402
import selfrestart  # noqa: E402
import status  # noqa: E402
import situation  # noqa: E402
import identity  # noqa: E402
import memory  # noqa: E402
import unlock  # noqa: E402

API_VERSION = "1"
OPEN = {("GET", "/"), ("GET", "/v1/version"), ("POST", "/v1/pair")}   # everything else needs a paired client's token
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat.html")   # phone page: pair + ask, no secrets
PORT = int(os.environ.get("ANI_API_PORT", "8790"))
HOST = os.environ.get("ANI_API_HOST", "0.0.0.0")     # inside the pod; the host publishes it on loopback only
MAX_BODY = 16_000


class _Gov:
    """One governor per person for the API, each built lazily (memory read-only), each opening only that person's
    memory folder."""
    govs = {}
    lock = threading.Lock()

    @classmethod
    def get(cls, uid=None):
        uid = uid or pairing.OWNER
        with cls.lock:
            if uid not in cls.govs:
                user = registry.user(uid)
                if user is None:
                    raise LookupError(uid)
                cls.govs[uid] = governor.Governor(user=user)
                cls.govs[uid].away = True       # internet is turned on at ANI's own window only (Phil 2026-12-29)
            return cls.govs[uid]

    @classmethod
    def fresh(cls, uid):
        """The person's governor with their memory as it is on disk NOW. The API never writes memory, so a snapshot
        taken when the API started kept giving the model a fact the person had since removed with /forget at the
        console (task 1b7d38bb). The memory files' names, sizes and times are compared before every question and
        the memory is opened again when anything differs; so is the person's record, if their folder changed."""
        gov = cls.get(uid)
        if not hasattr(gov, "mem") or not hasattr(gov, "user"):     # a stand-in governor in tests
            return gov
        person = registry.user(gov.user.id) or gov.user
        folder = memory.folder(person)
        # The turns this person asked over the API that are not in their files yet (in the store, or held here)
        # are part of what the API knows: the signature covers the store and the held list too.
        sig = (_signature(folder), _signature(memory.Pending().dir), _Held.count(person.id, person.created))
        with cls.lock:
            if getattr(gov, "_mem_sig", None) != sig or gov.mem.dir != folder:
                mem = memory.Memory(folder)
                try:
                    mem.overlay(memory.Pending().for_person(person.id, person.created)
                                + _Held.lines(person.id, person.created))
                except (OSError, ValueError):
                    pass                        # the store cannot be read now: the person's own files still answer
                gov.user, gov.mem, gov._mem_sig = person, mem, sig
        return gov

    @classmethod
    def forget(cls, uid):
        with cls.lock:
            cls.govs.pop(uid, None)


def _signature(folder):
    try:
        return tuple(sorted((e.name, e.stat().st_size, e.stat().st_mtime_ns) for e in os.scandir(folder)
                            if e.name.endswith(".age")))
    except OSError:
        return ()


class _Held:
    """Turns the store would not take (no key, the folder read-only, a failed write): kept in this process with
    their own time and written, oldest first, the next time a turn can be saved. Never dropped silently (DECISIONS
    2026-12-23, "never leave a memory on the table"); readable text stays in RAM only, so they are lost if the API
    stops first, and /v1/ask says so with "remembered": false."""
    turns = []                  # (uid, created, you, ani, time)
    lock = threading.Lock()
    said = False
    # A file that is there while any turn is held (server mode: $RUN/unlock/held, RAM only, never the text), so a
    # server never restarts for a new version while a question would be lost (server_upgrade.sh watch, task 2eb573d9).
    path = os.environ.get("ANI_HELD_FILE", "")

    @classmethod
    def mark(cls):
        """The file says what is true now: there while a turn is held, gone when none is. Called with cls.lock held,
        and at the API's start, when a file left by an API that was stopped stands for turns that are gone."""
        if not cls.path:
            return
        try:
            if cls.turns:
                open(cls.path, "w").close()
            elif os.path.exists(cls.path):
                os.remove(cls.path)
        except OSError:
            pass                        # the upgrade watcher then goes by the key alone; the turns themselves are kept

    @classmethod
    def count(cls, uid, created):
        return sum(1 for t in cls.turns if t[:2] == (uid, created))

    @classmethod
    def lines(cls, uid, created):
        out = []
        for u, c, you, ani, t in list(cls.turns):
            if (u, c) == (uid, created):
                who = memory.tag(u, c)
                out += [memory.entry(memory.PERSON + who, you, t), memory.entry(memory.ANI_TO + who, ani, t)]
        return out

    @classmethod
    def save(cls, uid, created, you, ani):
        """True when this turn and every held one are in the store now."""
        with cls.lock:
            cls.turns.append((uid, created, you, ani, memory.now_utc()))
            return cls._flush()

    @classmethod
    def flush(cls):
        """Writes every held turn now, oldest first (memory was just unlocked). True when none is left held."""
        with cls.lock:
            return cls._flush()

    @classmethod
    def _flush(cls):
        try:
            return cls._write()
        finally:
            cls.mark()                  # before the answer is sent: a question held is marked while it is held

    @classmethod
    def _write(cls):
        try:
            pending = memory.Pending()
            while cls.turns:
                u, c, y, a, t = cls.turns[0]
                pending.add_turn(u, c, y, a, t)
                cls.turns.pop(0)        # only after the store has it: a retry never doubles a turn
        except (OSError, ValueError) as exc:
            if not cls.said:            # once, in podman logs; never the text
                cls.said = True
                sys.stderr.write("ANI API: questions cannot be saved to memory right now (%s); they are held "
                                 "and written when memory works\n" % type(exc).__name__)
                sys.stderr.flush()
            return False
        cls.said = False
        return True


def remember(uid, text, answer):
    """Hands one turn to the one writer through the store. Returns whether it is saved. Never raises."""
    try:
        person = registry.user(uid)
        if person is None:
            return False
        return _Held.save(person.id, person.created or "", text, answer)
    except Exception:
        return False


def visible(uid):
    """The tool names the token's person may see at all: those in their users.json tools list ("*" = every tool).
    A removed person sees none. What a tool may DO still goes through person_may at the time it is used."""
    person = registry.user(uid) if uid else None
    if person is None:
        return lambda name: False
    return lambda name: "*" in person.tools or name in person.tools


def public(c):
    """One tool record as the API gives it. Never `config` or `reason`: they carry the Tailscale login address,
    the names of the shared folders and the host's link name, and a paired program has no need of them (task
    575b7a96). The model still reads a tool's config through the governor's own config tool, inside the pod."""
    return {"name": c.name, "kind": c.kind, "state": c.state, "meaning": c.meaning}


# Request fields a client might use to say who it is. All are ignored as identity: the person is the one the
# client was paired for (pairing.binding). A body that names someone else is refused (review item 4).
WHO_FIELDS = ("user", "user_id", "userId", "uid", "person", "as", "as_user", "owner")


def person_may(uid, tool):
    """registry.allowed for the token's person: the same AND rule the chat path uses (task 37508b2f rumination,
    headless cycle). Live grants are read only when the tool has one; a removed person may use nothing."""
    person = registry.user(uid) if uid else None
    needs_grant = person is not None and ("*" in person.tools or tool in person.tools) and registry.GRANT_OF.get(tool)
    caps = {}
    if needs_grant:                     # the person's own grant from the chat counts (grants.py), as in the chat
        gov = _Gov.get(uid)
        caps = gov.live() if hasattr(gov, "live") else capabilities.live(gov.manifest)
    return registry.allowed(tool, caps, person, registry.State.TESTED)


def refuse(handler, tool, why):
    return handler.send(403, {"error": "the %s tool is not allowed for this person: %s" % (tool, why)})


def tools_now():
    gov = _Gov.get()
    gov.caps = gov.live() if hasattr(gov, "live") else capabilities.live(gov.manifest)
    state, nodes = situation.ani_nodes()
    caps, ns = registry.build(gov.caps, gov.mem, state, nodes, situation.NODE)
    return caps, ns


def tailscale_now():
    """Tailscale as this ANI sees it, read live from the pod's Tailscale socket."""
    st = situation.tailnet_status()
    state, nodes = situation.ani_nodes(status=st)
    url = situation.login_url(status=st) if st is not None else ""
    return {"present": st is not None, "signed_in": bool(st) and st.get("BackendState") == "Running",
            "state": state, "login_url": url or None, "message": situation.login_line(url) or None,
            "ani_nodes": [{"name": n, "online": up} for n, up in nodes or []]}


_REQ = threading.local()


class _Busy:
    """A file that is there while a question is being answered, so a restart waits for it (upgrade.sh quiet)."""
    path = os.environ.get("ANI_BUSY_FILE", "")
    lock, count = threading.Lock(), 0

    def __enter__(self):
        self.step(1)

    def __exit__(self, *_exc):
        self.step(-1)

    @classmethod
    def step(cls, n):
        with cls.lock:
            cls.count += n
            if not cls.path:
                return
            try:
                if cls.count > 0:
                    open(cls.path, "w").close()
                elif os.path.exists(cls.path):
                    os.remove(cls.path)
            except OSError:
                pass                    # the restart then does not wait; the question itself is not affected


TURN_ID = re.compile(r"\A[A-Za-z0-9_-]{8,64}\Z")    # a question's id from the phone page (X-ANI-Turn, task 4f8f48b8)
PREV_FOR = 1800     # seconds ANI's last answer over the API still counts as "the line before" (a "sure" to its offer)


def ask(text, uid=None):
    """_ask, with ANI's last answer to this person over the API kept for the next question (task fc77f6b9): the
    chat window's "sure" after an offer to search, and "how much do they cost?", need the line before. Kept in this
    process only, for PREV_FOR seconds."""
    try:
        gov = _Gov.fresh(uid)
        said, when = getattr(gov, "api_prev", ("", 0))
        gov.prev = said if time.monotonic() - when < PREV_FOR else ""
    except Exception:
        gov = None                      # _ask meets the same fault and answers for it as before
    answer, tool = _ask(text, uid)
    if gov is not None:
        gov.api_prev = (answer or "", time.monotonic())
    return answer, tool


def _ask(text, uid=None):
    """One question from the person `uid` (bound to the token) through the same gate and tools as the chat window.
    Returns (answer, tool used or None). The source addresses of a web search, the governor's own list, are left in
    _REQ.sources for this request's thread, and what memory should keep as ANI's side of the turn in _REQ.keep
    (None: the turn is not kept)."""
    _REQ.sources, _REQ.keep = [], None
    gov = _Gov.fresh(uid)
    # "I'll call you Sol", as in the chat window: the name goes on ANI's list and the governor's fixed reply answers
    # (Phil 12-29 15:55). Where the list cannot be written, the model answers with a note saying so and why.
    gov.name_note = ""
    if identity.given_word(text) and hasattr(gov, "name_given"):
        given = gov.name_given(identity.given_word(text))
        if given:
            gov.name_note = ""
            _REQ.keep = governor.ani_named_reply(given)
            return _REQ.keep, None
    if selfrestart.wanted(text or ""):          # never left to the model, which would say it had done it
        return selfrestart.away_answer(text, gov.manifest.get("version")), None
    stop = governor.gate.quit_reply(text, api=True)     # how to stop ANI, worded for someone who is not at its window
    if stop:
        _REQ.keep = stop
        return stop, None
    mem = getattr(gov, "mem", None)
    if (getattr(mem, "on", False) and getattr(mem, "state", "") != "locked" and hasattr(mem, "home_guess")
            and governor.WHERE_Q.match((text or "").replace("\u2019", "'"))):
        # Where the person lives: the governor's answer from memory, never the model's (task 23e86a55). Memory is
        # read-only here, so a place they only asked about is said as that, with no yes/no question.
        _REQ.keep = governor.where_reply(mem, away=True)[0]
        return _REQ.keep, None
    if (getattr(mem, "on", False) and getattr(mem, "state", "") != "locked" and hasattr(mem, "wants")
            and governor.WANT_Q.match((text or "").replace("\u2019", "'"))):
        _REQ.keep = governor.want_reply(mem)        # what they said they want: their own lines, quoted (task 7c7690b7)
        return _REQ.keep, None
    reply, lang = gov.gate(text, say=lambda _msg: None)
    if (reply is None and lang == "en" and not getattr(gov, "replay", "") and getattr(gov, "forced", None) is None
            and not gov.name_note and governor.intent.worth_asking(text, "")):
        # A command to ANI in the person's own wording, as in the chat window (tasks 15bfb51d, 1ecb819d): the model
        # restates it as one function call and the governor's own fixed handler answers, worded for this path.
        got = gov.intent_reply(text, "", away=True)
        reply = got[0] if got else None
    # Internet asked in the chat (grants.py): a "yes" answers the waiting query, and a note may come first.
    text = getattr(gov, "replay", "") or text
    note = getattr(gov, "notice", "")
    if reply is not None:
        _REQ.keep = reply
        return reply, None
    checked = False
    extra = gov.tool_result(text)
    if getattr(gov, "ask_reply", ""):           # the model's tool needs the internet: the governor's question
        _REQ.keep = gov.ask_reply
        return gov.ask_reply, None
    block, sources = getattr(gov, "web_block", ""), list(getattr(gov, "sources", []))    # this request's, read at once
    sysmsg = gov.system(lang, text)
    sysmsg = dict(sysmsg, content=sysmsg["content"] + extra)
    sent = [sysmsg, {"role": "user", "content": text + block}]      # web results: a marked block, never the system message
    if getattr(gov, "say_instead", ""):         # a page that was not opened: the governor's own sentence, no model
        _REQ.keep = gov.say_instead
        return (note + "\n" if note else "") + gov.say_instead, getattr(gov, "forced", None)
    answer = governor.ask(sent, show=False, sources=sources if block else ())   # addresses removed on every turn
    # A forecast never names a place its sources are not about (task 23e86a55).
    answer, about = gov.place_checked(answer) if hasattr(gov, "place_checked") else (answer, True)
    if not about:
        sources = []
    # The chat window's web-answer rules (governor-v1 fbdb1ec; task fc77f6b9). An answer that says it searched when
    # nothing ran: the search runs now, or the governor says nothing was searched. A $ price with no currency gets
    # the governor's note.
    if not block:
        answer = governor.said_it_searched(gov, text, answer, lang, [], away=True)
        if getattr(gov, "late_search", False):
            block, sources = getattr(gov, "web_block", ""), list(getattr(gov, "sources", []))
    said = answer
    if not block:
        # "Let me verify that.": a question about something that changes is checked, as in the chat window (task
        # 1250eded). The memory is read-only here, so a correction is told but not kept for later.
        answer = governor.verify_answer(gov, text, answer, lang, away=True)
        if getattr(gov, "late_search", False):
            block, sources = getattr(gov, "web_block", ""), list(getattr(gov, "sources", []))
            checked = not block             # it agreed: the answer is the model's own and is kept, its source is sent
    elif getattr(gov, "from_store", ""):
        answer += "\n\n" + gov.from_store
    # A refusal always says why and what to do instead (governor.why_note, task 5d2d290b), as in the chat window.
    why = gov.why_note(answer, away=True, lang=lang, line=text) if hasattr(gov, "why_note") and answer == said else ""
    answer = "\n\n".join(x for x in (answer, governor.currency_note(answer), why) if x)
    if note:
        answer = note + "\n" + answer
    tool = getattr(gov, "last_tool", (None, ""))
    governor.capture.row(sent, situation.tool_list_now(gov.caps, gov.mem, *situation.ani_nodes()), tool[0], tool[1],
                         answer, False, situation.NODE, governor.LAST_PICK["messages"], governor.LAST_PICK["pick"])
    _REQ.sources = [u for u in sources if u] if block or checked else []
    # An answer made from website text is not saved (task 5cfc1051), as in the chat window. The question is kept.
    _REQ.keep = getattr(gov, "web_saved", governor.WEB_SAVED) if block else answer
    return answer, getattr(gov, "forced", None)


class Handler(BaseHTTPRequestHandler):
    server_version = "ANI/" + API_VERSION
    timeout = 30        # seconds a client may sit on an open connection without sending; then it is closed

    def send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):      # requests are not logged: they may carry what the person asked
        pass

    def authorized(self, method):
        """Pairing gate: only /v1/version and /v1/pair are open; the rest need "Authorization: Bearer <token>".
        Sets self.user_id to the person the token belongs to."""
        self.user_id = None
        if (method, self.path) in OPEN:
            return True
        header = self.headers.get("Authorization")
        client, self.user_id = pairing.binding(header)
        if not client:
            self.send(401, {"error": "not paired: get a code (ani-pair on this computer for the owner, /pair NAME "
                                     "in the ANI console for someone else), then POST /v1/pair with it"})
            return False
        # Every route, not only /v1/ask: the person the token was paired for must still be here, and be the SAME
        # record. Removed with ani-users remove -> refused. Removed and a new person added under the same name ->
        # refused too: the token carries the first person's `created` stamp (tasks 575b7a96, 1b7d38bb).
        person = registry.user(self.user_id)
        if person is None or pairing.generation(header) != (person.created or ""):
            _Gov.forget(self.user_id)
            self.user_id = None
            self.send(403, {"error": "the person this program was paired for is no longer on this ANI: "
                                     "pair it again"})
            return False
        return True

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            raise ValueError("size")
        return json.loads(self.rfile.read(n))

    def do_GET(self):
        if not self.authorized("GET"):
            return
        if self.path == "/":
            try:
                page = open(PAGE, "rb").read()
            except OSError:
                return self.send(404, {"error": "no phone page in this build"})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'")
            self.end_headers()
            return self.wfile.write(page)
        try:
            if self.path == "/v1/version":
                return self.send(200, {"api": API_VERSION, "ani": _Gov.get().manifest.get("version"),
                                       "node": situation.NODE})
            if self.path == "/v1/tools":           # only the tools in this person's own list
                caps, _ = tools_now()
                mine = visible(self.user_id)
                return self.send(200, {"tools": [{"name": c.name, "state": c.state, "meaning": c.meaning}
                                                 for c in caps if mine(c.name)]})
            if self.path.startswith("/v1/tools/"):
                name = self.path[len("/v1/tools/"):]
                caps, _ = tools_now()
                for c in caps:
                    if c.name == name:
                        if not visible(self.user_id)(name):
                            governor.events.record("iam_refused", person=self.user_id, tool=name)
                            return refuse(self, name, "not in this person's tools")
                        return self.send(200, public(c))
                return self.send(404, {"error": "no such tool"})
            if self.path == "/v1/memory":
                return self.send(200, memory_state(self.user_id))
            if self.path.startswith("/v1/status"):  # what ANI is doing for this client's own question (4f8f48b8)
                url = urllib.parse.urlsplit(self.path)
                turn = (urllib.parse.parse_qs(url.query).get("turn") or [""])[0]
                if url.path != "/v1/status" or not TURN_ID.match(turn):
                    return self.send(400, {"error": "GET /v1/status?turn=<the id sent with /v1/ask>"})
                rec = status.get(turn, owner=self.user_id)
                return self.send(200, rec if rec is not None else {"active": False, "stage": None})
            if self.path in ("/v1/nodes", "/v1/tailscale"):
                tool = "nodes" if self.path == "/v1/nodes" else "tailscale"
                ok, why = person_may(self.user_id, tool)
                if not ok:
                    return refuse(self, tool, why)
            if self.path == "/v1/nodes":
                _, ns = tools_now()
                found, why = discovery.read()
                return self.send(200, {"nodes": [registry.dataclasses.asdict(n) for n in ns],
                                       "local": found if found is not None else [], "local_note": why})
            if self.path == "/v1/tailscale":
                return self.send(200, tailscale_now())
            return self.send(404, {"error": "unknown path"})
        except Exception as exc:            # one bad request never stops the API
            return self.send(500, {"error": type(exc).__name__})

    def unlock(self):
        try:
            return _unlock(self)
        except Exception as exc:
            return self.send(500, {"error": type(exc).__name__})

    def do_POST(self):
        if self.path == "/v1/pair":
            try:
                b = self.body()
                token, why = pairing.pair(b.get("code"), b.get("client"))
            except (ValueError, AttributeError):
                return self.send(400, {"error": "body must be JSON: {\"code\": \"123456\", \"client\": \"name\"}"})
            except OSError as exc:              # the pairing folder could not be read or written: say so, as JSON
                return self.send(500, {"error": type(exc).__name__})
            if token is None:
                return self.send(429 if why == pairing.BUSY else 403, {"error": why})
            return self.send(200, {"token": token, "client": b.get("client").strip(), "node": situation.NODE})
        if not self.authorized("POST"):
            return
        if self.path == "/v1/tailscale/link":
            try:
                ok, why = person_may(self.user_id, "tailscale")
                if not ok:
                    return refuse(self, "tailscale", why)
                return self.send(200, situation.link())       # same code path as the model's tailscale tool
            except Exception as exc:
                return self.send(500, {"error": type(exc).__name__})
        if self.path == "/v1/unlock":
            return self.unlock()
        if self.path != "/v1/ask":
            return self.send(404, {"error": "unknown path"})
        try:
            b = self.body()
            uid = self.user_id                              # from the token (authorized()), never from the body
            claimed = [str(b[k]) for k in WHO_FIELDS if k in b and b[k] not in (None, "")]
            if any(c != uid for c in claimed):
                return self.send(403, {"error": "this client is paired as %s and cannot ask as anyone else" % uid})
            text = str(b.get("text", "")).strip()
            if not text:
                return self.send(400, {"error": "missing text"})
            _REQ.sources, _REQ.keep = [], None
            # The page's own id for this question: GET /v1/status?turn=<id> then shows "Answering... Ns" while it
            # waits. Only this person may read it; with no id the stages are kept where no client can read them.
            turn = str(self.headers.get("X-ANI-Turn") or "")
            status.begin(turn if TURN_ID.match(turn) else None, owner=uid)
            try:
                with _Busy():
                    return self.answer(text)
            finally:
                status.end()
        except (ValueError, AttributeError):
            return self.send(400, {"error": "body must be a JSON object up to %d bytes" % MAX_BODY})
        except Exception as exc:
            return self.send(500, {"error": type(exc).__name__})

    def answer(self, text):
        answer, tool = ask(text, self.user_id)      # authorized() has checked the person is still here
        keep = getattr(_REQ, "keep", None)
        # Only a question that came over HTTP with a paired person's token is remembered (never the server's
        # own warm-up question). "remembered": is this turn in ANI's memory now, or only held until it can be.
        # null: a turn that is never kept (naming ANI, asking its name).
        kept = remember(self.user_id, text, keep) if keep is not None else None
        out = {"answer": answer, "tool": tool, "sources": getattr(_REQ, "sources", []), "remembered": kept}
        if unlock.person_mode():            # the owner's page sends the key when it sees "locked" or "new"
            out["memory"] = unlock.state()
        return self.send(200, out)


def memory_state(uid):
    """Where the memory key is, whether memory is open, and whether this person's device may open it (the owner's
    only). Names no file and carries no memory text."""
    if not unlock.person_mode():
        return {"key": "computer", "state": "open" if os.path.isfile(memory.KEY) else "locked", "can_unlock": False}
    return {"key": "person", "state": unlock.state(), "can_unlock": uid == pairing.OWNER}


def _unlocked():
    """Memory just opened: every governor is built again with it, and the turns held in RAM are written."""
    with _Gov.lock:
        _Gov.govs.clear()
    return _Held.flush()


def _unlock(handler):
    """POST /v1/unlock (server mode, the key with the person; unlock.py). Only the owner's paired device: the key
    opens everyone's memory on this ANI, so another paired person may not send or get it.
      {"key": "AGE-SECRET-KEY-1..."}   open memory with the key the device keeps
      {"new": true}                    no memory yet: make a key, answered ONCE as "key", for the device to keep"""
    if handler.user_id != pairing.OWNER:
        governor.events.record("iam_refused", person=handler.user_id, tool="unlock")
        return handler.send(403, {"error": "only the owner's own device can unlock ANI's memory"})
    if not unlock.person_mode():
        return handler.send(409, {"error": "this ANI keeps its memory key on its own computer; nothing to unlock"})
    try:
        b = handler.body()
        if not isinstance(b, dict):
            raise ValueError("body")
    except (ValueError, AttributeError):
        return handler.send(400, {"error": "body must be JSON: {\"key\": \"AGE-SECRET-KEY-1...\"} or {\"new\": true}"})
    if b.get("new") is True:
        key, why = unlock.new_key()
        if key is None:
            return handler.send(409, {"error": why})
        governor.events.record("memory_unlocked", person=handler.user_id, how="new")
        return handler.send(200, {"state": "open", "key": key, "held_saved": _unlocked()})
    ok, why = unlock.unlock(b.get("key"))
    if not ok:
        governor.events.record("unlock_refused", person=handler.user_id)
        return handler.send(429 if why.startswith("too many") else 403, {"error": why})
    governor.events.record("memory_unlocked", person=handler.user_id, how="key")
    return handler.send(200, {"state": "open", "held_saved": _unlocked()})


def stop_at_once(*_):
    """podman stop (the chat window closing, /exit): leave now. This is process 1 in its container, where a stop
    signal nobody handles is ignored, so every exit waited out Podman's 10 seconds (Phil 2026-12-27, task 03717acf).
    Nothing is lost: each turn is on disk before its answer is sent."""
    raise SystemExit(0)


def main():
    signal.signal(signal.SIGTERM, stop_at_once)
    if not governor.events.writable():      # said at start, in podman logs: nothing over the API would be counted
        sys.stderr.write("ANI API: the event log %s cannot be written; warning signs seen over the API will be "
                         "lost\n" % governor.events.FILE)
        sys.stderr.flush()
    _Busy.step(0)                           # a file left by an API that was killed
    _Held.mark()                            # likewise: nothing is held at a start
    governor.wait_for_model()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
