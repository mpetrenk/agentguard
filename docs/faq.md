# FAQ and limitations

## Does agentguard call an LLM for every decision?

No. Checking a tool call uses LeanRDF, Cedar and Z3 only, and is deterministic. An LLM is used when you run
`agentguard build` (to draft rules) and for answer checks (to translate text into logic).

## Can I trust the compiled rules?

Only after you review them. The build checks that rules parse, fit the schema, do not contradict each other, mean
the same thing across two compilations, and do not contradict your data, and it shows the values they compute for
your records. It cannot check that a rule means what the policy author meant. Read `build/report.json` and
`build/policies.cedar` after every build, and keep a `cases.json` test suite.

## Can I write rules myself instead of having them compiled?

Not yet. Every build regenerates rules from the policy text. Hand-written Cedar and SMT rules are on the roadmap.

## Which LLMs work?

Any OpenAI-compatible chat API with JSON mode. Set `ARC_BASE_URL` for a different endpoint (for example a local
Ollama server) and `ARC_COMPILE_MODEL` / `ARC_MODELS` for model names. The examples were built with `gpt-4.1`.

## How large can my ontology be?

Version 0.1 loads RDF files into memory and certifies each (entity, class) pair with LeanRDF, which takes up to a
few seconds per pair before caching. That suits graphs of up to a few thousand triples. Version 0.2 adds triple
stores for large graphs.

## What OWL does it understand?

The OWL 2 RL and EL rules implemented in LeanRDF: subclasses, equivalence, property restrictions such as
`someValuesFrom`, domain and range, property chains, some cardinality. Constructs outside those fragments (for
example `minCardinality`) are reported in the build; facts that depend on them can be missed, and
`strict_ontology: true` turns that into a build failure.

## Why was my call denied when the rules look right?

Check, in order:

1. `agentguard info`: is `binary_available` true? Without LeanRDF every fact is unknown.
2. The `facts` section of the decision: are the classes you expect certified? If a class is `not_derived` and in
   `sensitive_classes`, an "unless X" rule denies.
3. The principal: does it have every attribute `tools.json` declares, with the right values?
4. `stale_build`: did you change the ontology without rebuilding?

## Is it safe to expose the HTTP server?

Not directly. It has no authentication, and it trusts the principal in the request. Put it behind your own
authentication and set the principal server-side.

## Limitations in 0.1

- Rules are LLM-drafted and must be reviewed.
- Only class membership is certified; property values are trusted as stored.
- Data comes from files loaded at startup; restart to pick up new records.
- Cedar sees one call at a time: no workflow state or "never X after Y" rules.
- No decimal attributes in Cedar; no SHACL validation; one subject entity per answer check.
- No authentication on the HTTP server.

## Roadmap

- **0.2: RDF triple stores.** Schema from a file or the store; data from any SPARQL 1.1 endpoint (Amazon Neptune
  first; Jena Fuseki or embedded Oxigraph locally, including uploaded files). The store answers each fact query
  over its full contents and returns a witness, which LeanRDF certifies.
- Later: labeled property graphs, workflow state and history rules, SHACL validation, hand-written rules,
  generating `tools.json` from MCP or Claude tool definitions.
