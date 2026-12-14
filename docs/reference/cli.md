# CLI reference

```
agentguard [--project DIR] COMMAND ...
```

`--project` defaults to `$AGENTGUARD_PROJECT`, then the current directory. `agentguard --version` prints the
version. Exit codes: `0` success, `1` build finished with issues, `2` bad request or configuration.

| Command | What it does | LLM? |
|---|---|---|
| `init DIR` | Create an empty project | no |
| `build` | Compile policies into Cedar policies and SMT rules; write `build/` | yes |
| `info` | Ontology summary, modules, tools, LeanRDF status, whether the build is stale | no |
| `warm` | Certify facts for every entity and cache them | no |
| `facts ENTITY` | Certified facts about one entity | no |
| `entails ENTITY CLASS` | One certified class query, with certificate | no |
| `action TOOL [KEY=VALUE ...] --principal JSON` | Check a tool call | no |
| `answer -q Q -a A [--subject ENTITY]` | Check an answer against the rules | yes |
| `serve [--port 8088]` | Run the HTTP API (needs `agentguard[server]`) | for answer checks |
| `setup leanrdf [--prefix DIR]` | Build, verify and record the LeanRDF checker | no |

## Examples

```bash
agentguard init rooms
agentguard --project rooms build
agentguard --project rooms info
agentguard --project rooms facts ian
agentguard --project rooms entails board Room

agentguard --project rooms action book_room room=room1 employee=ian hours=4 \
    --principal '{"id": "bot-1", "role": "booking_assistant"}'

agentguard --project examples/bi action run_query 'tables=["sales","customers"]' sql="select 1" \
    --principal '{"id": "a1", "role": "analyst", "team": "finance"}'

agentguard --project rooms answer --subject ian \
    -q "How long can this employee book a room?" -a "Up to 8 hours."

agentguard --project rooms serve --port 8088
```

`action` values are parsed as JSON when possible (`hours=4` is an integer, `tables='["a","b"]'` is a list) and
used as strings otherwise. Quote values containing spaces.

Output is JSON on stdout. Errors (unknown entity, wrong argument type, missing principal attribute) go to stderr
with exit code `2`.
