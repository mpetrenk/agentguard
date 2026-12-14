# tools.json reference

`tools.json` describes what the agent can do and how each tool call becomes an authorization request. A tool that
is not listed is denied by default.

```json
{
  "principal": {
    "type": "Agent",
    "attributes": {"role": "String", "team": "String"},
    "notes": "role is 'analyst' or 'data_engineer'. team is the agent's team id."
  },
  "resource_types": {
    "Table": {"attributes": ["certified", "ownedBy"], "notes": "optional text for the LLM"}
  },
  "tools": {
    "run_query": {
      "description": "Run a read-only query over one or more tables.",
      "resource_type": "Table",
      "resource_arg": "tables",
      "args": {"tables": "entity_list", "sql": "string"}
    }
  }
}
```

## `principal`

| Field | Meaning |
|---|---|
| `type` | Cedar entity type of the caller. Default `Agent`. |
| `attributes` | Name → `String`, `Long` or `Boolean`. Every request must send all of them, plus a string `id`. |
| `notes` | Free text for the LLM: which values attributes take (role names, id formats). |

The principal must come from **your application's session**, never from the agent's own output.

## `resource_types`

| Field | Meaning |
|---|---|
| `attributes` | Ontology property names to expose to Cedar. Allowed kinds: boolean, integer, string, and object properties (the target entity's id). Decimals are not supported. |
| `notes` | Optional text for the LLM. |

Every resource entity also gets two attributes from the facts module:

- `provenClasses` (`Set<String>`): classes it is certified to belong to. Its certified classes are also Cedar
  parents, so `resource in Class::"Boardroom"` works.
- `provenAbsentClasses` (`Set<String>`): classes it may be treated as **not** belonging to (see
  [How it works](../concepts.md#facts-that-cannot-be-proven)).

## `tools.<name>`

| Field | Required | Meaning |
|---|---|---|
| `description` | recommended | What the tool does. Read by the LLM when it writes policies. |
| `resource_type` | yes | One of `resource_types`. |
| `resource_arg` | yes, or `null` | The argument Cedar authorizes against. `null` means the tool acts on no specific entity. |
| `args` | yes | Argument name → kind (table below). Calls with missing, extra or mistyped arguments are rejected. |
| `entitlements` | no | Value checks run by the reasoning module (below). |

The tool name must be exactly what your agent sends. For MCP tools in the Claude Agent SDK, strip the
`mcp__<server>__` prefix (the Claude hook does this with `tool_prefix`).

### Argument kinds

| Kind | Value | How it is used |
|---|---|---|
| `entity` | string: an entity id, `prefix:name`, or full IRI | Looked up in the ontology; its facts are certified. If it is not the resource, it reaches Cedar as `context.<arg>` (id), `context.<arg>Classes` and `context.<arg>AbsentClasses`. |
| `entity_list` | non-empty list of entity ids | Only allowed as `resource_arg`. Every entity must be allowed. |
| `int` | integer | Cedar context (`context.<arg>`), and may fill an entitlement claim. |
| `bool` | true / false | Cedar context, and may fill an entitlement claim. |
| `string` | string | Cedar context only. Never inserted into a claim. |

An unknown entity id is an error (CLI exit code 2, HTTP 400), not a decision.

### Entitlements

```json
"entitlements": [
  {"claim": "(<= {dailyMg} maxDoseMg)", "subject_arg": "patient", "require": "VALID"}
]
```

| Field | Meaning |
|---|---|
| `claim` | An SMT-LIB boolean term. `{arg}` is replaced with the call's value; only `int` and `bool` arguments are allowed, so an agent cannot inject logic through a string. Other names must be variables of the compiled policy model: ontology classes as `is_<Class>`, ontology numeric and boolean properties, and the outputs you declare in `agentguard.json`. |
| `subject_arg` | The entity whose certified facts are used. For an `entity_list`, the claim is checked for each entity. |
| `require` | `VALID` (default): the claim must follow from the rules and facts in every case. `SATISFIABLE`: it only has to be possible. |

When an entitlement fails, the reason includes what the policy computes, for example
`the policy gives maxBookingHours = 2`.

Common claim shapes:

| Intent | Claim |
|---|---|
| Amount must equal what the policy computes | `(= refundAmount {amount})` |
| Amount must not exceed a computed limit | `(<= {dailyMg} maxDoseMg)` |
| Only if the policy allows it at all | `(and canReturn (= refundAmount {amount}))` |
| A boolean outcome must hold | `withinScanLimit` |

## Validation

`tools.json` is checked when the project loads. Errors name the tool and field, for example
`tool prescribe: claim placeholder {note} must name an int or bool argument`.
