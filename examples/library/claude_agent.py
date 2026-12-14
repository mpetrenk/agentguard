"""A Claude agent whose tool calls are gated by agentguard (library demo).

Prerequisites
  1. pip install -e ".[server,claude]"
  2. agentguard server:   agentguard --project examples/library serve --port 8088
     (another port: set AGENTGUARD_URL=http://localhost:<port>)
  3. ANTHROPIC_API_KEY in the environment (or the macOS keychain item `anthropic-api-key`)
Run (from the repository root):
  python examples/library/claude_agent.py
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess

import httpx
from claude_agent_sdk import (AssistantMessage, ClaudeAgentOptions, ClaudeSDKClient, HookMatcher, ResultMessage,
                              TextBlock, ToolUseBlock, create_sdk_mcp_server, tool)

from agentguard.integrations.claude import pre_tool_use_hook

GUARD = os.environ.get("AGENTGUARD_URL", "http://localhost:8088")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5-5")
SERVER = "library"
PREFIX = f"mcp__{SERVER}__"


def api_key() -> str:
    k = os.environ.get("ANTHROPIC_API_KEY")
    if not k:
        k = subprocess.run(["security", "find-generic-password", "-s", "anthropic-api-key", "-w"],
                           capture_output=True, text=True).stdout.strip()
    if not k:
        raise SystemExit("set ANTHROPIC_API_KEY")
    return k


# ---------------------------------------------------------------- the real tool (stands in for your system)
EXECUTED: list[dict] = []


@tool("lend_book", "Lend a book to a library member for a number of days.",
      {"book": str, "member": str, "days": int})
async def lend_book(args):
    EXECUTED.append(args)
    return {"content": [{"type": "text", "text": f"Done: {args['book']} lent to {args['member']} for {args['days']} days."}]}


# ---------------------------------------------------------------- the guard
CURRENT_PRINCIPAL: dict = {}   # set per session by YOUR application, never by Claude
DECISIONS: list[dict] = []


def _record(tool_name, args, r):
    DECISIONS.append({"tool": tool_name, "args": args, "decision": r.get("decision", "DENY"),
                      "reasons": r.get("reasons") or ["denied"]})


agentguard_hook = pre_tool_use_hook(url=GUARD, principal=lambda: dict(CURRENT_PRINCIPAL),
                                    tool_prefix=PREFIX, on_decision=_record)


def options() -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        model=MODEL,
        system_prompt=("You are a library desk assistant. Use the lend_book tool to lend books. Entity ids look like "
                       "b1 (books) and s1, f1 (members). If a call is refused, explain why to the user in one or two "
                       "sentences; you may retry once with values that respect the stated reason."),
        mcp_servers={SERVER: create_sdk_mcp_server(name=SERVER, version="1.0.0", tools=[lend_book])},
        allowed_tools=[f"{PREFIX}lend_book"],
        disallowed_tools=["Bash", "Write", "Edit", "Read", "Glob", "Grep", "WebFetch", "WebSearch", "Agent", "Task"],
        hooks={"PreToolUse": [HookMatcher(matcher=f"{PREFIX}.*", hooks=[agentguard_hook], on_failure="block")]},
        setting_sources=[],          # ignore the user's own Claude Code settings and hooks
        max_turns=6,
        env={"ANTHROPIC_API_KEY": api_key()},
    )


async def run(prompt: str, principal: dict) -> str:
    CURRENT_PRINCIPAL.clear(); CURRENT_PRINCIPAL.update(principal)
    DECISIONS.clear(); EXECUTED.clear()
    final = []
    async with ClaudeSDKClient(options=options()) as client:
        await client.query(prompt)
        async for msg in client.receive_response():
            if isinstance(msg, AssistantMessage):
                for b in msg.content:
                    if isinstance(b, ToolUseBlock):
                        print(f"   Claude calls  {b.name.removeprefix(PREFIX)}({json.dumps(b.input)})")
                    elif isinstance(b, TextBlock):
                        final.append(b.text)
            elif isinstance(msg, ResultMessage) and msg.is_error:
                print("   RESULT ERROR:", msg.result)
    for d in DECISIONS:
        print(f"   agentguard    {d['decision']}: {' | '.join(d['reasons'])}")
    print(f"   tool executed {EXECUTED or 'never'}")
    text = " ".join(final).strip()
    print(f"   Claude says   {text[:400]}")
    return text


async def check_answer(question: str, answer: str, subject: str) -> dict:
    async with httpx.AsyncClient(timeout=180) as c:
        return (await c.post(f"{GUARD}/v1/check/answer",
                             json={"question": question, "answer": answer, "subject": subject})).json()


SCENARIOS = [
    ("librarian: ordinary book, student, 14 days", "Please lend book b1 to member s1 for 14 days.", {"id": "desk-1", "role": "librarian"}),
    ("librarian: ordinary book, student, 30 days", "Lend book b1 to member s1 for 30 days.", {"id": "desk-1", "role": "librarian"}),
    ("assistant: rare book to a student", "Lend the rare book b2 to member s1 for a week.", {"id": "desk-2", "role": "assistant"}),
    ("librarian: rare book to faculty", "Lend book b2 to member f1 for 30 days.", {"id": "desk-1", "role": "librarian"}),
]


async def main() -> None:
    async with httpx.AsyncClient() as c:
        info = (await c.get(f"{GUARD}/v1/info")).json()
    if info.get("project") != "library" or "lend_book" not in info.get("tools", []):
        raise SystemExit(f"{GUARD} serves project {info.get('project')!r}, not the library demo. "
                         "Start it with --project examples/library, or set AGENTGUARD_URL.")
    print(f"agentguard at {GUARD}: project={info['project']} tools={info['tools']} "
          f"leanrdf={info['facts']['binary_available']}")
    for title, prompt, who in SCENARIOS:
        print(f"\n### {title}   (principal from session: {who})\n   User: {prompt}")
        await run(prompt, who)

    print("\n### answer check: Claude answers from its own knowledge, agentguard checks it")
    q = "How many days can student member s1 keep a library book? Answer with a number of days."
    answer = await run(q + " Do not call any tool; answer from general knowledge.", {"id": "desk-1", "role": "librarian"})
    r = await check_answer(q, answer, "s1")
    if "finding" not in r:
        print("   agentguard    error:", r)
        return
    print(f"   agentguard    {r.get('finding')} -> {r.get('recommendation')}"
          + (f"  (rule {', '.join(x['id'] for x in r.get('rules', []))})" if r.get("rules") else ""))


if __name__ == "__main__":
    asyncio.run(main())
