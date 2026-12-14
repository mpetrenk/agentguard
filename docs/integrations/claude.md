# Claude agents

agentguard plugs into the [Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/hooks) as a `PreToolUse`
hook: every tool call is checked before it runs. Denied calls never execute, and Claude receives the reasons.

```bash
pip install "agentguard[claude]"
```

## In-process

```python
from agentguard import Guard
from agentguard.integrations.claude import pre_tool_use_hook
from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, HookMatcher

guard = Guard("path/to/project")

def session_principal() -> dict:
    # From YOUR login/session. Never from the model's output.
    return {"id": "agent-7", "role": "assistant"}

hook = pre_tool_use_hook(guard=guard, principal=session_principal, tool_prefix="mcp__library__")

options = ClaudeAgentOptions(
    mcp_servers={"library": my_mcp_server},
    allowed_tools=["mcp__library__lend_book"],
    hooks={"PreToolUse": [HookMatcher(matcher="mcp__library__.*", hooks=[hook], on_failure="block")]},
)
```

## Against a running server

```python
hook = pre_tool_use_hook(url="http://localhost:8088", principal=session_principal, tool_prefix="mcp__library__")
```

## Options

| Argument | Meaning |
|---|---|
| `guard` or `url` | A local `Guard`, or the base URL of `agentguard serve`. Exactly one. |
| `principal` | Function returning the caller's principal for the current session. |
| `tool_prefix` | Removed from Claude's tool name before lookup. MCP tools are named `mcp__<server>__<tool>`. |
| `on_decision(tool, args, result)` | Optional callback, e.g. for logging. |
| `shadow=True` | Log decisions but never block. Use it to tune policies on real traffic, then turn it off. |

A malformed call (wrong argument names or types) becomes a denial with the error as the reason.

## What happens on a denial

With the library example, asking an agent to "lend book b1 to member s1 for 30 days":

1. Claude calls `lend_book(book="b1", member="s1", days=30)`.
2. agentguard returns `DENY: (<= 30 maxLoanDays) contradicts the policy; the policy gives maxLoanDays = 14`.
3. The tool does not run. Claude reads the reason, retries with `days=14`, and the call is allowed.

Run it yourself with [examples/library/claude_agent.py](https://github.com/mpetrenk/agentguard/blob/main/examples/library/claude_agent.py) (needs
`ANTHROPIC_API_KEY`).

## Checklist

- [ ] `on_failure="block"`: otherwise the SDK lets a call through if the hook fails.
- [ ] A `matcher` that covers exactly the tools in `tools.json`. Unlisted tools are denied by default.
- [ ] Tool and argument names in `tools.json` match the agent's tools exactly.
- [ ] The principal comes from your session.
- [ ] The agent has no other way to do the same thing (a shell, raw SQL, an ungoverned MCP server).
- [ ] `agentguard warm` before go-live, so first calls do not wait for certification.

## Checking answers

Hooks guard actions. To check what Claude tells the user, call `guard.check_answer(question, answer, subject)` on
the final text before showing it. Handle `REVISE` by sending the finding and rules back to Claude, and `CLARIFY`
by asking the user for the missing fact.

## Other frameworks

Any framework works: before running a tool, call `guard.check_action(tool, args, principal)` (or
`POST /v1/check/action`) and run the tool only on `ALLOW`. With the Anthropic Messages API, return a
`tool_result` with `is_error: true` and the reasons on `DENY`.
