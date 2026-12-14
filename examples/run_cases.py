"""Run decision cases for a project. Usage: python examples/run_cases.py examples/<name> [cases.json]

cases.json (default: <project>/cases.json):
[{"label": "...", "tool": "...", "args": {...}, "principal": {...}, "expect": "ALLOW" | "DENY" | "ERROR"}]
No LLM is called: uses the project's build artifacts.
"""
import json
import sys
from pathlib import Path

from agentguard.app import App
from agentguard.core.errors import GuardError

proj = Path(sys.argv[1])
cases = json.loads(Path(sys.argv[2] if len(sys.argv) > 2 else proj / "cases.json").read_text())
app = App(proj)
bad = 0
for c in cases:
    try:
        r = app.check_action(c["tool"], c["args"], c["principal"])
        got, reasons = r["decision"], r["reasons"]
    except GuardError as e:
        got, reasons = "ERROR", [str(e)]
    ok = got == c["expect"]
    bad += not ok
    print(f"{got:<5} {'ok' if ok else 'MISMATCH':<8} {c['label']}")
    for x in reasons:
        print(f"        - {x}")
print(f"\n{len(cases) - bad}/{len(cases)} as expected")
raise SystemExit(bad)
