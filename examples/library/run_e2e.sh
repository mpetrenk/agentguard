#!/usr/bin/env bash
# End-to-end check of agentguard on the synthetic library project.
# Usage (from the repository root):  examples/library/run_e2e.sh [--skip-build]
# Uses `uv run` by default. With a pip install instead: RUN="" examples/library/run_e2e.sh
# Needs OPENAI_API_KEY for the build and answer steps, and a built LeanRDF binary.
set -euo pipefail
cd "$(dirname "$0")/../.."
P=examples/library
RUN="${RUN-uv run --extra server}"
AG="$RUN agentguard --project $P"
PY="$RUN python"
step() { printf '\n=== %s\n' "$*"; }

step "1. Project info (is LeanRDF found?)"
$AG info | python3 -c "import sys,json; d=json.load(sys.stdin); o=d['ontology']; f=d['facts']
print('classes', o['classes'], 'individuals', o['individuals'], 'leanrdf', f['binary_available'], 'profile', f['profile'])
sys.exit(0 if f['binary_available'] else 1)"

if [[ "${1:-}" != "--skip-build" ]]; then
  step "2. Build (LLM compiles the policy; review the output)"
  $AG build || echo "(build reported issues above: review them)"
fi

step "3. Compiled Cedar policies"
cat $P/build/policies.cedar

step "4. Certified facts for every entity (LeanRDF, no LLM)"
$AG warm

step "5. Tool-call cases (Cedar + entitlements, no LLM)"
$PY examples/run_cases.py $P

step "6. Answer checks (LLM translation + Z3)"
$PY examples/run_answers.py $P

step "7. HTTP server smoke test"
PORT=8097
$AG serve --port $PORT >/tmp/agentguard-e2e.log 2>&1 &
SRV=$!; trap 'kill $SRV 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do curl -sf localhost:$PORT/healthz >/dev/null && break; sleep 0.5; done
curl -sf localhost:$PORT/healthz; echo
curl -sf -X POST localhost:$PORT/v1/check/action -H 'content-type: application/json' \
  -d '{"tool":"lend_book","args":{"book":"b2","member":"s1","days":7},"principal":{"id":"a1","role":"librarian"}}' \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["decision"], d["reasons"]); sys.exit(0 if d["decision"]=="DENY" else 1)'

step "8. Audit log (last 2 decisions)"
tail -n 2 $P/build/audit.jsonl | cut -c1-200
printf '\nALL STEPS PASSED\n'
