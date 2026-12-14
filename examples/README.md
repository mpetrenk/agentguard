# Examples

Each directory is a complete agentguard project with its rules already built, so you can run the cases without an
LLM key. Every example uses the same library code.

| Example | Domain | What it shows | Run |
|---|---|---|---|
| [rooms](rooms) | Meeting-room booking | The quickstart: a computed limit and a class-based permission | `python examples/run_cases.py examples/rooms` |
| [library](library) | Library lending | End-to-end script, Claude agent, a rule over two entities | `examples/library/run_e2e.sh` |
| [retail](retail) | Returns and refunds | Fees and refund amounts, RDFS inference for an untyped item | `python examples/run_cases.py examples/retail` |
| [bi](bi) | Data access | OWL restriction (PII tables), multi-table queries | `python examples/run_cases.py examples/bi` |
| [clinic](clinic) | Prescribing | Dose formulas, an allergy rule over patient and drug | `python examples/run_cases.py examples/clinic` |

Scripts:

- `run_cases.py PROJECT`: runs `PROJECT/cases.json` (tool calls with expected decisions). No LLM.
- `run_answers.py PROJECT`: runs `PROJECT/answers.json` (answer checks). Calls the LLM.

To rebuild an example from its policy text: `agentguard --project examples/<name> build` (needs `OPENAI_API_KEY`).
Rebuilt rules may be worded differently; review them and rerun the cases.
