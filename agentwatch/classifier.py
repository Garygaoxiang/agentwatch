"""Classify parsed events into AgentWatch event types."""

from __future__ import annotations

from typing import Any

# ── Notification hook keyword sets ────────────────────────────────────────
# Input-waiting keywords → input_required (agent is idle, waiting for you to
# TYPE a reply — e.g. "Claude is waiting for your input"). Distinct from a
# yes/no permission prompt.
_INPUT_KEYWORDS_EN = {
    "waiting for your input", "waiting for input", "waiting for user",
    "is waiting", "waiting for you", "awaiting your", "idle",
    "type a response", "your response", "respond to continue",
}
_INPUT_KEYWORDS_ZH = {
    "等你输入", "等待输入", "等待你的", "请输入", "输入内容",
    "回复以继续", "继续输入", "等你回复", "等待回复",
}
# Strong keywords → permission_required (user MUST approve — yes/no/options).
_PERMISSION_KEYWORDS_EN = {
    "permission", "permissions", "allow", "approve", "approval",
    "confirm", "confirmation", "needs your attention",
    "requires user", "user action required",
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
    """Scan Notification hook text and bucket it into a distinct interaction state.

    Returns one of 'input_required', 'permission_required', or
    'attention_required' (default fallback for Notification events).
    """
    text_lower = raw_text.lower()

    # Input-waiting is checked first: "waiting for your input" is the idle
    # state where you must TYPE a reply, not a yes/no approval.
    for kw in _INPUT_KEYWORDS_EN:
        if kw in text_lower:
            return "input_required"
    for kw in _INPUT_KEYWORDS_ZH:
        if kw in text_lower:
            return "input_required"

    # Check strong permission keywords next.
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
