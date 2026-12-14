# agentguard

Guardrails for AI agents, built from **any** ontology and **any** policy documents. You describe your domain
(an RDF ontology, plain-language policies, the agent's tools); agentguard compiles that into formal rules and
checks every tool call and answer before it takes effect. The code contains no domain content.

> **Status: research prototype (0.1).** Facts come from RDF files loaded in memory, so it suits graphs up to a
> few thousand triples. Rules are drafted by an LLM and must be reviewed. Triple-store support is planned
> (see [Roadmap](#roadmap)).

## Three modules

| Module | Guards | Engine |
|---|---|---|
| **Facts** (`modules/leanrdf`) | What is true about an entity: which ontology classes it belongs to | [LeanRDF](https://github.com/Volland/rdf-lean): proof search, then a verified Lean checker; certificates are saved |
| **Reasoning** (`modules/arc`) | What values must be and what the agent *says*: entitlement and answer checks | LLM-drafted SMT rules checked by Z3 (an open-source emulation of Automated Reasoning checks) |
| **Actions** (`modules/cedar`) | What the agent *does*: who may call which tool on which entity | [Cedar](https://www.cedarpolicy.com), default deny |

A tool call is allowed only if Cedar permits it **and** every entitlement the tool declares is proven, both using
only facts the facts module certified. Anything not established fails closed.

## Install

Requires Python 3.11+.

    pip install "agentguard[server] @ git+https://github.com/mpetrenk/agentguard"
    agentguard setup leanrdf          # one-time: builds the LeanRDF checker (needs git and the Lean toolchain)

`setup leanrdf` needs `elan` (the Lean toolchain manager): `brew install elan-init` on macOS, or the
[elan installer](https://github.com/leanprover/elan) on Linux. The first build takes several minutes.
Building rules and checking answers calls an LLM: set `OPENAI_API_KEY` (or any OpenAI-compatible endpoint via
`ARC_BASE_URL`). Checking tool calls needs no LLM.

Extras: `[server]` for the HTTP API, `[claude]` for the Claude Agent SDK hook, `[dev]` for tests.

## Quick start (the bundled library example)

    git clone https://github.com/mpetrenk/agentguard && cd agentguard
    pip install -e ".[server,dev]"
    agentguard setup leanrdf
    agentguard --project examples/library warm                  # certify facts (no LLM)
    python examples/run_cases.py examples/library               # 9 tool calls -> 9/9 as expected
    agentguard --project examples/library action lend_book book=b1 member=s1 days=30 \
        --principal '{"id":"a1","role":"librarian"}'
    # DENY: (<= 30 maxLoanDays) contradicts the policy; the policy gives maxLoanDays = 14

    examples/library/run_e2e.sh                                 # full flow incl. build, answers, HTTP (needs OPENAI_API_KEY)

## Your own project

    agentguard init my-project

    my-project/
      agentguard.json     settings (may be {})
      ontology.ttl        any RDF syntax rdflib reads; several files allowed
      policies/           policy documents, .txt or .md, one clear rule per sentence
      tools.json          the agent's tools and how calls map to authorization requests
      build/              generated: Cedar policies, SMT rules, certificates, report.json, audit.jsonl

    agentguard --project my-project build      # LLM compiles the policies; then REVIEW build/report.json
    agentguard --project my-project action TOOL k=v ... --principal '{"id": "...", ...}'
    agentguard --project my-project serve      # HTTP API

### tools.json

```json
{
  "principal": {"type": "Agent", "attributes": {"role": "String"}, "notes": "role is 'librarian' or 'assistant'."},
  "resource_types": {"Book": {"attributes": []}},
  "tools": {
    "lend_book": {
      "description": "Lend a book to a member for a number of days.",
      "resource_type": "Book", "resource_arg": "book",
      "args": {"book": "entity", "member": "entity", "days": "int"},
      "entitlements": [{"claim": "(<= {days} maxLoanDays)", "subject_arg": "member", "require": "VALID"}]
    }
  }
}
```
- Argument kinds: `entity`, `entity_list` (resource only; every entity must be allowed), `int`, `string`, `bool`.
- Resource attributes must be ontology properties. Each resource also gets `provenClasses` and `provenAbsentClasses`.
- Entity arguments other than the resource reach Cedar as `context.<arg>`, `context.<arg>Classes` and
  `context.<arg>AbsentClasses`, so a policy can relate two entities.
- An entitlement is an SMT-LIB claim the call must satisfy; it may interpolate only `int` and `bool` arguments.
  Names such as `maxLoanDays` are declared as `reasoning.outputs` in `agentguard.json`.

### agentguard.json (all optional)

```jsonc
{
  "name": "my-project",
  "ontology": "ontology.ttl",
  "policies": "policies",
  "modules": {"facts": true, "reasoning": true, "actions": true},
  "facts": {
    "profile": "owl",                 // "owl" (OWL 2 RL/EL rules) or "rdfs"
    "closed_world": true,             // may "not derived" be treated as "not a member"?
    "sensitive_classes": [],          // classes where only a proof of absence counts
    "binary": null                    // path to leanrdf-demo; else $LEANRDF_BIN, then `setup leanrdf`, then $PATH
  },
  "reasoning": {
    "outputs": [{"name": "maxLoanDays", "type": "int", "description": "..."}],
    "compile_runs": 2,                // compile twice; Z3 checks the two results are equivalent
    "domain_context": ""
  },
  "llm": {"compile_model": "gpt-4.1", "answer_models": ["gpt-4.1", "gpt-4.1-mini"]}
}
```

## Use from Python and from a Claude agent

```python
from agentguard import Guard
g = Guard("examples/library")
g.check_action("lend_book", {"book": "b1", "member": "s1", "days": 14}, {"id": "a1", "role": "librarian"})
```

```python
from agentguard.integrations.claude import pre_tool_use_hook
from claude_agent_sdk import ClaudeAgentOptions, HookMatcher

hook = pre_tool_use_hook(guard=g, principal=lambda: session_principal(), tool_prefix="mcp__library__")
options = ClaudeAgentOptions(hooks={"PreToolUse": [
    HookMatcher(matcher="mcp__library__.*", hooks=[hook], on_failure="block")]})
```
The principal must come from your session, never from the model. `on_failure="block"` makes a guard error block
the call. `shadow=True` logs decisions without blocking, for tuning. A full runnable agent is in
`examples/library/claude_agent.py`.

HTTP API: `POST /v1/check/action`, `POST /v1/check/answer`, `POST /v1/facts`, `POST /v1/entails`,
`GET /v1/policy`, `GET /v1/info`, `GET /healthz` (interactive docs at `/docs`).

## Examples (same code, four unrelated domains)

| Example | What it exercises | Action cases |
|---|---|---|
| `examples/library` | the end-to-end demo, a second entity in a rule, a computed limit | 9/9 |
| `examples/retail` | RDFS range inference (an untyped item), refund amounts | 10/10 |
| `examples/bi` | an OWL restriction (a table with a PII column is a PII table), multi-table calls | 8/8 |
| `examples/clinic` | an OWL restriction (allergy), disjointness, dose formulas | 9/9 |

## How "unknown" is handled

| Facts status | Meaning | Treated as absent? |
|---|---|---|
| ENTAILED | certificate accepted by the verified checker | (member) |
| REFUTED | checked countermodel (RDFS); downgraded to NOT_DERIVED when the ontology has OWL class axioms | yes |
| NOT_DERIVED | sound rules derived nothing; not a proof | only if `closed_world` and the class is not in `sensitive_classes` |
| UNKNOWN | error, timeout, missing binary, inconsistent data | never; checks fail closed |

Cedar policies may not exclude a class with `!(resource in Class::...)`; the build rejects it and requires
`resource.provenAbsentClasses.contains(...)`, so a missing fact cannot grant access.

## Limits
- **Compiled rules can be wrong.** The build checks syntax, schema, consistency, drift between two compilations,
  and runs the rules on your own data, but it cannot judge meaning. Review `build/report.json` and
  `build/policies.cedar` after every build.
- Only class membership is certified; property values are trusted as asserted.
- Data is loaded from files at startup (small graphs; restart after data changes).
- Cedar sees one call at a time: no workflow state or "never X after Y" rules.
- Decimal attributes cannot reach Cedar. No SHACL data validation. One subject entity per answer check.
- The first certification of an entity can take seconds; `agentguard warm` precomputes and caches.
- The HTTP server has no authentication; put it behind your own, and take principal attributes from your session.

## Roadmap
- **0.2: RDF triple stores.** Schema from a file or the store; data from any SPARQL 1.1 endpoint (Amazon Neptune
  first; Jena Fuseki or embedded Oxigraph locally, including uploaded files). The store answers each fact query
  over its full contents and returns a witness; LeanRDF certifies the witness.
- Later: labeled property graphs, workflow state and history rules, SHACL validation.

## Tests

    pip install -e ".[dev]"
    pytest -q          # offline; uses the real Cedar and LeanRDF engines, skips LeanRDF tests if it is not installed

## License

Apache License 2.0. See `LICENSE` and `NOTICE`.
