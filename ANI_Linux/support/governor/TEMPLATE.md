# Inference prompt and tool-call template (governor v1)

What the model is sent for one exchange, in order. The source is the code named on each line; it is the reference.

1. **Tool pick (grammar-limited, before the answer).** `governor.pick_tool`: one system message (the tool list in
   words) + the user line; llama.cpp `grammar` = `root ::= "none" | "time" | "nodes" | "reach" | "memory" |
   "registry" | "config" | "web_search" | "tailscale"` (`situation.PICKABLE`; never `web_fetch`); temperature 0,
   max 4 tokens. Skipped when the governor forces a tool (config questions -> `config`, search questions with
   SearXNG up -> `web_search`, a web address the person typed or "open the second one" after a search ->
   `web_fetch`).
2. **Governor runs the tool** (`situation.run_tool`). `config` = get_tool_config: the named tool's `tools/<name>.toml`.
3. **Answer request.** ONE system message (Gemma's template takes one), built as:
   `[permissions: internet=on files=off computer=off]` + newline + `governor.SYS` + `" The person writes in <lang>.
   Answer only in <lang>."` + `situation.facts()` (live block: name, node, model, date/time, tool index
   `name (state): meaning; ...`, ANI nodes, memory) + memory facts (`memory.for_model`) + the tool result
   (`Governor.tool_result`: "Result of the <tool> check, run by the governor just now: ... Answer from this.", or for
   web_search: only the rule `governor.WEB_RULE`; the results themselves never join the system message).
   Then the recent turns (`governor.trimmed`, about 5,000 characters) and the user line. For a web search the user
   line is followed by the results in a marked block (`governor.web_block`: `[web search results. ...]` ...
   `[end of web search results]`, no web addresses, no square brackets or control bytes from the websites). The
   governor shows the sources from its own list, removes any other address from the answer, and saves
   `governor.WEB_SAVED` to memory in place of that answer. A page the governor opened (`web_fetch`, `webpage.py`)
   goes the same way: the rule `governor.PAGE_RULE` in the system message, the page's readable text (at most
   `max_chars`, tools/web_fetch.toml) in `[web page text. ...]` ... `[end of web page text]` after the user line
   (`governor.page_block`), the page's address shown by the governor as the source, `governor.PAGE_SAVED` in memory.
   Sampling: temperature 0.7, max_tokens 350, `cache_prompt`.
4. **Fixed replies** (no model): `own_answer` (creator, nodes), `ability_answer` (can you connect/read ...),
   `gate.decide` (off / upgrade / speech / permission replies).

Captured rows (`capture.py`, ANI_CAPTURE) hold step 3's exact messages, the tool call and result, and the answer.
