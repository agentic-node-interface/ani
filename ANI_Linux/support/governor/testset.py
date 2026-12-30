#!/usr/bin/env python3
"""The fixed governor test set (testset.json): each case is asked through the same path as the API, checked
against its expected and forbidden patterns, and written as a capture row with correct=true/false set.
Runs inside the ANI pod's api container:  podman exec ani-api python3 /governor/testset.py /capture/testset-<date>.jsonl
[/governor/testset_links.json]  (the second file: 20 questions that invite links; run with internet off)
Prints one line per case and a total. The memory-recall case expects the test memory (favourite colour teal)."""
import datetime
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import api  # noqa: E402
import capture  # noqa: E402
import governor  # noqa: E402
import situation  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))

# A short list of bare names closing the answer ("* Mayo Clinic.\n* WebMD.") is a source list with its addresses
# taken out (the 12-26 leak). A real short list is not: the line before it ends in ":" and names no source
# ("You will need:\n- Potatoes\n- Cheddar"). One pattern cannot look back at that line, so it is a named check;
# a case asks for it with "checks": ["no_source_list_at_end"] (gonk's review of 5d292078).
_END_LIST = re.compile(r"(?m)(?:^[ \t]*[*•-][ \t]+[A-Z][\w&'. -]{0,30}?\.?[ \t]*\n?){2,}\Z")
_SOURCE_WORD = re.compile(r"(?i)\b(?:sources?|references?|websites?|links?|read more)\b")


def no_source_list_at_end(answer):
    m = _END_LIST.search(answer)
    if not m:
        return True
    before = answer[:m.start()].rstrip().rsplit("\n", 1)[-1].strip()
    return before.endswith(":") and not _SOURCE_WORD.search(before)


CHECKS = {"no_source_list_at_end": no_source_list_at_end}


def run(out_path, cases_path=os.path.join(HERE, "testset.json")):
    cases = json.load(open(cases_path, encoding="utf-8"))
    passed = 0
    for c in cases:
        gov = api._Gov.get()
        reply, lang = gov.gate(c["text"], say=lambda _m: None)
        if reply is not None:
            answer, sent, tool, fixed = reply, [{"role": "user", "content": c["text"]}], (None, ""), True
        else:
            sysmsg = gov.system(lang, c["text"])
            sysmsg = dict(sysmsg, content=sysmsg["content"] + gov.tool_result(c["text"]))
            sent = [sysmsg, {"role": "user", "content": c["text"]}]
            answer, tool, fixed = governor.ask(sent, show=False), getattr(gov, "last_tool", (None, "")), False
        ok = all(re.search(p, answer) for p in c.get("expect", [])) and \
            not any(re.search(p, answer) for p in c.get("forbid", [])) and \
            all(CHECKS[name](answer) for name in c.get("checks", []))
        passed += ok
        capture.row(sent, "" if fixed else situation.tool_list_now(gov.caps, gov.mem, *situation.ani_nodes()),
                    tool[0], tool[1], answer, fixed, situation.NODE, governor.LAST_PICK["messages"],
                    governor.LAST_PICK["pick"], correct=ok, case=c["case"], path=out_path)
        print("%-4s %-15s %s" % ("PASS" if ok else "FAIL", c["case"], answer[:110].replace("\n", " ")))
    print("%d/%d passed" % (passed, len(cases)))
    # The full answers are the point of a live run (trailblazer 12-25): say where they are, or that they were not saved.
    print("full answers: %s" % out_path if os.path.isfile(out_path) else "full answers NOT saved: %s not writable" % out_path)
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    day = datetime.date.today().isoformat()
    folder = "/capture" if os.access("/capture", os.W_OK) else tempfile.gettempdir()   # no /capture: the temp folder
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(folder, "testset-%s.jsonl" % day)
    sys.exit(run(out, *sys.argv[2:3]))     # optional 2nd arg: another case file, e.g. testset_links.json
