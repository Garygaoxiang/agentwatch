"""Self-check for notification classification.

A push that just says "waiting for you" is useless from across the room.  These
assert that each hook payload turns into a line naming what is actually needed:
finished vs asking, approve vs pick-one-of-N vs pick-several, and which project.

Run: .venv/Scripts/python.exe test_notify_classify.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agentwatch.message_builder import build_message, describe_request, project_name

CWD = {"cwd": str(Path(__file__).resolve().parent)}


def ask(multi, options, question="pick"):
    return {**CWD, "hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion",
            "tool_input": {"questions": [{"question": question, "multiSelect": multi,
                                          "options": [{"label": o} for o in options]}]}}


def check_project_labels():
    """The label must name the project, not wherever the agent happens to stand.

    The session cwd is often several levels inside a repo, so its last segment
    alone gives labels like "tools", "api" or a dated task folder -- with
    several sessions pushing to one phone, none of those say who called.
    """
    import tempfile
    from agentwatch.message_builder import project_name

    def label(cwd):
        return project_name({"cwd": str(cwd)})

    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "myproj"
        (repo / ".git").mkdir(parents=True)
        deep = repo / "apps" / "api"
        deep.mkdir(parents=True)

        # Inside a repo the root names the project; the leaf keeps two sessions
        # in one monorepo apart.
        assert label(deep) == "myproj/api", label(deep)
        assert label(repo) == "myproj", label(repo)

        # The project survives clipping even when the leaf is long -- it is the
        # part of the label that carries the meaning.
        long_leaf = repo / ("260819-083-a-very-long-task-folder-name")
        long_leaf.mkdir()
        assert label(long_leaf).startswith("myproj/"), label(long_leaf)
        assert len(label(long_leaf)) < len(str(long_leaf))

        # Outside a repo the parent still names the project better than the
        # leaf: "plain/tools", never a bare "tools".
        plain = Path(tmp) / "plain" / "tools"
        plain.mkdir(parents=True)
        assert label(plain) == "plain/tools", label(plain)

    # No cwd, no label -- the title is left alone rather than prefixed with junk.
    assert project_name({}) == ""
    assert project_name(None) == ""


def main():
    # Which project the push came from.
    check_project_labels()
    # Derived, not hardcoded: the checkout is not always called "agentwatch".
    here = Path(CWD["cwd"]).name
    assert project_name(CWD) == here, project_name(CWD)
    assert project_name({}) == ""
    title = build_message("task_done", {}, raw=CWD)["title"]
    assert title.startswith(f"[{here}]"), title

    # Finished vs still wants something from you.
    done = describe_request({**CWD, "hook_event_name": "Stop",
                             "last_assistant_message": "全部改完了。"})
    asking = describe_request({**CWD, "hook_event_name": "Stop",
                               "last_assistant_message": "改完了。" + chr(10) + "要补测试吗？"})
    assert "验收" in done and "问你" not in done, done
    assert "问你" in asking, asking

    # Background work still running is not the same as finished.
    busy = describe_request({**CWD, "hook_event_name": "SubagentStop",
                             "last_assistant_message": "ok", "background_tasks": [1, 2]})
    assert "2 个后台任务" in busy, busy

    # Approve/deny vs pick-one-of-N vs pick-several must not read alike.
    approve = describe_request({**CWD, "hook_event_name": "PermissionRequest",
                                "tool_name": "Bash",
                                "tool_input": {"command": "rm -rf /tmp/build"}})
    single = describe_request(ask(False, ["A", "B", "C", "D"]))
    multi = describe_request(ask(True, ["A", "B", "C", "D"]))
    assert "授权" in approve and "rm -rf /tmp/build" in approve, approve
    assert "单选" in single and "4 选 1" in single, single
    assert "多选" in multi and "4 项" in multi, multi
    assert len({approve, single, multi}) == 3, "the three must read differently"

    # Option count is read from the payload, not assumed to be four.
    assert "2 选 1" in describe_request(ask(False, ["yes", "no"]))

    # Notification kinds stay distinct.
    kinds = {t: describe_request({**CWD, "hook_event_name": "Notification",
                                  "notificationType": t})
             for t in ("permission_prompt", "agent_needs_input", "idle_prompt")}
    assert len(set(kinds.values())) == 3, kinds
    assert "Allow" in kinds["permission_prompt"], kinds

    # Unknown/irrelevant events add no line rather than guessing.
    assert describe_request({}) == ""
    assert describe_request({**CWD, "hook_event_name": "PostToolUse"}) == ""

    # notificationType decides routing; housekeeping pings must not buzz.
    from agentwatch.classifier import classify
    from agentwatch.event_parser import parse_event
    from agentwatch.policy import should_send_notification

    def route(kind):
        raw = {**CWD, "hook_event_name": "Notification", "notificationType": kind,
               "message": "Claude needs your permission to use Bash"}
        return classify(parse_event(raw, "Notification"))

    assert route("permission_prompt") == "permission_required"
    assert route("agent_needs_input") == "attention_required"
    # Completion shares task_done so it dedups against Stop instead of double-pushing.
    assert route("agent_completed") == "task_done"
    # Idle is you not having replied yet, and auth/quota pings are housekeeping.
    for quiet in ("idle_prompt", "auth_success", "quota_auto_resume_fired"):
        assert route(quiet) == "info", quiet
        assert not should_send_notification(route(quiet), {"mode": "actionable"}), quiet
    # Older Claude Code sends no notificationType — keyword scan still covers it.
    assert classify(parse_event({**CWD, "hook_event_name": "Notification",
                                 "message": "Claude needs your permission to use Bash"},
                                "Notification")) == "permission_required"

    print("OK - project tagged; done/asking, approve/single/multi all distinct; "
          "notification types routed, housekeeping silent")


if __name__ == "__main__":
    main()
