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
    from . import __version__
    p = argparse.ArgumentParser(
        prog="agentguard",
        description="Guardrails for AI agents, compiled from your ontology and policy documents.",
        epilog="examples:\n"
               "  agentguard init my-project\n"
               "  agentguard --project my-project build\n"
               "  agentguard --project my-project action lend_book book=b1 member=s1 days=14 \\\n"
               "      --principal '{\"id\": \"agent-1\", \"role\": \"librarian\"}'\n\n"
               "docs: https://github.com/mpetrenk/agentguard/tree/main/docs",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"agentguard {__version__}")
    p.add_argument("--project", default=os.environ.get("AGENTGUARD_PROJECT", "."), metavar="DIR",
                   help="project directory (default: $AGENTGUARD_PROJECT or the current directory)")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="COMMAND")
    i = sub.add_parser("init", help="create an empty project")
    i.add_argument("dir", help="directory to create")
    sub.add_parser("build", help="compile policies into Cedar and SMT rules (uses the LLM)")
    sub.add_parser("info", help="show what the project contains and whether LeanRDF is available")
    sub.add_parser("warm", help="certify facts for every entity and cache them (no LLM)")
    f = sub.add_parser("facts", help="certified facts about one entity")
    f.add_argument("entity", help="entity id, prefix:name or full IRI")
    e = sub.add_parser("entails", help="check one class membership with a certificate")
    e.add_argument("entity"); e.add_argument("cls", metavar="CLASS")
    a = sub.add_parser("action", help="check a tool call (Cedar + entitlements, no LLM)")
    a.add_argument("tool")
    a.add_argument("args", nargs="*", metavar="KEY=VALUE",
                   help="tool arguments; values are parsed as JSON when possible, e.g. days=14 tables='[\"a\",\"b\"]'")
    a.add_argument("--principal", required=True, metavar="JSON",
                   help='the caller, e.g. \'{"id": "agent-1", "role": "librarian"}\'')
    n = sub.add_parser("answer", help="check an agent's answer against the rules (uses the LLM)")
    n.add_argument("-q", "--question", required=True)
    n.add_argument("-a", "--answer", required=True)
    n.add_argument("--subject", help="entity the answer is about (its certified facts are used)")
    s = sub.add_parser("serve", help="run the HTTP API (needs agentguard[server])")
    s.add_argument("--port", type=int, default=8088)
    su = sub.add_parser("setup", help="install external components")
    su.add_argument("component", choices=["leanrdf"], help="leanrdf: build and verify the LeanRDF checker")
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
