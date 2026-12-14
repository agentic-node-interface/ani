#!/usr/bin/env python3
"""ANI API, version 1: the communications channel any person can use to reach their own ANI from their own devices.
Plain HTTP and JSON. Documented in API.md. Standard library only.

Runs as its own container in the ANI pod (same image as the governor). It listens on port 8790 inside the pod; the
launcher publishes that port on this computer's loopback only (127.0.0.1), and the pod's Tailscale container can
serve it to the person's own tailnet once they turn that on. Memory is mounted read-only here: in version 1 the
API answers questions but does not add to the memory (the chat window is the one writer).
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import capabilities  # noqa: E402
import governor  # noqa: E402
import registry  # noqa: E402
import situation  # noqa: E402

API_VERSION = "1"
PORT = int(os.environ.get("ANI_API_PORT", "8790"))
HOST = os.environ.get("ANI_API_HOST", "0.0.0.0")     # inside the pod; the host publishes it on loopback only
MAX_BODY = 16_000


class _Gov:
    """One governor for the API, built lazily (memory read-only)."""
    gov = None

    @classmethod
    def get(cls):
        if cls.gov is None:
            cls.gov = governor.Governor()
        return cls.gov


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


def ask(text):
    """One question through the same gate and tools as the chat window. Returns (answer, tool used or None)."""
    gov = _Gov.get()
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

    def do_GET(self):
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
            if self.path == "/v1/nodes":
                _, ns = tools_now()
                return self.send(200, {"nodes": [registry.dataclasses.asdict(n) for n in ns]})
            if self.path == "/v1/tailscale":
                return self.send(200, tailscale_now())
            return self.send(404, {"error": "unknown path"})
        except Exception as exc:            # one bad request never stops the API
            return self.send(500, {"error": type(exc).__name__})

    def do_POST(self):
        if self.path == "/v1/tailscale/link":
            try:
                return self.send(200, situation.link())       # same code path as the model's tailscale tool
            except Exception as exc:
                return self.send(500, {"error": type(exc).__name__})
        if self.path != "/v1/ask":
            return self.send(404, {"error": "unknown path"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_BODY:
                return self.send(400, {"error": "body must be JSON up to %d bytes" % MAX_BODY})
            text = str(json.loads(self.rfile.read(n)).get("text", "")).strip()
            if not text:
                return self.send(400, {"error": "missing text"})
            answer, tool = ask(text)
            return self.send(200, {"answer": answer, "tool": tool})
        except ValueError:
            return self.send(400, {"error": "body is not JSON"})
        except Exception as exc:
            return self.send(500, {"error": type(exc).__name__})


def main():
    governor.wait_for_model()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
