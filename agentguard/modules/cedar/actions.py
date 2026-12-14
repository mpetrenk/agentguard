"""Module 3 (action guardrails): Cedar decides who may call which tool on which entity.

Build: an LLM drafts Cedar policies from the policy documents using a schema derived from the ontology
and the tool catalog. Each policy must parse alone, the set must validate against the schema, and each
policy cites its source statements. Repairs are fed back to the LLM.
Runtime: one Cedar request per resource entity (a tool over a list of entities needs every one allowed).
Entity classes come only from the facts module's certified classes, as Cedar parents.
Default deny. Anything that cannot be evaluated is a DENY with the error reported.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import cedarpy
from agentguard.modules.arc.engine.llm import LLM

from ...core.errors import ConfigError
from ...core.ontology import Ontology
from ...core.tools import Tools, cedar_quote
from ...core.types import Facts

SYSTEM = """You write Cedar authorization policies that gate an AI agent's tool calls.
Return JSON: {"policies":[{"cedar":"<exactly one permit or forbid policy>","sources":["S1",...]}]}
Rules:
- Cedar is default-deny. Write `permit` for what the statements allow and `forbid` only for explicit prohibitions.
- Use only the entity types, attributes, actions and context attributes in the schema. Do not invent any.
- To require class membership write `resource in Class::"<ClassName>"`.
- To exclude a class write `resource.provenAbsentClasses.contains("<ClassName>")` as a condition of a permit.
  NEVER write `!(resource in Class::"<ClassName>")`: unknown membership must not count as non-membership.
- The scope in parentheses contains ONLY `principal ...`, `action ...` and `resource ...`, separated by commas.
  Every other condition goes in a `when { ... }` clause after the parentheses, joined with &&.
- One policy per distinct permission or prohibition. Do NOT add @annotations.
- sources lists the ids of the statements the policy is grounded in.
- Formalize only statements about who may or may not perform which action on what. Ignore statements that only
  define values, quantities, eligibility or computed outcomes; a separate logic system handles those.
- Do not grant permissions the statements do not grant. If no statement is about permissions, return no policies.
- When a statement relates the resource to another entity of the call (listed in the action's context), use that
  entity's context attributes so the policy applies only to the entities the statement names.
Syntax skeleton (shape only, use the real names from the schema):
{example}"""


def _normalize(text: str) -> str:
    """Mechanical fixes only: strip code fences and ensure the single terminating semicolon."""
    t = re.sub(r"^```\w*\s*|\s*```$", "", text.strip()).strip()
    return t if t.endswith(";") else t + ";"


class ActionModule:
    def __init__(self, onto: Ontology, tools: Tools, cfg: dict, llm_cfg: dict, build_dir: Path, llm: LLM | None = None):
        self.o, self.tools, self.cfg, self.llm_cfg, self.build_dir = onto, tools, cfg, llm_cfg, build_dir
        self._llm = llm
        self.policy_path = build_dir / "policies.cedar"
        self.sources_path = build_dir / "cedar_sources.json"
        self.schema = tools.cedar_schema(onto)
        self.policies = self.policy_path.read_text() if self.policy_path.exists() else None
        self.sources = json.loads(self.sources_path.read_text()) if self.sources_path.exists() else {}

    @property
    def llm(self) -> LLM:
        self._llm = self._llm or LLM()
        return self._llm

    # ------------------------------------------------------------------ build
    def _check(self, policies: list[dict]) -> list[str]:
        errors: list[str] = []
        for i, p in enumerate(policies):
            try:
                n = len(json.loads(cedarpy.policies_to_json_str(p["text"])).get("staticPolicies", {}))
                if n != 1:
                    errors.append(f"policy {i} must contain exactly one policy, found {n}")
            except Exception as e:
                errors.append(f"policy {i} does not parse ({str(e)[:160]}). Its text was: {p['text']}")
        for i, p in enumerate(policies):
            if re.search(r"!\s*\(\s*resource\s+in\s+Class::", p["text"]):
                errors.append(f"policy {i} uses !(resource in Class::...). Use resource.provenAbsentClasses.contains(...) "
                              "instead, so an unknown fact does not grant access")
        if errors or not policies:
            return errors
        res = cedarpy.validate_policies("\n".join(p["text"] for p in policies), self.schema)
        if not res.validation_passed:
            for e in res.errors:
                m = re.search(r"policy(\d+)", str(e))
                errors.append(str(e) + (f"  [policy text: {policies[int(m.group(1))]['text']}]" if m else ""))
        return errors

    def build(self, statements: list[str], max_repairs: int = 3) -> dict:
        numbered = "\n".join(f"S{i}: {s}" for i, s in enumerate(statements, 1))
        ctx = self.cfg.get("domain_context", "")
        messages = [{"role": "system", "content": SYSTEM.replace("{example}", self.tools.example_policy())},
                    {"role": "user", "content": f"Schema:\n{self.tools.schema_text_for_llm(self.o)}\n\n"
                                                + (f"Domain context: {ctx}\n\n" if ctx else "")
                                                + f"Statements:\n{numbered}"}]
        policies: list[dict] = []
        errors: list[str] = ["not started"]
        for _ in range(max_repairs + 1):
            data = self.llm.json(self.llm_cfg["compile_model"], messages)
            policies, errors = [], []
            for item in data.get("policies", []):
                ids = [s for s in item.get("sources", []) if re.fullmatch(r"S\d+", str(s)) and 1 <= int(s[1:]) <= len(statements)]
                text = _normalize(str(item.get("cedar", "")))
                if not ids:
                    errors.append(f"policy has no valid source ids: {text[:100]}")
                policies.append({"text": text, "source_ids": ids, "sources": [statements[int(s[1:]) - 1] for s in ids]})
            if not errors:
                errors = self._check(policies)
            if not errors:
                break
            messages += [{"role": "assistant", "content": json.dumps(data)},
                         {"role": "user", "content": "Fix these problems and return the full JSON again:\n- " + "\n- ".join(errors)}]
        if errors:
            policies = []  # never install policies that failed validation
        text = "\n\n".join(f'@sources("{",".join(p["source_ids"])}")\n{p["text"]}' for p in policies)
        self.policy_path.write_text(text)
        self.sources = {f"policy{i}": p["sources"] for i, p in enumerate(policies)}
        self.sources_path.write_text(json.dumps(self.sources, indent=2))
        (self.build_dir / "cedar_schema.json").write_text(json.dumps(self.schema, indent=2))
        self.policies = text
        return {"policies": len(policies), "issues": errors, "policy_list": policies,
                "cited_statements": sorted({s for p in policies for s in p["sources"]})}

    # ------------------------------------------------------------------ runtime
    def _entity(self, rtype: str, f: Facts) -> tuple[dict, list[str]]:
        attrs, missing = {}, []
        for a in self.tools.resource_types[rtype].get("attributes", []):
            if a in f.values:
                attrs[a] = f.values[a]
            elif a in f.relations:
                attrs[a] = f.relations[a]
            else:
                missing.append(a)
        attrs["provenClasses"] = sorted(f.entailed)
        attrs["provenAbsentClasses"] = sorted(f.absent())
        ent = {"uid": {"type": rtype, "id": f.entity}, "attrs": attrs,
               "parents": [{"type": "Class", "id": c} for c in f.entailed]}
        return ent, missing

    def decide(self, tool: str, args: dict, principal: dict, resources: list[Facts],
               context_facts: dict[str, Facts] | None = None) -> dict:
        if self.policies is None:
            raise ConfigError("action module not built")
        spec = self.tools.tools[tool]
        rtype = spec["resource_type"]
        context = {a: args[a] for a in self.tools.context_args(tool)}
        for a, f in (context_facts or {}).items():
            context[a], context[f"{a}Classes"], context[f"{a}AbsentClasses"] = f.entity, sorted(f.entailed), sorted(f.absent())
        p_ent = {"uid": {"type": self.tools.principal_type, "id": principal["id"]},
                 "attrs": {k: principal[k] for k in self.tools.principal_attrs}, "parents": []}
        classes = [{"uid": {"type": "Class", "id": c}, "attrs": {}, "parents": []} for c in self.o.classes]
        targets = resources or [None]
        per: list[dict] = []
        for f in targets:
            if f is None:  # tool with no resource: authorize against a placeholder of the resource type
                ent, missing, rid = {"uid": {"type": rtype, "id": "_none"},
                                     "attrs": {"provenClasses": [], "provenAbsentClasses": []}, "parents": []}, [], "_none"
            else:
                ent, missing, rid = (*self._entity(rtype, f), f.entity)
            out = {"resource": rid, "decision": "DENY", "policies": [], "errors": []}
            if missing:
                out["errors"].append(f"record for {rid} lacks required attributes {missing}")
                per.append(out)
                continue
            try:
                r = cedarpy.is_authorized(
                    {"principal": f"{self.tools.principal_type}::{cedar_quote(principal['id'])}",
                     "action": f"Action::{cedar_quote(tool)}", "resource": f"{rtype}::{cedar_quote(rid)}",
                     "context": context},
                    self.policies, [p_ent, ent, *classes], self.schema)
                out["decision"] = "ALLOW" if r.decision == cedarpy.Decision.Allow else "DENY"
                out["policies"] = [{"id": pid, "sources": self.sources.get(pid, [])} for pid in r.diagnostics.reasons]
                out["errors"] = [str(e) for e in r.diagnostics.errors]
            except Exception as e:
                out["errors"].append(f"{type(e).__name__}: {e}")
            per.append(out)
        decision = "ALLOW" if per and all(x["decision"] == "ALLOW" for x in per) else "DENY"
        return {"decision": decision, "per_resource": per}

    @staticmethod
    def explain(cedar: dict) -> list[str]:
        out = []
        for x in cedar["per_resource"]:
            who = "" if x["resource"] == "_none" else f" [{x['resource']}]"
            if x["decision"] == "ALLOW":
                out.append(f"Cedar{who}: permitted by " + ", ".join(p["id"] for p in x["policies"]))
            elif x["policies"]:
                out.append(f"Cedar{who}: forbidden by " + ", ".join(p["id"] for p in x["policies"]))
            elif not x["errors"]:
                out.append(f"Cedar{who}: no policy permits this call (default deny)")
            out += [f"Cedar{who} error: {e}" for e in x["errors"]]
        return out
