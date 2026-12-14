# Inference prompt and tool-call template (governor v1)

What the model is sent for one exchange, in order. The source is the code named on each line; it is the reference.

1. **Tool pick (grammar-limited, before the answer).** `governor.pick_tool`: one system message (the tool list in
   words) + the user line; llama.cpp `grammar` = `root ::= "none" | "time" | "nodes" | "reach" | "memory" |
   "registry" | "config" | "web_search"`; temperature 0, max 4 tokens. Skipped when the governor forces a tool
   (config questions -> `config`, search questions with SearXNG up -> `web_search`).
2. **Governor runs the tool** (`situation.run_tool`). `config` = get_tool_config: the named tool's `tools/<name>.toml`.
3. **Answer request.** ONE system message (Gemma's template takes one), built as:
   `[permissions: internet=on files=off computer=off]` + newline + `governor.SYS` + `" The person writes in <lang>.
   Answer only in <lang>."` + `situation.facts()` (live block: name, node, model, date/time, tool index
   `name (state): meaning; ...`, ANI nodes, memory) + memory facts (`memory.for_model`) + the tool result
   (`Governor.tool_result`: "Result of the <tool> check, run by the governor just now: ... Answer from this.", or for
   web_search: "The governor searched the web just now ... end with the sources as their web addresses.").
   Then the recent turns (`governor.trimmed`, about 5,000 characters) and the user line.
   Sampling: temperature 0.7, max_tokens 350, `cache_prompt`.
4. **Fixed replies** (no model): `own_answer` (creator, nodes), `ability_answer` (can you connect/read ...),
   `gate.decide` (off / upgrade / speech / permission replies).

Captured rows (`capture.py`, ANI_CAPTURE) hold step 3's exact messages, the tool call and result, and the answer.
