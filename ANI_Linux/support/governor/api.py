#!/usr/bin/env python3
"""ANI API, version 1: the communications channel any person can use to reach their own ANI from their own devices.
Plain HTTP and JSON. Documented in API.md. Standard library only.

Runs as its own container in the ANI pod (same image as the governor). It listens on port 8790 inside the pod; the
launcher publishes that port on this computer's loopback only (127.0.0.1), and the pod's Tailscale container can
serve it to the person's own tailnet once they turn that on. Memory is mounted read-only here: in version 1 the
API answers questions but does not add to the memory (the chat window is the one writer).

Every token belongs to one person (pairing.py, plan item 8): a question asked with it is answered from that person's
memory folder and checked against that person's tools list. The person comes only from the token, never from the
request body, so a program paired for sam cannot ask as the owner.
"""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capabilities  # noqa: E402
import discovery  # noqa: E402
import governor  # noqa: E402
import pairing  # noqa: E402
import registry  # noqa: E402
import situation  # noqa: E402
import identity  # noqa: E402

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
            return cls.govs[uid]

    @classmethod
    def forget(cls, uid):
        with cls.lock:
            cls.govs.pop(uid, None)


# Request fields a client might use to say who it is. All are ignored as identity: the person is the one the
# client was paired for (pairing.binding). A body that names someone else is refused (review item 4).
WHO_FIELDS = ("user", "user_id", "userId", "uid", "person", "as", "as_user", "owner")


def person_may(uid, tool):
    """registry.allowed for the token's person: the same AND rule the chat path uses (task 37508b2f rumination,
    headless cycle). Live grants are read only when the tool has one; a removed person may use nothing."""
    person = registry.user(uid) if uid else None
    needs_grant = person is not None and ("*" in person.tools or tool in person.tools) and registry.GRANT_OF.get(tool)
    caps = capabilities.live(_Gov.get().manifest) if needs_grant else {}
    return registry.allowed(tool, caps, person, registry.State.TESTED)


def refuse(handler, tool, why):
    return handler.send(403, {"error": "the %s tool is not allowed for this person: %s" % (tool, why)})


def tools_now():
    gov = _Gov.get()
    gov.caps = capabilities.live(gov.manifest)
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


def ask(text, uid=None):
    """One question from the person `uid` (bound to the token) through the same gate and tools as the chat window.
    Returns (answer, tool used or None)."""
    gov = _Gov.get(uid)
    # ANI's own name, as in the chat window: asked -> the record's name, fixed, never the model. Naming ANI happens
    # only in the chat window (the person's typed turn, the one writer; memory is read-only here).
    if identity.ASK.match(text or ""):
        return "My name is %s." % gov.ani_name(), None
    if identity.given_word(text):
        return ("To give me a name, type it in ANI's chat window on this computer. For now I am %s."
                % gov.ani_name()), None
    reply, lang = gov.gate(text, say=lambda _msg: None)
    if reply is not None:
        return reply, None
    extra = gov.tool_result(text)
    sysmsg = gov.system(lang)
    sysmsg = dict(sysmsg, content=sysmsg["content"] + extra)
    sent = [sysmsg, {"role": "user", "content": text}]
    answer = governor.ask(sent, show=False)
    tool = getattr(gov, "last_tool", (None, ""))
    governor.capture.row(sent, situation.tool_list_now(gov.caps, gov.mem, *situation.ani_nodes()), tool[0], tool[1],
                         answer, False, situation.NODE, governor.LAST_PICK["messages"], governor.LAST_PICK["pick"])
    return answer, getattr(gov, "forced", None)


class Handler(BaseHTTPRequestHandler):
    server_version = "ANI/" + API_VERSION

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
        client, self.user_id = pairing.binding(self.headers.get("Authorization"))
        if client:
            return True
        self.send(401, {"error": "not paired: type /pair in the ANI console, then POST /v1/pair with the code"})
        return False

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
            if self.path == "/v1/tools":
                caps, _ = tools_now()
                return self.send(200, {"tools": [{"name": c.name, "state": c.state, "meaning": c.meaning}
                                                 for c in caps]})
            if self.path.startswith("/v1/tools/"):
                name = self.path[len("/v1/tools/"):]
                caps, _ = tools_now()
                for c in caps:
                    if c.name == name:
                        return self.send(200, registry.dataclasses.asdict(c))
                return self.send(404, {"error": "no such tool"})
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

    def do_POST(self):
        if self.path == "/v1/pair":
            try:
                b = self.body()
                token, why = pairing.pair(b.get("code"), b.get("client"))
            except (ValueError, AttributeError):
                return self.send(400, {"error": "body must be JSON: {\"code\": \"123456\", \"client\": \"name\"}"})
            if token is None:
                return self.send(403, {"error": why})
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
            if registry.user(self.user_id) is None:     # removed with ani-users remove since pairing
                _Gov.forget(self.user_id)
                return self.send(403, {"error": "the person this program was paired for is no longer on this ANI: "
                                                "pair it again"})
            answer, tool = ask(text, self.user_id)
            return self.send(200, {"answer": answer, "tool": tool})
        except (ValueError, AttributeError):
            return self.send(400, {"error": "body must be a JSON object up to %d bytes" % MAX_BODY})
        except Exception as exc:
            return self.send(500, {"error": type(exc).__name__})


def main():
    governor.wait_for_model()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
