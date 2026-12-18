"""The pre-answer gate. Runs BEFORE the model answers anything.

For every message it works out (1) what the person wants (intent), (2) the language they wrote in, and (3) the
format they asked for. Then it decides: let the model answer, or give a fixed plain reply. Plain rules, no model,
except for an unclear request, where the governor asks the model one short constrained question (see governor.py).
"""
import re

INTENTS = ("chat", "internet", "files", "computer", "speech", "permission")

# --- intent rules: whole words or phrases, lower case. A few languages; the rest falls to the model check. -------
RULES = {
    # Asking ANI to wipe its memory. The pod never erases memory (task c03b3ea8); the person does, on the host, with
    # ani-memory delete (memory.sh) or the uninstaller.
    "forget": [r"\bforget (everything|all|me|what)\b",
               r"\b(erase|delete|wipe|clear) (your|all|the|my|all (of )?(your|my|the)) (memory|memories|chats?|history)\b", r"\bolvida(r)? todo\b", r"\boublie(r)? tout\b",
               r"\bvergiss alles\b"],
    # Asking ANI to change what it is allowed to do. ANI never changes its own permissions: it names the command
    # the person can run (the ani-permissions program, outside the pod). See permission_reply().
    "permission": [r"\b(allow|permit|authori[sz]e) you\b", r"\bgive you (access|permission)",
                   r"\blet you (use|see|read|look|access|open|go|search|browse|have|into|on)\b",
                   r"\bpermissions?\b", r"\b(turn|switch) (on|off) (the |your )?(internet|files?|access)\b"],
    "speech": [r"\bspeak\b", r"\bsay (it|that|this) (out )?loud", r"\bout loud\b", r"\baloud\b", r"\bvoice\b",
               r"\btalk to me\b", r"\bread (it|this|that) to me\b", r"\bhabla(r)?\b", r"\ben voz alta\b",
               r"\bà voix haute\b", r"\bparle(r|z)?\b", r"\bvorlesen\b", r"\blaut\b", r"\bsprich\b"],
    "internet": [r"\binternet\b", r"\bonline\b", r"\bweb\b", r"\bwebsite\b", r"https?://", r"\bwww\.",
                 r"\blook (it|this|that)? ?up\b", r"\bsearch\b", r"\bgoogle\b", r"\bbrowse\b",
                 r"\bweather\b", r"\bnews\b", r"\bstock price\b", r"\bbusca(r)?\b", r"\ben línea\b",
                 r"\bcherche(r)?\b", r"\ben ligne\b", r"\bsuche\b", r"\bnachschlagen\b", r"\bwetter\b",
                 r"\bclima\b", r"\bmétéo\b", r"\bnoticias\b"],
    "files": [r"\bfiles?\b", r"\bfolders?\b", r"\bdocuments?\b", r"\bmy (photos|pictures|downloads|desktop)\b",
              r"\b\w+\.(pdf|docx?|txt|csv|xlsx?|jpe?g|png)\b", r"\barchivos?\b", r"\bfichiers?\b",
              r"\bdatei(en)?\b", r"\bdossiers?\b", r"\bordner\b"],
    "computer": [r"\binstall\b", r"\buninstall\b", r"\bshut ?down\b", r"\brestart (my|the) (computer|pc)\b",
                 r"\b(open|launch|start|close) (the |my )?(app|program|browser|terminal|settings)\b",
                 r"\bon my (computer|pc|laptop|mac)\b", r"\brun (this|the|a) (command|program|script)\b",
                 r"\bclick\b", r"\binstala(r)?\b", r"\binstaller\b", r"\binstallieren\b"],
}
# Taking a permission back: checked before the "allow" rules, inside a permission request or on its own.
REVOKE = [r"\b(don'?t|do not|never) (let|allow) you\b", r"\bstop (using|going on) (the )?(internet|web)\b", r"\b(revoke|take away|disallow|forbid|block)\b",
          r"\b(stop|disable|remove|turn off|switch off)\b[^.?!]*\b(you|your)\b[^.?!]*"
          r"\b(internet|online|web|files?|folders?|documents?|access)\b",
          r"\b(turn|switch) off (the |your )?(internet|files?|access)\b"]
REVOKE_C = [re.compile(p, re.I) for p in REVOKE]
# Words that might need a capability, or might not ("check my grammar", "find a word for..."): ask the model.
UNCLEAR = [r"\bcheck\b", r"\bfind\b", r"\bdownload\b", r"\bsend\b", r"\bopen\b", r"\bsave\b", r"\bemail\b",
           r"\blatest\b", r"\btoday'?s\b", r"\bright now\b"]
COMPILED = {k: [re.compile(p, re.I) for p in v] for k, v in RULES.items()}
UNCLEAR_C = [re.compile(p, re.I) for p in UNCLEAR]


def classify(text):
    """One of INTENTS, or "unclear"."""
    if any(p.search(text) for p in REVOKE_C):
        return "permission"
    for intent in ("forget", "permission", "speech", "internet", "files", "computer"):
        if any(p.search(text) for p in COMPILED[intent]):
            return intent
    if any(p.search(text) for p in UNCLEAR_C):
        return "unclear"
    return "chat"


# --- language ----------------------------------------------------------------------------------------------------
LANG_NAMES = {"en": "English", "es": "Spanish", "fr": "French", "pt": "Portuguese", "zh": "Chinese (Simplified)",
              "hi": "Hindi", "ar": "Arabic", "fa": "Persian", "ru": "Russian", "id": "Indonesian", "de": "German",
              "ja": "Japanese", "ko": "Korean", "it": "Italian"}
STOP = {
    "en": "the you what who how is are i my me can do your and of to it this that please a an for at in on with "
          "from about be have has will should would there some any one give tell need not all or if get why when where",
    "es": "el la los las qué que quién quien cómo como eres es mi me puedes por favor y de un una hola gracias",
    "fr": "le la les qui que quoi comment es tu je mon moi peux vous et de un une bonjour merci est",
    "pt": "o a os as quem que como você voce é eu meu me pode por favor e de um uma olá obrigado não",
    "de": "der die das wer was wie bist du ich mein mich kannst und ist ein eine bitte hallo danke nicht",
    "it": "il lo la chi che cosa come sei io mio mi puoi per favore e di un una ciao grazie non",
    "id": "apa siapa bagaimana kamu anda saya aku bisa tolong dan yang ini itu halo terima kasih tidak",
}
STOP = {k: set(v.split()) for k, v in STOP.items()}


def language(text):
    """Best guess at the language of what the person typed: a code from LANG_NAMES."""
    if re.search(r"[぀-ヿ]", text):
        return "ja"
    if re.search(r"[가-힯]", text):
        return "ko"
    if re.search(r"[一-鿿]", text):
        return "zh"
    if re.search(r"[ऀ-ॿ]", text):
        return "hi"
    if re.search(r"[Ѐ-ӿ]", text):
        return "ru"
    if re.search(r"[؀-ۿ]", text):
        return "fa" if re.search(r"[پچژگ]|ی", text) else "ar"
    words = re.findall(r"[^\W\d_]+", text.lower())
    if re.search(r"[¿¡ñ]", text):
        return "es"
    if re.search(r"[ß]|\b\w*[äöü]\w*\b", text.lower()) and not re.search(r"[ãõç]", text.lower()):
        return "de"
    scores = {k: sum(w in s for w in words) for k, s in STOP.items()}
    best = max(scores, key=lambda k: (scores[k], k == "en"))
    return best if scores[best] > 0 else "en"


# --- fixed replies -----------------------------------------------------------------------------------------------
# English is the source wording (Phil 2026-12-13). Translations exist for some languages; the rest are UNFINISHED
# and fall back to English (see the build notes).
FIXED = {
    "speech": {"en": "To speak, I need to upgrade to the newer version of ANI.",
               "es": "Para hablar, necesito actualizarme a la versión más nueva de ANI.",
               "fr": "Pour parler, je dois passer à la nouvelle version d'ANI.",
               "de": "Um zu sprechen, muss ich auf die neuere Version von ANI aktualisieren.",
               "pt": "Para falar, preciso atualizar para a versão mais nova do ANI.",
               "it": "Per parlare, devo aggiornarmi alla versione più recente di ANI."},
    "internet_upgrade": {"en": "To use the internet, I need to upgrade to the newer version of ANI.",
                         "es": "Para usar internet, necesito actualizarme a la versión más nueva de ANI.",
                         "fr": "Pour utiliser internet, je dois passer à la nouvelle version d'ANI.",
                         "de": "Um das Internet zu nutzen, muss ich auf die neuere Version von ANI aktualisieren.",
                         "pt": "Para usar a internet, preciso atualizar para a versão mais nova do ANI.",
                         "it": "Per usare internet, devo aggiornarmi alla versione più recente di ANI."},
    "internet_off": {"en": "Right now I can't use the internet.",
                     "es": "Ahora mismo no puedo usar internet.",
                     "fr": "Pour l'instant, je ne peux pas utiliser internet.",
                     "de": "Im Moment kann ich das Internet nicht nutzen.",
                     "pt": "Agora não consigo usar a internet.",
                     "it": "Al momento non posso usare internet."},
    "files_off": {"en": "Right now I can't see your files.",
                  "es": "Ahora mismo no puedo ver tus archivos.",
                  "fr": "Pour l'instant, je ne peux pas voir vos fichiers.",
                  "de": "Im Moment kann ich deine Dateien nicht sehen.",
                  "pt": "Agora não consigo ver seus arquivos.",
                  "it": "Al momento non posso vedere i tuoi file."},
    "computer_off": {"en": "Right now I can't do things on your computer.",
                     "es": "Ahora mismo no puedo hacer cosas en tu computadora.",
                     "fr": "Pour l'instant, je ne peux rien faire sur votre ordinateur.",
                     "de": "Im Moment kann ich auf deinem Computer nichts tun.",
                     "pt": "Agora não consigo fazer coisas no seu computador.",
                     "it": "Al momento non posso fare cose sul tuo computer."},
    "forget": {"en": "I can't erase my memory myself. To delete it, run this in a terminal: ani-memory delete",
               "es": "No puedo borrar mi memoria yo mismo. Para eliminarla, ejecuta esto en una terminal: ani-memory delete",
               "fr": "Je ne peux pas effacer ma mémoire moi-même. Pour la supprimer, lancez ceci dans un terminal : ani-memory delete",
               "de": "Ich kann mein Gedächtnis nicht selbst löschen. Zum Löschen dies im Terminal ausführen: ani-memory delete",
               "pt": "Não consigo apagar minha memória sozinho. Para apagá-la, execute isto num terminal: ani-memory delete",
               "it": "Non posso cancellare la mia memoria da solo. Per eliminarla, esegui questo in un terminale: ani-memory delete"},
    "unsure": {"en": "I'm not sure if I can do that. Let me check.",
               "es": "No estoy seguro de poder hacer eso. Déjame comprobarlo.",
               "fr": "Je ne suis pas sûr de pouvoir le faire. Je vérifie.",
               "de": "Ich bin nicht sicher, ob ich das kann. Ich prüfe das.",
               "pt": "Não tenho certeza se consigo fazer isso. Deixe-me verificar.",
               "it": "Non sono sicuro di poterlo fare. Controllo."},
}
for _k, _v in {
    "files_upgrade": "To read your files, I need to upgrade to the newer version of ANI.",
    "perm_internet_allow": "I can't change my own permissions. To let me use the internet, run this in a "
                           "terminal: ani-permissions allow internet",
    "perm_internet_revoke": "I can't change my own permissions. To stop me using the internet, run this in a "
                            "terminal: ani-permissions revoke internet",
    "perm_files_allow": "I can't change my own permissions. To let me read a folder, run this in a terminal: "
                        "ani-permissions allow files {folder}",
    "perm_files_revoke": "I can't change my own permissions. To stop me reading your folders, run this in a "
                         "terminal: ani-permissions revoke files",
    "perm_computer": "This version of ANI can't do things on your computer, even with your permission.",
    "perm_show": "I can't change my own permissions. To see them, run this in a terminal: ani-permissions show",
}.items():
    FIXED[_k] = {"en": _v}       # English only so far: other languages fall back to English (build notes)

# Folder words a person may name in a request, and the folder the command then shows.
FOLDERS = [(re.compile(r"(~/[^\s,;?!'\"]+|/(home|mnt|media|srv)/[^\s,;?!'\"]+)"), None),
           (re.compile(r"\b(documents?|docs)\b", re.I), "~/Documents"),
           (re.compile(r"\bdownloads?\b", re.I), "~/Downloads"),
           (re.compile(r"\bdesktop\b", re.I), "~/Desktop"),
           (re.compile(r"\b(pictures|photos)\b", re.I), "~/Pictures"),
           (re.compile(r"\bmusic\b", re.I), "~/Music"),
           (re.compile(r"\bvideos?\b", re.I), "~/Videos")]


def permission_reply(text, lang):
    """The fixed reply to a request to allow or take back an ability. ANI only names the command; the person runs
    it. Never "allowed" by ANI itself."""
    if any(p.search(text) for p in COMPILED["speech"]):
        return fixed("speech", lang)
    what = next((n for n in ("internet", "files", "computer") if any(p.search(text) for p in COMPILED[n])), None)
    if what is None and FOLDERS[0][0].search(text):
        what = "files"
    revoke = any(p.search(text) for p in REVOKE_C)
    if what == "computer":
        return fixed("perm_computer", lang)
    if what == "internet":
        return fixed("perm_internet_revoke" if revoke else "perm_internet_allow", lang)
    if what == "files":
        if revoke:
            return fixed("perm_files_revoke", lang)
        folder = "~/Documents"
        for rx, name in FOLDERS:
            m = rx.search(text)
            if m:
                folder = name or m.group(1).rstrip(".")
                break
        return fixed("perm_files_allow", lang).format(folder=folder)
    return fixed("perm_show", lang)


# Tools this version has, per capability. Internet is used for updates only: no web lookup tool yet.
TOOLS = {"internet": False, "files": False, "computer": False}


def fixed(key, lang):
    return FIXED[key].get(lang, FIXED[key]["en"])


def decide(intent, caps, lang, formats=("typed",), text=""):
    """None = the model may answer. Otherwise the fixed reply to give instead. caps is {name: (on, reason)}."""
    if intent == "permission":
        return permission_reply(text, lang)
    if intent == "speech":
        return None if "spoken" in formats else fixed("speech", lang)
    if intent == "chat":
        return None
    if intent == "forget":
        return fixed("forget", lang)
    on = caps.get(intent, (False, ""))[0]
    if not on:
        return fixed(intent + "_off", lang)
    if not TOOLS.get(intent):
        # Allowed and working, but this version has no tool that does it.
        if intent in ("internet", "files"):
            return fixed(intent + "_upgrade", lang)
        return fixed(intent + "_off", lang)
    return None
