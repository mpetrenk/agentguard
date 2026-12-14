"""Composes the three modules for one project. Contains no domain content.

  facts      (modules/leanrdf)  certified class membership from the ontology
  reasoning  (modules/arc)      policy rules as SMT; answer checks and entitlement checks
  actions    (modules/cedar)    authorization of tool calls

check_action = actions (Cedar) AND every entitlement the tool declares (reasoning), both over certified facts.
check_answer = reasoning over certified facts.
Failure policy: anything not established fails closed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from agentguard.modules.arc.engine.llm import LLM

from .core.audit import Audit
from .core.errors import ConfigError, GuardError
from .core.ontology import Ontology
from .core.project import Project
from .core.statements import load_statements
from .core.tools import Tools
from .core.types import Facts
from .modules.arc import ReasoningModule
from .modules.cedar import ActionModule
from .modules.leanrdf import FactsModule


class App:
    def __init__(self, project: Project | str | Path | None = None, llm: LLM | None = None):
        self.p = project if isinstance(project, Project) else Project.load(project)
        self.p.build_dir.mkdir(parents=True, exist_ok=True)
        self.onto = Ontology(self.p.ontology_paths, self.p.cfg["facts"])
        self.tools = Tools.load(self.p.tools_path, self.onto) if self.p.tools_path.exists() else None
        self.facts = FactsModule(self.onto, self.p.cfg["facts"], self.p.build_dir / "certs")
        self.reasoning = (ReasoningModule(self.onto, self.p.cfg["reasoning"], self.p.cfg["llm"], self.p.build_dir, llm)
                          if self.p.enabled("reasoning") else None)
        if self.p.enabled("actions") and self.tools is None:
            raise ConfigError(f"actions module is enabled but the tool catalog is missing: {self.p.tools_path}")
        self.actions = (ActionModule(self.onto, self.tools, self.p.cfg["actions"], self.p.cfg["llm"], self.p.build_dir, llm)
                        if self.p.enabled("actions") else None)
        self.audit = Audit(self.p.build_dir / "audit.jsonl")
        rep = self.p.build_dir / "report.json"
        self.built_for = json.loads(rep.read_text()).get("ontology_sha256") if rep.exists() else None

    @property
    def stale(self) -> bool:
        return self.built_for != self.onto.digest

    # ------------------------------------------------------------------ build
    def build(self) -> dict:
        statements = load_statements(self.p.policy_files)
        if not statements:
            raise ConfigError(f"no policy statements found in {self.p.root / self.p.cfg['policies']}")
        issues: list[str] = []
        facts_rep = {k: v for k, v in self.facts.report().items() if k != "binary"}  # no local paths in report.json
        if facts_rep["unsupported_constructs"]:
            msg = (f"ontology uses {facts_rep['unsupported_constructs']}, which the verified checker's OWL 2 RL/EL "
                   "rules may not cover; facts depending on them can be missed")
            if self.p.cfg["facts"]["strict_ontology"]:
                raise ConfigError(msg)
            issues.append("facts: " + msg)
        if not facts_rep["binary_available"]:
            issues.append("facts: LeanRDF binary not found (run `agentguard setup leanrdf`); every class fact will be "
                          "UNKNOWN and checks fail closed")
        reasoning_rep = self.reasoning.build(statements) if self.reasoning else None
        actions_rep = self.actions.build(statements) if self.actions else None
        for name, rep in (("reasoning", reasoning_rep), ("actions", actions_rep)):
            if rep:
                issues += [f"{name}: {i}" for i in rep["issues"]]
        if self.tools and self.reasoning:
            names = {v.name for v in self.reasoning.pm.variables}
            for t, spec in self.tools.tools.items():
                for ent in spec.get("entitlements", []):
                    used = set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", re.sub(r"\{\w+\}", "", ent["claim"])))
                    used -= {"and", "or", "not", "ite", "true", "false", "=>"}
                    if used - names:
                        issues.append(f"tool {t}: entitlement claim uses variables the policy model lacks: {sorted(used - names)}")
        data_check = []
        if self.reasoning and self.p.cfg["reasoning"]["check_entities"] and self.facts.available():
            for e in self.onto.entity_names()[: int(self.p.cfg["reasoning"]["check_entities_limit"])]:
                a = self.reasoning.audit_entity(self.facts.facts(e))
                data_check.append(a)
                if a["status"] == "CONTRADICTS_DATA":
                    issues.append(f"reasoning: the compiled rules contradict the ontology's own data for {e}; every check "
                                  f"on it will fail. Rules involved: " + "; ".join(f"{r['id']} {r['smt']}" for r in a["rules"]))
        cited = set((reasoning_rep or {}).get("cited_statements", [])) | set((actions_rep or {}).get("cited_statements", []))
        uncovered = [s for s in statements if s not in cited]
        report = {
            "project": self.p.name, "ontology": self.onto.summary(), "statements": len(statements),
            "coverage": 1 - len(uncovered) / len(statements), "uncovered_statements": uncovered,
            "facts": facts_rep, "reasoning": reasoning_rep and {k: v for k, v in reasoning_rep.items() if k != "cited_statements"},
            "actions": actions_rep and {k: v for k, v in actions_rep.items() if k != "cited_statements"},
            "smt_rules": self.reasoning.rules_view() if self.reasoning else [],
            "data_check": data_check,
            "issues": issues, "ontology_sha256": self.onto.digest,
        }
        (self.p.build_dir / "report.json").write_text(json.dumps(report, indent=2, default=str))
        self.built_for = self.onto.digest
        return report

    # ------------------------------------------------------------------ entry points
    def get_facts(self, ref: str) -> Facts:
        return self.facts.facts(ref)

    def facts_view(self, ref: str) -> dict:
        """Certified facts about one entity, as a plain dict."""
        return self.facts.facts(ref).view()

    def entails(self, ref: str, cls: str) -> dict:
        return self.facts.entails(ref, cls)

    def check_action(self, tool: str, args: dict, principal: dict) -> dict:
        if self.actions is None:
            raise ConfigError("the actions module is disabled for this project")
        if tool not in self.tools.tools:
            return self.audit.log({"kind": "action", "tool": tool, "decision": "DENY", "reasons":
                                   [f"unknown tool {tool!r}: not in the tool catalog (default deny)"]})
        args = self.tools.check_call(tool, args)
        self.tools.check_principal(principal)
        spec = self.tools.tools[tool]

        cache: dict[str, Facts] = {}
        def facts_of(ref: str) -> Facts:
            if ref not in cache:
                cache[ref] = self.facts.facts(ref)
            return cache[ref]

        ra = spec.get("resource_arg")
        refs = [] if ra is None else (args[ra] if isinstance(args[ra], list) else [args[ra]])
        resources = [facts_of(r) for r in refs]
        ctx_facts = {a: facts_of(args[a]) for a in self.tools.context_entities(tool)}
        cedar = self.actions.decide(tool, args, principal, resources, ctx_facts)
        reasons = ActionModule.explain(cedar)
        ok = cedar["decision"] == "ALLOW"

        entitlements = []
        for ent in spec.get("entitlements", []):
            if self.reasoning is None:
                reasons.append("Entitlement: reasoning module disabled, cannot confirm (deny)")
                ok = False
                continue
            subj = args[ent["subject_arg"]]
            for ref in (subj if isinstance(subj, list) else [subj]):
                r = self.reasoning.entitlement(ent["claim"], args, facts_of(ref), ent.get("require", "VALID"))
                r["subject"] = facts_of(ref).entity
                entitlements.append(r)
                if r["passed"]:
                    reasons.append(f"Entitlement [{r['subject']}]: {r['claim']} is {r['finding']} under the policy and certified facts")
                else:
                    ok = False
                    why = {"INVALID": "contradicts the policy", "SATISFIABLE": "is possible but not implied by the certified facts"}
                    msg = f"Entitlement [{r['subject']}]: {r['claim']} {why.get(r['finding'], 'was not confirmed (' + r['finding'] + ')')}"
                    known = {k: v for k, v in r.get("policy_values", {}).items() if v != "not determined"}
                    if known:
                        msg += "; the policy gives " + ", ".join(f"{k} = {v}" for k, v in known.items())
                    reasons.append(msg)
        out = {"kind": "action", "tool": tool, "args": args, "principal": principal.get("id"),
               "decision": "ALLOW" if ok else "DENY", "reasons": reasons, "cedar": cedar, "entitlements": entitlements,
               "facts": {k: v.view() for k, v in cache.items()},
               "degraded": any(v.degraded for v in cache.values()), "closed_world": self.facts.closed_world,
               "facts_profile": self.facts.profile, "stale_build": self.stale}
        return self.audit.log(out)

    def check_answer(self, question: str, answer: str, subject: str | None = None, models: list[str] | None = None) -> dict:
        if self.reasoning is None:
            raise ConfigError("the reasoning module is disabled for this project")
        f = self.facts.facts(subject) if subject else None
        r = self.reasoning.check_answer(question, answer, f, models)
        out = {"kind": "answer", "question": question, "answer": answer, "subject": f.entity if f else None, **r,
               "facts": {f.entity: f.view()} if f else {}, "degraded": bool(f and f.degraded),
               "closed_world": self.facts.closed_world, "stale_build": self.stale}
        return self.audit.log(out)

    def info(self) -> dict:
        return {"project": self.p.name, "root": str(self.p.root), "modules": self.p.cfg["modules"],
                "ontology": self.onto.summary(), "facts": self.facts.report(), "stale_build": self.stale,
                "tools": sorted(self.tools.tools) if self.tools else []}
