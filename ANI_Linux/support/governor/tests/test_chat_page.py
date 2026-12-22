#!/usr/bin/env python3
"""Tests for the phone page (chat.html): only one of the two forms shows, and the page fits a phone's visible height.
No Podman, no model needed. The browser part needs Chrome or Chromium and is skipped (said so) when none is found.
    python3 ANI_Linux/support/governor/tests/test_chat_page.py
"""
import http.server
import os
import re
import shutil
import subprocess
import sys
import threading

sys.dont_write_bytecode = True
GOV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
with open(os.path.join(GOV, "chat.html"), encoding="utf-8") as f:
    PAGE = f.read()

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(("ok   " + name) if ok else "FAIL %s   got: %r" % (name, got))


# The stylesheet itself. The page's own form{display:flex} used to beat the browser's rule for the hidden attribute,
# so both forms showed after pairing; and height:100vh put the input row under a phone browser's toolbar.
css = re.search(r"<style>(.*?)</style>", PAGE, re.S).group(1)
check("a hidden element is not displayed, whatever else sets display",
      re.search(r"\[hidden\]\s*\{\s*display\s*:\s*none\s*!important", css), css)
body = re.search(r"body\s*\{([^}]*)\}", css).group(1)
heights = re.findall(r"(?:^|;)\s*height\s*:\s*([^;]+)", body)
check("body height is the visible height (100dvh), with 100vh before it for older browsers",
      heights == ["100vh", "100dvh"], heights)

# A real browser: load the page unpaired and paired, read what is actually displayed.
HARNESS = """<!doctype html><title>t</title><body><script>
const want = new URLSearchParams(location.search).get("token");
if (want) localStorage.setItem("ani_token", want); else localStorage.removeItem("ani_token");
const f = document.createElement("iframe"); f.src = "/";
f.onload = () => { const d = f.contentDocument, w = f.contentWindow, s = id => w.getComputedStyle(d.getElementById(id)).display;
  const p = document.createElement("p"); p.id = "result"; p.textContent = "pair=" + s("pair") + " ask=" + s("ask");
  document.body.appendChild(p); };
document.body.appendChild(f);
</script></body>"""


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/v1/version":
            body, kind = b'{"node": "test"}', "application/json"
        else:
            body, kind = (HARNESS if path == "/harness" else PAGE).encode(), "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def displayed(chrome, port, query, profile):
    out = subprocess.run([chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--user-data-dir=" + profile,
                          "--virtual-time-budget=5000", "--dump-dom", "http://127.0.0.1:%d/harness%s" % (port, query)],
                         capture_output=True, text=True, timeout=90).stdout
    m = re.search(r'<p id="result">([^<]*)</p>', out)
    return m.group(1) if m else out[-300:]


chrome = os.environ.get("ANI_TEST_CHROME") or next(
    (p for p in map(shutil.which, ("google-chrome", "chromium", "chromium-browser", "google-chrome-stable")) if p), None)
if not chrome:
    print("skip browser checks: no Chrome or Chromium found (set ANI_TEST_CHROME to one)")
else:
    import tempfile
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    profile = tempfile.mkdtemp()
    try:
        got = displayed(chrome, srv.server_port, "", profile)
        check("not paired: the pairing box shows, the ask box does not", got == "pair=flex ask=none", got)
        got = displayed(chrome, srv.server_port, "?token=abc", profile)
        check("token stored: the pairing box is not displayed, the ask box is", got == "pair=none ask=flex", got)
    finally:
        srv.shutdown()
        shutil.rmtree(profile, ignore_errors=True)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
