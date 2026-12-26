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


def run(out_path, cases_path=os.path.join(HERE, "testset.json")):
    cases = json.load(open(cases_path, encoding="utf-8"))
    passed = 0
    for c in cases:
        gov = api._Gov.get()
        reply, lang = gov.gate(c["text"], say=lambda _m: None)
        if reply is not None:
            answer, sent, tool, fixed = reply, [{"role": "user", "content": c["text"]}], (None, ""), True
        else:
            sysmsg = gov.system(lang)
            sysmsg = dict(sysmsg, content=sysmsg["content"] + gov.tool_result(c["text"]))
            sent = [sysmsg, {"role": "user", "content": c["text"]}]
            answer, tool, fixed = governor.ask(sent, show=False), getattr(gov, "last_tool", (None, "")), False
        ok = all(re.search(p, answer) for p in c.get("expect", [])) and \
            not any(re.search(p, answer) for p in c.get("forbid", []))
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
