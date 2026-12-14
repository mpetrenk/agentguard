<h1 align="center">agentguard</h1>

<p align="center">
  <b>Formal guardrails for AI agents, compiled from your own ontology and policy documents.</b>
</p>

<p align="center">
  <a href="https://github.com/mpetrenk/agentguard/actions/workflows/ci.yml"><img src="https://github.com/mpetrenk/agentguard/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue.svg" alt="License: Apache-2.0"></a>
  <img src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue.svg" alt="Python 3.11 | 3.12 | 3.13">
  <img src="https://img.shields.io/badge/status-alpha-orange.svg" alt="Status: alpha">
</p>

<p align="center">
  <a href="docs/getting-started.md">Getting started</a> ·
  <a href="docs/concepts.md">How it works</a> ·
  <a href="docs/reference/tools.md">Reference</a> ·
  <a href="docs/integrations/claude.md">Claude agents</a> ·
  <a href="examples/">Examples</a>
</p>

<p align="center">
  <a href="demo/agentguard-demo.mp4"><img src="demo/agentguard-demo.gif" alt="agentguard CLI demo: a room-booking policy compiled to Cedar and SMT rules; the agent's tool calls are allowed or denied with reasons" width="900"></a>
  <br><sub>Real CLI runs on <a href="examples/rooms">examples/rooms</a>. Click for the MP4; re-render with <code>vhs demo/agentguard.tape</code>.</sub>
</p>

---

An AI agent that can issue refunds, prescribe, book or query data needs rules it cannot talk its way around.
agentguard turns the documents you already have (an RDF ontology and plain-language policies) into **formal rules**,
then checks every tool call and answer against them **before** it takes effect, with a reason for every decision.

```text
agent wants:  book_room(room="room1", employee="ian", hours=4)

DENY
  Cedar [room1]: permitted by policy0
  Entitlement [ian]: (<= 4 maxBookingHours) contradicts the policy; the policy gives maxBookingHours = 2
```

The policy text said *"The maximum booking length is 2 hours for an intern"*. Nobody wrote code for that rule:
agentguard compiled it, proved that `ian` is an intern from the ontology, and showed the agent the limit, so it can
correct itself.

## Highlights

- **Bring your own domain.** Any RDF ontology, any policy documents, any tools. The library contains no domain logic;
  the same code runs the retail, BI, clinical, library and booking [examples](examples/).
- **Three kinds of checks, one decision.** *Who may do what* (Cedar), *what a value must be* (SMT, checked by [Z3](https://github.com/Z3Prover/z3)), and
  *what is true about an entity* (OWL/RDFS reasoning certified by a verified Lean checker).
- **Fails closed.** Unknown tools, unproven facts, malformed calls and checker errors are all denials.
- **Explains itself.** Every decision cites the policy sentences, rules and certificates behind it, and is appended
  to an audit log.
- **Fits your stack.** Python API, CLI, HTTP API, and a ready-made hook for the Claude Agent SDK.
- **No LLM at decision time.** An LLM drafts rules at build time (you review them); checking a tool call is
  deterministic.

## Installation

Requires Python 3.11+ on macOS or Linux.

```bash
pip install "agentguard[server] @ git+https://github.com/mpetrenk/agentguard"
agentguard setup leanrdf        # one-time: builds the LeanRDF checker
```

`setup leanrdf` needs `git` and the Lean toolchain manager (`brew install elan-init` on macOS, or the
[elan installer](https://github.com/leanprover/elan) on Linux). The first build takes several minutes.
Building rules and checking answers calls an LLM: set `OPENAI_API_KEY` (or any OpenAI-compatible endpoint with
`ARC_BASE_URL`).

Extras: `[server]` HTTP API · `[claude]` Claude Agent SDK hook · `[dev]` tests.

## A first project in five files

```bash
agentguard init rooms
```

```turtle
# rooms/ontology.ttl : what exists
r:Boardroom a owl:Class ; rdfs:subClassOf r:Room .
r:Intern    a owl:Class ; rdfs:subClassOf r:Employee .
r:Manager   a owl:Class ; rdfs:subClassOf r:Employee .
r:board a r:Boardroom .   r:ian a r:Intern .   r:mia a r:Manager .
```

```markdown
<!-- rooms/policies/booking-policy.md : the rules, in plain language -->
1. The maximum booking length is 2 hours for an intern and 8 hours for a manager.
2. Booking assistants may book rooms for employees.
3. Only managers may book the boardroom.
```

```jsonc
// rooms/tools.json : what the agent can do
{ "principal": {"type": "Agent", "attributes": {"role": "String"}},
  "resource_types": {"Room": {"attributes": []}},
  "tools": {"book_room": {
      "resource_type": "Room", "resource_arg": "room",
      "args": {"room": "entity", "employee": "entity", "hours": "int"},
      "entitlements": [{"claim": "(<= {hours} maxBookingHours)", "subject_arg": "employee"}]}}}
```

```bash
agentguard --project rooms build      # compiles 3 sentences into Cedar + SMT rules; review build/report.json
```

```python
from agentguard import Guard

guard = Guard("rooms")
decision = guard.check_action(
    "book_room", {"room": "board", "employee": "ian", "hours": 1},
    principal={"id": "bot-1", "role": "booking_assistant"},
)
decision["decision"]   # 'DENY'  : interns may not book the boardroom
```

The complete version of this project, with the omitted prefixes and settings, is
[examples/rooms](examples/rooms), and [Getting started](docs/getting-started.md) builds it step by step.

## How it works

```mermaid
flowchart LR
  subgraph build["agentguard build (once, LLM-assisted)"]
    P[policies/*.md] --> L[LLM drafts rules]
    O[ontology.ttl] --> L
    T[tools.json] --> L
    L --> C["Cedar policies<br/>(who may do what)"]
    L --> S["SMT rules<br/>(what values must be)"]
    L --> R[report.json for review]
  end
  subgraph run["every tool call (deterministic)"]
    A[agent tool call] --> F["LeanRDF<br/>certified facts"]
    F --> CE[Cedar]
    F --> Z[Z3 entitlement check]
    CE --> D{ALLOW only if both pass}
    Z --> D
    D --> LOG[audit log]
  end
  C --> CE
  S --> Z
```

| Module | Question it answers | Engine | Guarantee |
|---|---|---|---|
| **Facts** | What is true about this entity? | [LeanRDF](https://github.com/Volland/rdf-lean) | A proof certificate checked by a verified Lean kernel |
| **Actions** | May this caller run this tool on this entity? | [Cedar](https://www.cedarpolicy.com) | Default deny, schema-validated policies |
| **Reasoning** | Is this value or answer what the policy implies? | [Z3 SMT solver](https://github.com/Z3Prover/z3) | `VALID` only if it follows for every case |

Read [How it works](docs/concepts.md) for the trust model, and what is and is not proven.

## Use it with a Claude agent

```python
from agentguard import Guard
from agentguard.integrations.claude import pre_tool_use_hook
from claude_agent_sdk import ClaudeAgentOptions, HookMatcher

guard = Guard("rooms")
hook = pre_tool_use_hook(guard=guard, principal=current_session_principal, tool_prefix="mcp__rooms__")

options = ClaudeAgentOptions(hooks={"PreToolUse": [
    HookMatcher(matcher="mcp__rooms__.*", hooks=[hook], on_failure="block")]})
```

Denied calls never run; Claude receives the reason and can adjust. See [Claude agents](docs/integrations/claude.md)
and the runnable [examples/library/claude_agent.py](examples/library/claude_agent.py).

## Examples

| Example | What it shows | Cases |
|---|---|---|
| [rooms](examples/rooms) | The quickstart: a computed limit and a class-based permission | 6/6 |
| [library](examples/library) | End-to-end script, Claude agent, rules that relate two entities | 9/9 |
| [retail](examples/retail) | Refund amounts with fees, RDFS inference for an untyped item | 10/10 |
| [bi](examples/bi) | A table is a PII table if any column holds PII (OWL restriction); multi-table queries | 8/8 |
| [clinic](examples/clinic) | Dose limits by age and weight; an allergy rule over patient *and* drug | 9/9 |

```bash
python examples/run_cases.py examples/rooms
```

## Documentation

- [Getting started](docs/getting-started.md): install, build and test a project in 15 minutes
- [How it works](docs/concepts.md): the three modules, decisions, certificates, the trust model
- [Writing policies](docs/writing-policies.md): how to phrase rules so they compile correctly
- Reference: [project files and settings](docs/reference/project.md) · [tools.json](docs/reference/tools.md) ·
  [CLI](docs/reference/cli.md) · [Python API](docs/reference/python.md) · [HTTP API](docs/reference/http.md)
- [Claude agents](docs/integrations/claude.md) · [FAQ and limitations](docs/faq.md)

## Status

agentguard is an **alpha research prototype**. It is tested on Python 3.11 to 3.13 on macOS and Linux, but it has
not been used in production. Know these limits before you rely on it:

- Rules are **drafted by an LLM** and can be wrong in meaning. The build checks syntax, schema, consistency,
  drift between two compilations, and runs the rules on your data, but a person must review them.
- Data is loaded from RDF files at startup, which suits graphs up to a few thousand triples.
- Only class membership is certified; property values are trusted as stored.
- The HTTP server has no authentication.

Next: **0.2 adds RDF triple stores** (any SPARQL 1.1 endpoint, Amazon Neptune first). See the
[changelog](CHANGELOG.md) and [FAQ](docs/faq.md#roadmap).

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). To report a vulnerability, see
[SECURITY.md](SECURITY.md).

## License

[Apache License 2.0](LICENSE). agentguard builds on [LeanRDF](https://github.com/Volland/rdf-lean),
[Cedar](https://github.com/cedar-policy/cedar), [Z3](https://github.com/Z3Prover/z3) and
[rdflib](https://github.com/RDFLib/rdflib); see [NOTICE](NOTICE).
