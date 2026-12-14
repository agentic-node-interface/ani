"""Training capture for tests (off unless ANI_CAPTURE names a file). Every exchange becomes one JSONL row that a
LoRA trainer can read. Plain text, so it is NEVER on for a person's own chats: only for test runs.

Row format (one JSON object per line):
  time         UTC, ISO 8601
  node         computer name
  template     "governor-v1" plus the prompt template's source (governor.py SYS + situation.facts + tool_result)
  messages     [system, user]: exactly what the model was sent (system includes the tool index and live facts)
  tool_index   the one-line-per-tool index that was in the system prompt
  tool_call    the tool the governor ran before answering (pick_tool or forced), or null
  tool_config  the get_tool_config text when tool_call == "config", else null
  tool_result  the text the governor added to the prompt, or null
  answer       the final answer shown
  fixed_reply  true when the governor answered without the model (gate or own answer)
  correct      null when captured; set true/false by review (the fixed test set sets it itself)
  pick_messages the grammar-limited tool-pick request (messages), or null when no pick ran (fixed reply, forced tool)
  pick         the tool the pick step chose, or null
  case         test-set case id (test-set rows only)
"""
import datetime
import json
import os

PATH = os.environ.get("ANI_CAPTURE", "")


def row(messages, tool_index, tool_call, tool_result, answer, fixed_reply, node="", pick_messages=None, pick=None,
        correct=None, case=None, path=None):
    path = path or PATH
    if not path:
        return
    rec = {"time": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "node": node,
           "template": "governor-v1", "messages": messages, "tool_index": tool_index, "tool_call": tool_call,
           "tool_config": tool_result if tool_call == "config" else None, "tool_result": tool_result or None,
           "answer": answer, "fixed_reply": fixed_reply, "correct": correct,
           "pick_messages": pick_messages, "pick": pick}
    if case:
        rec["case"] = case
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass
