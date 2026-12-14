# Quickstart example: meeting-room booking

The smallest complete agentguard project: 5 classes, 4 records, 3 policy sentences, 1 tool.
It is the project built step by step in [docs/getting-started.md](../../docs/getting-started.md).

    python examples/run_cases.py examples/rooms      # 6/6 as expected (no LLM needed; build/ is included)
    agentguard --project examples/rooms build         # rebuild from the policy text (needs OPENAI_API_KEY)
