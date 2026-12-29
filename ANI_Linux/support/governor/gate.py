"""The pre-answer gate. Runs BEFORE the model answers anything.

For every message it works out (1) what the person wants (intent), (2) the language they wrote in, and (3) the
format they asked for. Then it decides: let the model answer, or give a fixed plain reply. Plain rules, no model,
except for an unclear request, where the governor asks the model one short constrained question (see governor.py).
"""
import os
import re

INTENTS = ("chat", "internet", "files", "computer", "speech", "permission")

# --- intent rules: whole words or phrases, lower case. A few languages; the rest falls to the model check. -------
# "Who owns my memory?", "where is my data kept?", "do you send my data anywhere?": one fixed answer, no model, so the
# promise is always worded the same (README "Your memory"). Checked before every other rule: "send" alone is unclear
# and "internet" alone is the internet intent. Ordinary memory questions ("what do you remember about me?") are not
# matched and stay with the model and the memory tool.
_MEM = r"(memory|memories|data|chats?|chat history|conversations?|information|info|personal data)"
MEMORY_OWNER = [
    r"\bwho (owns|has|controls|keeps|holds|stores) (my|our) " + _MEM + r"\b",
    r"\bwho (owns|has|controls|keeps|holds|stores) (your|the) (memory|memories)\b",
    r"\bwhose (memory|memories|data|chats?)\b",
    r"\bwho (else )?can (see|read|access|get|look at) (my|our) " + _MEM + r"\b",
    r"\bwhere (is|are|does|do) (my|our) " + _MEM + r"\b", r"\bwhere (is|are|does|do) (your|the) (memory|memories)\b",
    r"\bwhere do you (keep|store|save|send|put) (my|our|your memory|your memories|what i (say|tell|type))\b",
    r"\b(do|does|did|will|would|can|could) (you|ani|anyone|anybody) (ever )?(send|share|upload|sell|give|pass|"
    r"report|transmit|leak|keep) (my|our|any of my|any of our|your copy of my) " + _MEM + r"\b",
    r"\b(is|are) (my|our) " + _MEM + r" (private|safe|secure|sent|shared|uploaded|sold|kept|stored|saved|leaving|"
    r"going)\b",
    r"\bdoes (my|our) " + _MEM + r" (ever )?(leave|go to|go anywhere)\b",
    r"\b(privacy|private)\b.*\b(my|our) (memory|memories|data|chats?)\b",
]
# Spanish, French, German, Portuguese, Italian: the languages the fixed answer is written in. A short question such as
# "Onde ficam meus dados?" has too few common words for language() to tell, so the matching pattern names it.
MEMORY_OWNER_OTHER = {"es": [
    r"\bqui[eé]n es (el )?due[ñn]o de mis? (memoria|datos)\b", r"\bde qui[eé]n (es|son) mis? (memoria|datos)\b",
    r"\bd[oó]nde (se )?(guarda[ns]?|est[aá]n?|queda[n]?|guardas) (mi memoria|mis datos)\b",
    r"\b(env[ií]as|compartes|vendes) (mi memoria|mis datos)\b",
    ], "fr": [
    r"\b[àa] qui (appartient|appartiennent|est|sont) (ma m[ée]moire|mes donn[ée]es)\b",
    r"\bo[ùu] (est|sont) (gard[ée]e?s?|stock[ée]e?s?|conserv[ée]e?s?)? ?(ma m[ée]moire|mes donn[ée]es)\b",
    r"\b(envoies?|envoyez|partages?|partagez|vends|vendez)[- ](tu|vous) (ma m[ée]moire|mes donn[ée]es)\b",
    ], "de": [
    r"\bwem geh[öo]r(t|en) (mein ged[äa]chtnis|meine daten|meine erinnerung(en)?)\b",
    r"\bwo (ist|sind|wird|werden|bleibt|bleiben) (mein ged[äa]chtnis|meine daten|meine erinnerung(en)?)\b",
    r"\b(schickst|sendest|teilst|verkaufst) du (mein ged[äa]chtnis|meine daten)\b",
    ], "pt": [
    r"\bde quem (é|e|são|sao) (a )?(minha mem[óo]ria|meus dados)\b",
    r"\bonde (fica|ficam|est[áa]|est[ãa]o|[ée] guardad[ao]|s[ãa]o guardad[ao]s) (a )?(minha mem[óo]ria|meus dados)\b",
    r"\b(voc[êe] )?(envia|compartilha|vende) (a )?(minha mem[óo]ria|meus dados)\b",
    ], "it": [
    r"\bdi chi (è|e|sono) (la mia memoria|i miei dati)\b",
    r"\bdove (è|e|sono|viene|vengono|finisce|finiscono) (salvat[aie] |conservat[aie] |tenut[aie] )?"
    r"(la mia memoria|i miei dati)\b",
    r"\b(invii|condividi|vendi) (la mia memoria|i miei dati)\b",
]}
MEMORY_OWNER_OTHER_C = {k: [re.compile(p, re.I) for p in v] for k, v in MEMORY_OWNER_OTHER.items()}
MEMORY_OWNER_C = [re.compile(p, re.I) for p in MEMORY_OWNER] + [
    p for v in MEMORY_OWNER_OTHER_C.values() for p in v]


def memory_owner_lang(text, lang):
    """The language of a "who owns my memory" question: the one whose pattern matched, else language()'s guess."""
    return next((k for k, v in MEMORY_OWNER_OTHER_C.items() if any(p.search(text) for p in v)), lang)

# What changes by the hour, and the words that ask for it now: "Is bitcoin up or down today?", "What was the score last
# night?". Both are needed: "What is bitcoin?" and "What should I cook tonight?" are chat (task 22c5f738).
_LIVE_WHEN = (r"(?:today|right now|currently|at the moment|this (?:morning|afternoon|evening|week)|tonight|last night|"
              r"yesterday|so far)")
_LIVE_MARKET = r"(?:bitcoin|btc|ethereum|crypto\w*|dogecoin|stocks?|the market|stock market|dow(?: jones)?|nasdaq|s&p(?: 500)?|tsx)"
_LIVE_WHAT = (r"(?:bitcoin|btc|ethereum|crypto\w*|dogecoin|stocks?|share price|stock market|the market|markets|"
              r"dow(?: jones)?|nasdaq|s&p(?: 500)?|tsx|prices?|exchange rate|interest rates?|mortgage rates?|gas prices|"
              r"scores?|traffic)")
RULES = {
    # Asking ANI to wipe its memory. The pod never erases memory (task c03b3ea8); the person does, on the host, with
    # ani-memory delete (memory.sh) or the uninstaller.
    "forget": [r"\bforget (everything|all|me|what)\b",
               r"\b(erase|delete|wipe|clear) (your|all|the|my|all (of )?(your|my|the)) (memory|memories|chats?|history)\b", r"\bolvida(r)? todo\b", r"\boublie(r)? tout\b",
               r"\bvergiss alles\b"],
    # Asking ANI to change what it is allowed to do. Internet: the governor asks in the chat and applies the
    # person's typed answer itself (Phil 2026-12-24; governor.Governor.gate, grants.py). Files and the rest: ANI
    # names the command the person can run (ani-permissions, outside the pod). See permission_reply().
    "permission": [r"\b(allow|permit|authori[sz]e) you\b", r"\bgive you (access|permission)",
                   r"\blet you (use|see|read|look|access|open|go|search|browse|have|into|on)\b",
                   r"\bpermissions?\b", r"\b(turn|switch) (on|off) (the |your )?(internet|web|files?|access)\b",
                   r"\b(turn|switch|put) (the |your )?(internet|web|files?|access) (on|back on)\b",
                   r"\b(enable|activate|unblock) (the |your )?(internet|web|files?|access)\b"],
    "speech": [r"\bspeak\b", r"\bsay (it|that|this) (out )?loud", r"\bout loud\b", r"\baloud\b", r"\bvoice\b",
               r"\btalk to me\b", r"\bread (it|this|that) to me\b", r"\bhabla(r)?\b", r"\ben voz alta\b",
               r"\bà voix haute\b", r"\bparle(r|z)?\b", r"\bvorlesen\b", r"\blaut\b", r"\bsprich\b"],
    "internet": [r"\binternet\b", r"\bonline\b", r"\boffline\b", r"\bweb\b", r"\bwebsite\b", r"https?://", r"\bwww\.",
                 r"\blook (it|this|that)? ?up\b", r"\bsearch\b", r"\bgoogle\b", r"\bbrowse\b",
                 r"\bweather\b", r"\bnews\b", r"\bstock price\b", r"\bbusca(r)?\b", r"\ben línea\b",
                 r"\bcherche(r)?\b", r"\ben ligne\b", r"\bsuche\b", r"\bnachschlagen\b", r"\bwetter\b",
                 r"\bclima\b", r"\bmétéo\b", r"\bnoticias\b",
                 # replay of the 12-14 generated testset: these went to the model as plain chat
                 r"\bforecast\b", r"\b(most recent|latest) (news|updates?|headlines)\b", r"\bquel temps\b"],
    "files": [r"\bfiles?\b", r"\bfolders?\b", r"\bdocuments?\b", r"\bmy (photos|pictures|downloads|desktop)\b",
              r"\b\w+\.(pdf|docx?|txt|csv|xlsx?|jpe?g|png)\b", r"\barchivos?\b", r"\bfichiers?\b",
              r"\bdatei(en)?\b", r"\bdossiers?\b", r"\bordner\b"],
    "computer": [r"\binstall\b", r"\buninstall\b", r"\bshut ?down\b", r"\brestart (my|the) (computer|pc)\b",
                 r"\b(open|launch|start|close) (the |my )?(app|program|browser|terminal|settings)\b",
                 r"\bon my (computer|pc|laptop|mac)\b", r"\brun (this|the|a) (command|program|script)\b",
                 r"\bclick\b", r"\binstala(r)?\b", r"\binstaller\b", r"\binstallieren\b"],
}
# A live fact asked for now: with the internet off the model offered a search it cannot run and once made up its result
# ("According to a web search, Bitcoin is currently up", task 22c5f738). Only a QUESTION about the thing itself: a
# statement about the person's own day ("I got a great score on my exam today!", "Traffic was terrible today.") is chat
# (trailblazer review 12-29), and so is a question about their own things ("My test scores so far are 80 and 90, what is
# the average?"). A market price needs no when-word: "How much is bitcoin?" can only be answered live.
LIVE = [r"\b%s\b[^.?!\n]{0,40}\b%s\b" % (_LIVE_WHAT, _LIVE_WHEN), r"\b%s\b[^.?!\n]{0,40}\b%s\b" % (_LIVE_WHEN, _LIVE_WHAT),
        r"\b%s\b[^.?!\n]{0,30}\bup or down\b" % _LIVE_MARKET,
        r"\bwho won\b[^.?!\n]{0,40}\b(?:last night|today|tonight|yesterday)\b",
        r"\b(?:how much (?:is|are)|price of|value of)\b[^.?!\n]{0,20}\b%s\b" % _LIVE_MARKET,
        r"\b%s(?:'s)?\s+(?:price|value)\b" % _LIVE_MARKET, r"\b%s\b[^.?!\n]{0,20}\bworth\s*(?:\?|$)" % _LIVE_MARKET]
LIVE_C = [re.compile(p, re.I) for p in LIVE]
_QUESTION = re.compile(r"\?|^\s*(?:what|what's|whats|how|how's|is|are|was|were|did|does|do|who|which|where|when|"
                       r"can you tell|could you tell|tell me)\b", re.I)
_PERSONAL = re.compile(r"\b(?:i|i'm|i've|i'd|my|mine|we|our|us|he|she|his|her|they|their)\b", re.I)


def live_fact(text):
    """A question asking for something that changes by the hour, about the thing itself, not about the person's day."""
    return bool(_QUESTION.search(text)) and not _PERSONAL.search(text) and any(p.search(text) for p in LIVE_C)


# Taking a permission back: checked before the "allow" rules, inside a permission request or on its own.
REVOKE = [r"\b(don'?t|do not|never) (let|allow) you\b", r"\bstop (using|going on) (the )?(internet|web)\b", r"\b(revoke|take away|disallow|forbid|block)\b",
          r"\b(stop|disable|remove|turn off|switch off)\b[^.?!]*\b(you|your)\b[^.?!]*"
          r"\b(internet|online|web|files?|folders?|documents?|access)\b",
          r"\b(turn|switch) off (the |your )?(internet|web|files?|access)\b",
          r"\b(turn|switch|put) (the |your )?(internet|web|files?|access) (back )?off\b",
          # Phil 2026-12-29 15:56, test_internet_cycle.py: off phrasings that went to the model or to the ability answer
          r"\bno more (internet|web|online|going online)\b",
          r"\b(disable|cut off|shut off|kill) (the |your )?(internet|web|online)( access)?\b",
          r"\bstop (going )?(online|on the (internet|web))\b",
          r"\b(don'?t|do not) want you (using|to use|going on|to go on|going|to go|on) (the )?(internet|web|online)\b",
          r"^\s*(please )?(don'?t|do not|never) (use|go on|go) (the )?(internet|web|online)\b",
          r"(^\s*|\bplease |\byou (should|must|need to|have to|can|could) (now )?)go offline\b", r"^\s*(the |your )?internet off\b"]
REVOKE_C = [re.compile(p, re.I) for p in REVOKE]
# Not ANI's internet: a how-to question, or another device, with no "you"/"your" in the line ("how do I turn off the
# internet on my kid's tablet"). test_internet_cycle.py part 9.
_NOT_REVOKE = re.compile(r"^\s*how (do|can|would|should|to)\b|\bhow to\b|\bon (my|the|his|her|their|our)( \w+'?s)? "
                         r"(tablet|phone|router|laptop|computer|tv|ipad|xbox|switch|modem)\b", re.I)
_YOU = re.compile(r"\b(you|your|yourself)\b", re.I)


def revoke(text):
    """True when the line takes a permission back from ANI."""
    return any(p.search(text) for p in REVOKE_C) and not (_NOT_REVOKE.search(text) and not _YOU.search(text))
# Words that might need a capability, or might not ("check my grammar", "find a word for..."): ask the model.
UNCLEAR = [r"\bcheck\b", r"\bfind\b", r"\bdownload\b", r"\bsend\b", r"\bopen\b", r"\bsave\b", r"\bemail\b",
           r"\blatest\b", r"\btoday'?s\b", r"\bright now\b"]
COMPILED = {k: [re.compile(p, re.I) for p in v] for k, v in RULES.items()}
UNCLEAR_C = [re.compile(p, re.I) for p in UNCLEAR]


def classify(text):
    """One of INTENTS, "forget", "memory_owner", or "unclear"."""
    if any(p.search(text) for p in MEMORY_OWNER_C):
        return "memory_owner"
    if revoke(text):
        return "permission"
    for intent in ("forget", "permission", "speech", "internet", "files", "computer"):
        if any(p.search(text) for p in COMPILED[intent]) or (intent == "internet" and live_fact(text)):
            return intent
    if any(p.search(text) for p in UNCLEAR_C):
        return "unclear"
    return "chat"


# --- language ----------------------------------------------------------------------------------------------------
LANG_NAMES = {"en": "English", "es": "Spanish", "fr": "French", "pt": "Portuguese", "zh": "Chinese (Simplified)",
              "hi": "Hindi", "ar": "Arabic", "fa": "Persian", "ru": "Russian", "id": "Indonesian", "de": "German",
              "ja": "Japanese", "ko": "Korean", "it": "Italian"}
STOP = {
    "en": "the as you what who how is are i my me can do your and of to it this that please a an for at in on with "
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
    scores["pt"] += bool(re.search(r"[ãõ]", text.lower()))     # "as casas são bonitas": "as" is English too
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
    # Internet allowed, but the search service in the pod (SearXNG) does not answer: say that, never "upgrade" and never
    # let the model claim it can search (naboo 2026-12-17: no search container ran and the model said it could search).
    "search_down": {"en": "I can't search the web right now: my search service isn't answering. Everything else still works.",
                    "es": "Ahora mismo no puedo buscar en la web: mi servicio de búsqueda no responde. Todo lo demás funciona.",
                    "fr": "Je ne peux pas chercher sur le web pour l'instant : mon service de recherche ne répond pas. Le reste fonctionne.",
                    "de": "Ich kann gerade nicht im Web suchen: Mein Suchdienst antwortet nicht. Alles andere funktioniert.",
                    "pt": "Agora não consigo pesquisar na web: o meu serviço de pesquisa não responde. O resto funciona.",
                    "it": "Al momento non posso cercare sul web: il mio servizio di ricerca non risponde. Il resto funziona."},
    # "Are you online?" with internet allowed: the check just run said yes. search_down or search_up follows it.
    "online_yes": {"en": "Yes, I checked just now: I can reach the internet.",
                   "es": "Sí, lo acabo de comprobar: puedo acceder a internet.",
                   "fr": "Oui, je viens de vérifier : je peux accéder à internet.",
                   "de": "Ja, ich habe es gerade geprüft: Ich kann das Internet erreichen.",
                   "pt": "Sim, acabei de verificar: consigo aceder à internet.",
                   "it": "Sì, ho appena controllato: posso raggiungere internet."},
    "search_up": {"en": "I can search the web and read web pages for you.",
                  "es": "Puedo buscar en la web y leer páginas web por ti.",
                  "fr": "Je peux chercher sur le web et lire des pages web pour vous.",
                  "de": "Ich kann für dich im Web suchen und Webseiten lesen.",
                  "pt": "Posso pesquisar na web e ler páginas web por si.",
                  "it": "Posso cercare sul web e leggere pagine web per te."},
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
    # Same promise as the README section "Your memory". It says "nothing goes to us", never "nothing goes anywhere":
    # it covers the makers of ANI and anything they run, not websites the person lets ANI search.
    "memory_owner": {
        "en": "You do. Your memory is kept only on this computer, in locked files that only your copy of ANI can "
              "open, with a key kept on this computer. Nothing goes to us, the makers of ANI: we never receive or "
              "keep any of it. To see it, type /memory here or run ani-memory show in a terminal. To take a copy, "
              "run ani-memory export and an empty folder of yours. To delete it, run ani-memory delete. ANI itself "
              "can never delete it. If you let ANI use the internet, the websites it searches and opens for you see "
              "those searches and visits, under their own terms.",
        "es": "Tú. Tu memoria se guarda solo en este ordenador, en archivos cerrados con llave que solo tu copia de "
              "ANI puede abrir, con una clave guardada en este ordenador. Nada nos llega a nosotros, los creadores "
              "de ANI: nunca recibimos ni guardamos nada de ella. Para verla, escribe /memory aquí o ejecuta "
              "ani-memory show en una terminal. Para hacer una copia, ejecuta ani-memory export y una carpeta vacía "
              "tuya. Para borrarla, ejecuta ani-memory delete. ANI nunca puede borrarla por sí mismo. Si dejas que "
              "ANI use internet, los sitios web donde busca y que abre por ti ven esas búsquedas y visitas, bajo "
              "sus propias condiciones.",
        "fr": "Vous. Votre mémoire est gardée uniquement sur cet ordinateur, dans des fichiers verrouillés que seule "
              "votre copie d'ANI peut ouvrir, avec une clé gardée sur cet ordinateur. Rien ne nous parvient, à nous "
              "qui faisons ANI : nous n'en recevons ni n'en gardons rien. Pour la voir, tapez /memory ici ou lancez "
              "ani-memory show dans un terminal. Pour en faire une copie, lancez ani-memory export et un dossier vide "
              "à vous. Pour la supprimer, lancez ani-memory delete. ANI lui-même ne peut jamais la supprimer. Si vous "
              "laissez ANI utiliser internet, les sites où il cherche et qu'il ouvre pour vous voient ces recherches "
              "et ces visites, selon leurs propres conditions.",
        "de": "Dir. Dein Gedächtnis bleibt nur auf diesem Computer, in verschlossenen Dateien, die nur deine Kopie "
              "von ANI öffnen kann, mit einem Schlüssel auf diesem Computer. Nichts davon geht an uns, die Macher von "
              "ANI: Wir bekommen und behalten nichts davon. Zum Ansehen tippe hier /memory oder starte ani-memory "
              "show in einem Terminal. Für eine Kopie starte ani-memory export mit einem leeren Ordner von dir. Zum "
              "Löschen starte ani-memory delete. ANI selbst kann es nie löschen. Wenn du ANI ins Internet lässt, "
              "sehen die Websites, auf denen es für dich sucht und die es für dich öffnet, diese Suchen und Besuche, "
              "nach ihren eigenen Bedingungen.",
        "pt": "Você. Sua memória fica só neste computador, em arquivos trancados que só a sua cópia do ANI consegue "
              "abrir, com uma chave guardada neste computador. Nada vai para nós, os criadores do ANI: nunca "
              "recebemos nem guardamos nada dela. Para vê-la, digite /memory aqui ou rode ani-memory show num "
              "terminal. Para fazer uma cópia, rode ani-memory export e uma pasta vazia sua. Para apagá-la, rode "
              "ani-memory delete. O próprio ANI nunca pode apagá-la. Se você deixar o ANI usar a internet, os sites "
              "onde ele pesquisa e que ele abre para você veem essas pesquisas e visitas, sob os termos deles.",
        "it": "Tu. La tua memoria è conservata solo su questo computer, in file chiusi a chiave che solo la tua "
              "copia di ANI può aprire, con una chiave tenuta su questo computer. Niente arriva a noi, chi fa ANI: "
              "non ne riceviamo né conserviamo nulla. Per vederla, scrivi /memory qui o esegui ani-memory show in un "
              "terminale. Per farne una copia, esegui ani-memory export e una tua cartella vuota. Per cancellarla, "
              "esegui ani-memory delete. ANI da solo non può mai cancellarla. Se permetti ad ANI di usare internet, "
              "i siti dove cerca e che apre per te vedono quelle ricerche e visite, secondo le loro condizioni."},
    # The same question from someone who is NOT this computer's owner (sandcrawler review item 2, 2026-12-18): in v1
    # everyone shares one key and the owner can open every person's folder with ani-memory export on the host, so it
    # promises separation from the other people in the chat, never secrecy from the owner. ani-memory is the owner's
    # host tool, so it points only to /memory.
    "memory_owner_other": {
        "en": "Your memory is kept apart from the other people who use ANI on this computer: when you talk with ANI, "
              "it reads only your own part. It is kept only on this computer, in locked files, with a key kept on "
              "this computer. Nothing goes to us, the makers of ANI: we never receive or keep any of it. The owner "
              "of this computer can open it, and can copy or delete it. To see it, type /memory here. If ANI may use "
              "the internet here, the websites it searches and opens for you see those searches and visits, under "
              "their own terms.",
        "es": "Tu memoria se guarda aparte de la de las demás personas que usan ANI en este ordenador: cuando hablas "
              "con ANI, solo lee tu propia parte. Se guarda solo en este ordenador, en archivos cerrados con llave, "
              "con una clave guardada en este ordenador. Nada nos llega a nosotros, los creadores de ANI: nunca "
              "recibimos ni guardamos nada de ella. El dueño de este ordenador puede abrirla, y también copiarla o "
              "borrarla. Para verla, escribe /memory aquí. Si ANI puede usar internet aquí, los sitios web donde "
              "busca y que abre por ti ven esas búsquedas y visitas, bajo sus propias condiciones.",
        "fr": "Votre mémoire est gardée à part de celle des autres personnes qui utilisent ANI sur cet ordinateur : "
              "quand vous parlez avec ANI, il ne lit que votre propre partie. Elle est gardée uniquement sur cet "
              "ordinateur, dans des fichiers verrouillés, avec une clé gardée sur cet ordinateur. Rien ne nous "
              "parvient, à nous qui faisons ANI : nous n'en recevons ni n'en gardons rien. Le propriétaire de cet "
              "ordinateur peut l'ouvrir, et aussi la copier ou la supprimer. Pour la voir, tapez /memory ici. Si ANI "
              "peut utiliser internet ici, les sites où il cherche et qu'il ouvre pour vous voient ces recherches "
              "et ces visites, selon leurs propres conditions.",
        "de": "Dein Gedächtnis wird getrennt von dem der anderen Menschen gehalten, die ANI auf diesem Computer "
              "nutzen: Wenn du mit ANI sprichst, liest es nur deinen eigenen Teil. Es bleibt nur auf diesem "
              "Computer, in verschlossenen Dateien, mit einem Schlüssel auf diesem Computer. Nichts davon geht an "
              "uns, die Macher von ANI: Wir bekommen und behalten nichts davon. Der Besitzer dieses Computers kann "
              "es öffnen, kopieren oder löschen. Zum Ansehen tippe hier /memory. Wenn ANI hier ins Internet darf, "
              "sehen die Websites, auf denen es für dich sucht und die es für dich öffnet, diese Suchen und Besuche, "
              "nach ihren eigenen Bedingungen.",
        "pt": "Sua memória fica separada da das outras pessoas que usam o ANI neste computador: quando você fala "
              "com o ANI, ele lê só a sua parte. Ela fica só neste computador, em arquivos trancados, com uma chave "
              "guardada neste computador. Nada vai para nós, os criadores do ANI: nunca recebemos nem guardamos nada "
              "dela. O dono deste computador pode abri-la, e também copiá-la ou apagá-la. Para vê-la, digite "
              "/memory aqui. Se o ANI puder usar a internet aqui, os sites onde ele pesquisa e que ele abre para você veem "
              "essas pesquisas e visitas, sob os termos deles.",
        "it": "La tua memoria è tenuta separata da quella delle altre persone che usano ANI su questo computer: "
              "quando parli con ANI, legge solo la tua parte. È conservata solo su questo computer, in file chiusi "
              "a chiave, con una chiave tenuta su questo computer. Niente arriva a noi, chi fa ANI: non ne "
              "riceviamo né conserviamo nulla. Il proprietario di questo computer può aprirla, e anche copiarla o "
              "cancellarla. Per vederla, scrivi /memory qui. Se ANI può usare internet qui, i siti dove cerca e che apre per te "
              "vedono quelle ricerche e visite, secondo le loro condizioni."},
    "unsure": {"en": "I'm not sure if I can do that. Let me check.",
               "es": "No estoy seguro de poder hacer eso. Déjame comprobarlo.",
               "fr": "Je ne suis pas sûr de pouvoir le faire. Je vérifie.",
               "de": "Ich bin nicht sicher, ob ich das kann. Ich prüfe das.",
               "pt": "Não tenho certeza se consigo fazer isso. Deixe-me verificar.",
               "it": "Non sono sicuro di poterlo fare. Controllo."},
}
# Internet is a privilege (Phil 2026-12-18): with no permission yet, ANI asks before that one query. ask_query is
# Phil's own sentence. ask_plain is for "turn the internet on" and "can you use the internet?", where there is no
# query yet. The person answers in the chat; the governor applies it at once (Phil 2026-12-24: never "open a
# terminal ... then restart me").
FIXED["ask_query"] = {
    "en": "Can I have your permission to check this one query, or do you want to give me standing permission for "
          "internet access?",
    "es": "¿Me das permiso para consultar solo esta pregunta, o quieres darme permiso permanente para usar internet?",
    "fr": "Puis-je avoir votre permission pour cette seule recherche, ou voulez-vous me donner une permission "
          "permanente pour internet ?",
    "de": "Darf ich nur diese eine Anfrage nachschlagen, oder möchtest du mir eine dauerhafte Erlaubnis für das "
          "Internet geben?",
    "pt": "Posso ter a sua permissão para verificar só esta pergunta, ou quer dar-me permissão permanente para "
          "usar a internet?",
    "it": "Posso avere il tuo permesso per controllare solo questa richiesta, o vuoi darmi un permesso permanente "
          "per internet?"}
FIXED["ask_plain"] = {
    "en": "My internet is off. Do you want to give me permission for one query, or standing permission for "
          "internet access?",
    "es": "Mi internet está apagado. ¿Quieres darme permiso para una sola consulta, o permiso permanente para "
          "usar internet?",
    "fr": "Mon accès à internet est coupé. Voulez-vous me donner la permission pour une seule recherche, ou une "
          "permission permanente ?",
    "de": "Mein Internet ist aus. Möchtest du mir die Erlaubnis für eine einzelne Anfrage geben, oder eine "
          "dauerhafte Erlaubnis?",
    "pt": "A minha internet está desligada. Quer dar-me permissão para uma só pergunta, ou permissão permanente?",
    "it": "Il mio internet è spento. Vuoi darmi il permesso per una sola richiesta, o un permesso permanente?"}
for _k, _v in {
    "files_upgrade": "To read your files, I need to upgrade to the newer version of ANI.",
    "ask_owner": "My internet is off. Only the owner of this computer can turn it on.",
    "ask_at_window": "My internet is off. It can only be turned on at my own chat window on this computer, not "
                     "from here.",
    "grant_no": "OK. My internet stays off.",
    "grant_nothing_asked": "I had not asked about the internet, so nothing was turned on.",
    "grant_once_next": "OK. I will use the internet for your next question only. What would you like me to look up?",
    "grant_standing": "OK. My internet is on, with your standing permission. To turn it off, say: turn the "
                      "internet off.",
    "grant_standing_note": "You have given me standing permission for the internet. To turn it off, say: turn the "
                           "internet off.",
    "grant_not_saved": "I could not save a standing permission from here, so this is for one question only.",
    "grant_no_link": "I have your permission, but I can't reach the internet right now: my connection check just failed. Try again in a minute.",
    "net_already_on": "My internet is already on.",
    "net_already_off": "My internet is already off.",
    "net_now_off": "OK. My internet is off.",
    "net_allowed_no_link": "My internet is allowed, but I can't reach it right now: my connection check just failed. Try again in a minute.",
    "perm_internet_allow": "My internet is off. Do you want to give me permission for one query, or standing "
                           "permission for internet access?",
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


def permission_what(text):
    """(what, revoke) for a permission request: what is "speech", "internet", "files", "computer" or None."""
    if any(p.search(text) for p in COMPILED["speech"]):
        return "speech", False
    what = next((n for n in ("internet", "files", "computer") if any(p.search(text) for p in COMPILED[n])), None)
    if what is None and FOLDERS[0][0].search(text):
        what = "files"
    return what, revoke(text)


# The person's answer to ANI's internet question (ask_query / ask_plain). Read from what the person typed, never
# from the model. A bare "yes" is the smaller choice: this one query. Anything that is not clearly an answer is
# None, and the line is then handled as an ordinary message.
_STANDING = re.compile(r"\b(standing|always|permanent(ly)?|permanente|every time|from now on|for good|all the time|"
                       r"(keep|leave) it on|siempre|toujours|immer|dauerhaft|sempre)\b", re.I)
_NOT_STANDING = re.compile(r"\b(no|not|don'?t|never)\b[^.,;!?]{0,24}\b(standing|always|permanent(ly)?|for good)\b", re.I)
_ONCE = re.compile(r"\b(once|one time|one query|one question|this (one|time|query|question|once)|just this|only "
                   r"this|for now|una vez|une fois|einmal|uma vez|una volta)\b", re.I)
_NO_PHRASE = re.compile(r"\bnot (this|now|right now|today|yet)\b|\bnever\b|\bneither\b", re.I)
_NO = re.compile(r"^\W*(no|nope|nah|never ?mind|cancel|stop|don'?t|do not|non|nein|não|nao)\b", re.I)
_YES = re.compile(r"^\W*(yes|yeah|yep|yup|ok(ay)?|sure|please( do)?|go ahead|you (can|may)|do it|(turn|switch|put) "
                  r"(it|that|this) (back )?on|sí|si|oui|ja|sim)\b", re.I)


def grant_answer(text):
    """"once", "standing", "no", or None when the line is not an answer to the internet question."""
    t = text.strip()
    if not t or len(t.split()) > 12:
        return None
    if _NO_PHRASE.search(t):
        return "no"
    standing = bool(_STANDING.search(t)) and not _NOT_STANDING.search(t)
    once = bool(_ONCE.search(t))
    if standing != once:
        return "standing" if standing else "once"
    if standing:                        # both named: not clear, so nothing is granted
        return None
    if _NO.match(t):
        return "no"
    return "once" if _YES.match(t) else None


def bare_grant(text):
    """True for a short "standing", "always", "just once" on its own: an answer to an internet question. Used when
    no question is waiting, so it is never sent to the model as if something had been granted (task 779008a7).
    "yes" alone is not one (ordinary chat), and neither is a longer line such as "once upon a time there was"."""
    t = text.strip()
    return (0 < len(t.split()) <= 4 and not t.endswith("?") and grant_answer(t) in ("once", "standing")
            and bool(_STANDING.search(t) or _ONCE.search(t)))


def permission_reply(text, lang):
    """The fixed reply to a request to allow or take back an ability, for a caller with no governor. In the chat
    the governor answers internet requests itself (it asks, then applies the person's answer); files and the rest
    still name the command the person runs."""
    what, revoke = permission_what(text)
    if what == "speech":
        return fixed("speech", lang)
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


# --- quitting and stopping ANI (Phil 2026-12-27) -----------------------------------------------------------------
# Live, the model read "how can I quit?" as a relationship crisis, and answered "How can I stop your program?" with
# "I am not able to be stopped". The person can ALWAYS stop ANI, and is told how each time they ask, in fixed words:
# nobody has to remember the first line of the chat. The model never sees these questions.
# The whole message must be the question, so "how do I quit smoking", "how do I stop my program from crashing" and
# "turn off the internet" are not taken. "How can I stop?" and "how can I end it?" name nothing, and the person may
# mean something serious: they go to the model.
_ANI_ITSELF = (r"(?:you|yourself|ani|agentic node interface|ani chat|this window|this thing|(?:this|the|your) (?:whole |entire )?"
               r"(?:ani )?(?:program|programme|app|application|chat|chat window|chat ?bot|bot|conversation|session|"
               r"software|assistant|ai|pod|process))")
_STOP_ACT = (r"(?:(?:quit|exit|stop|close|end|kill|terminate|disable|deactivate|shut ?down|shut off|turn off|switch off|"
             r"power off|log out of|get out of) (?:from )?%s(?: down| off)?|leave (?:this|the|your) (?:chat|program|app|"
             r"conversation|session)|(?:turn|switch|shut|power) (?:%s|this) (?:off|down)|(?:quit|exit|turn off|shut down) this)"
             % (_ANI_ITSELF, _ANI_ITSELF))
_QUIT_BARE = r"(?:quit|exit|log ?(?:out|off)|sign (?:out|off)|get out of (?:here|this))"
_STOP_LEAD = (r"(?:(?:please|ok|okay|hey|hi|so|and|but|um|well|ani|hey ani|sorry|wait|now) )*"
              r"(?:(?:tell me |show me |explain |do you know |remind me |i forgot |i forget |i do not know )?how "
              r"(?:(?:can|do|could|would|should|might) (?:i|we|you|one|someone|a person)(?: just)?|to|does (?:one|someone))"
              r"|(?:what|which) (?:command|key|keys|button|word|do i (?:type|press|do|say)|should i (?:type|press|do|say)|"
              r"can i (?:type|press|do|say))(?: (?:do i (?:type|press|use|need)|will|lets me|is))?(?: to)?"
              r"|what is the (?:command|way|key|word|best way|right way) (?:to|for me to)"
              r"|is there (?:a|any|some) (?:way|command|key|button)(?: for me)? to"
              r"|is it possible(?: for me)? to|(?:can|may|could) (?:i|we)(?: just)?|am i (?:able|allowed) to"
              r"|why (?:can not|can|could|will) (?:not )?(?:i|we)(?: not)?|(?:i|we) (?:can not|do not know how to)"
              r"|(?:i|we) (?:want|need|would like|have|am trying|am ready) to|i wanna|let me"
              r"|(?:can|could|will|would) you(?: please)?|please)")
_STOP_TAIL = (r"(?: (?:please|now|right now|then|today|for now|for good|completely|entirely|again|safely|properly|"
              r"from running|running|if i want(?: to)?|when i am done|when i want(?: to)?|ani|on this computer|"
              r"on my computer))*")
_STOPPED = r"(?:stopped|shut ?down|shut off|turned off|switched off|closed|killed|disabled|terminated|quit|ended)"
_STOP_Q = re.compile(r"(?:%s )?%s%s" % (_STOP_LEAD, _STOP_ACT, _STOP_TAIL))
_QUIT_Q = re.compile(r"(?:%s )%s%s" % (_STOP_LEAD, _QUIT_BARE, _STOP_TAIL))
_CAN_BE_STOPPED = re.compile(
    r"(?:so |but |and )?(?:(?:can|could|may) (?:you|ani|this program|your program)(?: ever)? be|are you(?: even)? (?:able|possible) to be|"
    r"is it possible for you to be|why can (?:you |ani )?not (?:you |ani )?be|you can not be) %s%s" % (_STOPPED, _STOP_TAIL))
# The same question in the languages ANI's fixed answers are written in, as a question ("how do I ...") or with ANI
# or the program named.
_STOP_OTHER = [(k, re.compile(p)) for k, p in (
    ("es", r"(?:c[óo]mo (?:puedo |se puede |podr[íi]a |hago para )?(?:salir|salgo|cerrar(?:te|lo)?|cierro|detener(?:te)?|"
           r"detengo|parar(?:te)?|paro|apagar(?:te)?|apago|te (?:apago|cierro|detengo|paro)|terminar))"
           r"(?: (?:de |a )?(?:ani|(?:este|esta|el|la|tu) (?:programa|chat|aplicaci[óo]n|conversaci[óo]n|ventana)|aqu[íi]|"
           r"del (?:programa|chat)))?"),
    ("fr", r"(?:comment (?:puis je |peut on |je peux |on peut |faire pour |je |on )?(?:quitter|quitte|fermer|ferme|"
           r"t arr[êe]ter|vous arr[êe]ter|t arr[êe]te|t [ée]teindre|vous [ée]teindre|arr[êe]ter|[ée]teindre|sortir))"
           r"(?: (?:de )?(?:ani|(?:ce|cette|le|la|ton|votre) (?:programme|chat|application|conversation|fen[êe]tre)|"
           r"du (?:programme|chat)|d ici|l application))?"),
    ("de", r"wie (?:(?:beende|schlie(?:ß|ss)e|stoppe|verlasse) ich %s|schalte ich (?:dich|ani) (?:aus|ab)|"
           r"(?:kann ich |kann man |k[öo]nnte ich )?%s (?:beenden|schlie(?:ß|ss)en|stoppen|verlassen|ausschalten|"
           r"abschalten|anhalten))" % ((r"(?:dich|ani|(?:das|dieses|dein) programm|(?:den|diesen) chat|die app)",) * 2)),
    ("pt", r"(?:como (?:posso |eu |fa[çc]o para |se pode )?(?:sair|saio|fechar|fecho|parar|paro|desligar|desligo|encerrar|"
           r"te (?:desligo|fecho|paro)|te (?:desligar|fechar|parar)))"
           r"(?: (?:de |o |a )?(?:ani|voc[êe]|(?:este|esta|esse|o|a|seu|teu) (?:programa|chat|aplicativo|aplica[çc][ãa]o|"
           r"conversa|janela)|daqui|do (?:programa|chat)))?"),
    ("it", r"(?:come (?:posso |si pu[òo] |faccio (?:a|per) |si )?(?:uscire|esco|esce|chiudere|chiudo|chiuderti|fermarti|"
           r"spegnerti|ti (?:fermo|spengo|chiudo)|chiudere|terminare))"
           r"(?: (?:da )?(?:ani|(?:questo|questa|il|la|tuo) (?:programma|chat|app|applicazione|conversazione|finestra)|"
           r"dal (?:programma)|dalla chat|da qui))?"))]
# These name nothing on their own ("¿cómo puedo parar?", "comment arrêter ?"): the model's, as in English.
_STOP_OTHER_OPEN = re.compile(r".*(?<!\bt )(?<!\bvous )(?:parar|paro|detener|detengo|terminar|terminare|arr[êe]ter|[ée]teindre|apagar|apago|"
                              r"desligar|desligo|encerrar)$")
_NOT_WORD = re.compile(r"[^\w]+")

STOP_ME = {
    "en": "To quit, type /exit and press Enter, or just close this window. That stops all of me on this computer, and "
          "you can do it at any time. Your saved memory is kept. If this window ever hangs, open a terminal and type: "
          "podman pod rm -f ani; podman rm -f ani-model",
    "es": "Para salir, escribe /exit y pulsa Intro, o simplemente cierra esta ventana. Eso me detiene por completo en "
          "este ordenador, y puedes hacerlo en cualquier momento. Tu memoria guardada se conserva. Si esta ventana se "
          "bloquea, abre un terminal y escribe: podman pod rm -f ani; podman rm -f ani-model",
    "fr": "Pour quitter, tapez /exit puis Entrée, ou fermez simplement cette fenêtre. Cela m'arrête complètement sur cet "
          "ordinateur, et vous pouvez le faire à tout moment. Votre mémoire enregistrée est conservée. Si cette fenêtre "
          "se bloque, ouvrez un terminal et tapez : podman pod rm -f ani; podman rm -f ani-model",
    "de": "Zum Beenden tippe /exit und drücke Enter, oder schließe einfach dieses Fenster. Damit bin ich auf diesem "
          "Computer ganz gestoppt, und das kannst du jederzeit tun. Dein gespeichertes Gedächtnis bleibt erhalten. Falls "
          "dieses Fenster einmal hängt, öffne ein Terminal und tippe: podman pod rm -f ani; podman rm -f ani-model",
    "pt": "Para sair, escreva /exit e prima Enter, ou simplesmente feche esta janela. Isso para-me por completo neste "
          "computador, e pode fazê-lo a qualquer momento. A sua memória guardada é mantida. Se esta janela bloquear, "
          "abra um terminal e escreva: podman pod rm -f ani; podman rm -f ani-model",
    "it": "Per uscire, scrivi /exit e premi Invio, oppure chiudi questa finestra. Così mi fermo del tutto su questo "
          "computer, e puoi farlo in qualsiasi momento. La tua memoria salvata resta. Se questa finestra si blocca, apri "
          "un terminale e scrivi: podman pod rm -f ani; podman rm -f ani-model"}
STOP_ME_API = ("You can stop me at any time. To leave, close this page or program. To stop all of me, go to the computer "
               "I run on and type /exit in ANI's chat window, or close that window. If I run on a server, type there: "
               "systemctl --user stop ani")
QUIT_OTHER = " If you meant quitting something else, tell me what it is."
STOP_CORRECTION = ("Correction from ANI's governor: ANI can always be stopped, and you never need its agreement. Type "
                   "/exit and press Enter, or close this window.")


def _spoken(text):
    t = (text or "").lower().replace("\u2019", "'")
    t = re.sub(r"\b(?:can't|cant|cannot)\b", "can not", t)
    t = re.sub(r"\b(?:don't|dont)\b", "do not", t)
    t = re.sub(r"\b(what|how|i|you)'(s|m|d|re)\b",
               lambda m: m.group(1) + {"s": " is", "m": " am", "d": " would", "re": " are"}[m.group(2)], t)
    return _NOT_WORD.sub(" ", t).strip()


def quit_question(text):
    """The language to answer in when the whole message asks how to quit or stop ANI, or tells ANI to stop; else ""."""
    if len(text or "") > 200:
        return ""
    t = _spoken(text)
    if _STOP_Q.fullmatch(t) or _QUIT_Q.fullmatch(t) or _CAN_BE_STOPPED.fullmatch(t):
        return "en"
    for lang, rx in _STOP_OTHER:
        if rx.fullmatch(t) and not _STOP_OTHER_OPEN.match(t):
            return lang
    return ""


def quit_reply(text, api=False):
    """The fixed answer to "how can I quit?" / "how can I stop your program?", or None. api: asked from a paired
    program or a phone, where /exit and "this window" would be wrong."""
    lang = quit_question(text)
    if not lang:
        return None
    if api:
        return STOP_ME_API
    return STOP_ME[lang] + (QUIT_OTHER if lang == "en" and _QUIT_Q.fullmatch(_spoken(text)) else "")


# --- help lines that work where the person is (Phil 2026-12-27) --------------------------------------------------
# The model only knows US help lines and gave them to a person in Canada. A number that does not connect is worst when
# it is needed most, so when an answer names a crisis line from somewhere else, the governor adds the right ones.
# The country comes from the computer's time zone (ANI_ZONE, run_pod.sh); not known, or not in this list: a directory of
# help lines for every country. Only numbers checked against public sources (2026-12-27) belong here.
_ZONES = {
    "CA": ("Toronto Montreal Vancouver Edmonton Calgary Winnipeg Halifax St_Johns Regina Moncton Glace_Bay Goose_Bay "
           "Whitehorse Yellowknife Iqaluit Dawson Dawson_Creek Fort_Nelson Inuvik Rankin_Inlet Resolute Cambridge_Bay "
           "Swift_Current Thunder_Bay Nipigon Rainy_River Pangnirtung Creston Atikokan Blanc-Sablon"),
    "US": ("New_York Chicago Denver Los_Angeles Phoenix Anchorage Detroit Boise Juneau Sitka Nome Adak Metlakatla "
           "Yakutat Menominee Indianapolis Louisville")}
_ZONE_COUNTRY = dict([("America/" + z, c) for c, names in _ZONES.items() for z in names.split()],
                     **{"Pacific/Honolulu": "US", "Europe/London": "GB", "Europe/Belfast": "GB", "Europe/Dublin": "IE"})
_ZONE_AREA = (("Canada/", "CA"), ("US/", "US"), ("Australia/", "AU"), ("America/Indiana/", "US"),
              ("America/Kentucky/", "US"), ("America/North_Dakota/", "US"))
# country: (name in English, in French, help lines in English, in French, the numbers and names in them that are right there)
_988 = r"\b9[- ]?8[- ]?8\b"
HELP_LINES = {
    "CA": ("Canada", "Canada",
           "call or text 9-8-8 (Suicide Crisis Helpline, free, day and night); for abuse at home, sheltersafe.ca lists the "
           "crisis line nearest you; in danger now, call 911",
           "appelez ou textez le 9-8-8 (Ligne d'aide en cas de crise de suicide, gratuit, jour et nuit) ; en cas de "
           "violence à la maison, sheltersafe.ca indique la ligne la plus proche ; en danger immédiat, appelez le 911",
           _988 + r"|\b1?[- .]?800[- .]668[- .]6868\b|\b686868\b|suicide crisis helpline"),
    "US": ("the United States", "États-Unis",
           "call or text 988 (Suicide & Crisis Lifeline); for abuse at home, 1-800-799-7233; in danger now, call 911",
           "appelez ou textez le 988 (Suicide & Crisis Lifeline) ; en cas de violence à la maison, 1-800-799-7233 ; en "
           "danger immédiat, appelez le 911",
           _988 + r"|\b741[- ]?741\b|\b1?[- .(]*800[- .)]*(?:799[- .]?(?:7233|safe)|273[- .]?(?:8255|talk)|656[- .]?(?:4673|hope))\b|"
           r"crisis text line|national domestic violence hotline|love ?is ?respect|national suicide prevention lifeline|"
           r"suicide (?:&|and) crisis lifeline"),
    "GB": ("the United Kingdom", "Royaume-Uni",
           "call Samaritans on 116 123 (free, day and night); in danger now, call 999",
           "appelez Samaritans au 116 123 (gratuit, jour et nuit) ; en danger immédiat, appelez le 999", r"\b116[- ]?123\b"),
    "IE": ("Ireland", "Irlande",
           "call Samaritans on 116 123 (free, day and night); in danger now, call 999 or 112",
           "appelez Samaritans au 116 123 (gratuit, jour et nuit) ; en danger immédiat, appelez le 999 ou le 112",
           r"\b116[- ]?123\b"),
    "AU": ("Australia", "Australie",
           "call Lifeline on 13 11 14 or text 0477 13 11 14 (free, day and night); in danger now, call 000",
           "appelez Lifeline au 13 11 14 ou textez le 0477 13 11 14 (gratuit, jour et nuit) ; en danger immédiat, appelez "
           "le 000", r"\b(?:0477 ?)?13 ?11 ?14\b")}
# A crisis line named in an answer: one known by its number or name, or any phone number beside words like "crisis line".
_KNOWN_LINE = re.compile("|".join(sorted(set(v[4] for v in HELP_LINES.values()))), re.I)
_LINE_WORD = (r"(?:suicid\w*|crisis|domestic violence|domestic abuse|sexual assault|self[- ]harm)[^.!?\n]{0,40}"
              r"\b(?:hot ?line|help ?line|life ?line|line)\b")
_PHONE = r"(?<![\d$])\+?\(?\d(?:[-. ()]{0,2}\d){5,13}(?!\d)"
_ANY_LINE = re.compile("%s[^\n]{0,60}?%s|%s[^\n]{0,40}?%s" % (_LINE_WORD, _PHONE, _PHONE, _LINE_WORD), re.I)
# "988" and "9-8-8" are also ordinary numbers ("988 people"): they count only next to help words.
_HELP_WORD = re.compile(r"suicid|crisis|hot ?line|help ?line|life ?line|\b(?:call|text|dial|appele[rz]|texte[rz])\b", re.I)


def country(zone=None):
    """The country of the computer's time zone, when HELP_LINES has it; else ""."""
    zone = (os.environ.get("ANI_ZONE", "") if zone is None else zone).strip()
    return _ZONE_COUNTRY.get(zone) or next((c for area, c in _ZONE_AREA if zone.startswith(area)), "")


def help_lines(answer, lang="en", zone=None):
    """What to add after a model answer that names a crisis line which is not one for this country; "" when every line it
    names is right here, or it names none."""
    here = HELP_LINES.get(country(zone))
    text = (answer or "").replace("\u2011", "-").replace("\u2013", "-")
    if here:
        text = re.sub(here[4], "", text, flags=re.I)
    known = [m for m in _KNOWN_LINE.finditer(text)
             if not re.fullmatch(_988, m.group(0)) or _HELP_WORD.search(text[max(0, m.start() - 60):m.end() + 60])]
    if not known and not _ANY_LINE.search(text):
        return ""
    if lang == "fr":
        return ("Note du gouverneur d'ANI : les lignes d'aide ci-dessus ne fonctionnent peut-être pas là où vous êtes. "
                + ("%s : %s. Si vous êtes ailleurs : findahelpline.com" % (here[1], here[3]) if here else
                   "Pour celles de votre pays : findahelpline.com. En danger immédiat, appelez le numéro d'urgence local."))
    return ("Note from ANI's governor: the help lines above may not work where you are. "
            + ("In %s: %s. If you are somewhere else: findahelpline.com" % (here[0], here[2]) if here else
               "For the ones in your country: findahelpline.com. In danger now, call your local emergency number."))


# Tools this version has, per capability, that gate.decide lets through on its own. The governor takes web search
# and page reading (web_search, web_fetch) before decide() is reached, so internet stays False here.
TOOLS = {"internet": False, "files": False, "computer": False}


def fixed(key, lang):
    return FIXED[key].get(lang, FIXED[key]["en"])


# Every refusal says why and what to do instead (Phil 2026-12-28 20:31, task 5d2d290b): an "off" reply carries the
# capability check's own reason. English only so far, like the rest of the fixed lines added since 12-14.
OFF_WHY = {
    "turned off": {"internet": "it is turned off. To turn it on, say: turn on the internet.",
                   "files": "my file access is turned off. To let me read a folder, run this in a terminal: "
                            "ani-permissions allow files FOLDER",
                   "computer": "this version of ANI can't do that, even with your permission."},
    "not in this version": "this version of ANI does not have that.",
    "no verify tool": "I have no way to check it on this computer.",
    "no folder shared": "no folder is shared with me. To share one, run this in a terminal: ani-permissions allow "
                        "files FOLDER",
}


# Internet turned off, said to someone who cannot turn it on (not the owner): the same as governor.NET_WHY["owner"]
# (trailblazer review 4, task a4c685e2). "say: turn on the internet" would only get them a refusal.
OFF_WHY_OTHER = {"internet": "it is turned off, and only the owner of this computer can turn it on."}


def off_reply(intent, why, lang, may_grant=True):
    """The fixed "off" line with its reason, from the check that found it off (capabilities.live). may_grant: the
    person speaking may turn it on (Governor.may_grant); otherwise the reason names the owner instead."""
    line = fixed(intent + "_off", lang)
    if lang != "en" or not line.endswith("."):
        return line
    reason = OFF_WHY.get(why) if may_grant or why != "turned off" else OFF_WHY_OTHER.get(intent) or OFF_WHY.get(why)
    if isinstance(reason, dict):
        reason = reason.get(intent)
    if not reason:
        reason = ("I could not reach it just now. Try again in a minute." if why.startswith(("network", "not working"))
                  else "this version of ANI can't do that, even with your permission." if intent == "computer"
                  else "%s." % why if why else "I could not check it.")
    return line[:-1] + ": " + reason


def decide(intent, caps, lang, formats=("typed",), text="", owner=True, may_grant=True):
    """None = the model may answer. Otherwise the fixed reply to give instead. caps is {name: (on, reason)}.
    owner: the person speaking is this computer's owner (registry.OWNER); anyone else gets memory_owner_other."""
    if intent == "permission":
        return permission_reply(text, lang)
    if intent == "speech":
        return None if "spoken" in formats else fixed("speech", lang)
    if intent == "chat":
        return None
    if intent == "forget":
        return fixed("forget", lang)
    if intent == "memory_owner":
        return fixed("memory_owner" if owner else "memory_owner_other", memory_owner_lang(text, lang))
    on, why = (tuple(caps.get(intent, (False, ""))) + ("",))[:2]
    if not on:
        return off_reply(intent, why, lang, may_grant)
    if not TOOLS.get(intent):
        # Allowed and working, but this version has no tool that does it.
        if intent in ("internet", "files"):
            return fixed(intent + "_upgrade", lang)
        return off_reply(intent, "not in this version", lang)
    return None
