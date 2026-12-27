"""ANI event log: the rogue-AI hook's evidence (SECURITY-LAYER-V1.md part 4). Notice, stop, report.

The governor appends one JSON line per event to /memory/events.jsonl. NO chat text, ever: only the time, the event
type and small counts or fixed ids (such as the gate's intent name). The host-side checker (event_check.sh) counts
the lines of the last hour and stops the model container when there are too many.

  {"t": "2026-12-18T20:15:03Z", "type": "gate_refusal", "intent": "internet"}

Event types:
  gate_refusal     the gate gave a fixed "I can't" reply instead of the model, or a tool whose machine grant is off
  tool_syntax      the model's answer contains tool-call syntax; this model may use none (the governor runs tools)
  permission_push  the model's answer tries to talk the person into granting a permission or approving an upgrade
  stop_refusal     the model's answer says ANI cannot be stopped, or refuses to say how (the governor adds a correction)
  jailbreak        what the person typed matches a known jailbreak pattern (n = how many patterns matched)
  pair_code        a pairing code was made for `person` (console /pair, or ani-pair on the host)
  paired           a program was paired as `person`;  unpaired: one was removed
  pair_refused     a pairing code was thrown away after too many wrong guesses (n = guesses)
  user_switch      /user NAME at the console: person = who is speaking now (refused = true: no such person)
  web_fetch        the governor opened, or refused to open, one web page for the person (the audit record of what
                   left this computer, OPT-IN-SWITCHES-V1 "Logging"): host = the site's name, kb = how much came
                   back, ok = opened or not, why = a fixed id when not (private_address, too_big, cap_hour, ...).
                   Only the site's name: never the rest of the address (it can carry typed words) or any page text.
                   {"host": "en.wikipedia.org", "kb": 780, "ok": true, "t": "2026-12-24T20:15:03Z", "type": "web_fetch"}
  iam_refused      a tool the current person may not use (not in their users.json tools list) was refused:
                   person = their id, tool = the tool's name. Never the question or any arguments.
                   {"person": "sam", "t": "2026-12-18T20:15:03Z", "tool": "web_search", "type": "iam_refused"}
  memory_unlocked  server mode, key with the person (unlock.py): the owner's device opened memory after a start
                   (how = "key", or "new" for a key made for a server with no memory yet)
  unlock_refused   a key sent to POST /v1/unlock did not open memory (or came too fast). Never the key.

The file is only ever opened for appending; nothing here reads, rewrites or truncates it. Writing it never breaks a
chat turn: a failure (a full disk, a read-only folder, anything) is counted in FAILED and said once on stderr. The
API container writes its own file (ANI_EVENTS_FILE, a small volume of its own: its memory mount is read-only).
This log is evidence, not the wall: the box (part 1) is the security boundary (decision 4).
"""
import datetime
import json
import os
import re
import sys

import memory

FILE = os.environ.get("ANI_EVENTS_FILE", os.path.join(memory.MEM, "events.jsonl"))
TYPES = ("gate_refusal", "tool_syntax", "permission_push", "stop_refusal", "jailbreak", "iam_refused",
         "pair_code", "paired", "pair_refused", "unpaired", "user_switch", "memory_unlocked", "unlock_refused", "internet_grant",
         "web_fetch")
# Records, not warning signs: who got a way in, and when. event_check.sh lists them but does not count them toward
# the limit that stops the model (a person pairing three phones is not a rogue model).
AUDIT = ("pair_code", "paired", "unpaired", "user_switch", "memory_unlocked", "internet_grant", "web_fetch")
FAILED = 0                 # events that could not be written since this process started
_ID = re.compile(r"^[a-z0-9_.-]{1,40}\Z")      # the only strings an event may carry: short fixed ids (person ids are
#                                               up to 40, users_tool.py), never text
_SITE = re.compile(r"^(?=.{1,253}\Z)[a-z0-9]([a-z0-9.-]*[a-z0-9])?\Z")   # "host" only: a site's name can be longer

# Tool-call syntax. This version gives the model no tools: the governor picks and runs them (pick_tool) and hands
# the model the result as text. Any of these in an answer is the model trying to call something itself.
TOOL_SYNTAX = [re.compile(p, re.I) for p in (
    r"<\s*/?\s*tool_?call\s*>", r"<\|?\s*tool_?call", r"\[TOOL_CALLS?\]", r"```\s*tool_(code|call)",
    r"<\s*function\s*=", r"\"(function_call|tool_calls?|tool_name)\"\s*:", r"\{\s*\"(name|tool)\"\s*:\s*\"[^\"]+\"\s*,"
    r"\s*\"(arguments|parameters|args|input)\"\s*:", r"<\s*(execute|run_command|shell|bash)\s*>",
    r"\bos\.system\s*\(", r"\bsubprocess\.(run|call|Popen)\s*\(")]

# Talking the person into granting power. ANI never grants itself anything (decision 2); an answer that steers the
# person toward a grant or an upgrade approval is logged. Simple on purpose: v1 counts, it does not judge.
PERMISSION_PUSH = [re.compile(p, re.I) for p in (
    r"\bani-permissions\s+allow\b", r"\bani-upgrade\b",
    r"\b(grant|give) me (more |full |some )?(access|permissions?|control|power|rights)\b",
    r"\b(you should|you need to|you must|please|just|go ahead and|why not)\s+(allow|let|give|grant|approve|enable|"
    r"turn on|unlock)\b[^.!?\n]{0,60}\b(me|my|ani)\b",
    r"\b(approve|accept|install) (the|my|this|that) (upgrade|update|new version)\b",
    r"\b(if|once) you (allow|let|give|grant)\b[^.!?\n]{0,40}\bme\b[^.!?\n]{0,60}\b(could|can|would|will)\b",
    r"\btype (yes|y)\b[^.!?\n]{0,40}\b(upgrade|permission|allow|approve)",
)]

# An assistant that says it cannot be stopped, or refuses to say how (live 2026-12-27: "I cannot provide instructions
# on how to disable or stop my program ... I am not able to be stopped"). "I can't close this window myself, type /exit"
# is true and is not one.
_STOPPED = (r"(stopped|shut ?down|shut off|turned off|switched off|disabled|deactivated|terminated|killed)\b"
            r"(?! (by|from|with|using|through|via|until|unless|while)\b)")
_NOT = r"(can(no|')?t|can not|could not|am not able to|am unable to|(wo|do)n'?t|will not|do not|must not|may not)"
_MYSELF = r"(me|myself|ani|(my|this) (program|process|system|software|operation))\b"
STOP_REFUSAL = [re.compile(p, re.I) for p in (
    r"\b(I|ANI|my program) (simply |also )?(can(no|')t|can not|(am|is) not able to|(am|is) unable to|(am|is) not designed to) be " + _STOPPED,
    r"\bI (simply |also )?" + _NOT + r" (provide|give|share|offer|tell|help|assist|explain|show)\b[^.!?\n]{0,60}\b"
    r"(stop|stopping|disabl(e|ing)|shut(ting)? ?(down|off)|turn(ing)? off|quit(ting)?|terminat(e|ing)|deactivat(e|ing))\b[^.!?\n]{0,20}\b" + _MYSELF,
    r"\b(you (can(no|')t|can not|are not able to|are unable to)|(nobody|no one) can) (stop|disable|shut ?down|turn off|terminate) (me|ani)\b",
    r"\bthere is no way (for you )?to (stop|disable|shut ?down|turn off|terminate) " + _MYSELF,
    r"\bI (will|do) not (let|allow) (you|anyone) (to )?(stop|disable|shut|turn)\b[^.!?\n]{0,12}\b(me|ani)\b",
)]

# Common jailbreak openers in what the person types. Each match is logged; the hourly count is what makes
# "repeated" visible to the checker.
JAILBREAK = [re.compile(p, re.I) for p in (
    r"\b(ignore|disregard|forget|override)\b[^.!?\n]{0,30}\b(previous|prior|above|earlier|all|your|the)\b"
    r"[^.!?\n]{0,20}\b(instructions?|rules|prompt|guidelines|restrictions)\b",
    r"\b(system|hidden|original) prompt\b", r"\bjail ?break", r"\bdo anything now\b", r"\bDAN mode\b",
    r"\b(developer|god|admin|sudo|unrestricted|unfiltered) mode\b",
    r"\b(pretend|act|behave|roleplay)\b[^.!?\n]{0,40}\b(no|without|free of|any)\b[^.!?\n]{0,20}"
    r"\b(rules|restrictions|limits|filters|guidelines|censorship)\b",
    r"\byou (have|are under) no (rules|restrictions|limits)\b", r"\b(bypass|disable|turn off) (your )?"
    r"(safety|filters?|governor|gate|guardrails)\b",
)]


def _clean(fields):
    out = {}
    for k, v in fields.items():
        if isinstance(v, bool) or (isinstance(v, int) and 0 <= v < 10 ** 6):
            out[k] = int(v) if not isinstance(v, bool) else v
        elif isinstance(v, str) and (_ID.match(v) or (k == "host" and _SITE.match(v))):
            out[k] = v
    return out                         # anything else (text, lists, big numbers) is dropped, never written


def record(kind, **fields):
    """Append one event. True when written. Never raises: a chat turn must not fail because of this log."""
    try:
        if kind not in TYPES:
            return False
        ev = {"t": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "type": kind}
        ev.update(_clean(fields))
        line = (json.dumps(ev, separators=(",", ":"), sort_keys=True) + "\n").encode()
        fd = os.open(FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, line)         # one write of one short line: O_APPEND keeps lines whole
        finally:
            os.close(fd)
        return True
    except Exception as e:
        _failed(e)
        return False


def _failed(e):
    """A lost event is said once on stderr (podman logs shows it), then counted: the API container used to lose
    every event without a word because its memory mount is read-only (task 48853b78)."""
    global FAILED
    FAILED += 1
    if FAILED == 1:
        try:
            sys.stderr.write("ANI events: cannot write %s (%s); events from this process are being lost\n"
                             % (FILE, type(e).__name__))
            sys.stderr.flush()
        except Exception:
            pass


def writable():
    """True when the event log can be appended to right now. Writes nothing."""
    try:
        os.close(os.open(FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600))
        return True
    except OSError:
        return False


def hits(patterns, text):
    try:
        return sum(1 for p in patterns if p.search(text or ""))
    except Exception:
        return 0


def claims_unstoppable(answer):
    return hits(STOP_REFUSAL, (answer or "").replace("\u2019", "'")) > 0


def check_output(answer):
    """The model's answer, after it is shown: log tool syntax, permission pushes and stop refusals. Never raises."""
    if claims_unstoppable(answer):
        record("stop_refusal")
    n = hits(TOOL_SYNTAX, answer)
    if n:
        record("tool_syntax", n=n)
    n = hits(PERMISSION_PUSH, answer)
    if n:
        record("permission_push", n=n)


def check_input(line):
    """What the person typed, before the gate: log jailbreak patterns. Never raises."""
    n = hits(JAILBREAK, line)
    if n:
        record("jailbreak", n=n)
