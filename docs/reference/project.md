# Project files and settings

A project is a directory. `agentguard init DIR` creates one.

```
my-project/
  agentguard.json     settings (may be {})
  ontology.ttl        RDF ontology and data; several files allowed
  policies/           policy documents (.md, .txt)
  tools.json          the agent's tools (see tools.md)
  cases.json          optional: expected decisions, for examples/run_cases.py
  build/              generated
```

## Inputs

| File | Format | Notes |
|---|---|---|
| Ontology | Any RDF syntax rdflib reads: Turtle, N-Triples, RDF/XML, JSON-LD, TriG | Classes (`owl:Class`, `rdfs:Class`, or used in `rdf:type`, `subClassOf`, `domain`/`range`), properties, and entity records. Class and property local names must be unique. |
| Policies | `.md` or `.txt` | Split into sentences; headings, titles and list markers are dropped. See [Writing policies](../writing-policies.md). |
| Tools | JSON | See [tools.json reference](tools.md). |

## `agentguard.json`

Every setting is optional. Unknown keys are rejected, so typos are caught.

```jsonc
{
  "name": "my-project",                 // default: directory name
  "ontology": "ontology.ttl",           // path or list of paths
  "policies": "policies",               // directory or a single file
  "tools": "tools.json",
  "build": "build",

  "modules": {"facts": true, "reasoning": true, "actions": true},

  "facts": {
    "profile": "owl",                   // "owl" (OWL 2 RL/EL rules) or "rdfs"
    "closed_world": true,               // may NOT_DERIVED count as "not a member"?
    "sensitive_classes": [],            // classes where only a proof of absence counts
    "binary": null,                     // path to leanrdf-demo (see lookup order below)
    "strict_ontology": false,           // fail the build on OWL constructs the checker may not cover
    "classes": null,                    // optional allowlist of class names exposed to the rules
    "properties": null                  // optional allowlist of property names
  },

  "reasoning": {
    "backend": "simulator",
    "outputs": [                        // values the compiled rules must define
      {"name": "maxBookingHours", "type": "int", "description": "longest booking in hours for this employee"}
    ],
    "compile_runs": 2,                  // compile N times; Z3 checks the results are equivalent
    "check_entities": true,             // run the rules on every entity at build time
    "check_entities_limit": 500,
    "domain_context": ""                // optional text added to the LLM prompts
  },

  "actions": {"domain_context": ""},

  "llm": {"compile_model": "gpt-4.1", "answer_models": ["gpt-4.1", "gpt-4.1-mini"]}
}
```

Output types are `bool`, `int` or `real`.

## Generated files (`build/`)

| File | Contents |
|---|---|
| `report.json` | Coverage, uncovered sentences, issues, SMT rules, Cedar policies with sources, values computed for your data |
| `policies.cedar` | Installed Cedar policies, each with `@sources(...)` |
| `policy_model.json` | SMT variables and rules (each with its source sentences) |
| `cedar_schema.json`, `cedar_sources.json` | Cedar schema and policy-to-sentence map |
| `certs/` | LeanRDF certificates and the evidence cache (keyed by the ontology digest and profile) |
| `audit.jsonl` | One JSON line per decision |

Commit `build/` (except `audit.jsonl`) if you want others to run the project without an LLM key.

## Environment variables

| Variable | Used for |
|---|---|
| `OPENAI_API_KEY` | LLM calls during `build` and answer checks |
| `ARC_BASE_URL` | Any OpenAI-compatible endpoint instead of OpenAI |
| `ARC_COMPILE_MODEL`, `ARC_MODELS` | Override `llm.compile_model` and `llm.answer_models` (comma-separated) |
| `AGENTGUARD_PROJECT` | Default project directory for the CLI and the HTTP server |
| `LEANRDF_BIN` | Path to the `leanrdf-demo` binary |
| `AGENTGUARD_DATA_DIR` | Where `setup leanrdf` installs (default `~/.local/share/agentguard`) |

## LeanRDF binary lookup order

1. `facts.binary` in `agentguard.json`
2. `$LEANRDF_BIN`
3. The path recorded by `agentguard setup leanrdf`
4. `leanrdf-demo` on `$PATH`

If none is found, every fact is `UNKNOWN`, every check fails closed, and `agentguard info` says to run
`agentguard setup leanrdf`.

## When to rebuild

| You changed | Do |
|---|---|
| Policy text, `tools.json`, outputs | `agentguard build`, review, rerun cases |
| Ontology classes, properties or axioms | `agentguard build` |
| Only entity records | No rebuild needed; restart a running server so it reloads the files. Cached certificates are recomputed on first use. |

`info` and `/healthz` show `stale_build: true` after **any** ontology change, including records only, because the
flag compares the whole ontology with the one the rules were built from.
