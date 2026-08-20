"""Classify parsed events into AgentWatch event types."""

from __future__ import annotations

from typing import Any

# ── Notification hook keyword sets ────────────────────────────────────────
# Strong keywords → permission_required (user MUST act).
_PERMISSION_KEYWORDS_EN = {
    "permission", "permissions", "allow", "approve", "approval",
    "confirm", "confirmation", "needs your attention",
    "waiting for input", "waiting for user", "requires user",
    "user action required",
}
_PERMISSION_KEYWORDS_ZH = {
    "权限", "允许", "批准", "确认", "等待用户",
    "需要你", "需要用户", "需要操作", "是否继续", "请确认",
}
# Softer keywords → attention_required (user SHOULD check).
_ATTENTION_KEYWORDS_EN = {
    "continue?", "proceed?", "notice", "warning",
    "requires attention", "user input", "intervention",
}
_ATTENTION_KEYWORDS_ZH = {
    "注意", "提醒", "需要处理", "需要介入",
}


def _scan_notification_text(raw_text: str) -> str:
    """Scan Notification hook text for permission / attention keywords.

    Returns 'permission_required', 'attention_required', or 'attention_required'
    (default fallback for Notification events).
    """
    text_lower = raw_text.lower()

    # Check strong permission keywords first.
    for kw in _PERMISSION_KEYWORDS_EN:
        if kw in text_lower:
            return "permission_required"
    for kw in _PERMISSION_KEYWORDS_ZH:
        if kw in text_lower:
            return "permission_required"

    # Check softer attention keywords.
    for kw in _ATTENTION_KEYWORDS_EN:
        if kw in text_lower:
            return "attention_required"
    for kw in _ATTENTION_KEYWORDS_ZH:
        if kw in text_lower:
            return "attention_required"

    # Notification hook fired but no strong keyword → still attention_required.
    return "attention_required"


# Notification.notificationType -> AgentWatch event type.  Anything Claude Code
# sends that is not listed here is housekeeping and stays silent (info).
NOTIFICATION_TYPE_MAP: dict[str, str] = {
    "permission_prompt": "permission_required",
    "worker_permission_prompt": "permission_required",
    "agent_needs_input": "attention_required",
    "elicitation_response": "attention_required",
    # Idle means you have not replied yet — you already know that.  The case
    # worth a buzz ("it finished while you were away") is Stop/SubagentStop.
    "idle_prompt": "info",
    # Completion routes to task_done so it shares the per-turn dedup with
    # Stop/SubagentStop instead of pushing a second time.
    "agent_completed": "task_done",
}


def notification_type(raw: dict[str, Any] | None) -> str:
    """Read the Notification kind from a hook payload.

    The hook input spells it snake_case (notification_type), matching
    hook_event_name and tool_name; the camelCase spelling is accepted too so a
    future rename cannot silently turn the lookup below into dead code.
    """
    raw = raw or {}
    return raw.get("notification_type") or raw.get("notificationType") or ""


def classify(parsed: dict[str, Any]) -> str:
    """Return an event-type label for the parsed event.

    Possible return values:
        permission_required  — Notification hook with permission/approval keywords.
        attention_required   — Notification hook without strong permission keywords.
        task_done            — Stop hook fired.
        danger               — High-risk tool usage detected (policy.py upgrades).
        drift                — Suspected task-boundary violation (policy.py upgrades).
        failure              — Consecutive failures reached threshold (policy.py upgrades).
        pretooluse           — PreToolUse, pending policy evaluation.
        posttooluse          — PostToolUse (success).
        posttooluse_error    — PostToolUse with error indicators.
        info                 — Informational, no notification needed.
    """
    event_name = parsed.get("event_name", "")

    if event_name == "PermissionRequest":
        return "permission_required"

    if event_name == "PermissionDenied":
        return "permission_denied"

    if event_name == "Notification":
        # notificationType is the authoritative field Claude Code sets; trust it
        # over keyword-scanning the message text, which cannot tell "agent
        # finished" from "agent needs you" and reads housekeeping pings
        # (auth_success, quota_auto_resume_*) as things worth a buzz.
        kind = notification_type(parsed.get("raw_event"))
        if kind in NOTIFICATION_TYPE_MAP:
            return NOTIFICATION_TYPE_MAP[kind]
        if kind:
            return "info"
        raw_text = parsed.get("raw_text", "")
        return _scan_notification_text(raw_text)

    if event_name == "Stop":
        return "task_done"

    if event_name == "PreToolUse":
        return "pretooluse"

    if event_name == "PostToolUse":
        if parsed.get("has_error"):
            return "posttooluse_error"
        return "posttooluse"

    return "info"


def classify_simulated(scenario: str) -> str:
    """Map a simulate subcommand to an event type."""
    mapping = {
        "danger": "danger",
        "done": "task_done",
        "drift": "drift",
        "failure": "failure",
        "permission": "permission_required",
        "permission-request": "permission_required",
        "permission-denied": "permission_denied",
    }
    return mapping.get(scenario, "info")
