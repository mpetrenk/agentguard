# End-to-end demo: library lending (synthetic data)

Inputs a user writes:

| File | Content |
|---|---|
| `ontology.ttl` | Book, RareBook, ReferenceBook, Member, Student, Faculty; 3 books and 2 members |
| `policies/lending-policy.md` | 5 plain-language rules (one value rule, four permission rules) |
| `tools.json` | one tool, `lend_book(book, member, days)`, with the check `days <= maxLoanDays` |
| `agentguard.json` | declares the computed value `maxLoanDays` |
| `cases.json`, `answers.json` | expected decisions, used to test the build |

Run everything (from the repository root):

    export OPENAI_API_KEY=...
    examples/library/run_e2e.sh              # info, build, Cedar, facts, 9 tool cases, 3 answers, HTTP, audit
    examples/library/run_e2e.sh --skip-build # reuse build/ (no LLM for the build step)

Expected: `9/9 as expected`, `3/3 as expected`, `ALL STEPS PASSED`. The build is LLM-drafted, so read
`build/policies.cedar` and `build/report.json` each time; a rebuild may word rules differently.

## With a Claude agent

`claude_agent.py` runs a Claude Agent SDK agent whose `lend_book` calls go through a `PreToolUse` hook to
agentguard (`on_failure="block"`, so a guard failure blocks the call). The caller's role comes from the session,
not from Claude.

    pip install -e ".[server,claude]"
    agentguard --project examples/library serve --port 8096                               # terminal 1
    AGENTGUARD_URL=http://localhost:8096 python examples/library/claude_agent.py          # terminal 2

Needs `ANTHROPIC_API_KEY` (or the macOS keychain item `anthropic-api-key`) and `OPENAI_API_KEY` on the server
for the answer check. The script refuses to run if the server is serving a different project.
