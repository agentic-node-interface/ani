"""ANI memory, owned by the governor. Moved from ani_chat.py (build 53a122f) with one change: the full wipe
("forget everything") is gone. The pod never erases all memory (Phil, 2026-12-13); to delete it, the person runs
`ani-memory delete` on the host (memory.sh: stops ANI, removes the memory volume and its key), or uninstalls ANI.

  /memory/facts.age             what ANI knows about the person, one line per fact
  /memory/2026-12-13.log.age    one file per day (UTC), one line per thing said, oldest first

Those two are the owner's, at the volume root, so memory saved before people had folders stays where it is. Every
other person has the same two kinds of file in a folder of their own, /memory/users/<id>/ (V1-MEMORY-IAM-PLAN
2026-12-18, item 2). Memory(folder) reads and writes only its own folder; one person never sees another's memory.

Each file is encrypted with age using ANI's own key (a Podman secret). Readable text exists only in memory.
"""
import contextlib
import datetime
import glob
import json
import os
import re
import subprocess

import safetext

try:
    import fcntl
except ImportError:         # not on Windows; the governor runs in a Linux container
    fcntl = None

MEM = os.environ.get("ANI_MEMORY_DIR", "/memory")
KEY = os.environ.get("ANI_KEY_FILE", "/run/secrets/ani-memory-key")
AGE = os.environ.get("ANI_AGE", "/usr/bin/age")

MAX_FACTS = 30          # facts kept
RECENT_ENTRIES = 12     # lines of the most recent day given to the model
# Start-up memory digest (Phil, DECISIONS 2026-12-27 00:41, task 38aa2e8f): "check the previous 24 hours of memories,
# distill them into a short context, inject it into the model's context". The last 24 hours of chat, frozen at start,
# go to the model as the person's own lines (what they told ANI, deduplicated) plus the last few lines said. Capped,
# because the model is small and the whole system text is re-read at every start.
DIGEST_HOURS = 24
DIGEST_TAIL = 6         # the last lines said (person and ANI) given as they were
DIGEST_LINES = 16       # the person's own earlier lines in the window, most recent kept
DIGEST_LINE_CHARS = 160
DIGEST_CHARS = 1600     # all the person's lines together
ONE_PER_KIND = ("place", "age")    # a new one replaces the old one
# A person's names are a list (Phil 2026-12-28 23:14, task ca36d2f2): "My last name is Bell" after "my name is Phil"
# ADDS Bell, it never replaces Phil. No fixed length and no first/last assumption (many given names, two surnames):
# Phil, Phillip, Phil Bell and Mr. Bell are all him. Each name is a "name" fact line, oldest first; the same name
# again is not doubled; at most MAX_NAMES, the oldest going first. "That's not my name" takes away the name it
# names ("Bob is not my name", "my name is not Bob"), or, naming none, the name learned last.
MAX_NAMES = 12
NOT_NAME = "not-name"   # find_facts: the person said this name (or, "", the last one learned) is not theirs
SELF_RE = re.compile(r"(?<![^\W_])(?:i|i'm|i've|i'd|i'll|im|my|mine|myself)(?![^\W_])", re.I)
ENTRY_CHARS = 220       # each of those lines is cut to this length
NO_NAME = ("You do not know their name yet. If they ask, say they have not told you yet and that you will remember it if "
           "they tell you. Never say you are unable to store information about them.")
# A miss is the worse error (the model then says it cannot store information); a false catch adds one line for one
# turn. Probed on 28 should-catch and 16 plain lines (gonk review 6fc1b06f). "my <word> name(s)" counts only with a
# name word (real, full, first...) or on a question, so "my kids names are hard" is not a catch (gonk review ba867d98).
_ASKS = r"(?:\?|^\W*(?:what|what's|whats|who|how|which|do|did|does|can|could|will|would|tell|say|remind)\b)"
# A line about an earlier chat: the end of that chat is given to the model even in the middle of this one (for_model).
EARLIER_ASKED = re.compile(r"\b(?:earlier|before|last time|yesterday|last night|this morning|the other day|previous(?:ly)?|"
                           r"again|(?:left|leave) off|pick up where|where were we|remember (?:what|when|that|how)|i (?:told|said to|asked) you|"
                           r"we (?:talked|spoke|chatted|discussed)|you (?:said|told|mentioned|asked)|"
                           r"(?:did|have) (?:we|i|you) (?:talk|speak|chat|discuss|say|tell|ask|mention)\w*)\b", re.I)

ASKS_ABOUT_ME = re.compile(r"\bmy (?:(?:real|full|first|last|middle|given|family|legal|actual|proper|own|user|screen|pet) )?"
                           r"names?\b(?! for\b)|^(?=.*" + _ASKS + r").*\bmy \w+ names?\b(?! for\b)|\bwho(?:'m| am(?! i supposed\b)| is this| i am)\b|"
                           r"\bcall(?:ed)? me\b|\bi(?:'m| am) called\b(?! to\b)|\bam i called\b|"
                           r"\bwhat (?:did|have) i (?:tell|told|say|said)\b|\bhave we (?:met|talked|spoken|chatted)\b|"
                           r"\b(?:a|your) memory\b|\bmy (?:data|info|information|details|chats?)\b.{0,20}\b(?:stored|saved|kept)\b|"
                           r"\bstranger to you\b|\bwho(?:'s| is) talking to you\b|\bwho are you talking to\b|"
                           r"\bremember me\b|\b(?:know|about) me\b|"
                           r"\byou\b.{0,20}\b(?:know|recogni[sz]e|remember|forget|forgot|store|save|keep)\b.{0,25}\b(?:me|my|i|our|us)\b|"
                           r"\b(?:do|can|will|did|could) you (?:\w+ )?(?:remember|store|save|forget)\b", re.I)

# Wake-up rule (Phil, DECISIONS 2026-12-23 18:57, task f836944a): capture first, attribute after. What ANI hears
# before it knows who spoke is saved AT ONCE under this tag, in /memory/unresolved/ (no person's folder), and moved
# into the right person's memory by Memory.attach once the speaker is known. Phil's own term for the tag.
UNRESOLVED = "speaker unresolved"
UNRESOLVED_DIR = "unresolved"
# The same store is how the API hands a paired person's turns to the one writer (task 91321124): the API cannot
# write a person's memory (mounted read-only there), so it saves the turn here, tagged with WHO asked, and the chat
# window or the start-up pass moves it into that person's day file. The tag names the person's id and their record's
# `created` stamp, so a later person added under the same id never gets the first person's lines.
PERSON = "person "          # "person <id>" or "person <id> <created>": what that person asked
ANI_TO = "ANI to "          # "ANI to <id>" or "ANI to <id> <created>": ANI's answer to it


def tag(uid, created=""):
    """The part of a store line's speaker field that names one person: "<id>" or "<id> <created>"."""
    if not USER_ID_RE.fullmatch(uid or "") or not re.fullmatch(r"[0-9A-Za-z:.+-]*", created or ""):
        raise ValueError("bad person tag")
    return uid + (" " + created if created else "")


def is_ani(who):
    return who == "ANI" or who.startswith(ANI_TO)


def owner_of(who):
    """The person tag of a store line's speaker field, or None for a line that names no one."""
    for lead in (PERSON, ANI_TO):
        if who.startswith(lead):
            return who[len(lead):]
    return None

LOCKED = "I have memories from before, but I can't open them right now: the key that opens them is not here or does not fit. I can still chat, and I won't touch them."


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def stamp(t=None):
    return (t or now_utc()).strftime("%Y-%m-%dT%H:%M:%SZ")


def local(ts, fmt="%d %b %Y %H:%M"):
    """A stored UTC time, shown in the person's local time."""
    try:
        return datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc).astimezone().strftime(fmt)
    except ValueError:
        return ts


def one_line(text):
    return " ".join(text.split())


def entry(speaker, text, t=None):
    return "%s | %s | %s" % (stamp(t), speaker, one_line(text))


def parse(line):
    parts = line.split(" | ", 2)
    return parts if len(parts) == 3 else None


# --- how memory is shown: the chat's /memory and the host's ani-memory show and export use the same words ----------
def fact_phrase(kind, text):
    """A fact in the person's own terms: "Your name is Sam", "You live in Thorold, ON", "You are 56 years old"."""
    return {"name": "Your name is %s", "place": "You live in %s", "age": "You are %s years old",
            "asked-place": "You asked about %s", "likely-place": "You asked more than once about %s (you have not "
            "said you live there)"}.get(kind, "%s") % text


def fact_text(line):
    """One fact as /memory shows it: "Your name is Sam (learned 13 Dec 2026)"."""
    ts, kind, text = parse(line)
    text = safetext.clean(text)
    return "%s (learned %s)" % (fact_phrase(kind, text), local(ts, "%d %b %Y"))


def chat_text(line):
    """One line of a day's chat as /memory DAY shows it, in local time: "13 Dec 2026 10:00  You: hello"."""
    ts, who, text = parse(line)
    text = safetext.clean(text)
    return "%s  %s: %s" % (local(ts), {"YOU": "You", UNRESOLVED: "Someone (speaker unresolved)"}.get(who, "ANI"), text)


# --- encryption: age does all of it ----------------------------------------------------------------------------
def encrypt_to(path, text):
    """Encrypt text to path, owner-only (0600) like users.json: the file exists at 0600 before age writes into it,
    so no reader ever sees it wider, whatever the umask."""
    tmp = path + ".tmp"
    try:
        os.remove(tmp)                                     # a stale tmp could carry a wider mode or be a link
    except FileNotFoundError:
        pass
    os.close(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600))
    done = subprocess.run([AGE, "-e", "-i", KEY, "-o", tmp], input=text.encode(), capture_output=True)
    if done.returncode != 0:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise OSError("could not encrypt")
    os.chmod(tmp, 0o600)                                   # in case the writer replaced the file
    durable_replace(tmp, path)


def durable_replace(tmp, path):
    """tmp becomes path, crash-safe (task b580251c: a crash must not cost the turns already said): the new file's
    bytes reach the disk before the rename, and the rename itself is on disk before this returns. A reader sees the
    old file or the new one, never half of one."""
    fd = os.open(tmp, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, path)
    try:
        fd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
    except OSError:                                        # Windows cannot open a folder; the rename stands anyway
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def decrypt(path):
    done = subprocess.run([AGE, "-d", "-i", KEY, path], capture_output=True)
    if done.returncode != 0:
        raise OSError("could not decrypt")
    return done.stdout.decode("utf-8", "replace")


# --- memory ----------------------------------------------------------------------------------------------------
LIKE_RE = re.compile(r"\bi (?:really |also |do not |don't |don\u2019t |dont )?"
                     r"(?:like|love|prefer|enjoy|hate|dislike)\b[^.!?\n]{2,80}", re.I)
KEEP_RE = re.compile(r"\bremember(?: that|:)\s+([^\n]{3,120})", re.I)
# A liking is saved only when the person states it outright (task 9da6060f). "I don't think I like cold weather" was
# saved as "I like cold weather", and so were "it's not that I like ...", "nobody thinks I like ..." and "my wife says
# I like ...". The rule (gonk's review): the liking must open its clause. After the last "but" or ";" of the sentence
# only short openers may stand before it ("honestly", "well", "no,"). Words before an "and" or a comma are let through
# when they carry none of the turning or reporting words below ("my sister is Ann and I like jazz").
LIKE_OPENERS = frozenset("no yes yeah yep nope well oh ok okay and also honestly actually so now personally really "
                         "frankly still plus anyway look listen hey hi hello lol".split())
LIKE_CLAUSE_RE = re.compile(r";|\bbut\b", re.I)
LIKE_JOIN_RE = re.compile(r",|\band\b", re.I)
LIKE_LEAD_NO_RE = re.compile(r"n't\b|\b(?:not|never|nobody|no one|none|hardly|barely|dont|cant|wouldnt|isnt|think|"
                             r"thinks|thought|say|says|said|saying|tell|tells|told|believe|believes|guess|suppose|"
                             r"doubt|wonder|claim|claims|assume|assumes|pretend|wish|false|untrue|if|whether|unless|"
                             r"used to|ask|asks|asked)\b", re.I)
# "I hate it": what "it" was is not in the line, so the saved fact would mean nothing later.
LIKE_BARE_RE = re.compile(r"(?:it|that|this|them|those|these|him|her|you)\W*", re.I)
LIKE_VERB_RE = re.compile(r"\b(?:like|love|prefer|enjoy|hate|dislike)\b\s*", re.I)


def find_like(text):
    """The first liking or dislike the person states outright in `text`, or "". Skipped: one asked as a question,
    one that does not open its clause (turned round or reported by the words before it), and one about a bare "it"."""
    text = text.replace("\u2019", "'")
    for m in LIKE_RE.finditer(text):
        if text[m.end():m.end() + 1] == "?":
            continue
        clause = LIKE_CLAUSE_RE.split(re.split(r"[.!?\n]", text[:m.start()])[-1])[-1]
        parts = LIKE_JOIN_RE.split(clause)
        before, opener = " ".join(parts[:-1]), parts[-1]
        if LIKE_LEAD_NO_RE.search(before) or not set(re.findall(r"[^\W\d_]+", opener.lower())) <= LIKE_OPENERS:
            continue
        said = m.group(0)
        if LIKE_BARE_RE.fullmatch(said[LIKE_VERB_RE.search(said).end():].strip()):
            continue
        return said
    return ""
# Where the person lives and how old they are (task 38aa2e8f: "Did you know I live in Thorold, ON ?" was lost at the
# next start). Only the person's own first-person statement, even inside a question ("did you know I live in X?"),
# never a question about it ("where do I live?", "do I live in X?"). A place starts with a capital letter, so
# "I live in fear" is not a place; it may carry a region after a comma ("Thorold, ON").
PLACE_RE = re.compile(r"\b(?i:(?:i (?:live|am living|'m living|reside)|i'm based|i am based|my home is|i moved)"
                      r" (?:in|to|near)) ((?:[A-Z][\w'.-]*)(?: [A-Z][\w'.-]*){0,3}(?:, ?[A-Z][\w.]*(?: [A-Z][\w.]*)?)?)")
AGE_RE = re.compile(r"\b(?:i(?:'m| am) (\d{1,3}) (?:years? old|yrs? old|years of age)|my age is (\d{1,3})\b)", re.I)
# A place the person asked about without saying they live there (task 23e86a55: "Read the weather.com web page for
# Thorold, Ontario", then "Where do I live?" after a restart got "I do not have access to your location"). Read only
# from the person's own typed line, written "City, Region" after in/for/near, where the region is a Canadian province
# or territory, a US state, or one of a few countries (name or post code; OK, HI, ME and IN are left out as codes:
# "in Paris, OK?"). Kept as "asked-place"; asked about again, it becomes the one "likely-place". Never a "place":
# only "I live in ..." or a yes to ANI's own question makes it that.
REGIONS = ("Ontario|Quebec|Qu\u00e9bec|British Columbia|Alberta|Manitoba|Saskatchewan|Nova Scotia|New Brunswick|"
           "Newfoundland and Labrador|Newfoundland|Prince Edward Island|Yukon|Northwest Territories|Nunavut|"
           "Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|"
           "Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|"
           "Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|"
           "North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|"
           "Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming|"
           "Canada|USA|United States|England|Scotland|Wales|Ireland|Northern Ireland|UK|United Kingdom|Australia|"
           "New Zealand|France|Germany|Spain|Italy|Mexico|India|Japan|"
           "ON|QC|BC|AB|MB|SK|NS|NB|NL|PE|PEI|YT|NT|NU|"
           "AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|ID|IL|IA|KS|KY|LA|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OR|PA|"
           "RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY")
_CITY = r"((?:[A-Z][\w'.-]*)(?: [A-Z][\w'.-]*){0,2}), ?(%s)(?![\w-])" % REGIONS
ASKED_PLACE_RE = re.compile(r"\b(?i:in|for|near|around|at|of) " + _CITY)
CITY_REGION_RE = re.compile(_CITY)             # "Thorold, Ontario" anywhere in a text (the governor's forecast check)
_CITY_LEAD = re.compile(r"^(?:(?:In|For|Near|Around|At|Of|The|And|But|Today|Tonight|Tomorrow|Currently|Now) )+")
ASKED_KINDS = ("asked-place", "likely-place")
MAX_ASKED = 5           # single asks kept, most recent


def city_of(place):
    """"Thorold" from "Thorold, Ontario"."""
    return place.split(",")[0].strip()


def places_in(text):
    """Every "City, Region" written in a text, as (city, region), sentence-opening words cut off the city."""
    out = []
    for m in CITY_REGION_RE.finditer(text.replace("\u2019", "'")):
        city = _CITY_LEAD.sub("", m.group(1))
        if city:
            out.append((city, m.group(2)))
    return out


ASKED_BEFORE_RE = re.compile(r"\b(?:do|does|did|don't|didn't|can|could|should|would|will|where|am)\s+$", re.I)
# What the person said they want or need, in their own first-person words (task 7c7690b7: "What do I desire?" was
# answered by the model, which named the questions the person had asked, not "I need a girlfriend"). Never a question
# ("do I need a visa?"), never an order to ANI ("I want you to..."), never "I want to know/ask/see".
WANT_RE = re.compile(r"(?<![^\W_])i(?: (?:really |just |still |also )?(?:need|want|desire|wish for|would like|"
                     r"would love|am looking for)|'d (?:really )?(?:like|love)|'m looking for)"
                     r"(?! (?:you|to (?:know|ask|see|check|hear|find out))(?![^\W_]))\s+[^.!?\n]{2,80}", re.I)
MAX_WANTS = 3


def wants_in(text):
    """The person's own "I need/want ..." statements in one typed line, as they wrote them."""
    text = one_line(text.replace("\u2019", "'"))
    return [m.group(0).strip() for m in WANT_RE.finditer(text) if not ASKED_BEFORE_RE.search(text[:m.start()])]


# --- names -----------------------------------------------------------------------------------------------------
# Rule-based, one table per language (the 14 in manifest.json). "strong" phrases always introduce a name. "weak"
# ones ("I'm", "soy", "ich bin") often do not ("I'm tired"), so after them the name must start with a capital letter
# and must not be a common word. Languages without capital letters have no weak phrases.
NAME_PHRASES = {
    "en": ("my name is now|my name is|my name's|my last name is|my surname is|my family name is|my first name is|"
           "my middle name is|my full name is|my given name is|change my name to|rename me to|you can call me|call me|"
           "i'm called|i am called|they call me|i go by", "i'm|i am"),
    "es": ("me llamo|mi nombre es|llámame|llamame|puedes llamarme|cámbiame el nombre a", "soy|yo soy"),
    "fr": ("je m'appelle|mon nom est|appelle-moi|appelez-moi|on m'appelle|moi c'est", "je suis"),
    "pt": ("meu nome é|me chamo|pode me chamar de|me chame de|me chama de", "sou|eu sou"),
    "it": ("mi chiamo|il mio nome è|chiamami|puoi chiamarmi", "sono|io sono"),
    "de": ("ich heiße|ich heisse|mein name ist|nenn mich|nennt mich|nennen sie mich", "ich bin"),
    "id": ("nama saya adalah|nama saya|namaku|nama aku|panggil saya|panggil aku", "saya|aku"),
    "ru": ("меня зовут|моё имя|мое имя|зовите меня|зови меня", "я"),
    "ar": ("اسمي هو|اسمي|ناديني|نادني", ""),
    "fa": ("اسم من|اسمم|من را صدا کن", ""),
    "hi": ("मेरा नाम", ""),
    "zh": ("我的名字是|我的名字叫|我名叫|我叫|叫我", ""),
    "ja": ("私の名前は|わたしの名前は|僕の名前は|俺の名前は|名前は", ""),
    "ko": ("제 이름은|내 이름은", ""),
}
# "That's not my name": the stored name is dropped (and a new one taken if the same message gives it).
NOT_MY_NAME = ("that's not my name|that is not my name|not my name|isn't my name|my name isn't|my name is not|wrong name|"
               "ese no es mi nombre|no es mi nombre|no me llamo|ce n'est pas mon nom|je ne m'appelle pas|"
               "não é o meu nome|não é meu nome|não me chamo|non è il mio nome|non mi chiamo|nicht mein name|"
               "ich heiße nicht|ich heisse nicht|bukan nama saya|bukan namaku|не моё имя|не мое имя|меня зовут не|"
               "ليس اسمي|اسمم نیست|اسم من نیست|मेरा नाम नहीं|不是我的名字|我不叫|名前じゃない|名前ではありません|"
               "이름이 아니")
# Common words that follow the phrases above but are not names, per language: time words ("call me tonight"),
# small words ("call me at", "I'm not"), states ("I'm tired"), and the nouns German capitalises ("ich bin Lehrer").
NOT_NAMES = {
    "en": "a an the not now no please later back when if tomorrow tonight today soon again on at in so very just i "
          "thanks thank hello hi hey "
          "maybe anytime sometime sometimes after before around by from with and or but to too also still really "
          "sure fine ok okay good great well sorry tired hungry thirsty sick busy bored ready done here there home "
          "going trying looking happy sad new old glad afraid confused lost late early alone this that what who "
          "monday tuesday wednesday thursday friday saturday sunday morning evening afternoon tonite asap "
          "canadian american british english french german spanish mexican chinese indian japanese korean "
          "italian russian christian muslim jewish hindu buddhist human male female",
    "es": "no un una el la mañana hoy luego después tarde pronto ahora cuando si de en a muy bien mal cansado "
          "español española mexicano mexicana cansada aquí allí listo lista feliz triste nuevo nueva por para con que yo",
    "fr": "pas un une le la demain aujourd'hui ce soir plus tard bientôt maintenant quand si de en à très bien "
          "fatigué fatiguée ici là prêt prête content contente triste nouveau nouvelle désolé désolée",
    "pt": "não um uma o a amanhã hoje depois mais tarde logo agora quando se de em muito bem cansado cansada "
          "aqui ali pronto pronta feliz triste novo nova",
    "it": "non un una il lo la domani oggi stasera dopo più tardi presto ora adesso quando se di in a molto bene "
          "italiano italiana stanco stanca qui lì pronto pronta felice triste nuovo nuova",
    "de": "nicht ein eine der die das morgen heute heute abend später bald jetzt wann wenn in an zu sehr gut "
          "müde hier da fertig froh traurig neu so auch Lehrer Lehrerin Student Studentin Arzt Ärztin Deutscher "
          "Deutsche Rentner Rentnerin Schüler Schülerin Vegetarier Fan Mann Frau Kind Mutter Vater Ingenieur",
    "id": "tidak bukan besok hari ini nanti sekarang kalau jika di ke dari sangat baik capek lelah lapar senang "
          "sedih sudah sedang akan mau ingin bisa juga orang Indonesia",
    "ru": "не завтра сегодня потом позже сейчас когда если в на очень устал устала рад рада здесь тут готов "
          "готова тоже уже",
    "ar": "ما ماذا ليس لا غدا اليوم لاحقا الآن عندما إذا من في و وأنا وانا هو هي",
    "fa": "چیست چه چی کی نیست نه فردا امروز بعدا الان وقتی اگر از در و است هست",
    "hi": "नहीं कल आज बाद अभी जब अगर से में और है हैं था क्या",
    "zh": "什么 谁 不 明天 今天 晚上",
    "ja": "何 誰 だれ なに",
    "ko": "뭐 무엇 누구 아니",
}
NOT_NAMES = {w.lower() for words in NOT_NAMES.values() for w in words.split()}
NO_SPACES = ("zh", "ja", "ko")           # names run straight on into the next word; endings are cut off instead
ENDINGS = ("と申します", "といいます", "と言います", "ですよ", "ですか", "です", "だよ", "だ", "さん",
           "입니다", "이에요", "예요", "이야", "야", "就好", "吧")
STOP_CHARS = r"\s,.!?;:\"()\[\]，。！？、؟،"


def _phrases(alts, spaced):
    words = sorted((p for p in alts.split("|") if p), key=len, reverse=True)
    body = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in words)
    return re.compile((r"(?<![^\W_])(?:%s)(?=\s)" if spaced else "(?:%s)") % body, re.I)


NAME_RULES = []                           # (pattern, language, weak), strong phrases first
for _weak in (False, True):
    for _lang, _pair in NAME_PHRASES.items():
        if _pair[_weak]:
            NAME_RULES.append((_phrases(_pair[_weak], _lang not in NO_SPACES), _lang, _weak))
NOT_MY_NAME_RE = _phrases(NOT_MY_NAME, False)
IT_IS_RE = re.compile(r"(?<![^\W_])(?:it's|it is)(?=\s)", re.I)       # "that's not my name, it's Robin"
TITLE_RE = re.compile(r"\s*(dr|mr|mrs|ms|mx|prof|rev|sr|sra|mme|hr)\.\s+(?=[^\W\d_])", re.I)   # a title written with its full stop
JA_KO_AFTER_RE = re.compile(r"(?:私は|わたしは|僕は|저는\s*)?([^\s、。！？]{1,10}?)(?:이)?(?:と申します|といいます|と言います|"
                            r"라고\s*합니다|라고\s*해요)")


def _cut_endings(word):
    """"田中です" -> "田中", "민수입니다" -> "민수"."""
    for e in ENDINGS:
        if word.endswith(e) and len(word) > len(e):
            return word[:-len(e)]
    return word


# Lower-case words inside a surname ("van der Berg", "de la Cruz", "von Trapp"): they join the name when a
# capitalised word follows them, and are kept as written (review of task ca36d2f2, trailblazer, point c). Only after
# a strong phrase ("my name is"): after a weak one they mean "from" ("soy de México", "eu sou do Brasil").
NAME_PARTICLES = frozenset("van von der den de del della degli di da das dos do du la le les ten ter bin ibn".split())


def keep_names(names):
    """At most MAX_NAMES of the person's names. Past that the oldest go first, except the very first one, which
    is the name they are greeted by (Memory.name()): it stays (review of task ca36d2f2, trailblazer, point b)."""
    return names if len(names) <= MAX_NAMES else names[:1] + names[1 - MAX_NAMES:]


def _name_after(rest, lang, weak):
    """(name, characters used) for the name at the start of rest, the text right after an introducing phrase."""
    if lang in NO_SPACES:
        m = re.match(r"\s*([^%s]{1,12})" % STOP_CHARS, rest)
        word = _cut_endings(m.group(1)) if m else ""
        if lang == "zh" and re.fullmatch(r"[\u4e00-\u9fff]+", word):
            word = word[:4]
        bad = not word or any(word.startswith(w) for w in NOT_NAMES if not w.isascii())
        return ("", 0) if bad else (word, m.end())
    titled = TITLE_RE.match(rest)                 # "Dr. Bell": the full stop after a title does not end the name
    if titled:
        name, used = _name_after(rest[titled.end():], lang, weak)
        if name and name[0].isupper():
            return ("%s. %s" % (titled.group(1)[:1].upper() + titled.group(1)[1:].lower(), name))[:40], titled.end() + used
    tokens = list(re.finditer(r"[^%s]+|[^\s]" % STOP_CHARS, rest))[:8]
    if not tokens:
        return "", 0
    first = tokens[0].group()
    lead = 0                                      # "my surname is de la Cruz": particles before the first word
    while not weak and lead < len(tokens) - 1 and lead < 3 and tokens[lead].group().lower() in NAME_PARTICLES:
        lead += 1
    if lead and not tokens[lead].group()[:1].isupper():
        lead = 0
    first = tokens[lead].group()
    if not first[0].isalpha() or first.lower().strip("'-") in NOT_NAMES or (weak and not first[0].isupper()):
        return "", 0
    cased = first[0].lower() != first[0].upper()

    def ok(w):
        return w[0].isalpha() and w.lower() not in NOT_NAMES and (not cased or w[0].isupper())

    kept, words, i = tokens[:lead + 1], 1, lead + 1
    while i < len(tokens) and words < (3 if cased else 2):   # "Sam Smith"; one more word at most without capitals
        j = i
        while (cased and not weak and j < len(tokens) and j - i < 3   # "soy de México" is where, not who
               and tokens[j].group().lower() in NAME_PARTICLES):
            j += 1                                # "van der", "de la": only with a capitalised word after them
        if j > i and not (j < len(tokens) and tokens[j].group().lower() not in NAME_PARTICLES
                          and ok(tokens[j].group())):
            break
        if j == i and not ok(tokens[i].group()):
            break
        kept += tokens[i:j + 1]
        words += 1
        i = j + 1
    after = tokens[i].group() if i < len(tokens) else "."
    if weak and after[0].isalpha() and after.lower() not in NOT_NAMES:
        return "", 0                              # "Soy Sauce is great": a weak phrase needs the name to end there

    def written(k, t):
        w = t.group().strip("'-")
        return w if k and w.lower() in NAME_PARTICLES else w[:1].upper() + w[1:]

    name = " ".join(written(k, t) for k, t in enumerate(kept))
    return name[:40], kept[-1].end()


def find_name(text, start=0):
    """(name, where the introducing phrase starts, where the name ends) or None."""
    for rule, lang, weak in NAME_RULES:
        for m in rule.finditer(text, start):
            name, used = _name_after(text[m.end():], lang, weak)
            if name:
                return name, m.start(), m.end() + used
    m = JA_KO_AFTER_RE.search(text, start)
    if m and m.group(1) not in NOT_NAMES:
        return m.group(1), m.start(), m.end()
    return None


# "my name is not Bob", "no me llamo Bob": the rejected name comes right after the phrase. "Bob is not my name": before.
NOT_MY_NAME_THEN = re.compile(r"(?:my name is not|my name isn't|no me llamo|je ne m'appelle pas|não me chamo|"
                              r"non mi chiamo|ich heiße nicht|ich heisse nicht|меня зовут не|我不叫)$", re.I)
SUBJECT_RE = re.compile(r"((?:\S+\s+){0,2}\S+)\s+is(?:\s+not)?\s*$", re.I)     # "Bob is" (not my name)
NOT_THESE = ("that", "it", "this", "that's", "it's")


def rejected_name(text, wrong):
    """What the person said is not their name, as written, or "" when the line names none ("that's not my name").
    Loose on purpose: it may carry a word too many ("Actually Bob") or be no name at all ("my name is not
    important"). Memory._learn takes off only a name ON THE LIST that is written in it, so a loose or lower-case
    answer ("bob is not my name") never takes off some other name (review of task ca36d2f2, trailblazer)."""
    if NOT_MY_NAME_THEN.search(text[:wrong.end()]):
        name, used = _name_after(text[wrong.end():], "en", True)
        if name:
            return name
        m = re.match(r"\s*((?:[^\s,.!?;:]+\s*){1,3})", text[wrong.end():])
        return m.group(1).strip() if m else ""
    before = text[:wrong.start()] + (" is" if wrong.group().lower().startswith("isn't") else "")
    m = SUBJECT_RE.search(before)
    if not m:
        return ""
    said = re.split(r"[,!?;:]\s*", m.group(1))[-1].strip(" .\"'(")
    return "" if not said or any(w.lower() in NOT_THESE for w in said.split()) else said


def written_in(name, text):
    """Is this name written in the text as whole words, any case?"""
    return bool(name and re.search(r"(?<!\w)%s(?!\w)" % re.escape(name), text, re.I))


def find_facts(text):
    """Facts in something the person typed: (kind, text) pairs. Plain patterns, no model involved.
    ("not-name", NAME) means the person said NAME is not theirs; ("not-name", "") that the last name learned is not.

    The save rule (V1-MEMORY-IAM-PLAN review item 5). A fact is saved only from the current person's own typed turn,
    and only when the person stated it themselves, which is their consent:
      - their name, when they introduce themselves ("my name is Sam", in 14 languages);
      - anything after "remember" ("remember that my sister is Ana");
      - a first-person liking or dislike in a statement ("I like growing tomatoes"), never in a question;
      - where they live ("I live in Thorold, ON") and their age ("I am 56 years old"), in their own first-person
        words, also inside a question ("did you know I live in Thorold?"), never a question about it ("do I live");
      - a place they asked about, written "City, Region" in their own line ("the forecast for Thorold, Ontario"),
        kept as a place they ASKED ABOUT ("asked-place"), never as where they live (task 23e86a55).
    Nothing else is saved: not ANI's answers (save_turn reads only `you`), not tool results, not other people's
    turns. A turn with none of these leaves facts.age exactly as it was. /memory shows the person every fact."""
    text = text.replace("\u2019", "'")
    found = []
    wrong = NOT_MY_NAME_RE.search(text)
    got = find_name(text, wrong.end() if wrong else 0)
    if wrong and not got:
        m = IT_IS_RE.search(text, wrong.end())
        name, used = _name_after(text[m.end():], "en", True) if m else ("", 0)
        got = (name, m.start(), m.end() + used) if name else None
    if wrong:
        found.append((NOT_NAME, rejected_name(text, wrong)))
    if got:
        found.append(("name", got[0]))
        more = got
        for _ in range(3):      # "my name is Phil. My last name is Bell.": each name in the line joins the list
            more = find_name(text, more[2])
            if not more:
                break
            if more[0].lower() not in [t.lower() for k, t in found if k == "name"]:
                found.append(("name", more[0]))
    for kind, rule in (("place", PLACE_RE), ("age", AGE_RE)):
        for m in rule.finditer(text):
            # "i" is matched case-blind; PLACE_RE is case-sensitive so the place needs its capital letter
            if not ASKED_BEFORE_RE.search(text[:m.start()]):
                said = next(g for g in m.groups() if g)
                if kind != "age" or 0 < int(said) < 130:
                    found.append((kind, said.strip(" ,.")))
                break
    if not any(k == "place" for k, t in found):
        m = ASKED_PLACE_RE.search(text)
        city = _CITY_LEAD.sub("", m.group(1)) if m else ""
        if city:
            found.append(("asked-place", "%s, %s" % (city, m.group(2))))
    m = KEEP_RE.search(text)
    if m:
        note = text[m.start(1):m.end(1)]
        if got and m.start(1) <= got[1] < m.end(1):     # "remember that my name is Sam": the name alone is enough
            note = note[:got[1] - m.start(1)] + note[got[2] - m.start(1):]
        if re.search(r"[^\W\d_]{2}", note):
            found.append(("note", one_line(note).rstrip(".!")))
    elif not text.strip().endswith("?"):
        said = one_line(find_like(text))
        if said:
            found.append(("note", said[:1].upper() + said[1:]))
    return found


USER_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
DAY_FILE_RE = re.compile(r"\d{4}-\d{2}-\d{2}\.log\.age")


def folder(user=None):
    """The memory folder of a person (a registry.User, or None for the owner). The owner, and anyone whose record
    says memory_dir "" and id "owner", is the volume root; everyone else is users/<id>, or their own memory_dir,
    which must stay inside the volume."""
    if user is None or (user.id == "owner" and not user.memory_dir):
        return MEM
    rel = user.memory_dir or os.path.join("users", user.id)
    if user.memory_dir == "" and not USER_ID_RE.fullmatch(user.id):
        raise ValueError("bad user id")
    path = os.path.normpath(os.path.join(MEM, rel))
    if os.path.isabs(rel) or not path.startswith(os.path.normpath(MEM) + os.sep):
        raise ValueError("memory folder outside the memory volume")
    return path


class Memory:
    """state is 'first' (nothing remembered yet), 'known' (memory opened) or 'locked' (memory there, cannot open).
    dir is the person's memory folder (folder(user)); default the volume root, the owner's."""

    def __init__(self, dir=None):
        self.dir = dir or MEM
        self.on = os.path.isdir(MEM)
        self.can_save = self.on and os.path.isfile(KEY) and os.path.exists(AGE)
        self.facts = []            # lines of facts.age
        self.days = {}             # day -> lines, for days opened in this session
        self.recent_day = None     # most recent day found at start
        self.recent = []           # its lines, as they were at start
        self.asked = []            # (day, lines) of older days the person asked to see
        self.could_save_at_start = self.can_save   # False: the chat window said at the start it cannot remember
        self.last_ani = ""         # what ANI said last in THIS chat (the governor puts its greeting here too)
        self.held = []             # (you, ani, time) said but not on disk yet; written as soon as memory works
        self.facts_unwritten = False   # facts learned from a held turn, known for this chat, not on disk yet
        self.window = []           # the lines of the last DIGEST_HOURS before this chat started, frozen at start
        self.started = now_utc()
        files = self.files()
        if not files:
            self.state = "first"
            return
        try:
            if not self.can_save:
                raise OSError("no key")
            if os.path.exists(self.path("facts")):
                self.facts = [l for l in decrypt(self.path("facts")).splitlines() if parse(l)]
            days = self.day_names()
            if days:
                self.recent_day = days[-1]
                self.recent = self.read_day(days[-1])
                for d in days[-2:-1]:                   # the day before: the 24 hours can span two UTC days
                    self.read_day(d)
            self.window = self._window()
            self.state = "known"
        except OSError:
            self.state = "locked"
            self.can_save = self.could_save_at_start = False

    def path(self, name):
        return os.path.join(self.dir, name + ".age")

    def files(self):
        """This person's memory files only: facts.age and the day files. Other .age files at the root (ANI's own
        record) and other people's folders are never counted, opened or set aside here."""
        if not self.on:
            return []
        return sorted(f for f in glob.glob(os.path.join(self.dir, "*.age"))
                      if os.path.basename(f) == "facts.age" or DAY_FILE_RE.fullmatch(os.path.basename(f)))

    def day_names(self):
        return sorted(os.path.basename(f)[:-8] for f in self.files() if f.endswith(".log.age"))

    def read_day(self, day):
        if day not in self.days:
            p = self.path(day + ".log")
            self.days[day] = [l for l in decrypt(p).splitlines() if parse(l)] if os.path.exists(p) else []
        return list(self.days[day])

    def name(self):
        """The name to greet the person by: the first one they gave (a surname given later, "my last name is Bell",
        must not turn "Hi Phil" into "Hi Bell"). All of them are in names()."""
        got = self.names()
        return got[0] if got else ""

    def names(self):
        """Every name the person gave, oldest first (task ca36d2f2)."""
        return [parse(l)[2] for l in self.facts if parse(l)[1] == "name"]

    def fact(self, kind):
        """The latest fact of one kind ("name", "place", "age"), or ""."""
        got = [parse(l)[2] for l in self.facts if parse(l)[1] == kind]
        return got[-1] if got else ""

    def home_guess(self):
        """(place, kind) for a question that needs the person's place and names none: where they said they live
        ("place"), else the place they asked about more than once ("likely-place"), else the last place they asked
        about ("asked-place"), else ("", ""). Only "place" may be stated as where they live."""
        for kind in ("place",) + ASKED_KINDS[::-1]:
            got = self.fact(kind)
            if got:
                return got, kind
        return "", ""

    def wants(self):
        """What the person said they want or need, in their own words, most recent first, at most MAX_WANTS: from
        the chats read at start (the last days) and this chat, held turns included. Read-only; nothing is saved as a
        fact (the save rule is unchanged)."""
        if not self.on or self.state == "locked":
            return []
        lines = sorted((l for d in self.days for l in self.days[d]), key=lambda x: parse(x)[0])
        said = [parse(l)[2] for l in lines if parse(l)[1] == "YOU"] + [you for you, ani, t in self.held]
        out, seen = [], set()
        for text in reversed(said):
            for w in reversed(wants_in(text)):
                if w.lower() not in seen:
                    seen.add(w.lower())
                    out.append(w)
        return out[:MAX_WANTS]

    def told_place(self, place):
        """The person answered yes to ANI's own "is that where you live?" (the governor checked the line was theirs
        and typed). Kept exactly as "I live in PLACE" would be. True when it is on disk."""
        if not self.on or not place:
            return False
        if self._learn("I live in %s" % place, now_utc(), write=False):
            self.facts_unwritten = True
        return self.flush()

    def not_home(self, place):
        """The person answered no: the place is no longer kept as one they asked about. True when on disk."""
        if not self.on:
            return False
        city = city_of(place).lower()
        kept = [l for l in self.facts if not (parse(l)[1] in ASKED_KINDS and city_of(parse(l)[2]).lower() == city)]
        if kept != self.facts:
            self.facts, self.facts_unwritten = kept, True
        return self.flush()

    def _asked(self, place, t):
        """A place the person asked about joins the facts: the first time as "asked-place", the next time as the
        one "likely-place". Nothing is kept once they have said where they live."""
        if self.fact("place"):
            return
        city = city_of(place).lower()
        same = [l for l in self.facts if parse(l)[1] in ASKED_KINDS and city_of(parse(l)[2]).lower() == city]
        if any(parse(l)[1] == "likely-place" for l in same):
            return
        if same:
            self.facts = [l for l in self.facts if l not in same and parse(l)[1] != "likely-place"]
            self.facts.append("%s | likely-place | %s" % (stamp(t), parse(same[-1])[2]))
            return
        self.facts.append("%s | asked-place | %s" % (stamp(t), place))
        once = [l for l in self.facts if parse(l)[1] == "asked-place"]
        self.facts = [l for l in self.facts if l not in once[:-MAX_ASKED]]

    def _window(self):
        """Every line said in the DIGEST_HOURS before this chat started, oldest first, from the days read so far."""
        since = stamp(self.started - datetime.timedelta(hours=DIGEST_HOURS))
        start = stamp(self.started)
        out = [l for d in sorted(self.days) for l in self.days[d] if since <= parse(l)[0] <= start]
        return sorted(out, key=lambda x: parse(x)[0])

    def digest(self):
        """The distilled last 24 hours (Phil 2026-12-27 00:41): (the person's own earlier lines, the last lines said).
        Plain rules, no model: the person's lines are kept (never ANI's, which can be wrong, e.g. a rename the
        governor never made), repeats and one-word replies dropped, cut to DIGEST_LINES / DIGEST_CHARS, most recent
        kept. The last DIGEST_TAIL lines (both sides) are given as they were, so ANI can pick up where it left off."""
        tail = self.window[-DIGEST_TAIL:]
        mine, seen = [], set()
        for l in reversed(self.window[:-DIGEST_TAIL] if len(self.window) > DIGEST_TAIL else []):
            ts, who, text = parse(l)
            text = one_line(text)[:DIGEST_LINE_CHARS]
            if who != "YOU" or len(text.split()) < 3 or text.lower() in seen or text.startswith("/"):
                continue
            seen.add(text.lower())
            mine.append("%s | YOU | %s" % (ts, text))
        # What the person said about themselves ("I live in...", "my sister...", "I need...") goes first; other
        # lines (questions about the world) fill what room is left. Most recent first within each.
        own = [l for l in mine if SELF_RE.search(parse(l)[2])]
        said, size = [], 0
        for l in own + [l for l in mine if l not in own]:
            n = len(parse(l)[2])
            if len(said) < DIGEST_LINES and size + n <= DIGEST_CHARS:
                said.append(l)
                size += n
        return sorted(said, key=lambda x: parse(x)[0]), tail

    def writable(self):
        """Can this memory be written right NOW? Looked up each time, so a key or volume that turns up in the middle
        of a chat is used. A locked memory is never written (its files are left exactly as they are)."""
        return self.state != "locked" and os.path.isdir(MEM) and os.path.isfile(KEY) and os.path.exists(AGE)

    def save_turn(self, you, ani, learn=True):
        """Adds what was just said to today's file and any new facts to the facts file. Never drops a turn silently
        (Phil, DECISIONS 2026-12-23: "never leave a memory on the table"; task 3a525ec4): a turn that cannot be
        written now (no key, locked, a failed write) is HELD in this process with its own time and written, in
        order, the next time anything can be saved. Readable text still exists only in RAM, never on disk. Facts
        in a held turn are known for the rest of this chat at once. Returns True when everything said so far is on
        disk, False while something is held, so the caller can tell the person. Never raises for a failed write.
        Memory switched off (no memory volume when ANI started) holds nothing. Called for EVERY question and
        answer, each turn (task b580251c: after a crash ANI remembered one thing); learn=False for a turn whose
        words are not about the person (ANI being given a name), which is kept but never read for facts."""
        if not self.on:
            return False
        t = now_utc()
        self.held.append((you, ani, t))
        if learn and self._learn(you, t, write=False, prev=self.last_ani):
            self.facts_unwritten = True
        self.last_ani = ani or ""
        return self.flush()

    def told_name(self, name):
        """The person's name from a line the fixed patterns did not read ("I go by Phil"; governor intent step, task
        15bfb51d). The caller has checked that the name is written in the person's own typed line. Kept exactly as
        "my name is NAME" would be: one more name on their list (task ca36d2f2). True when it is on disk."""
        if not self.on or not name:
            return False
        if self._learn("my name is %s" % name, now_utc(), write=False):
            self.facts_unwritten = True
        return self.flush()

    def flush(self):
        """Writes every held turn, oldest first, then the facts. True when nothing is left to write. A failure
        leaves the unwritten turns held; a turn leaves the held list only after its day file is on disk."""
        if not self.held and not self.facts_unwritten:
            return True
        if not self.writable():
            return False
        try:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            while self.held:
                you, ani, t = self.held[0]
                day = t.strftime("%Y-%m-%d")
                lines = self.read_day(day) + [entry("YOU", you, t), entry("ANI", ani, t)]
                encrypt_to(self.path(day + ".log"), "\n".join(lines) + "\n")
                self.days[day] = lines          # only after the file is written: a retry never doubles a line
                self.held.pop(0)
            if self.facts_unwritten:
                encrypt_to(self.path("facts"), "\n".join(self.facts) + "\n")
                self.facts_unwritten = False
        except OSError:
            return False
        self.can_save = True
        return True

    def _learn(self, you, t, write=True, prev=""):
        """New facts in what the person said (find_facts) join the facts, and facts.age unless write is False.
        Shared by save_turn and attach. Returns True when the facts changed."""
        new = find_facts(you)
        if not any(k in ("place", "asked-place") for k, t in new):
            # "Is there any financial assistance in Thorold?" after "... for Thorold, Ontario": the same place
            # asked about again, by its city alone.
            for l in reversed(self.facts):
                if parse(l)[1] in ASKED_KINDS and re.search(r"(?<!\w)%s(?!\w)" % re.escape(city_of(parse(l)[2])), you):
                    new.append(("asked-place", parse(l)[2]))
                    break
        if not new:
            return False
        before = list(self.facts)
        for kind, text in new:
            if kind == "asked-place":
                self._asked(text, t)
                continue
            if kind == NOT_NAME:
                # Only the name they mean goes. They named one ("Bob is not my name"): the names on the list written
                # in it, none when it is not on the list. They named none ("that's not my name"): a listed name
                # written anywhere in their line ("Carlos no es mi nombre"), else the name ANI just called them
                # (prev: "Hi Phil, good to see you again" -> Phil, not the surname learned last), else the one
                # learned last.
                names = [l for l in self.facts if parse(l)[1] == "name"]
                if text:
                    drop = ([l for l in names if parse(l)[2].lower() == text.lower()]
                            or [l for l in names if written_in(parse(l)[2], text)])
                else:
                    line = you.replace("\u2019", "'")
                    for k, given in new:
                        if k == "name" and given:
                            line = re.sub(re.escape(given), " ", line, flags=re.I)
                    drop = [l for l in names if written_in(parse(l)[2], line)]
                    if not drop:
                        drop = ([l for l in names if written_in(parse(l)[2], prev)] or names)[-1:]
                self.facts = [l for l in self.facts if l not in drop]
                continue
            if kind == "name":          # a later name joins the list, never replaces (task ca36d2f2)
                if text and not any(parse(l)[1] == "name" and parse(l)[2].lower() == text.lower() for l in self.facts):
                    self.facts.append("%s | %s | %s" % (stamp(t), kind, text))
                continue
            if kind == "place" and text:    # they said where they live: the places they only asked about are dropped
                self.facts = [l for l in self.facts if parse(l)[1] not in ASKED_KINDS]
            if kind in ONE_PER_KIND:    # a new name (place, age) replaces the old one; an empty name = "not my name"
                self.facts = [l for l in self.facts if parse(l)[1] != kind]
                if not text:
                    continue
            elif any(parse(l)[2].lower() == text.lower() for l in self.facts):
                continue
            self.facts.append("%s | %s | %s" % (stamp(t), kind, text))
        names = keep_names([l for l in self.facts if parse(l)[1] == "name"])
        kept = names + [l for l in self.facts if parse(l)[1] in ONE_PER_KIND]
        notes = [l for l in self.facts if parse(l)[1] not in ONE_PER_KIND + ("name",)][-(MAX_FACTS - len(kept)):]
        self.facts = kept + notes
        if write:
            encrypt_to(self.path("facts"), "\n".join(self.facts) + "\n")
        return self.facts != before

    def overlay(self, lines):
        """The API's view (task 91321124): these lines from the unresolved store belong to this person and are not
        in their files yet. They join what this Memory knows IN RAM ONLY, so the next question over the API is
        answered with them: the lines join their days (a line already there is not doubled), the latest day
        becomes the most recent chat, facts in them are known. Nothing is written. A locked memory takes nothing."""
        if self.state == "locked" or not lines:
            return 0
        by_day = {}
        for l in dict.fromkeys(lines):
            ts, who, text = parse(l)
            by_day.setdefault(ts[:10], []).append("%s | %s | %s" % (ts, "ANI" if is_ani(who) else "YOU", text))
        n = 0
        try:
            for day, moved in sorted(by_day.items()):
                have = self.read_day(day)
                new = [l for l in moved if l not in have]
                self.days[day] = sorted(have + new, key=lambda x: parse(x)[0])
                n += len(new)
                for l in new:
                    ts, who, text = parse(l)
                    if who == "YOU":
                        self._learn(text, datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"), write=False)
        except OSError:
            return n
        last = max(by_day)
        if self.recent_day is None or last >= self.recent_day:
            self.recent_day, self.recent = last, list(self.days[last])
        self.started = max(self.started, now_utc())
        self.window = self._window()
        return n

    def attach_own(self, uid, created="", pending=None):
        """Moves every line the API saved for this person (tagged with their id and `created` stamp) into this
        memory. Returns how many. Raises OSError when this memory cannot be written; then nothing moved."""
        pending = pending or Pending()
        mine = pending.for_person(uid, created)
        return self.attach(mine, pending, person=tag(uid, created)) if mine else 0

    def attach(self, lines, pending=None, person=None):
        """Wake-up rule, second half (DECISIONS 2026-12-23 18:57, task f836944a): the speaker of these "speaker
        unresolved" lines is now known to be this person. Each line moves into this person's day file for the day
        it was heard, with its own time, as YOU (ANI's lines stay ANI), in time order; facts in it are learned as if
        just said. The person's file is written FIRST and the lines leave the unresolved store only after, so a
        failure in between can leave a line in both places, never in neither. Lines not in the store are skipped.
        A line the API tagged for a person (task 91321124) is taken only when `person` is that same tag: one
        person's phone questions never land in another's memory, whatever lines the caller names.
        Returns how many were attached. Raises OSError when this memory cannot be written; then nothing moved."""
        pending = pending or Pending()
        if self.state == "locked" or not self.can_save:
            raise OSError("memory cannot be changed now")
        have = set(pending.lines())
        take = [l for l in dict.fromkeys(lines) if l in have and owner_of(parse(l)[1]) in (None, person)]
        by_day = {}
        for l in take:
            by_day.setdefault(parse(l)[0][:10], []).append(l)
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        for day, ls in sorted(by_day.items()):
            moved = []
            for l in ls:
                ts, who, text = parse(l)
                moved.append("%s | %s | %s" % (ts, "ANI" if is_ani(who) else "YOU", text))
            have_day = self.read_day(day)       # a line already there (a move that stopped half way) is not doubled
            merged = sorted(have_day + [l for l in moved if l not in have_day], key=lambda x: parse(x)[0])   # stable
            self.days[day] = merged
            encrypt_to(self.path(day + ".log"), "\n".join(merged) + "\n")
        for l in take:
            ts, who, text = parse(l)
            if not is_ani(who):
                self._learn(text, datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))
        pending.remove(take)
        return len(take)

    @staticmethod
    def shown(line):
        """A fact as /memory shows it, without the date: "Your name is Robin", "I like pizza"."""
        ts, kind, text = parse(line)
        text = safetext.clean(text)
        return fact_phrase(kind, text)

    def matching_facts(self, words):
        """/forget WORDS (V1-MEMORY-IAM-PLAN 2026-12-18, section 2): the facts in which EVERY typed word appears,
        in any order, case ignored. A word matches where a word in the fact starts with it, so "pizza" finds
        "I like pizzas" but "art" does not find "I like parties". Matched against the fact as /memory shows it, so
        "/forget name" finds the name. Punctuation around a typed word is ignored. Only this person's facts."""
        if isinstance(words, str):
            words = words.split()
        want = [w.strip(".,!?;:\"'()[]").casefold() for w in words]
        want = [re.compile(r"(?<!\w)" + re.escape(w)) for w in want if w]
        if not want:
            return []
        return [l for l in self.facts if all(w.search(self.shown(l).casefold()) for w in want)]

    def forget(self, lines):
        """Removes exactly these fact lines from facts.age and writes it again, encrypted. Other facts are kept;
        the day files are never opened or changed. Returns how many were removed. Raises OSError when memory
        cannot be changed now (locked, no key) or the file cannot be written; then nothing changes."""
        if self.state == "locked" or not self.can_save:
            raise OSError("memory cannot be changed now")
        drop = set(lines)
        kept = [l for l in self.facts if l not in drop]
        removed = len(self.facts) - len(kept)
        if removed:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            encrypt_to(self.path("facts"), "".join(l + "\n" for l in kept))
            self.facts = kept
        return removed

    def set_aside(self):
        """Start fresh: the files that cannot be opened are moved into a folder of their own, never deleted."""
        aside = os.path.join(self.dir, "unopened-" + now_utc().strftime("%Y%m%dT%H%M%SZ"))
        os.makedirs(aside, exist_ok=True)
        checked = [self.path("verified")] if os.path.exists(self.path("verified")) else []     # verify.py's store
        for f in self.files() + checked:
            os.replace(f, os.path.join(aside, os.path.basename(f)))

    def no_name(self, line, lang="en"):
        """What the model is told while the person's name is not known, only on a turn that asks about them or ANI's
        memory. Given on every turn, it was recited after unrelated answers ("I have not told you your name yet...")
        and "I have searched the web for..." followed, with nothing searched (task 2ee88b5c: 31 of 80 answers).
        ASKS_ABOUT_ME is English only, so a chat in another language is told on every turn, as before."""
        if self.state == "locked" or self.names() or (lang == "en" and not ASKS_ABOUT_ME.search(line or "")):
            return ""
        return NO_NAME

    def for_model(self, in_chat=False, line="", split=False):
        """The part of memory the model is given: facts first, then the most recent day. Kept small.
        in_chat: this chat already has turns of its own. Then the end of the earlier chat is left out unless the line
        asks about earlier chats or the person (EARLIER_ASKED, ASKS_ABOUT_ME): given on every turn, its old ANI lines
        were copied into new answers ("You crashed" got "I am unable to print" from an earlier chat, UAT row 31, task
        741cdc04). Facts, the digest and an older chat the person asked for are still given.
        split: (the part that stays the same all chat, the earlier-chat lines) instead of one text, so the governor
        can put the lines that come and go late in the prompt: llama.cpp re-reads everything after the first changed
        token, and a toggle early on re-read the whole history (gonk on 0.3.12, task bbc31e67)."""
        if self.state == "locked":
            locked = ("\n\nYou have memories from earlier chats with this person, but you cannot open them right "
                    "now. If the person asks about anything from earlier chats, including their name, say that you "
                    "have memories from before but cannot open them right now. This chat will not be remembered.")
            return (locked, "") if split else locked
        import verify                   # here, not at the top: verify.py imports this file
        out = []
        known = []
        names = self.names()
        if len(names) > 1:          # one line for all of them: they are all this person, none replaces another
            known.append("- Their names are %s and %s. Each of these is them." % (", ".join(names[:-1]), names[-1]))
        for l in self.facts:
            ts, kind, text = parse(l)
            if kind == "name" and len(names) > 1:
                continue
            if kind in ASKED_KINDS:
                # A place they only asked about is for the governor's own use ("Where do I live?", a local search),
                # never the model's: told "that may be their home", it changed the start prompt in the middle of a
                # chat and shifted unrelated answers (UAT rows 15 and 21, 2026-12-27).
                continue
            known.append("- Their name is %s." % text if kind == "name" else
                         "- They live in %s." % text if kind == "place" else
                         "- They told you they are %s years old (%s)." % (text, local(ts, "%d %b %Y"))
                         if kind == "age" else "- They told you: %s (%s)" % (text, local(ts, "%d %b %Y")))
        if known:
            out += ["What you know about the person from earlier chats:"] + known
        said, tail = self.digest()
        if said:
            out.append("What the person told you in the last %d hours, oldest first:" % DIGEST_HOURS)
            for l in said:
                ts, who, text = parse(l)
                out.append("- %s (%s)" % (text, local(ts)))
        if in_chat and not (EARLIER_ASKED.search(line or "") or ASKS_ABOUT_ME.search(line or "")):
            shown = []
        elif tail:
            shown = [(self.recent_day, tail, "The end of your most recent earlier chat with them")]
        else:       # nothing in the last 24 hours: the most recent day, as before
            shown = [(self.recent_day, self.recent[-RECENT_ENTRIES:], "Your most recent earlier chat with them")]
        shown += [(d, ls[-RECENT_ENTRIES:], "An older chat they asked about") for d, ls in self.asked[-1:]]
        prior = []
        for day, lines, title in shown:
            if lines:
                prior.append("%s, on %s:" % (title, local(parse(lines[0])[0], "%d %b %Y")))
                for l in lines:
                    ts, who, text = parse(l)
                    if who != "YOU":
                        text = verify.own_words(text)       # not the governor's lines around a check (task adc19b6f)
                        if not text:
                            continue
                    prior.append("%s: %s" % ("Person" if who == "YOU" else "ANI", text[:ENTRY_CHARS]))
        # ANI does keep memory (Phil 2026-12-24: it answered "I am designed to not store personal information").
        how = ("You do remember: your chats with this person are saved, encrypted, on this computer, and you learn "
               "facts such as their name when they tell you (for example \"my name is ...\" or \"remember that ...\"). ")
        use = ("\nUse what you remember only when it helps the answer. "
               "Do not recite it. If you know the person's name, you may use it.") if out or prior else ""
        if split:
            # The "Use what you remember" sentence stays in the stable part only when facts keep it there all chat;
            # with no facts it rides with the earlier-chat lines, so it does not toggle early (trailblazer review).
            earlier = "\n\n" + "\n".join(prior) if prior else ""
            if out:
                return "\n\n" + "\n".join(out) + "\n\n" + how + use, earlier
            return "\n\n" + how, earlier + use
        return ("\n\n" + "\n".join(out + prior) if out or prior else "") + "\n\n" + how + use


# --- the transcript: every question and answer of a chat, only when the person turned it on (task 66d69bc8) --------
# Off unless the person types /transcript on. Kept in their own memory folder, encrypted with the memory's key, one
# file per chat. It never leaves the computer; `ani-memory export` writes it out as plain text for its owner. Unlike
# the day files it keeps answers whole (their line breaks too) and every line the person typed, commands included.
TRANSCRIPT_FLAG = "transcript.on"
TRANSCRIPT_RE = re.compile(r"transcript-\d{8}T\d{6}Z\.chat\.age")


class Transcript:
    def __init__(self, mem):
        self.mem, self.rows, self.name = mem, [], ""

    def _flag(self):
        return os.path.join(self.mem.dir, TRANSCRIPT_FLAG)

    def on(self):
        return bool(self.mem.on) and os.path.exists(self._flag())

    def files(self):
        if not self.mem.on:
            return []
        return sorted(f for f in glob.glob(os.path.join(self.mem.dir, "transcript-*.chat.age"))
                      if TRANSCRIPT_RE.fullmatch(os.path.basename(f)))

    def turn_on(self):
        """True when the transcript is on from now. Needs a memory that can be written (the same key locks it)."""
        if not self.mem.on or not self.mem.writable():
            return False
        try:
            os.makedirs(self.mem.dir, mode=0o700, exist_ok=True)
            with open(self._flag(), "w", encoding="utf-8"):
                pass
            return True
        except OSError:
            return False

    def turn_off(self):
        self.rows, self.name = [], ""
        try:
            os.remove(self._flag())
        except OSError:
            pass
        return not os.path.exists(self._flag())

    def delete(self):
        """Removes every kept transcript of this person, one file at a time. Returns how many were removed."""
        n = 0
        for f in self.files():
            try:
                os.remove(f)
                n += 1
            except OSError:
                pass
        self.rows, self.name = [], ""
        return n

    def add(self, you, ani):
        """One question and what ANI showed for it, added to this chat's file. False when it is off or the write
        failed; never raises."""
        if not self.on() or not self.mem.writable():
            return False
        t = now_utc()
        if not self.name:
            self.name = "transcript-%s.chat" % t.strftime("%Y%m%dT%H%M%SZ")
        self.rows.append(json.dumps({"t": stamp(t), "question": you, "answer": ani}, ensure_ascii=False))
        try:
            encrypt_to(self.mem.path(self.name), "\n".join(self.rows) + "\n")
            return True
        except OSError:
            return False

    def read_all(self):
        """{"transcript-20261227T081500Z": its lines as text}, decrypted. Raises OSError when one cannot be opened."""
        return {os.path.basename(f)[:-len(".chat.age")]: decrypt(f) for f in self.files()}


class Pending:
    """The "speaker unresolved" store: /memory/unresolved/<day>.log.age, the same line format and encryption as a
    person's day files, with UNRESOLVED (or ANI) as the speaker. It belongs to no person: no person's Memory, /memory
    or for_model ever reads it, so a stranger's words never reach the owner's chat, or the reverse, before attach.
      add(text)        save what was just heard NOW, before anyone knows who said it. Returns the line saved.
      lines()          every line still waiting, oldest first.
      remove(lines)    drop exactly these lines (Memory.attach calls it after the person's file is written).
      add_turn(uid, created, you, ani)   the API's hand-off: one question and its answer, tagged for that person.
      for_person(uid, created)           the lines tagged for exactly that person, oldest first.
    Two processes use the store at once (the API adds, the chat window removes), so every change is made under a
    file lock: a line added while another is being removed is never lost.
    Nothing waits on identity and nothing is dropped for lack of it. A write that cannot happen (no key) raises
    OSError so the caller can say so; it is never silent."""

    def __init__(self, dir=None):
        self.dir = dir or os.path.join(MEM, UNRESOLVED_DIR)

    def _days(self):
        return sorted(os.path.basename(f)[:-8] for f in glob.glob(os.path.join(self.dir, "*.log.age"))
                      if DAY_FILE_RE.fullmatch(os.path.basename(f)))

    def _read(self, day):
        p = os.path.join(self.dir, day + ".log.age")
        return [l for l in decrypt(p).splitlines() if parse(l)] if os.path.exists(p) else []

    def _write(self, day, lines):
        p = os.path.join(self.dir, day + ".log.age")
        if lines:
            encrypt_to(p, "\n".join(lines) + "\n")
        elif os.path.exists(p):
            os.remove(p)

    @contextlib.contextmanager
    def _locked(self):
        """One writer at a time, across processes and containers (flock on a file in the store's own folder)."""
        if fcntl is None:
            yield
            return
        fd = os.open(os.path.join(self.dir, ".lock"), os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _append(self, pairs, t):
        if not (os.path.isdir(MEM) and os.path.isfile(KEY) and os.path.exists(AGE)):
            raise OSError("memory cannot be written now")
        t = t or now_utc()
        new = [entry(who, text, t) for who, text in pairs]
        day = t.strftime("%Y-%m-%d")
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        with self._locked():
            self._write(day, self._read(day) + new)
        return new

    def add(self, text, who=UNRESOLVED, t=None):
        return self._append([(who if who == "ANI" else UNRESOLVED, text)], t)[0]

    def add_turn(self, uid, created, you, ani, t=None):
        """What a paired person asked over the API and what ANI answered, saved at once and tagged for that person.
        Both lines go in one write, so a question is never kept without its answer. Returns the two lines."""
        who = tag(uid, created)
        return self._append([(PERSON + who, you), (ANI_TO + who, ani)], t)

    def lines(self):
        return [l for d in self._days() for l in self._read(d)]

    def for_person(self, uid, created=""):
        who = tag(uid, created)
        return [l for l in self.lines() if owner_of(parse(l)[1]) == who]

    def remove(self, lines):
        drop = set(lines)
        if not drop or not os.path.isdir(self.dir):
            return
        with self._locked():
            for d in self._days():
                have = self._read(d)
                kept = [l for l in have if l not in drop]
                if len(kept) != len(have):
                    self._write(d, kept)


def attach_waiting(log=None):
    """The start-up pass (run_pod.sh, before the API starts; task 91321124): makes the unresolved store's folder,
    then moves every line the API saved for a person still on this ANI into that person's memory. In server mode
    there is no chat window, so this pass is what puts phone questions into the day files. A person whose memory
    cannot be written now keeps their lines in the store; nothing is dropped. Returns how many lines moved."""
    import registry
    say = log or (lambda msg: None)
    if not (os.path.isdir(MEM) and os.path.isfile(KEY) and os.path.exists(AGE)):
        raise OSError("memory cannot be written now")
    pending = Pending()
    os.makedirs(pending.dir, mode=0o700, exist_ok=True)
    moved = 0
    for u in registry.users():
        try:
            if pending.for_person(u.id, u.created):
                moved += Memory(folder(u)).attach_own(u.id, u.created, pending)
        except (OSError, ValueError):
            say("attach: the lines waiting for %s stay in the store (memory cannot be written now)" % u.id)
    return moved
