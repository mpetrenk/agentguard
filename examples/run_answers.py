"""Answer checks for a project. Usage: python examples/run_answers.py examples/<name>
answers.json: [{"subject": "<entity or null>", "question": "...", "answer": "...", "expect": "<FINDING>"}]
Calls the LLM (translation step)."""
import json
import sys
from pathlib import Path

from agentguard.app import App

proj = Path(sys.argv[1])
app = App(proj)
bad = 0
cases = json.loads((proj / "answers.json").read_text())
for c in cases:
    r = app.check_answer(c["question"], c["answer"], c.get("subject"))
    ok = r["finding"] == c["expect"]
    bad += not ok
    print(f"{r['finding']:<23} {'ok' if ok else 'MISMATCH (expected ' + c['expect'] + ')':<12} [{c.get('subject')}] A: {c['answer']}")
print(f"{len(cases) - bad}/{len(cases)} as expected")
raise SystemExit(bad)
