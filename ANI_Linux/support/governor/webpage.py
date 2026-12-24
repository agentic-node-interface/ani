"""ANI reads one public web page (the web_fetch tool). Standard library only.

Only the governor runs this; the model has no network at all. It is called for an address the PERSON typed, or one
from the governor's own search records, never for an address the model wrote.

What it will do, and nothing else (OPT-IN-SWITCHES-V1 "Switch 1: internet"; limits in tools/web_fetch.toml):
  - one plain GET over https. An http:// address is asked for over https instead; if the site has no https, the
    page is not opened. No cookies, no logins, no forms, nothing sent but the address. Nothing is saved to disk.
  - public sites only. The name is looked up first and every address it gives must be a public one: this computer,
    the home network, the tailnet and link-local addresses are refused, so no page can point ANI at the search
    service, the model or a router. The connection then goes to exactly the address that was checked.
  - every redirect is checked the same way, at most MAX_REDIRECTS of them.
  - at most max_bytes of page and timeout_s seconds in all; a bigger or slower page is not opened.
  - text and HTML only. A PDF, a picture or a download is refused by its type.
  - a cap on pages per hour and per day, counted in this process.
The page comes back as plain readable text: scripts, styles, menus and forms are left out.

By hand (inside the governor container or anywhere with Python 3):  python3 webpage.py https://example.com/
"""
import html.parser
import http.client
import ipaddress
import re
import socket
import ssl
import threading
import time
import urllib.parse
import zlib

MAX_REDIRECTS = 5
DEFAULTS = {"max_bytes": 2000000, "timeout_s": 15, "max_chars": 4000, "per_hour": 60, "per_day": 300}
AGENT = "ani-governor (reads one page for the person at this computer)"
TYPES = ("text/html", "application/xhtml+xml", "text/plain")


class Refused(Exception):
    """The page was not opened. why = a short fixed id for the event log; str() = one plain sentence for the person."""
    def __init__(self, why, sentence):
        super().__init__(sentence)
        self.why = why


def config(cfg=None):
    """The limits, from the tool's own file (registry.config_for("web_fetch")); a bad or missing value keeps the
    default, and no value can be raised above it from the file."""
    out = dict(DEFAULTS)
    for k, top in DEFAULTS.items():
        v = (cfg or {}).get(k)
        if isinstance(v, int) and not isinstance(v, bool) and 0 < v <= top:
            out[k] = v
    return out


# --- the address ---------------------------------------------------------------------------------------------------
_HOST = re.compile(r"(?=.{1,253}\Z)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}\Z")
_FIND = re.compile(r"(?:https?://|www\.)[^\s<>\"'`\\^{}|\[\]]{1,2000}", re.I)


# "github.com/someone/thing" or "open example.com": an address typed without https://. Only common endings count, and
# a name with no path counts only after a word that asks to open it, so "what is ASP.net" stays an ordinary question.
_ENDINGS = r"(?:com|org|net|edu|gov|int|io|dev|app|ai|info|ca|uk|de|fr|eu|au|nz|ch|nl|br|jp|in|co)"
_BARE = re.compile(r"(?<![\w@./~:-])((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+" + _ENDINGS +
                   r")(/[^\s<>\"'`\\^{}|\[\]]{0,1900})?(?![\w@-]|\.\w)", re.I)
_OPEN = re.compile(r"\b(open|read|visit|go to|look at|fetch|load|browse|summari[sz]e|check out|what(?:'s| is| does) .{0,30}"
                   r"\b(?:on|at|say))\b", re.I)


def find_bare(text):
    """The first address typed without https:// (see _BARE), as an https address, or ''."""
    for m in _BARE.finditer(text or ""):
        if m.group(2) or _OPEN.search(text[:m.start()]):
            return _trim("https://" + m.group(0))
    return ""


def find(text):
    """The first web address in what the person typed, or ''. Closing punctuation of the sentence is not part of it."""
    m = _FIND.search(text or "")
    return _trim(m.group(0)) if m else ""


def _trim(url):
    url = url.rstrip(".,;:!?")
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1].rstrip(".,;:!?")
    return url


def parse(url):
    """(host, path with query) of an address ANI may ask for, or Refused. http:// becomes https://."""
    url = (url or "").strip()
    if url.lower().startswith("www."):
        url = "https://" + url
    if any(ord(c) < 33 or ord(c) == 127 for c in url) or len(url) > 2000:
        raise Refused("bad_address", "That is not a web address I can open.")
    try:
        p = urllib.parse.urlsplit(url)
        port = p.port
    except ValueError:
        raise Refused("bad_address", "That is not a web address I can open.")
    if p.scheme.lower() not in ("http", "https"):
        raise Refused("bad_scheme", "I only open web pages (https addresses).")
    if p.username is not None or p.password is not None:
        raise Refused("has_login", "I don't open addresses that carry a user name or password.")
    if port not in (None, 443) and not (port == 80 and p.scheme.lower() == "http"):
        raise Refused("bad_port", "I only open pages on the usual https port.")
    host = (p.hostname or "").rstrip(".").lower()
    try:
        host = host.encode("idna").decode("ascii") if host and not host.isascii() else host
    except UnicodeError:
        host = ""
    if _is_ip(host):
        raise Refused("ip_address", "I only open pages by their site name, not by a number address.")
    if not _HOST.match(host):
        raise Refused("bad_address", "That is not a web address I can open.")
    path = urllib.parse.quote(p.path or "/", safe="/%:@!$&'()*+,;=-._~")
    if p.query:
        path += "?" + urllib.parse.quote(p.query, safe="/%:@!$&'()*+,;=-._~?")
    return host, path


def _is_ip(host):
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return bool(re.fullmatch(r"[0-9.]+|0x[0-9a-f.x]+", host))     # 2130706433, 127.1, 0x7f.1: number forms too


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def public(ip):
    """True only for an address on the public internet."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped is not None:
        a = a.ipv4_mapped
    if a.version == 6 and (a.sixtofour is not None or a.teredo is not None or a in _NAT64):
        return False            # these forms carry an IPv4 address inside, which could be a private one
    return a.is_global and not (a.is_multicast or a.is_private or a.is_loopback or a.is_link_local or a.is_reserved)


def resolve(host, wait=5):
    """Every address the name gives, looked up within `wait` seconds (the lookup has no timeout of its own)."""
    out = []

    def look():
        try:
            out.extend(sorted({i[4][0] for i in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}))
        except (OSError, UnicodeError):
            pass
    t = threading.Thread(target=look, daemon=True)
    t.start()
    t.join(wait)
    return list(out)


class _Pinned(http.client.HTTPSConnection):
    """https to the site's name (certificate checked against the name), over the one address that was checked."""
    def __init__(self, host, ip, timeout):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip

    def connect(self):
        sock = socket.create_connection((self._ip, 443), self.timeout)
        # Kept in self.sock before the handshake, so the time limit in _get can end a handshake that never finishes.
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host, do_handshake_on_connect=False)
        self.sock.do_handshake()


def connect(host, ip, timeout):
    return _Pinned(host, ip, timeout)


# --- rate caps: counted in this process ------------------------------------------------------------------------------
_USED, _LOCK = [], threading.Lock()


def _take(cfg, now=None):
    now = time.time() if now is None else now
    with _LOCK:
        _USED[:] = [t for t in _USED if now - t < 86400]
        if sum(1 for t in _USED if now - t < 3600) >= cfg["per_hour"]:
            raise Refused("cap_hour", "I have opened as many pages as I may in one hour. Try again later.")
        if len(_USED) >= cfg["per_day"]:
            raise Refused("cap_day", "I have opened as many pages as I may in one day.")
        _USED.append(now)


# --- the request -----------------------------------------------------------------------------------------------------
def fetch(url, cfg=None, clock=time.monotonic):
    """Opens one page. Returns {"url", "host", "title", "text", "bytes", "cut"}; raises Refused with the reason.
    The name lookup and the connection are this module's resolve() and connect(), looked up at each call: the
    tests, which have no internet, put a local stand-in there."""
    cfg = config(cfg)
    host, path = parse(url)
    _take(cfg)
    end = clock() + cfg["timeout_s"]
    for _ in range(MAX_REDIRECTS + 1):
        left = end - clock()
        if left <= 0:
            raise Refused("too_slow", "The page took too long to answer, so I stopped.")
        ips = resolve(host, min(5, left))
        if not ips:
            raise Refused("no_such_site", "I could not find the site %s." % host)
        if not all(public(ip) for ip in ips):       # one private address among them is enough to refuse
            raise Refused("private_address", "I only open pages on the public internet, and %s is not one." % host)
        status, headers, body = _get(host, ips[0], path, cfg, end, clock)
        if status in (301, 302, 303, 307, 308):
            where = headers.get("location", "")
            if not where:
                raise Refused("bad_redirect", "The site sent me on without saying where.")
            nxt = urllib.parse.urljoin("https://%s%s" % (host, path), where)
            if not nxt.lower().startswith("https://"):
                raise Refused("bad_redirect", "The page sent me to an address that is not https, so I stopped.")
            host, path = parse(nxt)
            continue
        if status != 200:
            raise Refused("http_error", "The site answered with an error (HTTP %d)." % status)
        kind = headers.get("content-type", "").split(";")[0].strip().lower()
        if kind not in TYPES:
            raise Refused("not_a_page", "That address is not a page of text (it is %s), so I did not open it."
                          % (re.sub(r"[^a-z0-9/+.-]", "", kind)[:40] or "an unknown kind of file"))
        text = _decode(body, headers.get("content-type", ""))
        title, text = (("", _tidy(text)) if kind == "text/plain" else readable(text))
        if not text:
            raise Refused("no_text", "The page has no text I can read (it may need a browser to show anything).")
        cut = len(text) > cfg["max_chars"]
        if cut:
            text = text[:cfg["max_chars"]].rsplit(None, 1)[0]
        return {"url": "https://%s%s" % (host, path), "host": host, "title": title[:200], "text": text,
                "bytes": len(body), "cut": cut}
    raise Refused("bad_redirect", "The page sent me on too many times, so I stopped.")


def _get(host, ip, path, cfg, end, clock):
    """One GET. (status, headers with lower-case names, body bytes). The body is read only for a 200.
    A socket timeout only limits the wait for the NEXT byte, so a site that sends one byte at a time could hold ANI
    for hours. A timer closes the connection when the whole time is up, whatever the site is doing."""
    c, held, late = None, [], threading.Event()

    def stop():
        late.set()
        for s in held or [getattr(c, "sock", None)]:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except (OSError, AttributeError, ValueError):
                pass
    timer = threading.Timer(max(0.1, end - clock()), stop)
    timer.daemon = True
    try:
        c = connect(host, ip, max(0.1, end - clock()))
        timer.start()
        c.connect()
        held.append(c.sock)         # http.client lets go of it once the answer starts (Connection: close)
        c.request("GET", path, headers={"Host": host, "User-Agent": AGENT, "Accept": "text/html,text/plain;q=0.9",
                                        "Accept-Encoding": "gzip", "Connection": "close"})
        r = c.getresponse()
        headers = {k.lower(): v for k, v in r.getheaders()}
        if r.status != 200:
            return r.status, headers, b""
        try:
            declared = int(headers.get("content-length", "0"))
        except ValueError:
            declared = 0
        if declared > cfg["max_bytes"]:
            raise Refused("too_big", "The page is too big for me to open.")
        unzip = zlib.decompressobj(47) if "gzip" in headers.get("content-encoding", "").lower() or \
            "deflate" in headers.get("content-encoding", "").lower() else None
        got, size, raw = [], 0, 0
        while True:
            if clock() >= end:
                raise Refused("too_slow", "The page took too long to arrive, so I stopped.")
            piece = r.read(65536)
            if late.is_set():
                raise Refused("too_slow", "The page took too long to arrive, so I stopped.")
            if not piece:
                break
            raw += len(piece)
            if unzip is not None:
                piece = unzip.decompress(piece, cfg["max_bytes"] + 1 - size)
                if unzip.unconsumed_tail:
                    raise Refused("too_big", "The page is too big for me to open.")
            size += len(piece)
            if size > cfg["max_bytes"] or raw > cfg["max_bytes"]:
                raise Refused("too_big", "The page is too big for me to open.")
            got.append(piece)
        return 200, headers, b"".join(got)
    except Refused:
        raise
    except Exception as e:
        if late.is_set():
            raise Refused("too_slow", "The page took too long to answer, so I stopped.")
        _refuse(e, host)
    finally:
        timer.cancel()
        if c is not None:
            try:
                c.close()
            except Exception:
                pass


def _refuse(e, host):
    """The plain reason for an error while asking for a page; an error that is not one of these is raised as it is."""
    try:
        raise e
    except ssl.SSLError:
        raise Refused("no_https", "I could not open %s safely over https, so I did not open it." % host)
    except (socket.timeout, TimeoutError):
        raise Refused("too_slow", "The page took too long to answer, so I stopped.")
    except (OSError, http.client.HTTPException, zlib.error):
        raise Refused("network", "I could not reach %s just now." % host)


# --- from HTML to readable text --------------------------------------------------------------------------------------
_META = re.compile(rb"<meta[^>]{0,200}charset\s*=\s*[\"']?\s*([a-zA-Z0-9_.:-]{2,40})", re.I)


def _decode(body, content_type):
    m = re.search(r"charset\s*=\s*[\"']?([a-zA-Z0-9_.:-]{2,40})", content_type or "", re.I)
    names = [m.group(1)] if m else []
    m = _META.search(body[:4096])
    if m:
        names.append(m.group(1).decode("ascii", "replace"))
    for name in names + ["utf-8"]:
        try:
            return body.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", "replace")


def _tidy(text):
    """Control bytes out, runs of spaces to one, runs of empty lines to one."""
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f​-‏‪-‮⁠-⁤﻿]", "", text)
    lines = [" ".join(l.split()) for l in text.replace("\r", "\n").split("\n")]
    out = []
    for l in lines:
        if l or (out and out[-1]):
            out.append(l)
    return "\n".join(out).strip()


_JUNK = {"nav", "navbar", "navigation", "menu", "sidebar", "footer", "breadcrumb", "breadcrumbs", "cookie", "cookies",
         "consent", "advert", "advertisement", "ad", "ads", "promo", "share", "sharing", "social", "related",
         "comments", "newsletter", "subscribe", "popup", "modal", "toc", "noprint", "skip", "hidden", "sr",
         "visuallyhidden", "dropdown", "toolbar", "infobox", "navbox", "catlinks", "reflist", "references"}
_ROLES = {"navigation", "banner", "contentinfo", "complementary", "search", "dialog", "menu", "menubar", "toolbar"}


class _Reader(html.parser.HTMLParser):
    """Collects the words a person would read. strict: also leaves out parts whose class, id or role says they are
    a menu, a sidebar, a cookie notice and the like, and list items that are nothing but a link."""
    SKIP = {"script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "embed", "select",
            "button", "form", "nav", "footer", "aside", "dialog", "menu", "audio", "video", "map", "head", "sup"}
    BLOCK = {"p", "div", "br", "li", "ul", "ol", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6", "section",
             "article", "main", "header", "blockquote", "pre", "dd", "dt", "figcaption", "hr", "td", "th"}
    VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr"}
    MAIN = {"main", "article"}
    KEEP = {"html", "body", "main", "article"}          # never left out for their class: they wrap the whole page

    def __init__(self, strict=True):
        super().__init__(convert_charrefs=True)
        self.strict = strict
        self.skip, self.main, self.in_title, self.seen_title, self.link = [], 0, False, False, 0
        self.title, self.all, self.best = [], [], []
        self.items = []                 # open <li>: [pieces for all, pieces for best, chars in links, chars]

    def _junk(self, tag, a):
        if tag in self.KEEP:
            return False
        if (a.get("role") or "").lower() in _ROLES:
            return True
        words = re.split(r"[^a-z]+", ((a.get("class") or "") + " " + (a.get("id") or "")).lower())
        return any(w in _JUNK for w in words)

    def handle_starttag(self, tag, attrs):
        if tag == "title" and not self.seen_title and "svg" not in self.skip:
            self.in_title = self.seen_title = True
            return
        if tag in self.VOID:
            if tag in self.BLOCK and not self.skip:
                self._add("\n")
            return
        a = dict(attrs)
        hidden = "hidden" in a or a.get("aria-hidden") == "true" or \
            re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", a.get("style") or "", re.I)
        if self.skip or tag in self.SKIP or hidden or (self.strict and self._junk(tag, a)):
            self.skip.append(tag)
            return
        if tag == "a":
            self.link += 1
        if tag == "li" and self.strict:
            self.items.append([[], [], 0, 0])
        if tag in self.MAIN:
            self.main += 1
        if tag in self.BLOCK:
            self._add("\n")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
            return
        if self.skip:
            if tag in self.skip:                    # close back to the matching open tag; stray end tags are ignored
                while self.skip and self.skip.pop() != tag:
                    pass
            return
        if tag == "a" and self.link:
            self.link -= 1
        if tag == "li" and self.items:
            every, best, linked, chars = self.items.pop()
            if chars and linked * 10 < chars * 9:   # an item that is only a link is a menu entry, not reading text
                for s in every:
                    self._add(s, main=False)
                for s in best:
                    self._add(s, every=False)
        if tag in self.BLOCK:
            self._add("\n")
        if tag in self.MAIN and self.main:
            self.main -= 1

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        elif not self.skip:
            if self.items:
                n = len(data.strip())
                self.items[-1][3] += n
                self.items[-1][2] += n if self.link else 0
            self._add(data.replace("\n", " ").replace("\r", " "))

    def _add(self, s, every=True, main=True):
        if self.items:
            if every:
                self.items[-1][0].append(s)
            if main and self.main:
                self.items[-1][1].append(s)
            return
        if every:
            self.all.append(s)
        if main and self.main:
            self.best.append(s)


def _read(page, strict):
    r = _Reader(strict)
    try:
        r.feed(page)
        r.close()
    except Exception:           # broken markup: what was read up to there is still used
        pass
    whole, best = _tidy("".join(r.all)), _tidy("".join(r.best))
    text = best if len(best) >= 200 and len(best) * 5 >= len(whole) else whole
    return " ".join(_tidy("".join(r.title)).split()), text


def readable(page):
    """(title, text) of an HTML page: what a person would read, without scripts, menus, forms and notices. When the
    page marks its main part (<main>, <article>) and that part holds a fair share of the words, only that part is
    given. A page where leaving out the menu-like parts leaves almost nothing is read again without that rule."""
    title, text = _read(page, True)
    if len(text) < 200:
        loose = _read(page, False)[1]
        if len(loose) > len(text):
            text = loose
    return title, text


if __name__ == "__main__":
    import sys
    try:
        page = fetch(sys.argv[1])
    except IndexError:
        sys.exit(__doc__)
    except Refused as e:
        sys.exit("not opened (%s): %s" % (e.why, e))
    print("%s\n%s (%d bytes%s)\n\n%s" % (page["title"], page["url"], page["bytes"], ", cut" if page["cut"] else "",
                                       page["text"]))
