# Python API

```python
from agentguard import Guard, GuardError, ConfigError
```

## `Guard(project=None)`

Loads a project: the directory (or its `agentguard.json`), else `$AGENTGUARD_PROJECT`, else the current directory.
Raises `ConfigError` for an invalid project. Create one `Guard` per project and reuse it; it caches certified facts.

## `Guard.check_action(tool, args, principal) -> dict`

Checks one tool call. Does not call an LLM.

```python
r = guard.check_action("book_room", {"room": "room1", "employee": "ian", "hours": 4},
                       {"id": "bot-1", "role": "booking_assistant"})
```

```jsonc
{
  "decision": "DENY",                      // ALLOW | DENY
  "reasons": [
    "Cedar [room1]: permitted by policy0",
    "Entitlement [ian]: (<= 4 maxBookingHours) contradicts the policy; the policy gives maxBookingHours = 2"
  ],
  "cedar": {"decision": "ALLOW", "per_resource": [
      {"resource": "room1", "decision": "ALLOW", "errors": [],
       "policies": [{"id": "policy0", "sources": ["Booking assistants may book rooms for employees.", "..."]}]}]},
  "entitlements": [{"subject": "ian", "claim": "(<= 4 maxBookingHours)", "finding": "INVALID", "required": "VALID",
                    "passed": false, "policy_values": {"maxBookingHours": "2"},
                    "rules": [{"id": "R1", "smt": "(=> is_Intern (= maxBookingHours 2))", "sources": ["..."]}]}],
  "facts": {"ian": {"certified_classes": ["Employee", "Intern"], "certificates": [{"class": "Intern", "sha256": "..."}]}},
  "degraded": false,                       // true if some fact was UNKNOWN
  "closed_world": true, "facts_profile": "owl", "stale_build": false,
  "kind": "action", "tool": "book_room", "args": {"...": "..."}, "principal": "bot-1"
}
```

Raises `GuardError` for a malformed request: unknown argument, wrong type, unknown entity, missing principal
attribute. An unknown **tool** is not an error; it returns `DENY`.

## `Guard.check_answer(question, answer, subject=None, models=None) -> dict`

Checks an answer against the SMT rules. Calls the LLM to translate the text into logic.

```python
r = guard.check_answer("How long can this employee book a room?", "Up to 8 hours.", subject="ian")
r["finding"], r["recommendation"]      # ('INVALID', 'REVISE')
```

Fields: `finding`, `recommendation` (`SERVE`, `REVISE`, `CLARIFY`), `agreement` (share of translations that agree),
`per_translation`, `claims`, `rules`, `scenarios` (for `SATISFIABLE`: one case where the claim holds and one where
it fails), `not_checked`, `dropped_translations`, `translations`, `facts`, `degraded`.

## Facts

```python
guard.facts_view("board")      # {"certified_classes": ["Boardroom", "Room"], "certificates": [...], ...}
guard.entails("ian", "Employee")
# {"status": "ENTAILED", "cert": "cert-....json", "cert_sha256": "...", "profile": "owl", ...}
guard.get_facts("ian")         # the Facts object used internally
```

## Other methods

| Method | Returns |
|---|---|
| `guard.build()` | The build report (also written to `build/report.json`). Calls the LLM. |
| `guard.info()` | Project, modules, ontology summary, LeanRDF status, tools, `stale_build` |
| `guard.facts.warm()` | Certifies and caches facts for every entity |

## Exceptions

| Exception | Meaning |
|---|---|
| `GuardError` (subclass of `ValueError`) | The request is malformed. Not a policy decision. |
| `ConfigError` (subclass of `ValueError`) | The project, ontology or `tools.json` cannot be used, or a module is disabled |
