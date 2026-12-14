"""Gate a Claude Agent SDK agent's tool calls with agentguard.

    from agentguard import Guard
    from agentguard.integrations.claude import pre_tool_use_hook
    from claude_agent_sdk import ClaudeAgentOptions, HookMatcher

    guard = Guard("path/to/project")                       # in-process, or pass url="http://host:8088"
    hook = pre_tool_use_hook(guard=guard, principal=lambda: {"id": "agent-1", "role": "assistant"},
                             tool_prefix="mcp__myserver__")
    options = ClaudeAgentOptions(hooks={"PreToolUse": [
        HookMatcher(matcher="mcp__myserver__.*", hooks=[hook], on_failure="block")]})

Rules:
- `principal` must come from your session (who the user/agent really is), never from Claude's output.
- Use on_failure="block" so a guard error blocks the call instead of letting it through.
- Only tools listed in tools.json are allowed; anything else is denied by default.
Requires: pip install "agentguard[claude]" (claude-agent-sdk, httpx).
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable

from ..core.errors import ConfigError, GuardError

Principal = Callable[[], dict]


def decide(tool: str, args: dict, principal: dict, *, guard: Any = None, url: str | None = None,
           timeout: float = 120.0) -> dict:
    """Return {"decision": "ALLOW"|"DENY", "reasons": [...]} from a local Guard or an agentguard server."""
    if (guard is None) == (url is None):
        raise ValueError("pass exactly one of guard= or url=")
    if guard is not None:
        try:
            return guard.check_action(tool, args, principal)
        except (GuardError, ConfigError) as e:
            return {"decision": "DENY", "reasons": [f"{type(e).__name__}: {e}"]}
    import httpx
    r = httpx.post(f"{url.rstrip('/')}/v1/check/action", json={"tool": tool, "args": args, "principal": principal},
                   timeout=timeout)
    body = r.json()
    if r.status_code != 200:
        return {"decision": "DENY", "reasons": [str(body.get("detail", f"HTTP {r.status_code}"))]}
    return body


def pre_tool_use_hook(*, principal: Principal, guard: Any = None, url: str | None = None, tool_prefix: str = "",
                      on_decision: Callable[[str, dict, dict], None] | None = None,
                      shadow: bool = False):
    """Build an async PreToolUse callback for claude_agent_sdk.

    tool_prefix: removed from Claude's tool name before lookup (MCP tools are named mcp__<server>__<tool>).
    on_decision: optional callback(tool, args, result) for logging.
    shadow: log decisions but never block (use while tuning policies, then turn off).
    """
    async def hook(input_data, tool_use_id, context):
        name = input_data.get("tool_name", "")
        tool = name[len(tool_prefix):] if tool_prefix and name.startswith(tool_prefix) else name
        args = input_data.get("tool_input") or {}
        result = await asyncio.to_thread(decide, tool, args, principal(), guard=guard, url=url)
        if on_decision:
            on_decision(tool, args, result)
        if shadow or result.get("decision") == "ALLOW":
            return {}
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "agentguard: " + "; ".join(map(str, result.get("reasons") or ["denied"]))}}
    return hook
