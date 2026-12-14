#!/usr/bin/env python3
"""ANI governor. Runs in the governor container of the ANI pod; the model runs in the other container and only
turns text into text. The governor owns the memory volume and its key, reads the version manifest, runs each
capability's quick-check, gates every message BEFORE the model sees it, and writes the permissions line at the
top of every model prompt. Nothing is parsed out of the model's answers: what the model writes is shown as is.

Exit codes for the launcher: 0 = closed, 42 = start again (after "start fresh").
"""
import datetime
import json
import os
import re
import sys
import time
import urllib.request

import capabilities
import gate
import memory

MODEL = os.environ.get("ANI_MODEL_URL", "http://127.0.0.1:8080")
LOG = os.environ.get("ANI_LOG", os.path.join(memory.MEM, "governor.log"))
RESTART = 42
HISTORY_CHARS = 5000

INTRO = ("I am ANI, a chatbot running on your computer. What I can do depends on what you allow me to do. "
         "Right now I can chat with you here.")

SYS = (
    'The line above in square brackets lists what you are allowed to do right now; never mention that line. Never claim that you can do '
    'something that line shows as off, and never claim you can see files, use the internet for the person, or act '
    'on their computer. Your name is ANI. You are a chatbot running on this computer. Answer the question that '
    'was asked. Keep every answer short: one to three sentences, in plain words. Do not use lists, bullet points, '
    'headings or bold text unless the person asks for them. Give a longer answer only when the person asks for '
    'more detail. Stop as soon as the answer is complete. Do not introduce yourself unless asked. If asked who or '
    'what you are, say: "' + INTRO + '" If asked what ANI stands for, say: "Agentic Node Interface." Only if the '
    'person asks what you are built on, say: "I am ANI, built on the Gemma model from Google." Otherwise never '
    'mention Gemma or Google. You keep a memory of your chats with this person, encrypted on this computer.'
)


def log(msg):
    """Governor log: version, capability results, gate decisions. Never what the person typed."""
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), msg))
    except OSError:
        pass


# --- the model, over HTTP inside the pod --------------------------------------------------------------------------
def wait_for_model(tries=1200):
    for _ in range(tries):
        try:
            if urllib.request.urlopen(MODEL + "/health", timeout=2).status == 200:
                return True
        except OSError:
            time.sleep(0.5)
    return False


def post(body):
    req = urllib.request.Request(MODEL + "/v1/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=600)


def ask(messages, show=True, limit=350, one_line_only=False):
    """Streams the model's answer to the screen. Returns it. Same as 53a122f."""
    want = {"messages": messages, "stream": True, "temperature": 0.7, "max_tokens": limit, "cache_prompt": True}
    if one_line_only:
        want["stop"] = ["\n", ". ", "! ", "? "]
    said, held = [], ""
    with post(want) as r:
        for raw in r:
            if not raw.startswith(b"data: ") or raw.strip() == b"data: [DONE]":
                continue
            try:
                piece = json.loads(raw[6:])["choices"][0]["delta"].get("content")
            except (ValueError, KeyError, IndexError):
                continue
            if piece:
                piece = held + piece
                text = piece.rstrip()
                held = piece[len(text):]
                if not said:
                    text = text.lstrip()
                if text:
                    said.append(text)
                    if show:
                        sys.stdout.write(text)
                        sys.stdout.flush()
    return "".join(said).strip()


def model_intent(text):
    """The short constrained pass for an unclear request: the model may only answer one of gate.INTENTS."""
    grammar = "root ::= " + " | ".join('"%s"' % i for i in gate.INTENTS)
    body = {"messages": [
        {"role": "system", "content": "Classify what the person wants done. Answer with one word. chat = an answer "
         "in words only. internet = needs information from the internet or a website. files = needs to read or "
         "write files on their computer. computer = needs to run or change something on their computer. speech = "
         "wants a spoken answer."},
        {"role": "user", "content": text}],
        "temperature": 0, "max_tokens": 4, "grammar": grammar, "stream": False}
    try:
        with post(body) as r:
            word = json.loads(r.read())["choices"][0]["message"]["content"].strip().lower()
    except (OSError, ValueError, KeyError, IndexError):
        return "chat"
    return word if word in gate.INTENTS else "chat"


# --- the chat -----------------------------------------------------------------------------------------------------
def trimmed(history):
    kept, size = [], 0
    for m in reversed(history):
        size += len(m["content"])
        if kept and size > HISTORY_CHARS:
            break
        kept.append(m)
    kept.reverse()
    while kept and kept[0]["role"] != "user":
        kept.pop(0)
    return kept


def plain(text):
    return re.sub(r"[^\w ]+", "", text.lower()).strip()


class Governor:
    def __init__(self, manifest=None, caps=None):
        self.manifest = manifest or capabilities.load_manifest()
        log("start version=%s" % self.manifest.get("version"))          # logged only, never shown
        self.caps = caps if caps is not None else capabilities.live(self.manifest)
        for n, (on, why) in self.caps.items():
            log("capability %s=%s (%s)" % (n, "on" if on else "off", why))
        self.formats = tuple(self.manifest.get("formats", ["typed"]))
        self.mem = memory.Memory()

    def system(self, lang):
        reply_in = "The person writes in %s. Answer only in %s." % ((gate.LANG_NAMES[lang],) * 2)
        return {"role": "system", "content": capabilities.permissions_line(self.caps) + "\n" + SYS + " " +
                reply_in + self.mem.for_model()}

    def gate(self, line, say=print, classify_unclear=model_intent):
        """(fixed reply or None, language). Runs before the model answers."""
        lang = gate.language(line)
        intent = gate.classify(line)
        if intent == "unclear":
            say("\n" + gate.fixed("unsure", lang))
            intent = classify_unclear(line)
            if intent != "chat":   # the check: re-run the quick-check for what is needed, live
                self.caps = capabilities.live(self.manifest) if intent in capabilities.VERIFY else self.caps
        reply = gate.decide(intent, self.caps, lang, self.formats, line)
        log("gate intent=%s lang=%s -> %s" % (intent, lang, "fixed" if reply else "model"))
        return reply, lang


def heading(first):
    print("\n  ANI - Agentic Node Interface\n")
    if first:
        print("  ANI is a chatbot running on your computer. What it can do depends on what you allow it to do.")
        print("  It remembers your chats, kept encrypted on this computer.")
        print("  Type a question and press Enter. Type /exit to quit.\n")
    print("  Starting, one moment...", flush=True)


def show_memory(mem, arg):
    if mem.state == "locked":
        print("\n" + memory.LOCKED)
        return
    if arg:
        if arg not in mem.day_names():
            print("\nI have no chat saved for %s. Type /memory to see the days I have." % arg)
            return
        lines = mem.read_day(arg)
        print("\nOur chat saved under %s (times are your local time):" % arg)
        for l in lines:
            ts, who, text = memory.parse(l)
            print("  %s  %s: %s" % (memory.local(ts), "You" if who == "YOU" else "ANI", text))
        mem.asked.append((arg, lines))
        return
    print("\nWhat I remember about you:")
    if not mem.facts:
        print("  Nothing yet.")
    for l in mem.facts:
        ts, kind, text = memory.parse(l)
        print("  %s (learned %s)" % ("Your name is " + text if kind == "name" else text, memory.local(ts, "%d %b %Y")))
    days = mem.day_names()
    print("Days we chatted: %s" % (", ".join(days) if days else "none yet"))
    print("Type /memory and a day, such as /memory %s, to see it." % (days[-1] if days else memory.stamp()[:10]))


def chat(gov):
    mem, history = gov.mem, []
    if mem.state == "first" and mem.on and not mem.can_save:
        print("\nNote: ANI's memory could not be set up, so this chat will not be remembered.")
    elif mem.state == "locked":
        print("\n" + memory.LOCKED)
        print("This chat will not be remembered. If you want me to begin a new memory, type: start fresh")
    elif mem.state == "known":
        name = mem.name()
        print("\nHi %s, good to see you again." % name if name else "\nHi, good to see you again.")
    while True:
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        p = plain(line)
        if p in ("exit", "quit") and line.startswith("/"):
            return 0
        if p.startswith("memory") and line.startswith("/"):
            try:
                show_memory(mem, line[7:].strip())
            except OSError:
                print("\nI could not open that part of my memory.")
            continue
        if mem.state == "locked" and p == "start fresh":
            print("\nI will begin a new memory. The memories I can't open are kept, set aside, not deleted.")
            try:
                sure = input("Type yes to start fresh, or anything else to leave things as they are: ")
            except (EOFError, KeyboardInterrupt):
                return 0
            if plain(sure) == "yes":
                mem.set_aside()
                print("\nStarting again with a new memory...")
                return RESTART
            print("\nNothing was changed.")
            continue
        reply, lang = gov.gate(line)
        if reply is None and lang == "en" and p in ("who are you", "what are you"):
            reply = INTRO
        if reply is not None:
            answer = reply
            print("\n" + answer)
        else:
            print()
            try:
                answer = ask([gov.system(lang)] + trimmed(history + [{"role": "user", "content": line}]))
            except KeyboardInterrupt:
                print()
                continue
            except OSError:
                print("ANI's chat engine stopped. Close this window and start ANI again.")
                return 1
            print()
        history += [{"role": "user", "content": line}, {"role": "assistant", "content": answer}]
        try:
            mem.save_turn(line, answer)
        except OSError:
            mem.can_save = False
            print("\nNote: I could not save this to my memory, so the rest of this chat will not be remembered.")


def main():
    gov = Governor()
    heading(gov.mem.state == "first")
    if not wait_for_model():
        print("\nANI could not reach its chat engine. Close this window and start ANI again.")
        return 1
    return chat(gov)


if __name__ == "__main__":
    sys.exit(main())
