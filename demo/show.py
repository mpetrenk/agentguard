"""Pretty-print agentguard CLI JSON for the terminal demo.

Usage: agentguard ... | python demo/show.py
Reads the JSON the CLI prints and shows the decision, reasons and certified
facts in color. It only reformats fields; it adds no information of its own.
"""

from __future__ import annotations

import json
import sys

GREEN, RED, YELLOW, CYAN, DIM, BOLD, RESET = (
    "\033[32m", "\033[31m", "\033[33m", "\033[36m", "\033[2m", "\033[1m", "\033[0m",
)


def color_for(decision: str) -> str:
    return {"ALLOW": GREEN, "DENY": RED}.get(decision, YELLOW)


def show_decision(d: dict) -> None:
    decision = d.get("decision", "?")
    c = color_for(decision)
    args = ", ".join(f"{k}={v}" for k, v in d.get("args", {}).items())
    head = f"{d.get('tool', d.get('kind', ''))}({args})" if args else d.get("kind", "")
    print(f"{BOLD}{c}  {decision}{RESET}  {head}")
    # Pass/fail per reason comes from the structured fields, not the text.
    ok = {}
    for pr in d.get("cedar", {}).get("per_resource", []):
        ok[f"Cedar [{pr['resource']}]"] = pr["decision"] == "ALLOW"
    for e in d.get("entitlements", []):
        ok[f"Entitlement [{e.get('subject')}]"] = e.get("passed", False)
    for r in d.get("reasons", []):
        passed = next((v for k, v in ok.items() if r.startswith(k)), decision == "ALLOW")
        mark = f"{GREEN}✔" if passed else f"{RED}✘"
        print(f"    {mark}{RESET} {r}")
    for e in d.get("entitlements", []):
        if e.get("passed", False):
            continue
        for rule in e.get("rules", []):
            for s in rule.get("sources", []):
                print(f"    {DIM}policy: \"{s}\"{RESET}")


def show_facts(d: dict) -> None:
    print(f"{BOLD}{CYAN}  {d['entity']}{RESET}")
    certs = {c["class"]: c["sha256"][:12] for c in d.get("certificates", [])}
    for cls in d.get("certified_classes", []):
        print(f"    {GREEN}✔ {cls}{RESET}  {DIM}Lean certificate {certs.get(cls, '')}…{RESET}")
    for cls in d.get("refuted", []):
        print(f"    {RED}✘ {cls}{RESET}  refuted")
    absent = d.get("not_derived", [])
    if absent:
        print(f"    {DIM}not derived: {', '.join(absent)}{RESET}")


def main() -> None:
    raw = sys.stdin.read()
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        sys.stdout.write(raw)
        return
    if "decision" in d:
        show_decision(d)
    elif "certified_classes" in d:
        show_facts(d)
    else:
        print(json.dumps(d, indent=2))


if __name__ == "__main__":
    main()
