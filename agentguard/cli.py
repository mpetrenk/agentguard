"""CLI. Every command takes --project DIR (or $AGENTGUARD_PROJECT, default: current directory).

  agentguard init DIR                         scaffold an empty project
  agentguard build                            compile policies for all enabled modules (uses the LLM)
  agentguard info                             what the project contains and exposes
  agentguard warm                             precompute certificates for every entity (no LLM)
  agentguard facts ENTITY                     certified facts about one entity
  agentguard entails ENTITY CLASS             one certified class query
  agentguard action TOOL [k=v ...] --principal '{"id":"a1", ...}'   values: JSON (ints, lists, true/false) or plain strings
  agentguard answer -q Q -a A [--subject ENTITY]
  agentguard serve [--port 8088]              needs: pip install "agentguard[server]"
  agentguard setup leanrdf [--prefix DIR]     install and verify the LeanRDF checker
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .core.errors import ConfigError, GuardError

SCAFFOLD = {
    "agentguard.json": json.dumps({"name": None, "facts": {"profile": "owl", "closed_world": True},
                                   "reasoning": {"outputs": [], "domain_context": ""},
                                   "actions": {"domain_context": ""}}, indent=2),
    "tools.json": json.dumps({"principal": {"type": "Agent", "attributes": {}},
                              "resource_types": {}, "tools": {}}, indent=2),
    "ontology.ttl": "# Put your ontology here (any RDF syntax rdflib reads).\n",
    "policies/README.txt": "",
}


def _val(s: str):
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return s


def main() -> int:
    p = argparse.ArgumentParser(prog="agentguard")
    p.add_argument("--project", default=os.environ.get("AGENTGUARD_PROJECT", "."))
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("dir")
    for c in ("build", "info", "warm"):
        sub.add_parser(c)
    f = sub.add_parser("facts"); f.add_argument("entity")
    e = sub.add_parser("entails"); e.add_argument("entity"); e.add_argument("cls")
    a = sub.add_parser("action"); a.add_argument("tool"); a.add_argument("args", nargs="*")
    a.add_argument("--principal", required=True, help="JSON object")
    n = sub.add_parser("answer"); n.add_argument("-q", "--question", required=True)
    n.add_argument("-a", "--answer", required=True); n.add_argument("--subject")
    s = sub.add_parser("serve"); s.add_argument("--port", type=int, default=8088)
    su = sub.add_parser("setup"); su.add_argument("component", choices=["leanrdf"])
    su.add_argument("--prefix", help="where to clone and build rdf-lean")
    ns = p.parse_args()

    if ns.cmd == "init":
        root = Path(ns.dir)
        for rel, text in SCAFFOLD.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                path.write_text(text)
        print(f"created {root}: add your ontology, policy documents and tools, then run build")
        return 0
    if ns.cmd == "setup":
        from .setup_leanrdf import setup
        return setup(ns.prefix)
    if ns.cmd == "serve":
        try:
            import fastapi  # noqa: F401
            import uvicorn
        except ImportError:
            print('the HTTP server needs the server extra: pip install "agentguard[server]"', file=sys.stderr)
            return 2
        os.environ["AGENTGUARD_PROJECT"] = str(Path(ns.project).resolve())
        uvicorn.run("agentguard.server:app", port=ns.port)
        return 0

    from .app import App
    try:
        app = App(ns.project)
        if ns.cmd == "build":
            r = app.build()
            print(json.dumps({k: r[k] for k in ("project", "ontology", "statements", "coverage")}, indent=2))
            print(f"reasoning: {r['reasoning'] and {k: r['reasoning'][k] for k in ('rules_from_policy', 'ontology_axioms')}}")
            print(f"actions:   {r['actions'] and r['actions']['policies']} Cedar policies")
            vals = [d for d in r.get("data_check", []) if d.get("outputs") and any(v != "not determined" for v in d["outputs"].values())]
            if vals:
                print("What the rules compute for your data (check these numbers):")
                for d in vals:
                    print(f"  {d['entity']}: " + ", ".join(f"{k} = {v}" for k, v in d["outputs"].items()))
            for u in r["uncovered_statements"]:
                print("  UNCOVERED:", u)
            for x in r["issues"]:
                print("  ISSUE:", x)
            print(f"Review {app.p.build_dir}/report.json and policies.cedar before relying on them.")
            return 1 if r["issues"] else 0
        if ns.cmd == "info":
            out = app.info()
        elif ns.cmd == "warm":
            out = app.facts.warm()
        elif ns.cmd == "facts":
            out = app.get_facts(ns.entity).view()
        elif ns.cmd == "entails":
            out = app.entails(ns.entity, ns.cls)
        elif ns.cmd == "action":
            args = {k: _val(v) for k, v in (kv.split("=", 1) for kv in ns.args)}
            out = app.check_action(ns.tool, args, json.loads(ns.principal))
        else:
            out = app.check_answer(ns.question, ns.answer, ns.subject)
            out.pop("translations", None)
    except (GuardError, ConfigError) as err:
        print(f"{type(err).__name__}: {err}", file=sys.stderr)
        return 2
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
