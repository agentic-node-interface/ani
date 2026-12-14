#!/usr/bin/env python3
"""Name pickup in ANI's memory, in the 14 languages of manifest.json. No Podman, no model needed.
    python3 ANI_Linux/support/governor/tests/test_names.py
"""
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
GOV = os.path.dirname(HERE)
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(GOV)))
T = tempfile.mkdtemp()
MEM, KEY = os.path.join(T, "memory"), os.path.join(T, "key")
os.makedirs(MEM)
FAKE_AGE = os.path.join(ROOT, ".github", "tests", "fake_age.sh")
os.chmod(FAKE_AGE, 0o755)
os.environ.update(ANI_MEMORY_DIR=MEM, ANI_KEY_FILE=KEY, ANI_AGE=FAKE_AGE)
sys.path.insert(0, GOV)
import memory  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


def name_of(text):
    return dict(memory.find_facts(text)).get("name")


# Names that must be picked up, per language. --------------------------------------------------------------------
FOUND = {
    "en": [("my name is Phil", "Phil"), ("call me Alex", "Alex"), ("I'm Jordan", "Jordan"), ("I am Jordan", "Jordan"),
           ("Hi, I'm Jordan, nice to meet you", "Jordan"), ("call me Sam instead", "Sam"),
           ("actually call me Sam now", "Sam"), ("my name is now Robin", "Robin"),
           ("change my name to Robin", "Robin"), ("rename me to Robin", "Robin"), ("My name is Sam Smith.", "Sam Smith"),
           ("my name is phil and I like growing tomatoes", "Phil"), ("My name’s Ana", "Ana")],
    "es": [("me llamo Carlos", "Carlos"), ("Me llamo Carlos García", "Carlos García"), ("Hola, soy Lucía", "Lucía"),
           ("mi nombre es Ana", "Ana"), ("llámame Pepe", "Pepe")],
    "fr": [("je m'appelle Marie", "Marie"), ("Je m’appelle Jean Dupont", "Jean Dupont"),
           ("Bonjour, je suis Claire", "Claire"), ("appelle-moi Luc", "Luc")],
    "pt": [("meu nome é João", "João"), ("me chamo Ana", "Ana"), ("Oi, eu sou Pedro", "Pedro")],
    "it": [("mi chiamo Giulia", "Giulia"), ("il mio nome è Marco Rossi", "Marco Rossi"), ("Ciao, sono Luca", "Luca"),
           ("chiamami Gio", "Gio")],
    "de": [("ich heiße Jonas", "Jonas"), ("Mein Name ist Anna Schmidt", "Anna Schmidt"), ("Hallo, ich bin Lena", "Lena"),
           ("nenn mich Max", "Max")],
    "id": [("nama saya Budi", "Budi"), ("Nama saya adalah Siti", "Siti"), ("panggil aku Dewi", "Dewi")],
    "ru": [("меня зовут Иван", "Иван"), ("Меня зовут Анна Петрова", "Анна Петрова"), ("Привет, я Олег", "Олег")],
    "ar": [("اسمي أحمد", "أحمد"), ("مرحبا، اسمي هو فاطمة", "فاطمة")],
    "fa": [("اسم من سارا است", "سارا"), ("اسمم علی است", "علی")],
    "hi": [("मेरा नाम राहुल है", "राहुल"), ("मेरा नाम प्रिया शर्मा है", "प्रिया शर्मा")],
    "zh": [("我叫李明。", "李明"), ("我的名字是王芳", "王芳"), ("叫我小王吧，", "小王")],
    "ja": [("私の名前は田中です。", "田中"), ("はじめまして、佐藤と申します", "佐藤")],
    "ko": [("제 이름은 민수입니다", "민수"), ("내 이름은 지영이야", "지영"), ("김민준이라고 합니다", "김민준")],
}
# Things that are NOT names, per language: time words, states, small words, questions. -----------------------------
NOT_FOUND = {
    "en": ["I'm tired", "I am going home", "I'm not sure", "I am hungry", "call me tonight", "call me later",
           "call me at 416-555-1234", "call me when you are ready", "Call me Tomorrow", "what is my name?",
           "you are slow right now", "I'll call you Bob", "I'm OK", "I'm Canadian", "I'm Sorry", "Soy Sauce is great"],
    "es": ["soy de México", "estoy cansado", "llámame mañana", "llámame luego", "¿cómo me llamo?", "soy profesor"],
    "fr": ["je suis fatigué", "appelle-moi demain", "je suis prêt", "Je suis Désolé"],
    "pt": ["eu sou do Brasil", "me chame amanhã", "sou professor", "não sei"],
    "it": ["sono stanco", "chiamami domani", "sono qui", "Sono Stanco", "Sono Italiano"],
    "de": ["ich bin müde", "Ich bin Lehrer", "nenn mich morgen", "ich bin hier", "Ich bin Deutscher"],
    "id": ["saya capek", "panggil aku besok", "aku lapar", "Saya Indonesia"],
    "ru": ["я устал", "зови меня завтра", "я здесь"],
    "ar": ["كيف حالك؟", "ناديني غدا"],
    "fa": ["حالم خوب است", "اسم من چیست؟"],
    "hi": ["मैं ठीक हूँ", "मेरा नाम क्या है?"],
    "zh": ["我是学生", "我叫什么名字？", "叫我明天再来"],
    "ja": ["私は学生です", "名前は何ですか？"],
    "ko": ["저는 학생입니다", "제 이름은 뭐예요?"],
}
langs = json.load(open(os.path.join(GOV, "manifest.json")))["languages"]
check("every manifest language has name cases", sorted(langs) == sorted(FOUND) == sorted(NOT_FOUND),
      (sorted(langs), sorted(FOUND)))
for lang in langs:
    for text, want in FOUND.get(lang, []):
        got = name_of(text)
        check("[%s] name from %r -> %r" % (lang, text, want), got == want, got)
    for text in NOT_FOUND.get(lang, []):
        got = name_of(text)
        check("[%s] no name from %r" % (lang, text), got is None, got)

# "that's not my name", in each language: the stored name is cleared; a new one in the same message replaces it. --
WRONG = {"en": "that's not my name", "es": "ese no es mi nombre", "fr": "ce n'est pas mon nom",
         "pt": "esse não é o meu nome", "it": "non è il mio nome", "de": "das ist nicht mein Name",
         "id": "itu bukan nama saya", "ru": "это не моё имя", "ar": "هذا ليس اسمي", "fa": "این اسم من نیست",
         "hi": "यह मेरा नाम नहीं है", "zh": "这不是我的名字", "ja": "それは私の名前じゃない", "ko": "그건 제 이름이 아니에요"}
check("every manifest language has a 'not my name' case", sorted(WRONG) == sorted(langs))
for lang in langs:
    got = memory.find_facts(WRONG[lang])
    check("[%s] %r means the name is wrong" % (lang, WRONG[lang]), got == [("name", "")], got)
for text, want in [("that's not my name, it's Robin", "Robin"), ("my name is not Bob", ""),
                   ("no me llamo Carlos, me llamo Juan", "Juan"), ("我不叫小王，我叫小李", "小李"),
                   ("ich heiße nicht Bob, ich heiße Tom", "Tom")]:
    got = name_of(text)
    check("correction %r -> %r" % (text, want), got == want, got)

# Storage: correction clears, rename replaces, no duplicate note for the name. --------------------------------------
with open(KEY, "w") as f:
    f.write("AGE-SECRET-KEY-TEST\n")
m = memory.Memory()
m.save_turn("my name is Bob", "Hello Bob.")
check("name stored", memory.Memory().name() == "Bob", memory.Memory().name())
m.save_turn("that's not my name", "Sorry, what is it?")
check("'that's not my name' clears the stored name", memory.Memory().name() == "", memory.Memory().name())
m.save_turn("call me tonight", "OK.")
check("'call me tonight' stores no name", memory.Memory().name() == "", memory.Memory().name())
m.save_turn("My name is Sam Smith.", "Hello Sam.")
check("full two-word name stored", memory.Memory().name() == "Sam Smith", memory.Memory().name())
m.save_turn("change my name to Robin", "OK Robin.")
check("rename replaces the old name, one name line", memory.Memory().name() == "Robin"
      and sum(1 for l in memory.Memory().facts if memory.parse(l)[1] == "name") == 1, memory.Memory().facts)
m.save_turn("Please remember that my name is Sam.", "I will.")
facts = memory.Memory().facts
check("'remember that my name is Sam' is stored once, as the name", memory.Memory().name() == "Sam"
      and not any("my name" in memory.parse(l)[2].lower() for l in facts), facts)
got = memory.find_facts("remember that my name is Sam and my sister is Kate")
check("other things in the same 'remember' are still kept", ("name", "Sam") in got
      and any(k == "note" and "sister is Kate" in t for k, t in got), got)
check("governor code has no non-name regression: plain 'remember that' note kept",
      memory.find_facts("Remember that my sister lives in Ottawa.") == [("note", "my sister lives in Ottawa")])

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
