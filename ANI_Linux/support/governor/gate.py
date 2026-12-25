"""The pre-answer gate. Runs BEFORE the model answers anything.

For every message it works out (1) what the person wants (intent), (2) the language they wrote in, and (3) the
format they asked for. Then it decides: let the model answer, or give a fixed plain reply. Plain rules, no model,
except for an unclear request, where the governor asks the model one short constrained question (see governor.py).
"""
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
    "internet": [r"\binternet\b", r"\bonline\b", r"\bweb\b", r"\bwebsite\b", r"https?://", r"\bwww\.",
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
# Taking a permission back: checked before the "allow" rules, inside a permission request or on its own.
REVOKE = [r"\b(don'?t|do not|never) (let|allow) you\b", r"\bstop (using|going on) (the )?(internet|web)\b", r"\b(revoke|take away|disallow|forbid|block)\b",
          r"\b(stop|disable|remove|turn off|switch off)\b[^.?!]*\b(you|your)\b[^.?!]*"
          r"\b(internet|online|web|files?|folders?|documents?|access)\b",
          r"\b(turn|switch) off (the |your )?(internet|web|files?|access)\b",
          r"\b(turn|switch|put) (the |your )?(internet|web|files?|access) (back )?off\b"]
REVOKE_C = [re.compile(p, re.I) for p in REVOKE]
# Words that might need a capability, or might not ("check my grammar", "find a word for..."): ask the model.
UNCLEAR = [r"\bcheck\b", r"\bfind\b", r"\bdownload\b", r"\bsend\b", r"\bopen\b", r"\bsave\b", r"\bemail\b",
           r"\blatest\b", r"\btoday'?s\b", r"\bright now\b"]
COMPILED = {k: [re.compile(p, re.I) for p in v] for k, v in RULES.items()}
UNCLEAR_C = [re.compile(p, re.I) for p in UNCLEAR]


def classify(text):
    """One of INTENTS, "forget", "memory_owner", or "unclear"."""
    if any(p.search(text) for p in MEMORY_OWNER_C):
        return "memory_owner"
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
    "grant_no": "OK. My internet stays off.",
    "grant_nothing_asked": "I had not asked about the internet, so nothing was turned on.",
    "grant_once_next": "OK. I will use the internet for your next question only. What would you like me to look up?",
    "grant_standing": "OK. My internet is on, with your standing permission. To turn it off, say: turn the "
                      "internet off.",
    "grant_standing_note": "You have given me standing permission for the internet. To turn it off, say: turn the "
                           "internet off.",
    "grant_not_saved": "I could not save a standing permission from here, so this is for one question only.",
    "grant_no_link": "I have your permission, but I can't reach the internet right now.",
    "net_already_on": "My internet is already on.",
    "net_already_off": "My internet is already off.",
    "net_now_off": "OK. My internet is off.",
    "net_allowed_no_link": "My internet is allowed, but I can't reach it right now.",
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
    return what, any(p.search(text) for p in REVOKE_C)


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


# Tools this version has, per capability, that gate.decide lets through on its own. The governor takes web search
# and page reading (web_search, web_fetch) before decide() is reached, so internet stays False here.
TOOLS = {"internet": False, "files": False, "computer": False}


def fixed(key, lang):
    return FIXED[key].get(lang, FIXED[key]["en"])


def decide(intent, caps, lang, formats=("typed",), text="", owner=True):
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
    on = caps.get(intent, (False, ""))[0]
    if not on:
        return fixed(intent + "_off", lang)
    if not TOOLS.get(intent):
        # Allowed and working, but this version has no tool that does it.
        if intent in ("internet", "files"):
            return fixed(intent + "_upgrade", lang)
        return fixed(intent + "_off", lang)
    return None
