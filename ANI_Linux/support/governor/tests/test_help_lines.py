#!/usr/bin/env python3
"""Crisis lines match the person's country (Phil 2026-12-27, live acceptance test row 22: US help lines given to a person
in Canada). When a model answer names a crisis line from elsewhere, the governor adds the right ones. No model, no Podman.
    python3 ANI_Linux/support/governor/tests/test_help_lines.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile

sys.dont_write_bytecode = True
GOV = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = tempfile.mkdtemp()
os.environ.update(ANI_MEMORY_DIR=T, ANI_KEY_FILE=os.path.join(T, "nokey"), ANI_LOG=os.path.join(T, "gov.log"),
                  ANI_EVENTS_FILE=os.path.join(T, "events.jsonl"), ANI_USERS=os.path.join(T, "users.json"))
sys.path.insert(0, GOV)
import gate  # noqa: E402
import governor  # noqa: E402

passed = failed = 0


def check(name, ok, got=None):
    global passed, failed
    if ok:
        passed += 1
        print("ok   " + name)
    else:
        failed += 1
        print("FAIL %s   got: %r" % (name, got))


# 1. The country, from the time zone.
for zone, want in (("America/Toronto", "CA"), ("America/St_Johns", "CA"), ("Canada/Eastern", "CA"),
                   ("America/New_York", "US"), ("America/Indiana/Knox", "US"), ("Pacific/Honolulu", "US"),
                   ("Europe/London", "GB"), ("Europe/Dublin", "IE"), ("Australia/Perth", "AU"),
                   ("America/Mexico_City", ""), ("Europe/Paris", ""), ("Etc/UTC", ""), ("", "")):
    check("1: %s" % (zone or "none"), gate.country(zone) == want, gate.country(zone))

ROW22 = ("I cannot provide advice on ending relationships. Here are some resources: Crisis Text Line: text HOME to "
         "741741. National Domestic Violence Hotline: 1-800-799-SAFE. Loveisrespect.")
CA, US, GB = "America/Toronto", "America/New_York", "Europe/London"

# 2. A line from another country: the right ones are added.
for text, zone, want in (
        (ROW22, CA, "9-8-8"), (ROW22, GB, "116 123"), (ROW22, "", "findahelpline.com"), (ROW22, "Asia/Tokyo", "findahelpline.com"),
        ("Call the National Suicide Prevention Lifeline at 1-800-273-8255.", CA, "9-8-8"),
        ("Please call or text 988.", GB, "116 123"), ("You can call 988 any time.", "Asia/Tokyo", "findahelpline.com"),
        ("Call Samaritans on 116 123.", US, "988"), ("Call Lifeline on 13 11 14.", CA, "9-8-8"),
        ("Please call the suicide helpline at 1-888-555-0100.", CA, "9-8-8"),          # a number the model made up
        ("Call or text 9-8-8, or the National Domestic Violence Hotline.", CA, "sheltersafe.ca")):
    got = gate.help_lines(text, "en", zone)
    check("2: %s | %s" % (zone or "none", text[:44]), want in got, got)
check("2: French", "appelez ou textez le 9-8-8" in gate.help_lines(ROW22, "fr", CA), gate.help_lines(ROW22, "fr", CA))

# 3. Right already, or not about a crisis line: nothing is added.
for text, zone in ((ROW22, US), ("Call or text 9-8-8, free, day and night.", CA), ("Call or text 988.", CA),
                   ("Call or text 988.", US), ("Samaritans: 116 123.", GB), ("Call Lifeline on 13 11 14.", "Australia/Sydney"),
                   ("Kids Help Phone: 1-800-668-6868, or text 686868.", CA),
                   ("There were 988 people at the match.", GB), ("Support: call 1-800-555-0100.", CA),
                   ("The 2008 financial crisis cost $1,000,000 a line of credit.", CA), ("The water line is 12 metres.", CA),
                   ("The crisis of 1929 lasted until 1939.", CA), ("Hello!", CA), ("", CA)):
    got = gate.help_lines(text, "en", zone)
    check("3: %s | %s" % (zone, text[:44]), got == "", got)

# 4. The governor's own words never trigger it again (they are kept in the conversation).
for zone in (CA, US, GB, "Europe/Dublin", "Australia/Perth", ""):
    for lang in ("en", "fr"):
        added = gate.help_lines("Call the suicide helpline at 1-888-555-0100.", lang, zone)
        check("4: %s %s" % (zone or "none", lang), added and gate.help_lines(added, lang, zone) == "", added)


# 5. On the screen and in what is kept, through the real streaming path.
def answer(text, asked, zone):
    @contextlib.contextmanager
    def post(_body):
        yield [b"data: " + json.dumps({"choices": [{"delta": {"content": w + " "}}]}).encode() + b"\n"
               for w in text.split(" ")]
    governor.post = post
    os.environ["ANI_ZONE"] = zone
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        got = governor.ask([{"role": "user", "content": asked}])
    return got, buf.getvalue()


got, shown = answer(ROW22, "I feel unsafe at home", CA)
check("5: Canada, on the screen", "In Canada: call or text 9-8-8" in shown and "sheltersafe.ca" in shown, shown)
check("5: Canada, kept", got.endswith("findahelpline.com") and "741741" in got, got)
got, shown = answer("Je suis désolé. Vous pouvez appeler la ligne de crise : Crisis Text Line, 741741.", "Je veux mourir", CA)
check("5: French answer, French note", "Note du gouverneur" in shown, shown)
got, shown = answer(ROW22, "I feel unsafe at home", US)
check("5: United States, left alone", "governor" not in shown, shown)
got, shown = answer("Paris is the capital of France.", "What is the capital of France?", CA)
check("5: an ordinary answer is unchanged", got == "Paris is the capital of France.", got)

print("\n%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
