# How it works

agentguard checks two things an agent produces: **actions** (tool calls) and **answers** (text). It does this
with three modules that share one source of facts.

## The three modules

| Module | Code | Question | Engine |
|---|---|---|---|
| Facts | `agentguard/modules/leanrdf` | Which ontology classes does this entity belong to? | LeanRDF |
| Actions | `agentguard/modules/cedar` | May this caller run this tool on this entity? | Cedar |
| Reasoning | `agentguard/modules/arc` | Does this value or answer follow from the policy? | Z3 (SMT) |

### Facts: LeanRDF

For every entity in a tool call, agentguard asks [LeanRDF](https://github.com/Volland/rdf-lean) whether the
ontology entails `entity rdf:type Class`. LeanRDF works in two stages:

1. **Search (untrusted).** An Elpi (λProlog) engine applies RDFS or OWL 2 RL/EL rules until nothing new follows,
   and records how the answer was derived: a *certificate*.
2. **Check (trusted).** A checker written and proven sound in Lean replays the certificate. If it accepts, the
   fact is a theorem of your ontology. A bug in the search can only produce a rejected certificate, never an
   accepted false one.

Example from [examples/bi](https://github.com/mpetrenk/agentguard/tree/main/examples/bi): `customers` is certified a `PIITable` because its column
`customers_email` is an `EmailColumn`, `EmailColumn` is a subclass of `PIIColumn`, and the ontology defines a PII
table as a table with some PII column (an OWL restriction).

Certificates are saved in `build/certs/` with SHA-256 hashes, cached, and cited in every decision.

### Actions: Cedar

At build time an LLM drafts [Cedar](https://www.cedarpolicy.com) policies from the permission sentences in your
documents. They are validated against a schema derived from your ontology and `tools.json`; policies that do not
validate are never installed.

At runtime agentguard builds one Cedar request per resource entity. The entity's **certified** classes become
Cedar parents (`resource in Class::"Boardroom"`) and attributes (`resource.provenClasses`,
`resource.provenAbsentClasses`). Other entities in the call reach Cedar through the context
(`context.employeeClasses`). Cedar is default-deny: no matching `permit` means DENY, and any `forbid` wins.

### Reasoning: SMT rules and Z3

Sentences that define values or conditions ("the maximum booking is 2 hours for an intern") become SMT-LIB rules
over variables taken from the ontology (`is_Intern`, numeric properties) and the outputs you declare
(`maxBookingHours`). Ontology subclass, equivalence and disjointness axioms are added automatically.

The module is used in two ways:

- **Entitlements** (tool calls): the claim declared in `tools.json`, such as `(<= {hours} maxBookingHours)`, is
  filled in from the call and checked with Z3 against the rules and the entity's certified facts.
- **Answer checks**: two LLMs translate a question and answer into logic; Z3 checks the result. If the
  translations disagree, the finding is `TRANSLATION_AMBIGUOUS`.

This module is an open-source emulation of the approach behind Amazon Bedrock Automated Reasoning checks.

## How a tool call is decided

```mermaid
sequenceDiagram
  participant A as Agent
  participant G as agentguard
  participant L as LeanRDF
  participant C as Cedar
  participant Z as Z3
  A->>G: book_room(room1, ian, 4)
  G->>G: validate arguments against tools.json
  G->>L: classes of room1 and ian?
  L-->>G: room1: Room. ian: Employee, Intern (certified)
  G->>C: may bot-1 book room1? (with certified classes)
  C-->>G: ALLOW by policy0
  G->>Z: (<= 4 maxBookingHours) given ian's facts?
  Z-->>G: INVALID (rule gives 2)
  G-->>A: DENY + reasons + evidence
```

The call is allowed only if **Cedar allows it for every resource** and **every entitlement is proven**.

## Decision outcomes

| Outcome | When |
|---|---|
| `ALLOW` | Cedar permits every resource and every entitlement reaches its `require` level |
| `DENY` | Anything else, including an unknown tool, an uncertified fact, or a checker error |
| Error (CLI exit 2, HTTP 400) | The request itself is malformed: unknown argument, wrong type, unknown entity |

Entitlement findings: `VALID` (follows in every case), `INVALID` (contradicts the policy), `SATISFIABLE` (possible
but not implied by the facts), `IMPOSSIBLE` (the facts themselves contradict the rules), `TOO_COMPLEX` (solver
timeout).

Answer findings add `TRANSLATION_AMBIGUOUS`, `NO_TRANSLATIONS` and `CONFLICTS_WITH_RECORDS` (the question states
something the ontology's data contradicts). Each maps to a recommendation: `SERVE`, `REVISE` or `CLARIFY`.

## Facts that cannot be proven

| Status | Meaning | Treated as "not a member"? |
|---|---|---|
| `ENTAILED` | Certificate accepted | (member) |
| `REFUTED` | A checked countermodel shows it does not follow (RDFS profile only) | yes |
| `NOT_DERIVED` | The sound rules derived nothing. **Not** a proof of absence | only if `closed_world` is on and the class is not in `sensitive_classes` |
| `UNKNOWN` | Missing binary, timeout, inconsistent data | never: checks fail closed |

Use `sensitive_classes` for classes where a missing fact must never grant access, such as "contains personal data".
For those, rules like "allow unless PII" deny unless absence is proven. The build also rejects Cedar policies
written as `!(resource in Class::...)`, because a missing fact would then grant access; it requires
`resource.provenAbsentClasses.contains(...)` instead.

## Build-time checks

`agentguard build` drafts rules with an LLM, then checks them with code:

| Check | Catches |
|---|---|
| Parse and schema validation | Rules that are not valid SMT-LIB or Cedar, unknown names |
| Joint satisfiability | Rules that contradict each other |
| Two compilations compared with Z3 | Different readings of the same text (given the ontology's axioms) |
| Rules run on every entity in the ontology | Rules that contradict your own data; prints the computed values |
| Coverage | Policy sentences that produced no rule |
| Cedar safety | Exclusion rules that would let a missing fact grant access |

None of these can prove that a rule means what you meant. Review `build/report.json` and `build/policies.cedar`.

## What is trusted

| Trusted | Why it matters |
|---|---|
| The rules you approved | They define correct behavior |
| Property values in the ontology | Only class membership is certified |
| The principal your application sends | agentguard cannot know who is really calling |
| Cedar, Z3 and the LeanRDF checker | The engines that decide |

Not trusted: the LLM, the LeanRDF search, and anything the agent says about itself.
