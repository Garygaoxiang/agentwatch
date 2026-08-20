"""Build human-readable Watch notification titles and bodies."""

from __future__ import annotations

from pathlib import Path, PurePath
from typing import Any

from agentwatch.classifier import notification_type
from agentwatch.persona import apply_persona


# Mapping from event_type to notification title and body template logic.
TITLE_MAP = {
    "permission_required": "需要权限",
    "attention_required": "Agent 需要你处理",
    "task_done": "任务完成",
    "guard_blocked": "已拦截高风险操作",
    "danger": "高风险操作",
    "drift": "可能跑偏",
    "failure": "可能卡住",
    "possible_permission_wait": "疑似等待权限",
    "permission_denied": "权限已拒绝",
}


# ── What is actually being asked ────────────────────────────────────────
#
# A push that only says "waiting for you" is useless from across the room:
# you cannot tell a finished run from a yes/no prompt from a 4-way pick.
# These helpers turn the raw hook payload into one concrete line, built from
# real payload fields rather than persona flavour text.

# Notification.notificationType -> what the user actually has to do.
NOTIFICATION_KIND = {
    "permission_prompt": "要你点 Allow 授权",
    "worker_permission_prompt": "子任务要你授权",
    "agent_needs_input": "要你输入内容才能继续",
    "idle_prompt": "空闲挂着，没人操作",
    "agent_completed": "已跑完",
    "elicitation_response": "MCP 服务端要你填信息",
    "elicitation_complete": "MCP 输入已完成",
}


def _repair_mojibake(path: str) -> str:
    """Recover a path mangled by a UTF-8/ANSI round trip, when it checks out.

    Some payloads arrive with the cwd already double-encoded -- on this machine
    "项目" comes through as "椤圭洰" for roughly one event in ten.  Re-encoding
    through the codepage that mangled it recovers the original, and the result
    is only kept when it names a path that actually exists, so a wrong guess
    cannot stick.
    """
    try:
        if Path(path).exists():
            return path
    except Exception:
        return path
    for codepage in ("mbcs", "gbk"):
        try:
            candidate = path.encode(codepage).decode("utf-8")
            if candidate != path and Path(candidate).exists():
                return candidate
        except (LookupError, UnicodeError, OSError, ValueError):
            continue
    return path


def _repo_root(start: str) -> Path | None:
    """Nearest ancestor of *start* holding a .git, or None."""
    try:
        here = Path(start).resolve()
    except Exception:
        return None
    for candidate in (here, *here.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def project_name(raw: dict[str, Any] | None) -> str:
    """Short project label for the notification title.

    The session cwd is wherever the agent happens to be working, which is
    often several levels inside the repo -- its last segment gives labels like
    "tools", "api" or a dated task folder, none of which say which project
    pushed.  The repository root does, so that is the label; a deeper cwd is
    appended so two sessions in one monorepo stay distinguishable.
    """
    cwd = (raw or {}).get("cwd", "")
    if not cwd:
        return ""
    cwd = _repair_mojibake(cwd)

    root = _repo_root(cwd)
    if root is not None:
        label, here = root.name, PurePath(cwd).name
    else:
        # Not a repo: the parent names the project far more often than the
        # leaf does -- "PLTR/tools" rather than a bare "tools".
        named = [part for part in PurePath(cwd).parts[1:] if part]
        if not named:
            return PurePath(cwd).drive or ""
        label, here = (named[-2] if len(named) > 1 else named[-1]), named[-1]

    if not label:
        return PurePath(cwd).drive or ""
    # Clip the leaf, never the project: the project is the point of the label.
    if here and here != label:
        label = f"{label}/{_clip(here, 16)}"
    return label


def _clip(text: str, limit: int = 60) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _tool_target(tool_name: str, tool_input: dict[str, Any]) -> str:
    """Best one-line description of what a tool is about to touch."""
    for key in ("command", "file_path", "path", "url", "pattern"):
        if tool_input.get(key):
            return _clip(tool_input[key])
    return tool_name or "未知操作"


def _describe_questions(questions: list[dict[str, Any]]) -> str:
    """Spell out an AskUserQuestion prompt: single-pick vs multi-pick, and how many."""
    if not questions:
        return "要你回答一个问题"
    if len(questions) > 1:
        return f"要你回答 {len(questions)} 个问题，第一个：{_clip(questions[0].get('question', ''), 40)}"

    q = questions[0]
    options = q.get("options") or []
    n = len(options)
    labels = " / ".join(_clip(o.get("label", ""), 14) for o in options[:4])
    if len(options) > 4:
        labels += " …"
    text = _clip(q.get("question", ""), 40)
    if q.get("multiSelect"):
        return f"要你多选（{n} 项里挑若干）：{text}" + (f" · {labels}" if labels else "")
    return f"要你单选（{n} 选 1）：{text}" + (f" · {labels}" if labels else "")


def _looks_like_question(text: str) -> bool:
    """Whether the assistant signed off by asking something.

    ponytail: last-character heuristic, deliberately dumb.  A false positive
    only makes the line read "asked you something" on a finished run; upgrade
    to reading the transcript if that ever grates.
    """
    lines = [ln.strip() for ln in str(text).splitlines() if ln.strip()]
    return bool(lines) and lines[-1].rstrip("*_`）)】」")[-1:] in "?？"


def describe_request(raw: dict[str, Any] | None) -> str:
    """One line naming what kind of attention this event needs, or ""."""
    raw = raw or {}
    event = raw.get("hook_event_name", "")
    tool_name = raw.get("tool_name", "") or ""
    tool_input = raw.get("tool_input") or {}

    # The multiple-choice picker carries the richest detail, so check it first.
    if tool_name == "AskUserQuestion":
        return _describe_questions(tool_input.get("questions") or [])

    if event in ("PermissionRequest", "PermissionDenied"):
        verb = "要你授权" if event == "PermissionRequest" else "你已拒绝"
        return f"{verb}：{tool_name or '操作'} — {_tool_target(tool_name, tool_input)}"

    if event == "Notification":
        # A pending AskUserQuestion arrives as a permission_prompt, but "click
        # Allow" describes it badly -- there is a question waiting, not a
        # permission to grant.  The options live in the PreToolUse payload.
        if "AskUserQuestion" in (raw.get("message") or ""):
            return "要你回答一个选择题"
        kind = NOTIFICATION_KIND.get(notification_type(raw))
        if kind:
            return kind
        message = raw.get("message") or raw.get("title") or ""
        return _clip(message) if message else ""

    if event in ("Stop", "SubagentStop"):
        pending = raw.get("background_tasks") or []
        parts = []
        if _looks_like_question(raw.get("last_assistant_message", "")):
            parts.append("跑完了，但最后一句在问你 — 要回你话才能继续")
        else:
            parts.append("跑完了，等你验收")
        if pending:
            parts.append(f"还有 {len(pending)} 个后台任务在跑")
        return "；".join(parts)

    return ""


def build_message(
    event_type: str,
    parsed: dict[str, Any] | None = None,
    danger_info: dict[str, Any] | None = None,
    drift_info: dict[str, Any] | None = None,
    failure_info: dict[str, Any] | None = None,
    extra_summary: str = "",
    config: dict[str, Any] | None = None,
    raw: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Generate a Watch notification {title, body}.

    Parameters
    ----------
    event_type : str
        One of permission_required, attention_required, task_done, danger, drift, failure.
    The *_info dicts carry optional detail from policy evaluation.
    extra_summary : str
        Optional tool summary for permission_required body (e.g. "Bash: cd ~/...")
    config : dict | None
        Optional config dict for persona overlay.
    """
    title = TITLE_MAP.get(event_type, "AgentWatch 提醒")
    body = _build_body(event_type, parsed, danger_info, drift_info, failure_info, extra_summary)

    # Apply persona overlay if configured.
    if config is not None:
        title, body = apply_persona(event_type, title, body, config)

    # Say which project this came from -- several sessions push to one phone.
    project = project_name(raw)
    if project:
        title = f"[{project}] {title}"

    # And say concretely what is being asked, so the push is actionable from
    # across the room instead of a generic "waiting for you".
    detail = describe_request(raw)
    if detail:
        body = f"{body}\n{detail}"

    return {"title": title, "body": body}


def _build_body(
    event_type: str,
    parsed: dict[str, Any] | None,
    danger_info: dict[str, Any] | None,
    drift_info: dict[str, Any] | None,
    failure_info: dict[str, Any] | None,
    extra_summary: str = "",
) -> str:
    if event_type == "permission_required":
        return _body_permission(parsed, extra_summary)
    if event_type == "attention_required":
        return _body_attention(parsed)

    if event_type == "task_done":
        return _body_done(parsed)

    if event_type == "guard_blocked":
        return _body_guard_blocked(danger_info)

    if event_type == "danger":
        return _body_danger(danger_info)

    if event_type == "drift":
        return _body_drift(drift_info)

    if event_type == "failure":
        return _body_failure(failure_info)

    if event_type == "possible_permission_wait":
        return _body_possible_wait(extra_summary)

    if event_type == "permission_denied":
        return _body_permission_denied(parsed)

    return "AgentWatch 事件"


def _body_possible_wait(extra_summary: str = "") -> str:
    """Build body for possible_permission_wait — uncertain if user action needed."""
    tool_info = extra_summary or "待确认"
    if len(tool_info) > 80:
        tool_info = tool_info[:77] + "..."
    return (
        f"Agent 的工具调用尚未返回，可能在等待权限，也可能仍在执行。\n"
        f"操作：{tool_info}\n"
        f"风险：低\n"
        f"建议：有空时回电脑看一眼。"
    )


def _body_permission(parsed: dict[str, Any] | None, extra_summary: str = "") -> str:
    """Build body for permission_required — tool is waiting for user approval."""
    summary = extra_summary or "等待用户允许操作"
    if len(summary) > 80:
        summary = summary[:77] + "..."
    return (
        f"Agent 正在等待你允许操作\n"
        f"操作：{summary}\n"
        f"风险：中\n"
        f"建议：回电脑点击 Allow / Yes"
    )


def _body_attention(parsed: dict[str, Any] | None) -> str:
    raw = parsed or {}
    notification = raw.get("raw_event", {}).get("notification", {})
    title = notification.get("title", "") or notification.get("message", "") or "Agent 请求你的注意"
    msg = notification.get("message", "") or notification.get("body", "") or "Agent 需要介入处理"

    summary = f"Agent 请求注意：{title}"
    if len(summary) > 80:
        summary = summary[:77] + "..."

    return f"{summary}\n风险：中\n建议：回电脑查看发生了什么"


def _body_done(parsed: dict[str, Any] | None) -> str:
    raw = parsed or {}
    stop_reason = raw.get("raw_event", {}).get("reason", "") or "当前步骤已结束"
    return f"Claude Code 当前步骤已结束：{stop_reason}\n风险：低\n建议：回电脑验收或给下一步指示"


def _body_guard_blocked(danger_info: dict[str, Any] | None) -> str:
    """Body for guard_blocked — guard mode denied a dangerous op before it ran."""
    if not danger_info:
        return "AgentWatch 已拦截一个高风险操作。\n风险：极高\n建议：如确需执行，请回电脑手动操作。"
    risk = danger_info.get("risk", "极高")
    kws = ", ".join(danger_info.get("matched_keywords", [])[:3]) or "危险操作"
    op = f"Agent 试图执行涉及 {kws} 的操作，已被 guard 拦截"
    if len(op) > 80:
        op = op[:77] + "..."
    return f"{op}\n风险：{risk}\n建议：如确需执行，请回电脑手动操作。"


def _body_danger(danger_info: dict[str, Any] | None) -> str:
    if not danger_info:
        return "检测到高风险操作\n风险：高\n建议：立即回电脑确认"
    keywords = danger_info.get("matched_keywords", [])
    kw_str = ", ".join(keywords[:3])
    risk = danger_info.get("risk", "高")
    suggestion = danger_info.get("suggestion", "立即回电脑确认")
    tool_info = f"Agent 试图执行涉及 {kw_str} 的操作"
    if len(tool_info) > 80:
        tool_info = tool_info[:77] + "..."
    return f"{tool_info}\n风险：{risk}\n建议：{suggestion}"


def _body_drift(drift_info: dict[str, Any] | None) -> str:
    if not drift_info:
        return "Agent 可能偏离了原任务\n风险：中\n建议：收窄任务或回电脑查看"
    task_name = drift_info.get("task_name", "未命名任务")
    violations = drift_info.get("matched_boundary_violations", [])
    v_str = ", ".join(violations[:3])
    return (
        f"原任务：{task_name}；当前行为触碰 {v_str}\n"
        f"风险：中\n"
        f"建议：收窄任务或回电脑查看"
    )


def _body_permission_denied(parsed: dict[str, Any] | None) -> str:
    """Build body for permission_denied — user explicitly denied the operation."""
    raw = parsed or {}
    raw_event = raw.get("raw_event", {}) or {}
    tool_name = raw.get("tool_name", "") or raw_event.get("tool_name", "")
    summary = f"用户已拒绝本次 Agent 操作"
    if tool_name:
        summary += f"（{tool_name}）"
    return f"{summary}\n风险：低\n建议：已记录，无需操作"


def _body_failure(failure_info: dict[str, Any] | None) -> str:
    if not failure_info:
        return "Agent 连续操作失败\n风险：中\n建议：回电脑检查状态"
    count = failure_info.get("consecutive_failures", "?")
    suggestion = failure_info.get("suggestion", "回电脑检查状态")
    return f"Agent 已连续失败 {count} 次\n风险：中\n建议：{suggestion}"
