"""Self-check for SubagentStop routing.

Claude Desktop runs the main session in agent mode, so a finished turn arrives
as SubagentStop (agent_type "") and never as Stop.  A real Task-tool subagent
also emits SubagentStop but carries a non-empty agent_type and must stay quiet.

The notifier is stubbed out, so running this never pushes to a phone.

Run: .venv/Scripts/python.exe test_subagent_stop.py
"""

import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agentwatch.cli as C

BASE = {
    "session_id": "selftest",
    "cwd": str(Path(__file__).resolve().parent),
    "permission_mode": "auto",
    "stop_hook_active": False,
    "last_assistant_message": "done",
}


def run_hook(event, _real_log=False, **extra):
    """Invoke the hook in-process; return (logged_entry, pushes_sent)."""
    pushes = []
    send = "dispatch" if hasattr(C, "dispatch") else "send_bark"
    real_send, real_log, real_stdin = getattr(C, send), C.append_event, sys.stdin
    logged = []
    setattr(C, send, lambda title, b, nc: (pushes.append(title), True)[1])
    if _real_log:
        real_append = real_log
        C.append_event = lambda e: (logged.append(e), real_append(e))[0]
    else:
        C.append_event = logged.append
    sys.stdin = io.StringIO(json.dumps({**BASE, "hook_event_name": event, **extra}))
    try:
        C.cmd_hook(event)
    except SystemExit:
        pass
    finally:
        setattr(C, send, real_send)
        C.append_event, sys.stdin = real_log, real_stdin
    assert logged, f"{event} logged nothing"
    return logged[-1], pushes


def reset_selftest_state():
    """Drop prompt ids left by earlier runs so the dedup check is repeatable."""
    from agentwatch.store import load_state, save_state
    state = load_state()
    ids = state.get("notified_prompt_ids", [])
    keep = [i for i in ids if not i.startswith("selftest-")]
    if len(keep) != len(ids):
        state["notified_prompt_ids"] = keep
        save_state(state)


def main():
    # Main session finishing under Claude Desktop -> must push.
    e, pushes = run_hook("SubagentStop", agent_id="a1b2c3", agent_type="")
    assert e["event_type"] == "task_done", e["event_type"]
    assert e["source"] == "hook_subagent_stop", e["source"]
    assert len(pushes) == 1, f"main session must push, got {pushes}"

    # A real nested subagent finishing -> must stay silent.
    e, pushes = run_hook("SubagentStop", agent_id="d4e5f6", agent_type="Explore")
    assert e["event_type"] == "info", e["event_type"]
    assert e["source"] == "hook_subagent_stop_nested", e["source"]
    assert pushes == [], f"nested subagent must not push, got {pushes}"

    # Plain Stop (terminal Claude Code) unchanged.
    e, pushes = run_hook("Stop")
    assert e["event_type"] == "task_done", e["event_type"]
    assert len(pushes) == 1, f"Stop must still push, got {pushes}"

    # The dedup claim persists in state.json, so clear what earlier runs left
    # behind — otherwise this file only passes once.
    reset_selftest_state()

    # One turn can raise both Stop and SubagentStop -> exactly one push.
    pid = "selftest-turn-0001"
    _, first = run_hook("Stop", prompt_id=pid)
    e, second = run_hook("SubagentStop", prompt_id=pid, agent_id="a1", agent_type="")
    assert len(first) == 1, f"first event of a turn must push, got {first}"
    assert second == [], f"second event of the same turn must not push, got {second}"
    assert e["source"].endswith("_duplicate"), e["source"]

    # A different turn pushes again.
    _, third = run_hook("Stop", prompt_id="selftest-turn-0002")
    assert len(third) == 1, f"a new turn must push, got {third}"

    # One pending AskUserQuestion raises both PreToolUse and a permission
    # Notification — the user must be buzzed once, whichever arrives first.
    qid = "selftest-turn-0003"
    ask_tool = {"prompt_id": qid, "tool_name": "AskUserQuestion",
                "tool_input": {"questions": [{"question": "q", "multiSelect": False,
                                              "options": [{"label": "a"}, {"label": "b"}]}]}}
    ask_notif = {"prompt_id": qid, "notification_type": "permission_prompt",
                 "message": "Claude needs your permission to use AskUserQuestion"}
    _, a = run_hook("PreToolUse", **ask_tool)
    _, b = run_hook("Notification", **ask_notif)
    assert len(a) == 1, f"the question must push, got {a}"
    assert b == [], f"the same question must not push twice, got {b}"

    # Order must not matter: Notification first works the same way.
    qid2 = "selftest-turn-0004"
    _, c = run_hook("Notification", **{**ask_notif, "prompt_id": qid2})
    _, d = run_hook("PreToolUse", **{**ask_tool, "prompt_id": qid2})
    assert len(c) == 1 and d == [], f"order-independent dedup failed: {c} {d}"

    # A lone surrogate used to raise inside append_event, which aborted the
    # hook before it could notify — one odd character cost a whole push.
    surrogate = "finished " + chr(0xDCAA) + " ok"
    _, s1 = run_hook("Stop", _real_log=True, prompt_id="selftest-turn-0005",
                     last_assistant_message=surrogate)
    assert len(s1) == 1, f"an unencodable character must not cost the push, got {s1}"

    print("OK - main session pushes, nested subagent silent, "
          "Stop unchanged, one push per turn, question deduped, bad chars survive")


if __name__ == "__main__":
    main()
