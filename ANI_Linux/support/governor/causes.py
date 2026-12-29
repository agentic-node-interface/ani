"""Why is this question slow? The cause checks run at the alarm (task 6e92c5f1, slice 5; GOVERNOR-DESIGN.md, "Time
limits and the 10 s watcher", "At the alarm" point 2, test cases 6 and 7).

check() runs every check that applies at the same time, each in a thread of its own, and waits at most cause_check_s
(sla.json) for all of them together. It returns the causes found, in a fixed order: model, internet, search,
hardware. Each is a short dict {"cause": name, "detail": what was seen}. A check that does not finish in time counts
as its cause: a model server that takes longer than the limit to say it is healthy is the model's fault, and so on.

    model     the model server's /health, at the same address the governor's model calls use (ANI_MODEL_URL, or the
              Unix socket ANI_MODEL_SOCKET when it is set)
    internet  only when the question needs it: the quick internet check the internet tool already uses
              (capabilities.check_internet)
    search    only when the question needs it: situation.search_ready()
    hardware  load average against the number of cores, free memory, free disk on the memory volume (memory.MEM)

Every probe can be swapped (the probes argument), so the tests need no model, no network and no Podman. Nothing here
is ever shown to the person: what they see comes from sla.stall_line(cause=...), which has a line of its own for
"internet" and "model". Not wired in yet: status.py and governor.py do not import this module (that is the
background hand-off, slices 3b and 4)."""
import os
import shutil
import threading
import time

ORDER = ("model", "internet", "search", "hardware")
LOAD_PER_CORE = 2.0             # one minute load average above this many times the cores: the computer is overloaded
MEM_FREE_SHARE = 0.05           # less than this share of memory available
DISK_FREE_SHARE = 0.02          # less than this share of the memory volume free
DISK_FREE_MIN = 100 * 2 ** 20   # or less than 100 MB free on it, whatever its size


def limit():
    import sla
    return sla.limits()["cause_check_s"]


def _model_health(timeout):
    """The model server's /health: None when it answers 2xx, else what went wrong. Same address as the governor's
    model calls (governor.MODEL and governor.MODEL_SOCKET read these two variables the same way)."""
    sock = os.environ.get("ANI_MODEL_SOCKET", "")
    try:
        if sock:
            import situation
            c = situation._UnixHTTP(sock, timeout=timeout)
            try:
                c.request("GET", "/health", headers={"Host": "ani-model"})
                code = c.getresponse().status
            finally:
                c.close()
        else:
            import urllib.request
            url = os.environ.get("ANI_MODEL_URL", "http://127.0.0.1:8080") + "/health"
            with urllib.request.urlopen(url, timeout=timeout) as r:
                code = r.status
    except Exception as e:                      # urllib's HTTPError (a 503 while loading) lands here too
        return "model server: %s" % (getattr(e, "code", None) and "HTTP %d" % e.code or type(e).__name__)
    return None if 200 <= code < 300 else "model server: HTTP %d" % code


def _internet(timeout):
    import capabilities
    ok, detail = capabilities.check_internet(quick=True)
    return None if ok else detail


def _search(timeout):
    import situation
    return None if situation.search_ready() else "search service: no answer to its health check"


def _load():
    """(one minute load average, number of cores), or None where the system does not say."""
    try:
        return os.getloadavg()[0], os.cpu_count() or 1
    except (OSError, AttributeError):
        return None


def _memory():
    """(bytes available, bytes in all) from /proc/meminfo, or None where there is no such file."""
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            info = dict(line.split(":", 1) for line in f if ":" in line)
        return int(info["MemAvailable"].split()[0]) * 1024, int(info["MemTotal"].split()[0]) * 1024
    except (OSError, KeyError, ValueError):
        return None


def _disk():
    """(bytes free, bytes in all) on the memory volume, or None when it is not there."""
    import memory
    try:
        u = shutil.disk_usage(memory.MEM)
        return u.free, u.total
    except OSError:
        return None


def hardware(load=_load, mem=_memory, disk=_disk):
    """None when the computer looks fine, else what is short, all of it in one line. A reading the system does not
    give is left out, never guessed."""
    found = []
    got = load()
    if got and got[0] > LOAD_PER_CORE * got[1]:
        found.append("load %.1f on %d cores" % got)
    got = mem()
    if got and got[1] and got[0] < MEM_FREE_SHARE * got[1]:
        found.append("memory %d MB free of %d MB" % (got[0] >> 20, got[1] >> 20))
    got = disk()
    if got and got[1] and (got[0] < DISK_FREE_SHARE * got[1] or got[0] < DISK_FREE_MIN):
        found.append("memory disk %d MB free of %d MB" % (got[0] >> 20, got[1] >> 20))
    return "; ".join(found) or None


PROBES = {"model": _model_health, "internet": _internet, "search": _search, "hardware": lambda timeout: hardware()}


def check(need_internet=False, need_search=False, probes=None, timeout=None):
    """The causes found, in ORDER. internet and search are checked only when the question needs them. Every check
    runs at once; all together wait at most `timeout` seconds (cause_check_s from sla.json by default). A probe
    returns None when all is well, else a short detail; one that raises or does not finish counts as its cause."""
    probes = dict(PROBES, **(probes or {}))
    timeout = limit() if timeout is None else timeout
    names = [n for n in ORDER if n in ("model", "hardware") or (n == "internet" and need_internet)
             or (n == "search" and need_search)]
    results = {}

    def run(name):
        try:
            results[name] = ("done", probes[name](timeout))
        except Exception as e:
            results[name] = ("done", "%s check failed: %s" % (name, type(e).__name__))

    threads = [threading.Thread(target=run, args=(n,), name="ani-cause-" + n, daemon=True) for n in names]
    deadline = time.monotonic() + timeout
    for t in threads:
        t.start()
    for t in threads:
        t.join(max(0.0, deadline - time.monotonic()))
    found = []
    for n in names:
        got = results.get(n)
        if got is None:
            found.append({"cause": n, "detail": "%s check gave no answer within %g s" % (n, timeout)})
        elif got[1]:
            found.append({"cause": n, "detail": got[1]})
    return found
