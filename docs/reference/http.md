# HTTP API

```bash
pip install "agentguard[server]"
agentguard --project rooms serve --port 8088
```

Interactive docs at `http://localhost:8088/docs`. One server serves one project.

| Method and path | Body | Returns |
|---|---|---|
| `POST /v1/check/action` | `{"tool", "args", "principal"}` | A decision, same fields as `Guard.check_action` |
| `POST /v1/check/answer` | `{"question", "answer", "subject"?, "models"?}` | Same fields as `Guard.check_answer` |
| `POST /v1/facts` | `{"entity"}` | Certified facts |
| `POST /v1/entails` | `{"entity", "cls"}` | One class query with certificate |
| `GET /v1/policy` | | The build report |
| `GET /v1/info` | | Project information |
| `GET /healthz` | | `{"ok", "lean_available", "stale_build", "modules"}`, plus `"fix"` if LeanRDF is missing |
| `GET /` | | Service summary and endpoint list |

Status codes: `200` for every decision (including `DENY`); `400` for a malformed request (the `detail` field says
why); `409` for a configuration problem, such as a project that has not been built or a disabled module; `503` if the
project cannot be loaded at all.

```bash
curl -s -X POST localhost:8088/v1/check/action -H 'content-type: application/json' -d '{
  "tool": "book_room",
  "args": {"room": "board", "employee": "ian", "hours": 1},
  "principal": {"id": "bot-1", "role": "booking_assistant"}
}'
```

The server has **no authentication**. Run it on a private network or behind your own authentication, and make
sure callers cannot choose their own principal.
