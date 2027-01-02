"""Take a tool away from a reply that is stuck on it, whichever model answers.

The Assistant refuses a mail search it has already run several times (gateway/assistant/server.py,
REPEATED). A model can ask again all the same: an evening wrap-up did so 37 times, until the reply's tool
calls ran out and its notification was never sent. Open WebUI's own check (tool_repetition_error) looks
only at failed calls, and ends the whole reply. So after REFUSALS_MAX refusals the tool is gone for the
rest of the reply, every other tool stays, and of the refused calls the model sees only the first, with
SWITCHED_OFF as its result: a row of the same call invites one more. The chat keeps them all.

patch.py calls without_stuck_tools before each request of the tool loop.
"""
REFUSED = "Not searched again:"     # how the Assistant's refusal begins
REFUSALS_MAX = 3
SWITCHED_OFF = ("{name} is switched off for the rest of this reply: the same search was asked for too many times. "
                "Don't call it again. Go on with the steps that are not done yet, using what you already have, "
                "and say what you could not check. Your other tools still work.")


def text_of(content):
    if isinstance(content, str):
        return content
    return "".join(p.get("text") or "" for p in content or [] if isinstance(p, dict))


def refused_calls(output):
    """{tool name: [the ids of its refused calls]} in a reply's output items."""
    names = {i.get("call_id"): i.get("name") for i in output if i.get("type") == "function_call"}
    found = {}
    for i in output:
        if i.get("type") == "function_call_output" and text_of(i.get("output")).startswith(REFUSED):
            found.setdefault(names.get(i.get("call_id")), []).append(i.get("call_id"))
    found.pop(None, None)
    return found


def without_stuck_tools(payload, output, tools):
    """The next request without the tools this reply is stuck on. Also takes them out of tools, the ones
    the reply may run, so a call made anyway fails as an unknown tool."""
    stuck = {name: ids for name, ids in refused_calls(output).items() if len(ids) >= REFUSALS_MAX}
    if not stuck:
        return payload
    for name in stuck:
        tools.pop(name, None)
    first = {ids[0]: SWITCHED_OFF.format(name=name) for name, ids in stuck.items()}
    drop = {i for ids in stuck.values() for i in ids[1:]}
    messages = []
    for m in payload.get("messages") or []:
        if m.get("role") == "tool":
            if m.get("tool_call_id") in drop:
                continue
            if m.get("tool_call_id") in first:
                m = {**m, "content": first[m["tool_call_id"]]}
        elif m.get("tool_calls") and any(c.get("id") in drop for c in m["tool_calls"]):
            calls = [c for c in m["tool_calls"] if c.get("id") not in drop]
            m = {k: v for k, v in m.items() if k != "tool_calls"}
            if calls:
                m["tool_calls"] = calls
            elif not text_of(m.get("content")).strip():
                continue
        messages.append(m)
    left = [t for t in payload.get("tools") or [] if (t.get("function") or {}).get("name") not in stuck]
    payload = {**payload, "messages": messages, "tools": left}
    if not left:
        payload.pop("tools")
        payload.pop("tool_choice", None)
    return payload
